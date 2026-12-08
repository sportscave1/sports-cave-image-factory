"""Meta Review winner entry into the existing Instant Experience companion."""
import base64
from copy import deepcopy
import hashlib
from io import BytesIO
import json
import re

from PIL import Image


def validate(result, selection):
    """A refresh must retain the selected, archived winner and exact product."""
    import ads_page
    context = result.get('creative_refresh_context') or {}
    source = context.get('source_winner') or {}
    mapping = source.get('product_mapping') or {}
    row = (selection or {}).get('row') or {}
    from meta_review_handoff import resolve_campaign_type
    resolution = resolve_campaign_type(source)
    if not resolution['confirmed'] or resolution['campaign_type'] != 'Instant Experience':
        raise ValueError('The automatic refresh queue uses the existing Instant Experience companion. Open Creative Refresh for this format.')
    issue = ads_page.validate_creative_refresh_context(context)
    if issue:
        raise ValueError(issue)
    if (not re.fullmatch(r'[a-f0-9]{64}', str(source.get('image_sha256') or ''))
            or not source.get('ad_id')):
        raise ValueError('Apply the original winner from Meta Review before adding a refresh to the queue.')
    if (str(mapping.get('product_id') or '').rsplit('/', 1)[-1] != str(row.get('shopify_product_id') or '').rsplit('/', 1)[-1]
            or not mapping.get('product_handle')
            or mapping['product_handle'] != ads_page._edition_ops_product_handle_from_row(row)
            or result.get('product_url') != mapping.get('product_url')):
        raise ValueError('Confirm the winner’s exact Edition Ops product before queuing its refresh.')
    for field, component in (('winning_primary_text', 'primary_text'), ('winning_headline', 'headline')):
        if context.get(field) != str(((source.get('components') or {}).get(component) or {}).get('value') or '').strip():
            raise ValueError('The queued refresh must use the selected winner’s original copy.')


def identity(result):
    """Report dates/metrics and new page sessions cannot create duplicate ads."""
    context = result.get('creative_refresh_context') or {}
    source = context.get('source_winner') or {}
    value = [source.get('account_id') or source.get('ad_account_id'), source.get('ad_id'),
             source.get('creative_id'), source.get('image_sha256'),
             context.get('winning_primary_text'), context.get('winning_headline'),
             result.get('product_id'), result.get('product_url'),
             result.get('category'), result.get('country')]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def enqueue_from_review(user, package):
    """The Apply action submits the existing refresh builder without another form."""
    import ads_page
    import ads_companion_queue
    import design_publish_ad as companion
    import meta_review_handoff as handoff

    resolution = handoff.resolve_campaign_type(package)
    if not resolution['confirmed'] or resolution['campaign_type'] != 'Instant Experience':
        raise ValueError('Automatic creative refresh currently uses Instant Experience.')
    market = companion.country_name(package.get('market'))
    # Check page access before archiving anything. Product enrichment below uses
    # the same canonical mapping and original-media archive as the manual route.
    from os_accounts import can_access_page
    if not user.get('id') or not all(can_access_page(user, page) for page in ('Ads', 'Posting', 'Files')):
        raise ValueError('Creative refresh requires access to Ads, Posting and Files.')
    state = {}
    handoff.queue(deepcopy(package), state, str(user['id']))
    source = state[handoff.PENDING]
    mapping = source.get('product_mapping') or {}
    row = mapping.get('canonical_row') or {}
    sport, country = companion.check_request(user, mapping.get('category') or mapping.get('sport'), market)
    context = ads_page.normalize_creative_refresh_context(dict(
        winning_primary_text=source['components']['primary_text']['value'],
        winning_headline=source['components']['headline']['value'], source_winner=source))
    # A fixed seed preserves assignments across retries; the shared builder owns
    # the complete prompt, refresh plan and one-pair-per-cover CSV contract.
    result = ads_page.build_ads_result_record(mapping.get('product_title'), sport, country,
        'Instant Experience', product_id=mapping.get('product_id'), product_url=mapping.get('product_url'),
        variation_token=source['image_sha256'], creative_refresh_context=context,
        product_metadata=ads_page.instant_experience_product_metadata_from_selection({'row': row}, category=sport))
    return ads_companion_queue.enqueue(user, result, {'row': row},
        request_key='creative-refresh:' + identity(result))


