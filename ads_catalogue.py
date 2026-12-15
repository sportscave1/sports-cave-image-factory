"""Optional fourth ad for New Ads. No additional image or product selection."""
import re

TYPE = 'IA + Catalogue'
COLUMN = 'catalogue_primary_text'


def with_catalogue(result):
    """Extend only the export section used by the final Companion message."""
    if result.get('campaign_type') != 'Instant Experience' or result.get('workflow_mode') == 'creative_refresh':
        raise ValueError('IA + Catalogue requires a new Instant Experience pack.')
    master = result['master_prompt']
    from ads_page import build_instant_experience_completed_csv_contract as contract
    original = contract()
    if master.count(original) != 1:
        raise ValueError('Rebuild this pack with the current Instant Experience CSV format.')
    return dict(result, include_catalogue=True,
                master_prompt=master.replace(original, contract(catalogue=result)))


def instructions(result):
    return f"""Populate every original IA field. Keep variation 1 and do not rewrite the IA copy.
Primary Catalogue text for the fourth ad
After reading all three final primary texts, combine the strongest hook, fan emotion and collector appeal
from across all three into ONE fresh, short paragraph for the entire {result['category']} collection.
Use natural {result['country']} wording. Make the sport clear. Invite fans to explore the collection.
No individual player, team, specific product, single moment, edition count, discount or scarcity claim.
Use at most 300 characters. No heading, URL, extra headline, CTA field, image or new file.
Put this single description in {COLUMN} on the first data row only. Leave that last column empty
on rows 2 and 3. Preserve every original IA field, row and image exactly."""


def primary_text(rows, result):
    texts = [row[COLUMN].strip() for row in rows if row[COLUMN].strip()]
    if len(texts) != 1 or len(texts[0]) > 300:
        raise ValueError('Provide one Primary Catalogue text of up to 300 characters in catalogue_primary_text.')
    text = texts[0]
    normalized = ' '.join(text.casefold().split())
    from ads_page import resolve_instant_experience_description_context
    title = result.get('product_name') or ''
    context = resolve_instant_experience_description_context(
        title, result.get('category', ''), product_metadata=result.get('product_metadata'),
        country=result.get('country', ''))
    # Reuse the IA brief's known subjects, including both sides of a rivalry.
    # A single-player title may have no structured athlete metadata.
    subject = re.split(r'\s+[–—-]\s+', re.sub(r'\s+Wall Art\s*$', '', title, flags=re.I))[-1]
    subjects = [title, *context['ATHLETE_NAMES'], *context['TEAM_NAMES']]
    sport = str(result.get('category') or '').casefold()
    if subject and subject.casefold() != sport:
        subjects.append(subject)
    # Catch a named player's surname alone, even when the title is the only source.
    # Keep short common words such as "ball" available for sport-wide copy.
    for player in [*context['ATHLETE_NAMES'], subject]:
        parts = player.split()
        if (len(parts) == 2 and len(parts[-1]) >= 5 and parts[-1][0].isupper()
                and parts[-1].casefold() not in sport.split()):
            subjects.append(parts[-1])
    if (any(' '.join(row['primary_text'].casefold().split()) == normalized for row in rows)
            or any(isinstance(name, str) and name.strip()
                   and re.search(r'(?<!\w)' + re.escape(name.strip().casefold()) + r'(?!\w)', normalized)
                   for name in subjects)):
        raise ValueError('Write fresh Primary Catalogue text about the sport without naming the featured product, player or team.')
    return text


def ad_name(product_set_name):
    name = ' '.join(str(product_set_name or '').split())
    name = re.sub(r'\s+(?:wall art|catalogue|catalog)$', '', name, flags=re.I)
    if not name:
        raise ValueError('The selected Meta product set needs a name.')
    return name.upper() + ' CATALOGUE'


def creative_payload(*, name, page_id, instagram_user_id, product_set_id, primary_text, url_tags):
    # Graph product template, not the separate uploaded-card carousel workflow.
    return {
        'name': name,
        'product_set_id': str(product_set_id),
        'object_story_spec': {
            'page_id': str(page_id),
            'instagram_user_id': str(instagram_user_id),
            'template_data': {
                'link': 'https://www.sportscaveshop.com/',
                'message': primary_text,
                'name': '{{product.name}}',
                'call_to_action': {'type': 'SHOP_NOW'},
                'multi_share_end_card': False,
                'format_option': 'carousel_images_multi_items',
            },
        },
        'url_tags': str(url_tags or ''),
    }


def verify_creative(actual, creative_id, expected):
    actual = actual or {}
    story = actual.get('object_story_spec') or {}
    want = expected['object_story_spec']
    template = story.get('template_data') or {}
    data = want['template_data']
    return bool(creative_id and str(actual.get('id')) == creative_id
                and str(actual.get('product_set_id')) == expected['product_set_id']
                and str(story.get('page_id')) == want['page_id']
                and str(story.get('instagram_user_id')) == want['instagram_user_id']
                and not story.get('link_data') and not template.get('child_attachments')
                and not template.get('image_hash') and not template.get('image_url')
                and not template.get('multi_share_end_card')
                and template.get('format_option', data['format_option']) == data['format_option']
                and template.get('name') == data['name']
                and template.get('message') == data['message']
                and str(template.get('link', '')).rstrip('/') == data['link'].rstrip('/')
                and (template.get('call_to_action') or {}).get('type') == 'SHOP_NOW')
