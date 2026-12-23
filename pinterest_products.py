"""Optional product tagging on a confirmed Pin. Never create or recreate a Pin here."""
import re
from urllib.parse import urlsplit

import pinterest_api as api
from seo_companion_audit import ORIGIN


def description(copy, article_tags, sport):
    """Use approved public Journal topics. Never paste operational Shopify tags."""
    text = copy['description'].strip()
    published = {t.strip().casefold() for t in article_tags if isinstance(t, str)}
    candidates = [t for t in copy.get('tags', []) if t.casefold() in published]
    candidates += [sport]
    for tag in article_tags:
        match = re.fullmatch(r'SC_(?:SUBJECT|TEAM|EVENT|LEAGUE)_([A-Z0-9_]+)', tag)
        if match:
            label = match[1].replace('_', ' ')
            candidates.append(label if len(label) <= 4 else label.title())
    seen = {s.casefold() for s in re.findall(r'#(\w+)', text)}
    tags = []
    for candidate in candidates:
        if (not re.fullmatch(r"[\w '\u2019-]{2,48}", candidate) or '_' in candidate
                or re.match(r'(?i)^sc[- ]', candidate)):
            continue
        words = re.findall(r'[^\W_]+', candidate.replace("'", '').replace('\u2019', ''))
        tag = ''.join(w[0].upper()+w[1:] for w in words)
        if (len(tag) > 36 or not any(c.isalpha() for c in tag) or tag.casefold() in seen
                or tag.casefold() in {'sale', 'new', 'shopnow', 'featured', 'limitededition'}):
            continue
        seen.add(tag.casefold())
        tags.append('#' + tag)
        if len(tags) == 5:
            break
    return ' '.join([text, *tags]).strip()[:500]


def product_pin(generation, target, hero):
    """Only tag a Pinterest-identified Product Pin for this exact storefront path."""
    path = urlsplit(target).path
    if not re.fullmatch(r'/products/[a-z0-9][a-z0-9_-]*', path):
        return None
    domain = urlsplit(ORIGIN).hostname.removeprefix('www.')
    params = dict(page_size=250, domain=domain)
    for _ in range(4):
        page = api.request(generation, 'GET', '/pins', params=params)
        for pin in page['items']:
            identity = str(pin.get('id', ''))
            if pin.get('is_product') is not True or not identity.isdigit() or identity == hero:
                continue
            try:
                link = urlsplit(pin.get('link') or '')
            except ValueError:
                continue
            if (link.scheme == 'https' and link.netloc in (domain, 'www.'+domain)
                    and link.path.rstrip('/') == path):
                return identity
        if not page.get('bookmark'):
            break
        params = dict(params, bookmark=page['bookmark'])
    return None


def attach(item, candidate):
    generation, hero = item['generation'], item['pin_id']
    result = api.request(generation, 'POST', '/pins/' + hero + '/product_tags',
                         json={'product_tags': [{'pin_id': candidate}]})
    if not any(str(tag.get('pin_id')) == candidate for tag in result.get('product_tags', [])):
        raise api.Problem('Product tag unconfirmed.', retry=60)
    return candidate