def opening_reference(value):
    """Send the actual immutable winner through the existing WebP paste protocol."""
    from meta_review_store import load_media
    source = value['result']['creative_refresh_context']['source_winner']
    digest = source.get('image_sha256')
    data, _ = load_media(digest)
    if not data or len(data) > 8 * 1024**2 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('The archived winning banner is unavailable or changed. Reapply it from Meta Review.')
    with Image.open(BytesIO(data)) as image:
        if image.width * image.height > 20_000_000 or getattr(image, 'n_frames', 1) != 1:
            raise ValueError('Use one supported original winning banner.')
        output = BytesIO()
        # Only the attachment container changes. Preserve decoded winner pixels;
        # its archived original and source hash remain unchanged.
        image.convert('RGBA' if 'A' in image.getbands() else 'RGB').save(output, format='WEBP', lossless=True)
    payload = output.getvalue()
    if len(payload) > 16 * 1024**2:
        raise ValueError('The winning banner exceeds the companion attachment limit.')
    return dict(name='winner-' + digest[:16] + '.webp', type='image/webp', size=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(), data=base64.b64encode(payload).decode('ascii'))


def prepare(value):
    """Use the normal product verification, retaining winner and product roles."""
    import ads_page
    from ads_product_catalog import verify_live_black_frame_variant
    from ads_auto_post import destination
    from product_upload_services import Dropbox
    import design_publish_ad as companion

    old = value['result']
    reference = opening_reference(value)  # Fail before opening ChatGPT if missing.
    black = verify_live_black_frame_variant(value['product_gid'], value['handle'])
    if not black.get('original_black_image_url'):
        raise ValueError('No verified original Black-frame product image is available for this refresh.')
    context = deepcopy(old['creative_refresh_context'])
    context['canonical_reference'] = dict(url=black['original_black_image_url'],
        product_id=value['product_gid'], product_handle=value['handle'],
        variant_ids=[black['variant_id']], authority='CANONICAL_PRODUCT',
        evidence='Verified Shopify Black-frame variant-associated image')
    result = ads_page.build_ads_result_record(old['product_name'], old['category'], old['country'],
        old['campaign_type'], product_id=old['product_id'], product_url=old['product_url'],
        variation_token=old['variation_token'], campaign_moment=old.get('campaign_moment'),
        product_metadata=old.get('product_metadata'), creative_refresh_context=context)
    source = context['source_winner']
    instructions = f'''The actual winning banner is attached as {reference['name']}: WINNER_IE / WINNER_REFERENCE.
This is the selected Meta ad {source['ad_id']}; archived original SHA-256: {source['image_sha256']}.
Inspect that attached banner for the winning creative direction, room type and message.
It replaces the New Ads creative reference; do not use the canonical product photograph as the winning ad.
Separately retrieve the exact CANONICAL_PRODUCT image at this verified Shopify URL:
{black['original_black_image_url']}
Product: {json.dumps(result['product_name'])}; Shopify ID: {value['product_gid']}.
Black variant: {black['variant_id']}; verification page: {black['variant_url']}.
Retrieve and inspect the actual canonical image before generation, preserving its exact edition and frame.
Follow the existing Creative Refresh brief below, including its reference roles and complete three-cover/copy output.
If either actual reference is unavailable, report SC_AD_BLOCKED; never substitute another winner or invent the product.'''
    dbx = Dropbox()
    root = dbx.context['root_path']
    folder = destination(dbx.api, root, result) + '/refresh-' + value['upload']
    dbx.api.ensure_folder_path(dbx.token, folder, root_path=root)
    return dict(stage='opening', result=result, folder=folder, reference=black,
                prompt=companion.delivery_prompt(result, instructions, folder, value['upload']))
