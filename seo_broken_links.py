"""Evidence collected during the Companion audit. No network operations in the report reader."""
from collections import defaultdict
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from seo_companion_audit import ORIGIN, REPORT_URL_LIMIT, public_url
from seo_technical_audit import normalize_url

REPORT_KEY = 'seo_broken_links'
INVENTORY_KEY = 'seo_broken_links_inventory'
REDIRECTS = {301, 302, 303, 307, 308}
REDIRECT_QUERY = '''query SavedRedirects($after: String) {
    urlRedirects(first: 100, after: $after) {
        nodes { path target }
        pageInfo { hasNextPage endCursor }
    }
}'''


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def saved_redirects():
    from shopify_sync import graphql_request
    cursor = None
    for _ in range(100):
        data, _version = graphql_request(REDIRECT_QUERY, {'after': cursor})
        page = data['urlRedirects']
        yield from page['nodes']
        info = page['pageInfo']
        if not info['hasNextPage']:
            return
        if not info['endCursor'] or info['endCursor'] == cursor:
            break
        cursor = info['endCursor']
    raise ValueError('Incomplete redirect inventory')


def identity(value, base=ORIGIN):
    if not value or len(value) > 2048:
        raise ValueError('Invalid URL')
    url = public_url(normalize_url(public_url(value, base)))
    path = urlsplit(url).path
    if re.match(r'^/(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:cdn/|assets/|sitemap.*\.xml$|robots\.txt$|agents\.md$)', path, re.I):
        raise ValueError('Non-page URL')
    return url


