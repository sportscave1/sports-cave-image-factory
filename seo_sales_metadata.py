"""Public Journal metadata derived from the story and the verified Shopify edition."""
import re

from product_sport_tags import TAGS, classify_product, key


def clean_handle(slug):
    # Drop opaque suffixes but retain meaningful numbers in the story (e.g. 700th).
    slug = re.sub(r'-(?=[a-f0-9]*\d)[a-f0-9]{8,}$', '', slug)
    slug = re.sub(r'(?:-(?!(?:19|20)\d\d\b)\d+)+$', '', slug)
    return slug + '-wall-art' if slug[-1].isdigit() else slug


def handle_choices(job):
    """Never move an outstanding receipt to a different URL on retry."""
    if job.get('reserved') or not job.get('publish'):
        yield job['handle']
        return
    base = clean_handle(job['copy']['slug'])
    yield base
    # If a story already owns the slug, distinguish this edition using product words.
    extra = [word for word in key(job['product']).split()
             if word not in base.split('-') and not word.isdigit()]
    if extra:
        yield clean_handle('-'.join([base, *extra[:6]]))
    yield base + '-collector-edition'


def search_description(copy, product):
    """Prefer the story-specific snippet, keeping older copy responses usable."""
    for snippet in (copy.get('meta_description'), copy['description']):
        if snippet and re.search(r'\b(?:art|artwork|prints?|fram(?:e[ds]?|ing)|posters?|edition)\b', snippet, re.I):
            return snippet
    # Use complete titles rather than clipping the story or inventing product details.
    fallback = copy['headline'].rstrip('.') + ' — ' + product['title']
    return fallback if len(fallback) <= 160 else copy['description']


def journal_tags(tags, product):
    """Use the upload taxonomy without copying operational or promotional product tags."""
    groups = product['collections']['nodes']
    classification = classify_product(dict(product, collections=groups))
    smart = [t for t in product['tags'] if re.fullmatch(
        r'SC_(?:SPORT|LEAGUE|SUBJECT|TEAM|EVENT|YEAR|FORMAT|THEME|CATEGORY)_[A-Z0-9]+(?:_[A-Z0-9]+)*', t)]
    if classification.ready:
        smart.extend(classification.required_tags)

    # Preserve the storefront's actual spelling (e.g. NBA, McLaren, 49ers).
    labels = {key(t.split('_', 2)[2]) for t in smart}
    labels.update(key(sport) for sport, code in TAGS.items() if code in smart)
    edition = re.split(r'\s+[-–—|:]\s+', product['title'])[0]
    readable = [t for t in product['tags'] if key(t) in labels or key(t) == key(edition)
                or key(t) in ('framed sports art', 'sports wall art')]
    art_labels = {label + ' wall art' for label in labels}
    readable.extend(g['title'] for g in groups if key(g['title']) in art_labels)
    result = {}
    for tag in [*tags, *readable, *smart]:
        tag = tag.strip()
        if not tag or len(tag) > 100 or not tag.isprintable() or ',' in tag:
            continue
        if re.match(r'^sc[-_]', tag, re.I) and tag not in smart:
            continue
        result.setdefault(tag.casefold(), tag)
    return list(result.values())
