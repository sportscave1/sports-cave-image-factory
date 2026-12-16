"""Optional fourth ad for New Ads. No additional image or product selection."""
import re
from difflib import SequenceMatcher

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
    return dict(result, include_catalogue=True, catalogue_text_count=3,
                master_prompt=master.replace(original, contract(catalogue=result)))


def instructions(result):
    return f"""Populate every original IA field. Keep variation 1 and do not rewrite the IA copy.
Primary Catalogue text for ONE fourth ad, with three distinct options
Read all three final IA primary texts first. Take the strongest hook, fan emotion and collector
detail from across them. Write THREE original, short paragraphs for the entire {result['category']} collection.
1. Lead with a vivid memory fans share. Connect it to what they'd want on their wall.
2. Start with a different detail of following the sport. Make the reader picture their own room.
3. Use a collector's perspective. Give fans a fresh reason to choose a piece that tells their story.
Each option must work alone. Vary openings, imagery, rhythm and invitations to explore the collection.
Use natural {result['country']} wording. Make the sport clear. Be specific to the sport, never a player.
No individual player, team, specific product, single moment, edition count, discount or scarcity claim.
Use at most 300 characters per option. No heading, URL, extra headline, CTA field, image or new file.
Put one different option in {COLUMN} on EACH of the three existing data rows, in order.
Check for blank, repeated or lightly reworded options and rewrite only those before saving.
Preserve every original IA field, row and image exactly."""


def validate_options(value):
    """Old queued packs supply one string. New packs must supply all three options."""
    legacy = isinstance(value, str)
    texts = (value,) if legacy else value
    if (not isinstance(texts, (list, tuple)) or len(texts) != (1 if legacy else 3)
            or any(not isinstance(t, str) or not 0 < len(t.strip()) <= 300 for t in texts)):
        raise ValueError('Fill every Primary Catalogue text with up to 300 characters.')
    keys = []
    for text in texts:
        key = ' '.join(re.findall(r'\w+', text.casefold()))
        if not key or any(SequenceMatcher(None, key, other, autojunk=False).ratio() >= 0.85 for other in keys):
            raise ValueError('Write distinct Primary Catalogue texts with different hooks and wording.')
        keys.append(key)
    return tuple(t.strip() for t in texts)


def primary_text(rows, result):
    texts = [row[COLUMN].strip() for row in rows if row[COLUMN].strip()]
    if result.get('catalogue_text_count') == 3:
        options = validate_options(texts)
    elif len(texts) == 1:
        options = validate_options(texts[0])
    else:
        raise ValueError('This earlier export requires one Primary Catalogue text.')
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
    players = [*context['ATHLETE_NAMES'], *re.split(r'\s+(?:&|vs\.?|and)\s+', subject, flags=re.I)]
    for player in players:
        parts = player.split()
        if (len(parts) == 2 and len(parts[-1]) >= 5 and parts[-1][0].isupper()
                and parts[-1].casefold() not in sport.split()):
            subjects.append(parts[-1])
    for text in options:
        normalized = ' '.join(text.casefold().split())
        if (any(' '.join(row['primary_text'].casefold().split()) == normalized for row in rows)
                or any(isinstance(name, str) and name.strip()
                       and re.search(r'(?<!\w)' + re.escape(name.strip().casefold()) + r'(?!\w)', normalized)
                       for name in subjects)):
            raise ValueError('Write fresh Primary Catalogue text about the sport without naming the featured product, player or team.')
    return options if len(options) == 3 else options[0]


def ad_name(product_set_name):
    name = ' '.join(str(product_set_name or '').split())
    name = re.sub(r'\s+(?:wall art|catalogue|catalog)$', '', name, flags=re.I)
    if not name:
        raise ValueError('The selected Meta product set needs a name.')
    return name.upper() + ' CATALOGUE'


def creative_payload(*, name, page_id, instagram_user_id, product_set_id, primary_text, url_tags, legacy=False):
    texts = validate_options(primary_text)
    # The catalogue supplies card links. Set only personalisation here, leaving
    # destination_type, website overrides and web_only app-link treatment unset.
    enabled = ('adapt_to_placement', 'description_automation', 'enhance_cta', 'inline_comment', 'hide_price')
    disabled = ('image_background_gen', 'add_text_overlay')
    # Only reconstruct the old enhanced request for an already-created creative.
    if legacy:
        enabled += ('product_browsing', 'image_touchups')
    else:
        texts = texts[:2]
    return {
        'name': name,
        'product_set_id': str(product_set_id),
        'object_story_spec': {
            'page_id': str(page_id),
            'instagram_user_id': str(instagram_user_id),
            'template_data': {
                'link': 'https://www.sportscaveshop.com/',
                'message': texts[0],
                **({'name': '{{product.name}}'} if legacy else {}),
                'call_to_action': {'type': 'SHOP_NOW'},
                'multi_share_end_card': False,
                'format_option': 'carousel_images_multi_items',
            },
        },
        'asset_feed_spec': {
            'bodies': [{'text': text} for text in texts],
            'descriptions': [{'text': 'Limited Edition'}],
            'ad_formats': ['CAROUSEL', 'COLLECTION'],
            'optimization_type': 'FORMAT_AUTOMATION',
            **({'audios': [{'type': 'random'}]} if legacy else {}),
        },
        'destination_spec': {
            'native_commerce_experience': {
                'shop': {'enroll_status': 'OPT_IN'},
                'product_browsing': {'enroll_status': 'OPT_IN' if legacy else 'OPT_OUT'},
            },
        },
        'degrees_of_freedom_spec': {
            'creative_features_spec': {
                **{key: {'enroll_status': 'OPT_IN'} for key in enabled},
                **{key: {'enroll_status': 'OPT_OUT'} for key in disabled},
            },
        },
        'url_tags': str(url_tags or ''),
    }