class LinkReport:
    """Keep incoming edges even after a destination has already been visited."""

    def __init__(self):
        self.started = now()
        self.sources = defaultdict(set)
        self.checks = {}
        self.saved = {}
        self.gaps = set()
        self.maps = 0
        self.skipped = 0
        self.excluded_targets = set()
        self.inventory_complete = False
        self.throttles = defaultdict(int)

    def discover(self, value, source, *, base=ORIGIN):
        url = identity(value, base)
        if url not in self.sources and len(self.sources) >= REPORT_URL_LIMIT:
            self.gaps.add('Discovery limit reached. Further URLs were omitted.')
            return None
        self.sources[url].add(source)
        return url

    def redirects(self, rows):
        try:
            for row in rows:
                try:
                    url = self.discover(row['path'], 'Shopify redirect')
                except ValueError:
                    self.skipped += 1
                    try:
                        target = self.discover(row['target'], 'Shopify target of excluded path')
                        if target:
                            self.excluded_targets.add(target)
                    except ValueError:
                        pass
                    continue
                if not url:
                    break
                try:
                    self.saved[url] = self.discover(row['target'], 'Shopify target of ' + url)
                except ValueError:
                    self.saved[url] = None
            else:
                self.inventory_complete = True
        except Exception:
            self.gaps.add('Shopify redirect inventory unavailable or incomplete. Check navigation read access.')

    def inventory(self):
        return {'at': self.started, 'saved': self.saved, 'skipped': self.skipped,
                'excluded_targets': sorted(self.excluded_targets)}

    def fallback(self, inventory):
        if not inventory or self.saved:
            return
        self.gaps.add('Rechecked previously saved redirect paths from ' + inventory['at'] + '.')
        self.skipped = inventory['skipped']
        for url, target in inventory['saved'].items():
            self.discover(url, 'Shopify redirect')
            self.saved[url] = self.discover(target, 'Shopify target of ' + url) if target else None
        for target in inventory['excluded_targets']:
            self.discover(target, 'Shopify target of excluded path')

    def record(self, url, status=None, reason='', destination=None):
        self.checks[url] = (status, reason, destination, now())

    @staticmethod
    def section(url):
        path = re.sub(r'^/[a-z]{2}(?:-[a-z]{2})?/', '/', urlsplit(url).path, flags=re.I)
        return path.split('/')[1]

    def rate_limited(self, url):
        return self.throttles[self.section(url)] >= 3

    def response(self, url, fetched):
        status = fetched.status_code
        section = self.section(url)
        self.throttles[section] = self.throttles[section] + 1 if status == 429 else 0
        if self.rate_limited(url):
            self.gaps.add('Paused /' + section + ' after repeated HTTP 429 responses.')
        location = fetched.headers.get('Location') or fetched.headers.get('location')
        target, reason = None, ''
        if status in REDIRECTS:
            if not location or not location.strip():
                reason = 'Missing Location'
            else:
                try:
                    target = self.discover(location.strip(), 'Redirect from ' + url, base=url)
                except ValueError:
                    reason = 'Destination outside public scope'
        self.record(url, status, reason, target)
        return target

    def _trace(self, start, *, configured=False):
        """Walk recorded edges only. A short request budget never proves a loop."""
        url, seen = start, set()
        checked, status = self.started, None
        while True:
            if url in seen:
                return 'redirect', status, 'Saved loop' if configured else 'Redirect loop', url, checked
            seen.add(url)
            if configured and url in self.saved:
                target = self.saved[url]
                if not target:
                    return 'unknown', None, 'Saved target outside public scope', '', self.started
                url = target
                continue
            if url not in self.checks:
                return 'unknown', None, 'Not checked', '', checked
            status, reason, target, stamp = self.checks[url]
            checked = max(checked, stamp)
            if target:
                url = target
                continue
            final = url if url != start else ''
            if status in (404, 410):
                return ('redirect' if final else 'missing'), status, '', final, checked
            if reason == 'Missing Location':
                return 'redirect', status, reason, final, checked
            if status and 200 <= status < 300 and not reason:
                return None
            if not reason:
                reason = 'Blocked' if status in (401, 403, 429, 451) else 'Unverified'
            return 'unknown', status, reason, final, checked

    def snapshot(self, *, finished=True):
        rows = []
        gaps = set(self.gaps)
        pending = len(self.sources.keys() - self.checks.keys())
        if pending:
            gaps.add(f'{pending:,} discovered URLs still unchecked.')
        if self.skipped:
            gaps.add(f'Excluded private or app redirect paths ({self.skipped:,}). Public targets remain in scope.')
        for url in sorted(self.sources):
            if url not in self.checks:
                continue
            finding = self._trace(url)
            if url in self.saved:
                configured = self._trace(url, configured=True)
                if configured and (not finding or configured[0] == 'redirect' and finding[0] != 'redirect'):
                    kind, status, reason, final, stamp = configured
                    finding = kind, status, reason or 'Saved target', final, max(stamp, self.checks[url][-1])
            if not finding:
                continue
            kind, status, reason, final, stamp = finding
            sources = set(self.sources[url])
            for source in self.sources[url]:
                if source.startswith('Shopify target of '):
                    sources.discard('Redirect from ' + source.removeprefix('Shopify target of '))
            rows.append(dict(url=url, kind=kind, status=status, reason=reason, final=final,
                             checked=stamp, sources=sorted(sources)))
        unknown = sum(row['kind'] == 'unknown' for row in rows)
        if unknown:
            gaps.add(f'{unknown:,} URLs could not be verified. See the Unverified list.')
        return dict(started=self.started, finished=now() if finished else None, maps=self.maps,
                    pages=sum(bool(value[0]) for value in self.checks.values()),
                    discovered=len(self.sources), redirects=len(self.saved) + self.skipped,
                    gaps=sorted(gaps), rows=rows)


def pack_report(report):
    """Store a navigation source URL only once, even when it links to many failures."""
    index = {}
    rows = []
    for row in report['rows']:
        sources = [index.setdefault(source, len(index)) for source in row['sources']]
        rows.append({**row, 'sources': sources})
    return {**report, 'rows': rows, 'source_urls': list(index)}


def read_report():
    from supabase_backend import get_app_setting
    report = get_app_setting(REPORT_KEY, default={}, ensure_schema_first=False, pooled=True)
    # Initial snapshots stored the strings directly.
    if 'source_urls' in report:
        sources = report.pop('source_urls')
        for row in report['rows']:
            row['sources'] = [sources[i] for i in row['sources']]
    return report
