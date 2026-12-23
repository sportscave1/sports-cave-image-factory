"""Read-only, bounded public-storefront audits for the SEO Companion queue."""
from collections import deque
from html.parser import HTMLParser
import json
import os
import posixpath
import re
import time
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from requests import Timeout, ConnectionError as RequestConnectionError

from seo_technical_audit import CrawlResponse, StorefrontCrawler, RequestBudgetExceeded, audit_html, normalize_url

ORIGIN = 'https://www.sportscaveshop.com'
AGENT = 'SportsCaveSEOCompanion'
REPORT_HTML_BYTES = 8_000_000
MAX_PAGES = 200
MAX_REQUESTS = 240
MAX_SECONDS = 600
# The same product can be linked from many distinct collection URLs in each market.
# Check each of those routes. They can fail independently of the canonical product.
REPORT_URL_LIMIT = 6_000
REPORT_MAP_LIMIT = 100
REPORT_SECONDS = 5_400


def public_url(value, base=ORIGIN):
    parsed = urlsplit(urljoin(base, str(value or '').strip()))
    try:
        valid = (parsed.scheme == 'https' and parsed.hostname in {'www.sportscaveshop.com', 'sportscaveshop.com'}
                 and not parsed.username and not parsed.password and parsed.port in (None, 443))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError('Only public Sports Cave HTTPS URLs are allowed.')
    path = parsed.path or '/'
    safety_path = posixpath.normpath('/' + unquote(unquote(path)).replace('\\', '/').lstrip('/'))
    safety_path = re.sub(r'^/[a-z]{2}(?:-[a-z]{2})?(?=/)', '', safety_path.lower())
    if any(safety_path == prefix or safety_path.startswith(prefix + '/') for prefix in
           ('/admin', '/account', '/cart', '/checkout', '/checkouts', '/apps', '/search', '/password',
            '/orders', '/discount', '/wallets', '/challenge', '/services', '/admin-api')):
        raise ValueError('Private and transactional storefront paths are excluded.')
    return urlunsplit(('https', 'www.sportscaveshop.com', path, parsed.query, ''))


def page_key(value):
    parsed = urlsplit(public_url(value))
    return parsed.path.rstrip('/') or '/'


def source_url(value):
    try:
        parsed = urlsplit(public_url(value))
    except ValueError:
        return ''
    path = parsed.path
    parts = [part for part in path.split('/') if part]
    in_scope = (not parts or parts in (['collections'], ['blogs'])
                or len(parts) == 2 and parts[0] in ('collections', 'pages')
                or 2 <= len(parts) <= 3 and parts[0] == 'blogs')
    if parsed.query or not in_scope:
        return ''
    return public_url(value)


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.current = [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            if self.current:
                self.links.append(self.current)
            self.current = {'href': attrs.get('href', ''), 'anchor': ''}
        elif tag == 'img' and self.current:
            self.current['anchor'] += ' ' + (attrs.get('alt') or '')

    def handle_data(self, data):
        if self.current:
            self.current['anchor'] += data[:500]

    def handle_endtag(self, tag):
        if tag == 'a' and self.current:
            self.current['anchor'] = ' '.join(self.current['anchor'].split())[:300]
            self.links.append(self.current)
            self.current = None


class Robots:
    """Match scoped groups, wildcards and longest rules; allow wins equal-length ties."""
    def __init__(self, lines):
        self.groups = []
        agents, rules, directives = [], [], False
        for line in [*lines, 'user-agent: __end__']:
            text = line.split('#', 1)[0].strip()
            if ':' not in text:
                continue
            field, value = (part.strip() for part in text.split(':', 1))
            field = field.lower()
            if field == 'user-agent':
                if agents and directives:
                    self.groups.append((agents, rules))
                    agents, rules, directives = [], [], False
                agents.append(value.lower())
            elif agents:
                directives = True
                if field in ('allow', 'disallow') and value:
                    rules.append((value, field == 'allow'))
        if agents and rules:
            self.groups.append((agents, rules))

    def can_fetch(self, agent, url):
        path = urlsplit(url).path or '/'
        if urlsplit(url).query:
            path += '?' + urlsplit(url).query
        path = unquote(path)
        groups = [(max((len(a) if a != '*' else 0 for a in agents if a == '*' or a in agent.lower()), default=-1), rules)
                  for agents, rules in self.groups]
        specificity = max((score for score, _ in groups), default=-1)
        matches = []
        for score, rules in groups:
            if score != specificity or score < 0:
                continue
            for pattern, allow in rules:
                pattern = unquote(pattern)
                expression = re.escape(pattern).replace(r'\*', '.*')
                if pattern.endswith('$'):
                    expression = expression[:-2] + '$'
                if re.match(expression, path):
                    matches.append((len(pattern.replace('*', '').rstrip('$')), allow))
        return max(matches, default=(0, True))[1]


def retry_delay(headers):
    from datetime import datetime, timezone
    from email.utils import parsedate_to_datetime
    value = str(headers.get('Retry-After') or headers.get('retry-after') or '').strip()
    if value.isdigit():
        return int(value[:9])
    try:
        return max(0, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()) + 1)
    except (ValueError, TypeError, OverflowError):
        return 15