def _enrolment(settings, key):
    return (settings.get(key) or {}).get('enroll_status')


def unconfirmed_enhancements(actual, *, legacy=False):
    """Meta may withhold individual enhancements on ineligible placements."""
    features = (actual.get('degrees_of_freedom_spec') or {}).get('creative_features_spec') or {}
    missing = [key for key in ('description_automation', 'enhance_cta', 'inline_comment', 'hide_price')
               if _enrolment(features, key) != 'OPT_IN']
    if not legacy:
        if _enrolment(features, 'adapt_to_placement') != 'OPT_IN':
            missing.append('adapt_to_placement')
        return missing
    # Catalogue creatives may report touch-ups as placement adaptation.
    touchups = _enrolment(features, 'image_touchups') or _enrolment(features, 'adapt_to_placement')
    if touchups != 'OPT_IN':
        missing.append('image_touchups')
    if not (actual.get('asset_feed_spec') or {}).get('audios') and _enrolment(features, 'audio') != 'OPT_IN':
        missing.append('music')
    return missing


def standard_template(payload):
    """Original product carousel, with the first approved message and catalogue links."""
    story = payload['object_story_spec']
    standard = {key: payload[key] for key in ('name', 'product_set_id', 'url_tags')}
    standard['object_story_spec'] = dict(story, template_data=dict(story['template_data'], name='{{product.name}}'))
    return standard


def creative_mismatches(actual, creative_id, expected):
    """Keep failures actionable without logging creative content or the full Graph response."""
    actual = actual or {}
    story = actual.get('object_story_spec') or {}
    want = expected['object_story_spec']
    template = story.get('template_data') or {}
    data = want['template_data']
    feed = actual.get('asset_feed_spec') or {}
    wanted_feed = expected.get('asset_feed_spec', {})
    destination = actual.get('destination_spec') or {}
    commerce = destination.get('native_commerce_experience') or {}
    features = (actual.get('degrees_of_freedom_spec') or {}).get('creative_features_spec') or {}
    # Graph supplies WEBSITE_AND_SHOP by default on the original one-text template.
    default_shop = (not wanted_feed and destination.get('destination_type') == 'WEBSITE_AND_SHOP'
                    and _enrolment(commerce, 'shop') == 'OPT_IN')
    checks = {
        'creative ID': creative_id and str(actual.get('id')) == creative_id,
        'product set': str(actual.get('product_set_id')) == expected['product_set_id'],
        'Page': str(story.get('page_id')) == want['page_id'],
        'Instagram': str(story.get('instagram_user_id')) == want['instagram_user_id'],
        'catalogue cards': not (story.get('link_data') or template.get('child_attachments')
                                or template.get('image_hash') or template.get('image_url')
                                or template.get('multi_share_end_card')),
        'carousel format': template.get('format_option', data['format_option']) == data['format_option'],
        'product headline': template.get('name') == data.get('name'),
        'primary text': template.get('message') == data['message'],
        'catalogue destination': (
            (not destination.get('destination_type') or default_shop) and not destination.get('website')
            and actual.get('applink_treatment') in (None, '', 'automatic')
            and str(template.get('link', '')).rstrip('/') == data['link'].rstrip('/')),
        'Shop Now': (template.get('call_to_action') or {}).get('type') == 'SHOP_NOW',
        'generated backgrounds off': _enrolment(features, 'image_background_gen') != 'OPT_IN',
        'dynamic overlays off': _enrolment(features, 'add_text_overlay') != 'OPT_IN',
    }
    if wanted_feed:
        checks.update({
            'carousel and collection': (
                set(feed.get('ad_formats') or ()) == set(wanted_feed['ad_formats'])
                and feed.get('optimization_type') == 'FORMAT_AUTOMATION'),
            'primary text options': (
                sorted(b.get('text') or '' for b in feed.get('bodies') or [])
                == sorted(b['text'] for b in wanted_feed['bodies'])),
            'Limited Edition description': (
                [d.get('text') for d in feed.get('descriptions') or []] == ['Limited Edition']),
            'Shop': _enrolment(commerce, 'shop') == 'OPT_IN',
            'product browsing': _enrolment(commerce, 'product_browsing') == _enrolment(
                expected['destination_spec']['native_commerce_experience'], 'product_browsing'),
        })
        if 'audios' not in wanted_feed:
            checks['music off'] = not feed.get('audios') and _enrolment(features, 'audio') != 'OPT_IN'
            for feature in ('product_browsing', 'image_touchups'):
                checks[feature] = _enrolment(features, feature) != 'OPT_IN'
    return [label for label, ok in checks.items() if not ok]
