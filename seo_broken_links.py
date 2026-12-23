"""Evidence collected during the Companion audit. No network operations in the report reader."""
from collections import defaultdict
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from seo_companion_audit import ORIGIN, REPORT_URL_LIMIT, public_url
from seo_technical_audit import normalize_url
import seo_link_evidence as evidence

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
    seen = set()
    for _ in range(100):
        data, _version = graphql_request(REDIRECT_QUERY, {'after': cursor})
        page = data['urlRedirects']
        info = page['pageInfo']
        if type(info.get('hasNextPage')) is not bool or not isinstance(page['nodes'], list):
            raise ValueError('Invalid redirect inventory response')
        for row in page['nodes']:
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in ('path', 'target')):
                raise ValueError('Invalid Shopify redirect')
            yield row
        if not info['hasNextPage']:
            return
        if not page['nodes'] or not info['endCursor'] or info['endCursor'] in seen:
            break
        cursor = info['endCursor']
        seen.add(cursor)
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
        self.parsed = set()
        self.prior_links = []

    def checkpoint(self, links):
        """Save only completed HTML work, plus the frontier and compact internal edges."""
        urls = list(self.sources)
        index = {url: i for i, url in enumerate(urls)}
        return evidence.pack({'started': self.started, 'urls': urls,
                'ok': {str(index[u]): self.checks[u][-1] for u in self.parsed},
                'edges': [[index[src] for src in self.sources[u] if src in self.parsed] for u in urls],
                'links': [link for link in links if link['source_url'] in self.parsed]})

    def resume(self, state):
        """Reuse this job's parsed pages only. Recheck redirects and every uncertain response."""
        # Legacy checkpoints at the former cutoff may have lost links. Parse
        # those pages again rather than certify incomplete evidence on resume.
        if not state or ('link_blocks_v1' not in state and len(state.get('links', [])) >= 500):
            return
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(state['started'])).total_seconds()
        if not 0 <= age <= 7200:
            return
        urls = state['urls']
        if len(set(urls).union(self.sources)) > REPORT_URL_LIMIT or any(identity(url) != url for url in urls):
            return
        self.started = state['started']
        for url in urls:
            self.sources.setdefault(url, set())
        for i, stamp in state['ok'].items():
            url = urls[int(i)]
            if url not in self.saved:
                self.checks[url] = (200, '', None, stamp)
                self.parsed.add(url)
        for url, incoming in zip(urls, state['edges']):
            self.sources[url].update(urls[i] for i in incoming if urls[i] in self.parsed)
        self.prior_links = [link for link in evidence.expand(state)['links'] if link['source_url'] in self.parsed]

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
                        if target is None:
                            return
                        self.excluded_targets.add(target)
                    except ValueError:
                        pass
                    continue
                if not url:
                    break
                try:
                    target = self.discover(row['target'], 'Shopify target of ' + url)
                    if target is None:
                        return
                    self.saved[url] = target
                except ValueError:
                    self.saved[url] = None
            else:
                self.inventory_complete = True
        except Exception as error:
            # Never persist Shopify response bodies or authentication material.
            if 'ACCESS_DENIED' in str(error) or 'read_online_store_navigation' in str(error):
                self.gaps.add('Shopify denied redirect access. Check read_online_store_navigation on the installed app.')
            else:
                self.gaps.add('Shopify redirect inventory incomplete (' + type(error).__name__ + '). Check the Admin API connection.')

    def inventory(self):
        return {'at': self.started, 'saved': self.saved, 'skipped': self.skipped,
                'excluded_targets': sorted(self.excluded_targets)}

    def fallback(self, inventory):
        if not inventory or self.inventory_complete:
            return
        self.gaps.add('Used saved redirect paths from ' + inventory['at'] + ' for missing records.')
        self.skipped = max(self.skipped, inventory['skipped'])
        for url, target in inventory['saved'].items():
            if url in self.saved:
                continue
            self.discover(url, 'Shopify redirect')
            self.saved[url] = self.discover(target, 'Shopify target of ' + url) if target else None
        for target in inventory['excluded_targets']:
            self.discover(target, 'Shopify target of excluded path')

    def record(self, url, status=None, reason='', destination=None):
        self.checks[url] = (status, reason, destination, now())

    def response(self, url, fetched):
        status = fetched.status_code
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
            if reason == 'Storefront verification challenge':
                return 'unknown', status, reason, url if url != start else '', checked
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
            finding = self._trace(url)
            if url in self.saved and url in self.checks:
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