def challenged(headers):
    return (headers.get('cf-mitigated') or headers.get('Cf-Mitigated') or '').lower() == 'challenge'


def section(url):
    path = re.sub(r'^/[a-z]{2}(?:-[a-z]{2})?/', '/', urlsplit(url).path, flags=re.I)
    return path.split('/')[1]


class CrawlerAccessError(ValueError):
    """Safe diagnostic for the worker. Never include raw credentials."""


def crawler_headers():
    """Shopify Web Bot Auth for the primary storefront only, never part of audit output."""
    raw = os.environ.get('SEO_CRAWLER_AUTH')
    if not raw:
        return {}
    try:
        values = json.loads(raw)
        headers = {name: values[name] for name in ('Signature', 'Signature-Input')}
        if not all(isinstance(v, str) and v.strip() == v and v and v.isascii()
                   and v.isprintable() and len(v) <= 4096 for v in headers.values()):
            raise ValueError
        expiry = re.search(r';\s*expires=(\d+)', headers['Signature-Input'])
        if expiry and int(expiry[1]) <= time.time():
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise CrawlerAccessError('Invalid or expired Shopify crawler access. Replace SEO_CRAWLER_AUTH.') from None
    return {**headers, 'Signature-Agent': '"https://shopify.com"'}


class PublicCrawler(StorefrontCrawler):
    # The technical client retries 429 immediately. Handle it here across every resource instead.
    retry_status_codes = StorefrontCrawler.retry_status_codes - {429}

    def __init__(self, *args, **kwargs):
        self._auth = crawler_headers()
        if self._auth:
            kwargs.setdefault('request_interval_seconds', 0.5)
        super().__init__(*args, **kwargs)
        self._base_interval = self.request_interval_seconds
        self._clear_requests = 0
        self._paused = False
        self.stats['rate_limits'] = 0
        self.stats['challenges'] = 0
        self.session.headers['User-Agent'] = AGENT + '/1.0 (Sports Cave public link audit)'

    def _request_once(self, method, url, **kwargs):
        if method not in ('GET', 'HEAD'):
            raise ValueError('SEO Companion is read-only.')
        url = public_url(url)
        if getattr(self, 'robots', None) and not self.robots.can_fetch(AGENT, url):
            raise ValueError('Excluded by robots.txt')
        # Only send these headers after public_url has pinned the origin, never on the session.
        if self._paused:
            raise RequestBudgetExceeded('Storefront rate limit persisted. Check Shopify crawler access.')
        for attempt in range(4):
            response = super()._request_once(method, url, headers=self._auth, **kwargs)
            if challenged(response.headers):
                # A browser verification page isn't a page result or a transient load spike.
                self.stats['challenges'] += 1
                if response.status_code == 429:
                    self.stats['rate_limits'] += 1
                if response.headers.get('Retry-After') or response.headers.get('retry-after'):
                    delay = retry_delay(response.headers)
                    if delay > 120:
                        self._paused = True
                    else:
                        self.sleeper(delay)
                return response
            if response.status_code != 429:
                self._clear_requests += 1
                if self._clear_requests >= 30:
                    self.request_interval_seconds = max(self._base_interval, self.request_interval_seconds * 0.8)
                    self._clear_requests = 0
                return response
            self.stats['rate_limits'] += 1
            self._clear_requests = 0
            delay = max(5 * 2**attempt, retry_delay(response.headers))
            self.request_interval_seconds = max(self._base_interval, min(8, self.request_interval_seconds * 2))
            if attempt == 3 or delay > 120 or self.stats['total_storefront_requests'] >= self.request_limit:
                self._paused = True
                return response
            response.close()
            self.sleeper(delay)

    def fetch_step(self, url):
        """Let the shared audit queue visit each redirect hop just once."""
        # Daily priorities may already have fetched an unredirected page for its technical audit.
        key = normalize_url(url)
        cached = self._page_cache.get(key)
        if cached and normalize_url(cached.url) == key:
            return cached
        response = self._request_once('GET', url, stream=True)
        try:
            headers = dict(response.headers)
            mime = response.headers.get('Content-Type', 'text/html').lower()
            text = ''
            if response.status_code == 200 and 'html' in mime:
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body.extend(chunk)
                    if len(body) > REPORT_HTML_BYTES:
                        break
                text = body.decode('utf-8', 'replace')
            self.stats['pages_fetched'] += 1
            return CrawlResponse(response.status_code, headers, text, url)
        finally:
            response.close()


