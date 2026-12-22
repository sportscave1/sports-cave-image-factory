"""Add at most one link per destination to existing Journal prose."""
import html
import re

from product_sport_tags import ALIASES, collection_sports, key


def _names(product, prefix):
    return {tag[len(prefix):].replace('_', ' ') for tag in product['tags'] if tag.startswith(prefix)}


def _terms(product):
    title = re.sub(r'\s+wall art$', '', product['title'], flags=re.I)
    parts = re.split(r'\s+[-–—|:]\s+', title)
    people = _names(product, 'SC_SUBJECT_')
    teams = _names(product, 'SC_TEAM_')
    identities = {key(name) for name in people | teams}
    short_names = [name for name in re.split(r'\s+vs\.?\s+', parts[-1], flags=re.I)
                   if ' ' not in name and len(name) >= 4 and any(key(name) in key(n).split() for n in people)]
    # Prefer the edition name over a player. Never use arbitrary marketing tags.
    for part in parts:
        if len(part.split()) >= 2 or key(part) in identities:
            yield part, 0 if part == parts[0] else 1, None
    for name in sorted(people | teams):
        yield name, 2, None

    for name in short_names:
        yield name, 3, None

    for group in product['collections']['nodes']:
        handle = group['handle']
        if not group.get('storefront') or not re.fullmatch('[a-z0-9_-]+', handle):
            continue
        label = re.sub(r' (wall art|collection)$', '', group['title'], flags=re.I)
        sports, athletes = collection_sports(group)
        if athletes or key(label) in identities:
            yield label, 0, handle
            # A short player name must also be explicit in the edition title.
            for name in short_names:
                if key(name) in key(label).split():
                    yield name, 2, handle
        if len(sports) == 1:
            sport, = sports
            for term in (sport, label, *ALIASES.get(sport, ())):
                yield term, 1, handle
            if sport == 'Ice Hockey':
                yield 'hockey', 1, handle


def linked_body(paragraphs, product):
    """Compute spans in the plain text, then escape slices once. Never rewrite copy."""
    if not re.fullmatch('[a-zA-Z0-9_-]+', product['handle']):
        raise ValueError('Invalid product handle')
    choices = []
    for term, priority, handle in _terms(product):
        if not term.strip():
            continue
        pattern = re.escape(term.replace('’', "'")).replace(r'\ ', r'\s+').replace("'", "['’]")
        for i, paragraph in enumerate(paragraphs):
            for match in re.finditer(r'(?<!\w)' + pattern + r'(?!\w)', paragraph, re.I):
                choices.append((priority, -len(match[0]), i, *match.span(), handle or '', key(match[0])))

    # Prefer a pair if both destinations have distinct, non-overlapping words.
    ordered = sorted(set(choices))
    products = [match for match in ordered if not match[5]]
    groups = [match for match in ordered if match[5]]
    selected = (products or groups)[:1]
    for item in products:
        # Do not split an edition name or full player name just to get a second link.
        if item[0] > products[0][0]:
            break
        _, _, i, start, end, _, name = item
        group = next((g for g in groups if g[6] != name and
                      (g[2] != i or g[4] <= start or g[3] >= end)), None)
        if group:
            selected = [item, group]
            break

    links = {}
    for _, _, i, start, end, handle, _ in selected:
        path = '/collections/' + handle if handle else '/products/' + product['handle']
        links.setdefault(i, []).append((start, end, path))

    body = []
    for i, paragraph in enumerate(paragraphs):
        cursor = 0
        body.append('<p>')
        for start, end, path in sorted(links.get(i, [])):
            body.append(html.escape(paragraph[cursor:start]))
            body.append(f'<a href="{path}">{html.escape(paragraph[start:end])}</a>')
            cursor = end
        body.append(html.escape(paragraph[cursor:]) + '</p>')
    return ''.join(body)