def audit(job, *, crawler, progress=lambda value: None, stopped=lambda: False,
          clock=time.monotonic, max_pages=None, max_seconds=None, report=None, checkpoint=None):
    """Never infer absence beyond the checked HTML scope; never write to Shopify."""
    started = clock()
    targets = list(dict.fromkeys(public_url(url) for url in job.get('targets', [])))[:3]
    result = {'checked_at': job.get('started_at'), 'scope': 'Public server-rendered homepage, navigation, collections, blog and editorial HTML; target URLs from the daily report.',
              'targets': [], 'pages': [], 'links': [], 'proposals': [], 'gaps': [],
              'coverage_complete': False, 'storefront_changes': 0, 'report_date': job['date']}
    response = crawler.fetch_page(ORIGIN + '/robots.txt')
    if challenged(response.headers):
        raise RuntimeError('Storefront verification prevented reading robots.txt.')
    if response.status_code == 404:
        robots = Robots([])
        result['gaps'].append('robots.txt returned 404; no published rules were available.')
    elif response.status_code != 200:
        raise RuntimeError('robots.txt could not be verified; crawl was not started.')
    else:
        robots = Robots(response.text.splitlines())
    crawler.robots = robots
    queue, discovered = deque(), set()

    def enqueue(url, *, priority=False):
        if url and url not in discovered:
            discovered.add(url)
            if report is not None and url in report.checks:
                return
            if priority:
                queue.appendleft(url)
            else:
                queue.append(url)

    if report is not None:
        max_maps = REPORT_MAP_LIMIT
        max_pages = REPORT_URL_LIMIT if max_pages is None else min(max_pages, REPORT_URL_LIMIT)
        max_seconds = REPORT_SECONDS if max_seconds is None else min(max_seconds, REPORT_SECONDS)
        for url in sorted(report.parsed):
            if robots.can_fetch(AGENT, url):
                result['pages'].append({'url': url, 'status': 200, 'final_url': url})
            else:
                report.parsed.remove(url)
                report.checks.pop(url)
        result['reused_pages'] = len(result['pages'])
        result['links'] = [link for link in report.prior_links if link['source_url'] in report.parsed]
        enqueue(report.discover('/', 'Storefront'))
        for path in ('/collections', '/collections/v8-supercars-wall-art'):
            enqueue(report.discover(path, 'Companion starting page'))
        for url in report.sources:
            enqueue(url)
        for url in job.get('recheck', [])[:REPORT_URL_LIMIT]:
            try:
                enqueue(report.discover(url, 'Previously unverified URL'))
            except ValueError:
                report.gaps.add('Excluded a previous URL outside public scope.')
    else:
        max_maps = 10
        max_pages = MAX_PAGES if max_pages is None else max_pages
        max_seconds = MAX_SECONDS if max_seconds is None else max_seconds
        for path in ('/', '/collections', '/collections/v8-supercars-wall-art'):
            enqueue(ORIGIN + path)

    maps = deque([ORIGIN + '/sitemap.xml'])
    visited_maps = set()
    while maps and len(visited_maps) < max_maps:
        if stopped():
            raise InterruptedError('Companion stopped; audit can be retried.')
        url = maps.popleft()
        if url in visited_maps:
            continue
        visited_maps.add(url)
        try:
            if not robots.can_fetch(AGENT, url):
                raise ValueError('Sitemap excluded')
            fetched = crawler.fetch_page(url)
            if fetched.status_code != 200 or len(fetched.text) > 10_000_000:
                raise ValueError('Sitemap unavailable or too large')
            xml = ET.fromstring(fetched.text)
            kind = xml.tag.rsplit('}', 1)[-1]
            if kind not in ('sitemapindex', 'urlset'):
                raise ValueError('Invalid sitemap')
            if report is not None:
                report.maps += 1
            # Only direct loc / language alternate children, never nested image:loc.
            for node in (child for entry in xml for child in entry):
                tag = node.tag.rsplit('}', 1)[-1]
                alternate = report is not None and tag == 'link' and node.get('rel') == 'alternate'
                value = node.get('href') if alternate else node.text if tag == 'loc' else None
                if not value:
                    continue
                try:
                    candidate = public_url(value, url)
                    if kind == 'sitemapindex':
                        if report is not None or '/sitemap_products_' not in candidate:
                            maps.append(candidate)
                    elif report is not None:
                        if not candidate.endswith('/agents.md'):
                            enqueue(report.discover(candidate, url))
                    elif source_url(candidate):
                        enqueue(candidate)
                except ValueError:
                    result['gaps'].append('Excluded sitemap entry in ' + url)
        except (ValueError, ET.ParseError, OSError, RuntimeError):
            result['gaps'].append('Sitemap could not be read: ' + url)
        finally:
            crawler._page_cache.pop(normalize_url(url), None)
    if maps:
        result['gaps'].append('Sitemap discovery reached its file limit.')
    progress({'stage': 'auditing', 'sources_discovered': len(discovered), 'pages_checked': len(result['pages'])})
    for target in targets:
        if stopped():
            raise InterruptedError('Companion stopped.')
        if not robots.can_fetch(AGENT, target):
            result['gaps'].append('robots.txt excluded target: ' + target)
            result['targets'].append({'url': target, 'status': None, 'findings': []})
            continue
        try:
            response = crawler.fetch_page(target)
            final = public_url(response.url)
            result['targets'].append({'url': target, 'status': response.status_code, 'final_url': final,
                'findings': audit_html(target, status_code=response.status_code, headers=response.headers,
                                       html_text=response.text[:2_000_000], final_url=final)})
        except Exception as error:
            result['targets'].append({'url': target, 'status': None, 'findings': []})
            result['gaps'].append('Target could not be checked: ' + target + ' (' + type(error).__name__ + ')')
    target_keys = {page_key(url): url for url in targets}
    seen = set()
    blocked_until = {}
    deferred = deque()
    retrying = False
    last_progress = clock()
    while (queue or deferred) and len(result['pages']) < max_pages and clock() - started < max_seconds:
        if stopped():
            raise InterruptedError('Companion stopped.')
        if not queue:
            queue, deferred = deferred, deque()
            retrying = True
        url = queue.popleft()
        if url in seen:
            continue
        if blocked_until and clock() < blocked_until.get(section(url), 0):
            if retrying:
                if url not in report.checks:
                    report.record(url, reason='Deferred after storefront challenge')
            else:
                deferred.append(url)
            continue
        seen.add(url)
        if not robots.can_fetch(AGENT, url):
            if report is not None:
                report.record(url, reason='Blocked by robots.txt')
            else:
                result['gaps'].append('robots.txt excluded source: ' + url)
            continue
        try:
            if report is None:
                response = crawler.fetch_page(url)
            else:
                try:
                    response = crawler.fetch_step(url)
                except (Timeout, TimeoutError, ConnectionError, RequestConnectionError):
                    if retrying:
                        raise
                    seen.remove(url)
                    deferred.append(url)
                    continue
                if challenged(response.headers):
                    report.record(url, response.status_code, 'Storefront verification challenge')
                    blocked_until[section(url)] = clock() + 180
                    if not retrying:
                        seen.remove(url)
                        deferred.append(url)
                    continue
                if response.status_code in (408, 500, 502, 503, 504) and not retrying and not (
                        response.headers.get('Retry-After') or response.headers.get('retry-after')):
                    seen.remove(url)
                    deferred.append(url)
                    continue
                enqueue(report.response(url, response), priority=True)

            final = public_url(response.url)
            result['pages'].append({'url': url, 'status': response.status_code, 'final_url': final})
            if response.status_code != 200:
                if report is not None and response.status_code == 429:
                    report.gaps.add('HTTP 429 requires an extended pause. Check Shopify crawler access.')
                    break
                if report is None:
                    result['gaps'].append('Source returned HTTP ' + str(response.status_code) + ': ' + url)
                continue
            limit = REPORT_HTML_BYTES if report is not None else 2_000_000
            truncated = len(response.text) > limit or len(response.text.encode('utf-8')) > limit
            if truncated:
                result['gaps'].append('HTML exceeded the page size limit: ' + url)
            parser = Links()
            parser.feed(response.text[:limit])
            # Each source is parsed once. Limit deduplication memory to this page.
            link_ids = set()
            for link in parser.links:
                try:
                    if not link['href'] or link['href'].startswith('#'):
                        continue
                    destination = public_url(link['href'], final)
                    if report is not None:
                        # Append HTML discoveries behind the saved redirects and every sitemap locale.
                        enqueue(report.discover(destination, final))
                    elif len(discovered) < 2000:
                        enqueue(source_url(destination))
                except ValueError:
                    continue
                key = (destination, link['anchor'], link['href'])
                if page_key(destination) in target_keys and key not in link_ids:
                    link_ids.add(key)
                    result['links'].append({'source_url': url, 'anchor': link['anchor'],
                                            'href': link['href'][:1200], 'target_url': destination})
            if report is not None and not truncated:
                report.parsed.add(url)
        except RequestBudgetExceeded as error:
            queue.appendleft(url)
            result['gaps'].append(str(error) or 'Storefront request budget reached.')
            break
        except Exception as error:
            if report is not None and url not in report.checks:
                report.record(url, reason='Timeout' if isinstance(error, (Timeout, TimeoutError)) else 'Request failed')
            else:
                result['gaps'].append('Source could not be checked: ' + url + ' (' + type(error).__name__ + ')')
        finally:
            crawler._page_cache.pop(normalize_url(url), None)
            if checkpoint and report is not None and seen and len(seen) % 200 == 0:
                checkpoint(report.checkpoint(result['links']))
            if len(seen) % 10 == 0 or clock() - last_progress > 120:
                last_progress = clock()
                progress({'stage': 'auditing', 'pages_checked': len(result['pages']),
                          'sources_discovered': len(discovered), 'matching_links': len(result['links']),
                          'rate_limits': crawler.stats.get('rate_limits', 0),
                          'challenges': crawler.stats.get('challenges', 0)})
    queue.extend(deferred)
    result['remaining_sources'] = len(queue)
    result['sources_discovered'] = len(discovered)
    if report is not None:
        if not report.inventory_complete and not report.gaps:
            report.gaps.add('Shopify redirect inventory was not verified.')
        result['gaps'].extend(sorted(report.gaps))
        report.gaps.update(result['gaps'])
        # A confirmed missing destination is a finding. A blocked, failed or
        # unvisited URL means we could not verify coverage.
        findings = report.snapshot()['rows']
        unknown = {row['url'] for row in findings if row['kind'] == 'unknown'}
        unknown.update(url for url, (status, reason, _, _) in report.checks.items()
                       if not status or status >= 400 and status not in (404, 410)
                       or reason == 'Storefront verification challenge')
        result['missing_pages'] = sum(row['kind'] == 'missing' for row in findings)
        result['broken_redirects'] = sum(row['kind'] == 'redirect' for row in findings)
        result['redirect_inventory_complete'] = report.inventory_complete
        if unknown:
            result['gaps'].append(f'{len(unknown):,} URLs could not be verified. See Broken Links for individual checks.')
    result['coverage_complete'] = not queue and not result['gaps']
    if queue:
        result['gaps'].append('Crawl stopped at the page, request or time limit; remaining sources are not checked.')
    if report is None and len(discovered) >= 2000:
        result['gaps'].append('Discovery limit reached. Results are partial.')
        result['coverage_complete'] = False
    if report is not None:
        if queue:
            report.gaps.add('Crawl stopped at the page, request or time limit.')
        result['scope'] = 'Public storefront sitemaps, products, collections, pages, blogs and HTML navigation.'
    result['gaps'] = list(dict.fromkeys(result['gaps']))[:250]
    result['requests'] = crawler.stats['total_storefront_requests']
    result['rate_limits'] = crawler.stats.get('rate_limits', 0)
    result['challenges'] = crawler.stats.get('challenges', 0)
    result['duration_seconds'] = round(clock() - started, 1)
    result['proposals'] = proposals(result)
    result['limitations'] = 'No JavaScript-only links, private content, external backlinks, Shopify admin inventory, AU checkout availability or permanent-retirement decision was verified. No storefront write or outreach was performed.'
    result['deferred_work'] = 'This executor checks public HTML, technical observations and inbound links. Keyword research and copy/outreach drafting remain in the daily ChatGPT report; Shopify/admin checks and proposed live edits await review and implementation.'
    return result


def proposals(result):
    fixes = []
    for target in result['targets']:
        links = [r for r in result['links'] if page_key(r['target_url']) == page_key(target['url'])]
        if target['status'] in (404, 410):
            for link in links[:50]:
                fixes.append({'kind': 'broken_internal_link', **link, 'before': link['href'],
                    'proposed_after': 'Remove this buying link, or replace it with an equivalent, available edition after owner confirmation.',
                    'verification_required': 'Confirm retirement and an equivalent replacement, preserve collector facts and anchor intent, then verify HTTP 200, canonical and AU availability. A broad collection redirect is not assumed equivalent.'})
            fixes.append({'kind': 'retirement_review', 'target_url': target['url'],
                'before': 'HTTP ' + str(target['status']) + '; ' + str(len(links)) + ' matching link occurrences in checked HTML.',
                'proposed_after': 'Confirm permanent retirement. Keep the absent-page response if no equivalent replacement exists; propose a redirect only to a verified equivalent edition. No internal link edit is proposed where none was observed.',
                'verification_required': 'Check Shopify status/availability and Search Console/external entry URLs. Absence of links applies only to the recorded crawl scope.'})
        elif target['status'] is None:
            fixes.append({'kind': 'verification_gap', 'target_url': target['url'], 'before': 'Fetch not verified',
                'proposed_after': 'Resolve the recorded fetch or robots restriction and recheck before changing content.',
                'verification_required': 'Successful permitted public fetch; do not infer a broken page from a timeout.'})
    for i, fix in enumerate(fixes):
        fix['id'] = str(i + 1)
        fix['review_status'] = 'Awaiting review'
    return fixes
