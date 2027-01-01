"""Design Studio's opt-in Instant Experience handoff and posting queue."""
import hashlib
import json
import logging
import re
import time
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode
from uuid import UUID, NAMESPACE_URL, uuid4, uuid5

from ads_auto_recovery import RetryAd
from ads_image_contracts import INSTANT_EXPERIENCE_CONCEPTS
from product_upload_staff_queue import connect, digest

PROJECT = 'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/project'
PREFIX = 'design_publish_ad:'
CONTROL_KEY = PREFIX + 'enabled'
HEARTBEAT_KEY = PREFIX + 'desktop'
CHAT = re.compile(r'https://chatgpt\.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2(?:-sports-cave-meta-ads)?/c/[a-f0-9-]{36}')
COUNTRIES = {'Australia': ('AUS', 'AU', 'Australia'), 'USA': ('USA', 'US', 'United States'),
             'UK': ('UK', 'GB', 'United Kingdom'), 'Canada': ('CAN', 'CA', 'Canada'),
             'New Zealand': ('NZ', 'NZL', 'New Zealand')}
COVERS = {idea['id']: idea.get('artifact_filename') or idea['scene_name'].lower().replace(' ', '-') + '.jpg'
          for idea in INSTANT_EXPERIENCE_CONCEPTS}
LABELS = {'waiting': 'Waiting for the published product', 'preparing': 'Preparing the verified mockup',
          'opening': 'Opening Meta Ads in ChatGPT',
          'generating': 'Waiting for ad copy and three covers', 'posting': 'Creating the Meta campaign',
          'complete': 'Ads created · paused for review', 'failed': 'Ad needs attention', 'cancelled': 'Cancelled'}
LOG = logging.getLogger(__name__)


def country_name(value):
    value = str(value or '').strip().casefold()
    return next((name for name, aliases in COUNTRIES.items()
                 if value in {label.casefold() for label in (name, *aliases)}), '')


def primary_country(details):
    from home_brief_calendar import HISTORY_PREFIX, display_markets
    from morning_design_queue import identity
    try:
        job = UUID(details.get('morning_design_job_id') or '')
    except ValueError:
        return country_name(details.get('primary_market'))
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''SELECT j.edition_date::text AS edition_date, j.section, a.value FROM morning_design_jobs j
            LEFT JOIN app_settings a ON a.key=%s || j.edition_date::text WHERE j.id=%s''',
                    (HISTORY_PREFIX, job))
        row = cur.fetchone()
    if row and row['value']:
        for item in row['value'].get(row['section'], []):
            if identity(str(row['edition_date']), row['section'], item) == str(job):
                markets = display_markets(item)
                return country_name(markets[0] if markets else '')
    return country_name(details.get('primary_market'))


def check_request(user, sport, country):
    from os_accounts import can_access_page
    from sports_categories import normalize_sport_category
    if not all(can_access_page(user, page) for page in ('Ads', 'Posting', 'Files')):
        raise ValueError('Publish + ad requires access to Ads, Posting and Files.')
    country = country_name(country)
    sport = normalize_sport_category(sport)
    if not country or not sport or sport == 'Other':
        raise ValueError('Choose a supported country and sport for the ad.')
    return sport, country


def enqueue(cur, upload, requester, sport, country):
    key = PREFIX + str(upload)
    payload = dict(upload=str(upload), requester=str(requester), sport=sport, country=country, stage='waiting')
    cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES (%s,%s::jsonb,now())
        ON CONFLICT DO NOTHING''', (key, json.dumps(payload)))
    cur.execute('SELECT value FROM app_settings WHERE key=%s', (key,))
    existing = cur.fetchone()['value']
    if existing['country'] != country or existing['sport'] != sport:
        raise ValueError('This PSD revision already has an ad job with different targeting.')


def public(value):
    if not value:
        return None
    generating = value['stage']=='generating' and value.get('chat_generating') and time.time()-value.get('chat_observed_at', 0)<120
    retry = value.get('auto_recovery') or {}
    from ads_partial_delivery import saved_count
    partial = bool(value.get('partial_posting'))
    single = partial and len(value.get('partial_routes') or []) == 1
    needs_review = (value.get('blocked_collection') and not partial) or (value['stage'] == 'failed' and 'moderation_blocked' in str(value.get('detail') or '').casefold())
    from ads_auto_recovery import POLICY_BLOCK
    reason = (value.get('blocked_collection') or {}).get('reason') or value.get('detail') or ''
    review_kind = 'provider' if POLICY_BLOCK.search(str(reason)) else 'delivery'
    review_label = f'Needs {review_kind} review · {saved_count(value)}/3 covers saved' if needs_review and value['stage'] != 'generating' else None
    if value.get('recovered_set_ready') and value['stage'] == 'failed':
        review_label = 'Photoshop recovery ready · review all 3 covers'
    detail = 'ChatGPT is still generating; waiting for finished attachments' if generating else str(value.get('detail') or '')
    if value['stage'] == 'failed' and 'moderation_blocked' in detail.casefold():
        detail += ' Reserve rooms apply only to retryable technical failures; this provider rejection requires review.'
    posting_label = None
    if partial and value['stage'] == 'complete':
        detail = ('One Meta ad created paused using the saved cover and matching copy. ' if single else
                  'Two Meta ads created paused using the saved covers and matching copy. ') + value['blocked_collection']['reason']
        posting_label = ('1 Meta ad' if single else '2 Meta ads') + ' created · paused for review'
    elif value.get('posting_id') and retry.get('code') == 'reconciliation' and value['stage'] in ('waiting','posting'):
        posting_label = 'Meta Posting needs review · ' + str(saved_count(value)) + (' cover saved' if single else ' covers saved')
    elif partial and value['stage'] == 'posting':
        posting_label = 'Creating 1 Meta ad' if single else 'Creating 2 Meta ads'
    alert = value.get('cover_alert') if value['stage']=='generating' else None
    if alert:
        detail = value['detail']
    return dict(label=posting_label or review_label or alert or ('Companion update needed for product reference' if value.get('waiting_for_upload_companion') and value['stage']=='opening' else
                       'Companion update needed for refresh' if value.get('waiting_for_refresh_companion') and value['stage']=='opening' else
                       'Continuing updated ad workflow' if value.get('superseded_by') else
                       'Automatic recovery scheduled' if value['stage']=='waiting' and retry.get('state')=='scheduled' else
                       'Confirming the existing ChatGPT handoff' if value.get('handoff_pending') and value['stage']=='opening' else
                       'ChatGPT is thinking / generating' if generating else
                       'Saving completed ad files' if value.get('blocked_collection') and not partial and value['stage']=='generating' else
                       'Waiting for Meta catalogue' if value.get('catalog_retry') and value['stage']=='generating' else
                       'Restoring missing ad attachments' if value.get('attachment_repair', {}).get('state') in ('ready','sending','submitted') and value['stage']=='generating' else
                       f"Collecting ad files · {sum(name in value['artifacts'] for name in COVERS.values())} of 3 covers" if value.get('artifacts') and value['stage']=='generating' and value.get('cover_index', 4) >= 4 else LABELS[value['stage']]), detail=detail,
                active=value['stage'] not in ('complete', 'failed', 'cancelled'),
                posting_id=value.get('posting_id'))


def _enabled(cur):
    cur.execute('SELECT value FROM app_settings WHERE key=%s', (CONTROL_KEY,))
    row = cur.fetchone()
    return row is None or row['value'] is not False


def settings(enabled=None):
    from database_read_pool import display_connection
    with (connect() if enabled is not None else display_connection(connect)) as conn, conn.cursor() as cur:
        if enabled is not None:
            cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
            cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES (%s,%s::jsonb,now())
                ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()""",
                        (CONTROL_KEY, json.dumps(enabled)))
        return {'enabled': _enabled(cur)}


def _confirm_posting(value, receipt):
    from meta_posting_jobs import confirmed_ads

    expected = len(value['partial_routes']) if value.get('partial_posting') else 3
    if (value.get('result') or {}).get('include_catalogue'):
        expected = 4
    if receipt.get('status') != 'COMPLETE' or confirmed_ads(receipt) != (expected, expected):
        return False
    value.update(stage='complete', detail='')
    value.pop('resume_stage', None)
    if value.get('auto_recovery'):
        value['auto_recovery'].update(state='complete', completed_at=time.time())
    return True


def _check_receipts(cur, values):
    """Resolve stale checkpoints in memory. Only the leased worker persists them."""
    pending = {}
    for value in values:
        if value['stage'] == 'posting' or (value['stage'] == 'waiting' and
                (value.get('auto_recovery') or value.get('posting_id'))):
            # A lost submit acknowledgement can leave posting_id unsaved.
            identity = _posting_id(value['upload'])
            if not value.get('posting_id') or value['posting_id'] == identity:
                pending[identity] = value
    if not pending:
        return
    # The Posting service initializes its schema lazily.
    cur.execute("SELECT to_regclass('meta_posting_submissions') AS ledger")
    if not cur.fetchone()['ledger']:
        return
    placeholders = ','.join(['%s::uuid'] * len(pending))
    cur.execute(f"""SELECT submission_id, status, ad_type, ad_results
                    FROM meta_posting_submissions
                    WHERE status='COMPLETE' AND submission_id IN ({placeholders})""", tuple(pending))
    for receipt in cur.fetchall():
        identity = str(receipt['submission_id'])
        value = pending[identity]
        if _confirm_posting(value, receipt):
            value['posting_id'] = identity


def _recovery_blocked(value):
    if value.get('draft_blocked') or value.get('recovered_set_ready'):
        return True
    blocker = value.get('blocked_collection')
    if not blocker:
        return False
    # Play retains the rejected export slots until Photoshop saves each cover.
    # A matching active fallback uses the normal no-progress timer.
    studio = value.get('ad_studio') or {}
    if (value['stage'] != 'generating' or blocker.get('photoshop') is not True
            or not value.get('resume_token') or not CHAT.fullmatch(value.get('chat_url') or '')
            or studio.get('held_index') != 4 or studio.get('sent') is not True
            or studio.get('review') or studio.get('review_opened')):
        return True
    from ads_partial_delivery import refresh_rejections
    slots = refresh_rejections(value)
    return (not slots or studio.get('index') != slots[0]
            or studio.get('name') != list(COVERS.values())[slots[0]])


def dashboard(job_id=None, *, recovery_ids=None):
    from companion_read_connection import read_connection
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("""SELECT
            (SELECT value FROM app_settings WHERE key=%s) AS enabled,
            (SELECT updated_at > now()-interval '95 seconds'
             FROM app_settings WHERE key=%s) AS online""", (CONTROL_KEY, HEARTBEAT_KEY))
        status = cur.fetchone()
        enabled = status['enabled'] is not False
        sql = """SELECT a.value - 'prompt' - 'result' AS value,
            a.value->'result'->'include_catalogue' AS include_catalogue, a.updated_at,
            (SELECT value->>'action' FROM app_settings WHERE key='ads_job_control:' || (a.value->>'upload')) AS control,
            COALESCE(j.title, a.value->'result'->>'product_name') AS title,
            CASE WHEN a.value->>'source' IN ('new_ads','creative_refresh') THEN 6 ELSE j.stage END AS upload_stage
            FROM app_settings a LEFT JOIN product_upload_staff_jobs j ON a.key=%s || j.id::text
            WHERE (j.id IS NOT NULL OR (a.key LIKE %s AND a.value->>'source' IN ('new_ads','creative_refresh')))
              AND NOT EXISTS (SELECT 1 FROM app_settings c WHERE c.key='ads_job_control:' || (a.value->>'upload') AND c.value->>'action'='delete')
              AND (%s::text IS NULL OR a.key=%s)
            ORDER BY CASE a.value->>'stage'
                WHEN 'preparing' THEN 0 WHEN 'opening' THEN 0 WHEN 'generating' THEN 0 WHEN 'posting' THEN 0
                WHEN 'waiting' THEN 1 ELSE 2 END,
                CASE WHEN a.value->>'stage'='waiting' THEN a.updated_at END,
                a.updated_at DESC, a.key LIMIT 100"""
        args = (PREFIX, PREFIX + '%', job_id, PREFIX + job_id if job_id else None)
        if recovery_ids:
            sql = sql.replace('ORDER BY CASE', 'ORDER BY (a.key=ANY(%s::text[])) DESC, CASE')
            args += ([PREFIX + key for key in recovery_ids],)
        cur.execute(sql, args)
        rows = cur.fetchall()
        for row in rows:
            if row['include_catalogue']:
                row['value']['result'] = {'include_catalogue': True}
        _check_receipts(cur, (row['value'] for row in rows if row['control'] not in ('cancel', 'delete')))
        jobs = []
        for row in rows:
            value = row['value']
            if row['control']=='delete': continue
            if row['control']=='cancel':
                value.update(stage='cancelled',detail='Automation stopped. Already-started Meta operations must be reviewed in Posting.')
            entry = dict(public(value), id=value['upload'], updated_at=row['updated_at'].isoformat(),
                         title=row['title'], country=value['country'], sport=value['sport'],
                         stage=value['stage'], control_action=row['control'] or '', chat_url=value.get('chat_url'), targeting=value.get('targeting'),
                         can_play=value['stage'] in ('waiting','failed','cancelled') or bool(value['stage']=='generating' and value.get('draft_blocked')),
                         resume_message=value['cover_index']+1 if value.get('draft_blocked') and value['stage']=='generating' else None, can_cancel=value['stage'] not in ('complete','cancelled'),
                         resumable=value['stage'] in ('failed','generating') and bool(value.get('chat_url') and value.get('folder')) and not value.get('posting_id'))
            if value.get('source') == 'creative_refresh':
                entry['title'] = 'Creative refresh · ' + str(row['title'] or '')
            if value['stage'] == 'waiting' and row['upload_stage'] == 6 and not value.get('auto_recovery'):
                entry['label'] = 'Ready for the ad queue' if enabled else 'Ready · queue paused'
            elif value['stage'] == 'waiting' and row['upload_stage'] == 7:
                entry['label'] = 'Product upload needs attention'
            if recovery_ids is not None:
                retry = value.get('auto_recovery') or {}
                issue = value.get('last_cover_issue') or {}
                index = value.get('cover_index')
                if (value['stage'] == 'generating' and type(index) is int and index in range(4)
                        and type(issue.get('first_seen')) in (int, float)
                        and issue.get('index') == index and issue.get('state') in ('attention','uncertain','sending')
                        and value.get('cover_alert') == f'Needs attention - message {index+1}/4 stalled'):
                    entry['cover_issue'] = dict(state=issue['state'], since=issue['first_seen'],
                        draft=bool(issue.get('draft_before_send')), message=index+1, cause=issue.get('cause'))
                entry.update(attempts=retry.get('attempts', 0), due=retry.get('next_at', 0),
                             blocked=_recovery_blocked(value),
                             checkpoint=value.get('cover_index'), dependency=row['upload_stage'] != 6)
            jobs.append(entry)
        # A reconciled receipt must yield the header to genuinely pending work.
        jobs.sort(key=lambda item: {'waiting': 1, 'complete': 2, 'failed': 2, 'cancelled': 2}.get(item['stage'], 0))
        return {'online': bool(status and status['online']), 'enabled': enabled, 'jobs': jobs}


def write(key, value):
    with connect() as conn, conn.cursor() as cur:
        cur.execute('UPDATE app_settings SET value=%s::jsonb, updated_at=now() WHERE key=%s',
                    (json.dumps(value), key))


def _source_token(job):
    return hashlib.sha256(('design-publish-ad:' + job).encode()).hexdigest()


def _posting_id(job):
    return str(uuid5(NAMESPACE_URL, 'sports-cave-design-publish-ad:' + job))


def _prompt(result, saved, folder, job):
    black = saved['originals']['black-frame']
    black_path = saved['folder'] + '/' + black['filename']
    preview = ('https://www.dropbox.com/home' + quote(saved['folder'], safe='/')
               + '?' + urlencode({'preview': black['filename']}))
    reference = f"""The launcher attaches the original black-frame WebP as {black['filename']}.
First decode that attachment and verify its size and Dropbox content hash below.
A matching attachment satisfies the original-reference requirement; no external-host download is needed.
Its connected Dropbox identity is file ID
{black['file_id']}, revision {black['revision']}, and exact path {json.dumps(black_path, ensure_ascii=False)}.
Expected size: {black['size_bytes']} bytes. Dropbox content hash: {black['content_hash']}.
Dropbox preview for identification: {preview}
Use that exact attached original as the explicit image reference for each of the three separate covers, following the artwork
preservation rules below. A storefront image, preview or other frame is not a substitute."""
    return delivery_prompt(result, reference, folder, job)


def delivery_prompt(result, reference, folder, job):
    from ads_ie_two_line import active, REVIEW
    footer_review = REVIEW if active(result.get('master_prompt')) else 'Before the final response, inspect every actual cover against its assigned HEADLINE, SUPPORTING LINE and CTA: all three lines must be visible, with the top separator replaced in place by the specified metallic gold shimmer. Correct missing footer elements through the supplied final creative review, keeping the rest unchanged. Then verify all four downloadable attachments are present above.'
    outputs = '\n'.join(f'- {idea["scene_name"]}: {folder}/{COVERS[idea["id"]]}'
                        for idea in INSTANT_EXPERIENCE_CONCEPTS)
    brief = 'New Ads Instant Experience'
    execution = '''COVER CALL ISOLATION
Resolve the verified original product file into the image tool's actual reference input for EVERY cover, including a quality correction. A previously generated cover is for inspection only and must not become another cover's product reference. Never rely on implicit latest-image selection.
Use one focused visual request for the current cover's saved room, camera, product, composition and exact footer. Keep the other covers, room libraries, CSV, Dropbox, catalogue, posting and delivery instructions outside the image-tool request. Request one standalone image per call, never a collage or three-cover sheet.
Retain a compact local per-call record of the exact visual request, actual reference input and returned generation ID when available. Record actual submitted inputs rather than reconstructing them from commentary. Preserve accepted covers and correct only a failing slot within the brief's bounded recovery rules.
END COVER CALL ISOLATION'''
    if result.get('workflow_mode') == 'creative_refresh':
        brief = 'existing Creative Refresh Instant Experience'
        execution = ''  # Its approved winner/canonical reference roles remain independent.
        outputs = '\n'.join(f'- Refresh {index}: {folder}/{name}' for index, name in enumerate(COVERS.values(), 1))
        footer_review = 'Apply the existing Creative Refresh brief’s own final image, copy and CSV review. Preserve its exact assigned footer wording and reference roles. Do not replace them with New Ads instructions.'
    return f"""Sports Cave automatic ad job {job}

{reference}

Apply the {brief} brief below. Generate the three full-resolution covers
and actual UTF-8 ad_copy.csv. For a complete package, return all FOUR original downloadable
files together. If an image remains blocked, still attach every completed image and the
CSV; report the missing filenames honestly without claiming success or regenerating a
rejected slot. Use exactly these filenames (the companion saves them to these paths):
{outputs}
- CSV: {folder}/ad_copy.csv

Return actual JPEGs under the given .jpg filenames, not preview thumbnails or contact sheets.
Filenames identify saved delivery slots; each resolved scene below determines the room.
Keep the original bytes available until delivery is confirmed. Check that each attachment
points to the actual exported file, rather than renaming only its link label. Include a
table with each exact filename in its first column and its original Library link when
available, so the companion can recover a broken chat-card download without regenerating art.
Keep the current CSV format. Do not add image URLs to the CSV. Do not publish Meta ads or
operate the Ads app. The companion downloads these four attachments, saves and verifies them
in the job's Dropbox folder, selects verified targeting, and submits the existing posting job.
Once all four downloadable files are present, emit SC_AD_READY: {job}.
If a required step is blocked, finish independent work and end with SC_AD_BLOCKED:
followed by the exact incomplete checkpoint. Once delivery is verified, report completion.

{execution}

{result['master_prompt']}

{footer_review}
"""


def _prepare(value, job):
    if value.get('source') in ('new_ads', 'creative_refresh'):
        from ads_companion_queue import prepare
        return prepare(value)
    import ads_page
    from ads_auto_post import destination
    from product_upload_intake import Intakes
    from product_upload_mapping import read_edition
    from product_upload_services import Dropbox
    from product_upload_staff_mapping import verified_package
    from shopify_sync import fetch_product_by_shopify_id

    intake = Intakes(connect).read(str(job['intake_id']), job['worker_actor'])
    if not intake:
        raise ValueError('The exact Product Uploads intake is missing.')
    # The ad/posting identity remains the logical upload ID. A restarted upload
    # has a separate delivery token, which owns its verified image receipt.
    saved = verified_package(intake, job.get('dispatch_id') or value['upload'])
    info = intake['data']
    pid = info.get('product_gid')
    if not pid or not read_edition(connect, pid):
        raise ValueError('The published product could not be matched in Edition Ops.')
    product = fetch_product_by_shopify_id(pid)
    if (not product or product['shopify_product_id'] != pid or product['status'] != 'ACTIVE'
            or not product.get('online_store_url') or product['online_store_url'] != job['storefront']):
        raise ValueError('The live Shopify listing does not match this upload.')
    dbx = Dropbox()
    black = saved['originals']['black-frame']
    path = saved['folder'] + '/' + black['filename']
    current = dbx.metadata_if_present(path)
    if not current or any(current.get(k) != black[v] for k, v in
            (('id', 'file_id'), ('rev', 'revision'), ('size', 'size_bytes'), ('content_hash', 'content_hash'))):
        raise ValueError('The black-frame mockup changed after the Product Uploads receipt.')
    metadata = info.get('metadata') or {}
    result = ads_page.build_ads_result_record(
        product['title'], value['sport'], value['country'], 'Instant Experience',
        product_id=pid, product_url=product['online_store_url'],
        variation_token=_source_token(value['upload'])[:16],
        product_metadata={'product_sport': value['sport'], **{k: metadata[k] for k in
                          ('athletes', 'teams', 'league') if k in metadata}})
    root = dbx.context['root_path']
    folder = destination(dbx.api, root, result) + '/publish-' + value['upload']
    dbx.api.ensure_folder_path(dbx.token, folder, root_path=root)
    return dict(stage='opening', result=result, folder=folder,
                upload_reference=dict(black, path=path),
                handle=product.get('handle') or PurePosixPath(job['storefront'].split('?')[0]).name,
                prompt=_prompt(result, saved, folder, value['upload']))


def _selected_product_set(rows, sport):
    from ads_target_relevance import tokens
    from sports_categories import normalize_sport_category
    for suffix in (('popular', 'set'), ('popular',), ('wall', 'art')):
        matching = [row for row in rows if row.get('id') and
                    (words := tokens(row.get('name')))[:-len(suffix)] and
                    words[-len(suffix):] == suffix and
                    normalize_sport_category(' '.join(words[:-len(suffix)])) == sport]
        if len(matching) == 1:
            return str(matching[0]['id'])
        if matching:
            raise ValueError(f'Multiple {sport} catalog sets match. Choose the correct set in Posting.')
    raise ValueError(f'No {sport} Popular Set or {sport} Wall Art set was found in the configured catalog.')


def _selected_audience(posting, refs, result):
    from ads_target_relevance import rank_relevant_meta_options
    options = posting._audience_options(refs)
    from posting_import_csv import canonical_posting_country
    country = canonical_posting_country(result['country'])
    countries = {row['id']: ((row.get('targeting') or {}).get('geo_locations') or {}).get('countries') or []
                 for row in refs.get('saved_audiences') or ()}
    code = posting.COUNTRY_META_CODES[country]
    matching = [row for row in options if row['type'] != 'broad' and
                (not countries.get(row['id']) or code in countries[row['id']])]
    ranked = rank_relevant_meta_options(matching, product_title=result['product_name'],
                                        sport=result['category'], id_key='key')['options']
    return ranked[0] if ranked else options[0]


def _download(provider, meta, size_limit):
    if not (0 < meta.get('size', 0) <= size_limit):
        raise ValueError(f"{meta['name']} is empty or exceeds the upload limit.")
    actual, response = provider.api.get_psd_file_response(provider.token, meta['id'], meta['rev'])
    try:
        if any(actual.get(k) != meta[k] for k in ('size', 'content_hash', 'path_display')):
            raise ValueError('The Dropbox ad files changed during verification.')
        data = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            data.extend(chunk)
            if len(data) > meta['size']:
                raise ValueError('Dropbox returned more data than the saved ad file.')
        if len(data) != meta['size']:
            raise RuntimeError('Dropbox returned an incomplete ad file.')
        return bytes(data)
    finally:
        response.close()


def _post_request(value):
    if value.get('blocked_collection') and not value.get('partial_posting'):
        raise ValueError('This package contains rejected image slots; preserve its completed exports for review.')
    from ads_partial_delivery import posting_routes
    routes = posting_routes(value) if value.get('partial_posting') else list(COVERS.items())
    from ads_creative_contract import obsolete
    if not value.get('posting_id') and obsolete(value.get('result')):
        raise ValueError('An obsolete creative release cannot create a new campaign; rebuild through the current ad queue.')
    import ads_direct_post
    import ads_image_workflow
    import ads_page
    import ads_posting_page as posting
    from posting_import_csv import canonical_posting_country
    from product_upload_services import Dropbox

    result = value['result']
    dbx = Dropbox()
    preflight = value.get('source') == 'new_ads'
    if preflight:
        from ads_preflight import verify
        creatives = verify(value, dbx)
        if not creatives:
            return None
    else:
        filenames = ['ad_copy.csv', *(name for _, name in routes)]
        receipts = value.get('artifacts') or {}
        if receipts and any(name not in receipts for name in filenames):
            return None
        files = [dbx.metadata_if_present(value['folder'] + '/' + name) for name in filenames]
        if not all(files):
            return None
        for name, meta in zip(filenames, files):
            receipt = receipts.get(name)
            if receipt and any(meta.get(field) != receipt[saved] for field, saved in
                               (('id','id'),('rev','rev'),('content_hash','hash'),('size','size'))):
                raise ValueError('A collected ad file changed after its receipt. Review the imported draft before posting.')
            if not (meta.get('id') and meta.get('rev') and meta.get('content_hash') and
                    meta.get('path_display') == value['folder'] + '/' + name):
                raise ValueError('Dropbox returned an ad file outside this job’s exact delivery folder.')
        if len({meta['content_hash'] for meta in files[1:]}) != len(routes):
            raise ValueError('The ad routes need distinct covers.')
    refs = ads_direct_post.references(posting.AD_TYPE, state={})
    from ads_companion_targeting import select
    targeting = select(refs, result, client=posting.MetaPostingClient(), saved=value.get('targeting'))
    set_id, audience = targeting['product_set_id'], targeting['audience']
    if value.get('targeting') != targeting:
        value['targeting'] = targeting
        write(PREFIX+value['upload'], value)
    if not preflight:
        copy = ads_page.parse_instant_experience_copy_csv(_download(dbx, files[0], 2 * 1024**2), result)
        creatives = []
        for (route, name), meta in zip(routes, files[1:]):
            data = _download(dbx, meta, 20 * 1024**2)
            ads_image_workflow.inspect_instant_experience_original(data, original_name=name)
            record = ads_image_workflow.build_meta_posting_image_record(data, original_name=name)
            if not record['valid'] or record['source_format'] != 'JPEG':
                raise ValueError(f'{name} must be a valid full-resolution JPEG.')
            creatives.append(dict(copy[route][0], image=record))
    catalog_id = str(refs['catalog_resolution']['id'])
    if not posting._posting_form_ready(product_title=result['product_name'], product_url=result['product_url'],
            country=result['country'], sport=result['category'], creatives=creatives, catalog_id=catalog_id,
            product_set_id=set_id, dataset_id=refs['dataset_resolution']['id'],
            identities_ready=refs.get('page') and refs.get('instagram'), expected_ads=len(routes)):
        raise ValueError('The completed Dropbox files did not pass the Posting form checks.')
    catalogue = {}
    if result.get('include_catalogue'):
        if not preflight or len(creatives) != 3 or not creatives[0].get('catalogue_primary_text'):
            raise ValueError('Verify all three IA covers and Primary Catalogue text before posting.')
        if result.get('catalogue_text_count') == 3:
            from ads_catalogue import validate_options
            catalogue['catalogue_primary_text'] = validate_options(
                [c.get('catalogue_primary_text') for c in creatives])
        else:
            catalogue['catalogue_primary_text'] = creatives[0]['catalogue_primary_text']
    return posting._build_posting_request(
        **catalogue,
        submission_id=_posting_id(value['upload']), product_id=result['product_id'],
        product_title=result['product_name'], product_handle=value['handle'], product_url=result['product_url'],
        country=canonical_posting_country(result['country']), sport=result['category'], catalog_id=catalog_id, product_set_id=set_id,
        audience=audience, creatives=creatives, partial_pack=bool(value.get('partial_posting')))


def _step(key, value, job, event, age):
    from ads_companion_controls import stopped
    from meta_posting_jobs import JOBS, TERMINAL
    from meta_posting_service import PostingBusyError

    from ads_creative_contract import replace_unposted
    if replace_unposted(value):
        return {}

    stage = value['stage']
    # Polling writes cannot renew a stage deadline. Bootstrap old checkpoints
    # from saved handoff/activity evidence once, then retain the start time.
    if value.get('timed_stage') != stage:
        started = time.time() - age
        if stage == 'generating':
            started = value.get('generation_started_at') or value.get('handoff_started_at') or value.get('last_chat_activity_at') or started
        value.update(timed_stage=stage, stage_started_at=started)
        write(key, value)
    stage_age = time.time() - value['stage_started_at']
    if stage == 'waiting' and job['stage'] == 7:
        raise ValueError('Product publication or Edition Ops mapping needs attention.')
    if stage == 'preparing' and job['stage'] == 6:
        value.update(_prepare(value, job))
        from ads_companion_stages import build
        if build(value):
            value['cover_index'] = 0
        write(key, value)
        stage, age = 'opening', 0
    chat_url = event.get('chat_url')
    if (isinstance(chat_url, str) and CHAT.fullmatch(chat_url)
            and event.get('state') in ('submitted', 'blocked') and not value.get('chat_url')):
        value['chat_url'] = chat_url
        write(key, value)
    if stage in ('opening', 'generating') and value.get('cover_index', 4) < 3:
        from ads_studio import checkpoint
        recovery = checkpoint(value, event)
        if recovery is not None:
            write(key, value)
            return recovery
    if stage == 'opening' and event.get('state') == 'submitted':
        value.pop('prompt', None)
        stage, age = 'generating', 0
        value['stage'] = stage
        value['last_chat_activity_at'] = time.time()
        value.update(generation_started_at=time.time(), timed_stage=stage, stage_started_at=time.time())
        value.pop('handoff_pending', None)
        value['detail'] = 'ChatGPT accepted the prompt; waiting for the finished covers and copy.'
        write(key, value)
    if stage == 'opening' and event.get('state') in ('sending', 'uncertain'):
        value.update(handoff_pending=True, detail='Checking the existing ChatGPT conversation. The prompt will not be sent again.')
        # Keep a separate start time so polling cannot extend the handoff timeout.
        if not value.get('handoff_started_at'):
            value['handoff_started_at'] = time.time() - age
        write(key, value)
    if stage == 'generating' and (value.get('blocked_collection') or {}).get('photoshop'):
        # The saved export itself can report moderation on every poll.
        from ads_partial_delivery import advance as recover_export
        return recover_export(value, event)
    if stage in ('opening', 'generating') and event.get('state') in ('failed', 'blocked'):
        from ads_auto_recovery import POLICY_BLOCK
        reason = str(event.get('reason') or 'Check the Meta Ads conversation for the blocked step.')[:600]
        if value.get('cover_index', 4) < 4:
            # The combined-prompt repair assumes all three slots were attempted.
            # Never send it into a partially completed staged conversation.
            raise ValueError(f"Ad message {value['cover_index'] + 1}/4 stopped. {reason}")
        if POLICY_BLOCK.search(reason):
            from ads_partial_delivery import begin
            if not begin(value, reason):
                raise ValueError(reason)
        elif event.get('state') == 'blocked':
            # A finished partial handoff names unavailable files. Collect its
            # original successful exports before considering partial completion.
            from ads_partial_delivery import begin
            begin(value, reason)
        if not value.get('collect_only'):
            if stage == 'generating' and CHAT.fullmatch(value.get('chat_url', '')):
                raise RetryAd(reason, code='generation', mode='complete_missing')
            if any(word in reason.lower() for word in ('network', 'temporar', 'timed out', 'interrupted', 'connection')):
                raise RetryAd(reason, code='generation' if stage == 'generating' else 'handoff',
                              mode='complete_missing' if stage == 'generating' else None)
            raise ValueError(reason)
    if value.get('blocked_collection') and not value.get('partial_posting'):
        from ads_partial_delivery import advance
        collected = advance(value, event)
        if collected is not None:
            return collected
    if stage == 'opening':
        if value.get('upload_reference') and event.get('product_upload_reference') is not True:
            value['waiting_for_upload_companion'] = True
            value['detail'] = 'Waiting for the companion update that attaches the verified product original. No ad prompt has been sent.'
            write(key, value)
            return {}
        if value.pop('waiting_for_upload_companion', False):
            value['detail'] = 'Opening the ad with the verified product original attached.'
            write(key, value)
        if value.get('source') == 'creative_refresh' and event.get('creative_refresh_reference') is not True:
            value['waiting_for_refresh_companion'] = True
            value['detail'] = 'Waiting for the companion update that attaches the winning banner. No refresh prompt has been sent.'
            write(key, value)
            return {}
        if value.pop('waiting_for_refresh_companion', False):
            value['detail'] = 'Opening creative refresh with the winning banner attached.'
            write(key, value)
        if time.time() - value.get('handoff_started_at', time.time() - age) > 3600:
            raise RetryAd('The desktop could not confirm the existing ChatGPT conversation. Rechecking its saved send receipt without resending the prompt.', code='handoff')
        if 'cover_index' in value and not (event.get('staged_ads') is True and event.get('ad_outcomes') is True):
            value['detail'] = 'Update and reload the Sports Cave Companion for four-stage Ads. No prompt sent.'
            write(key, value)
            return {}
        opening = dict(id=value['upload'], project=PROJECT, receipt=_source_token(value['upload']),
                       prompt=value['prompt'], stage=stage)
        if value.get('source') == 'creative_refresh':
            from ads_refresh_companion import opening_reference
            opening.update(workflow_mode='creative_refresh', reference=opening_reference(value))
        elif value.get('upload_reference'):
            from ads_upload_reference import opening_reference
            opening.update(workflow_mode='publish_upload', reference=opening_reference(value))
        if 'cover_index' in value:
            from ads_companion_stages import build
            opening['cover_stages'] = build(value)
            opening.pop('prompt')
        return opening
    if stage == 'generating':
        if value.get('cover_index', 4) < 4:
            from ads_companion_stages import advance
            previous = value['cover_index']
            index = advance(value, event)
            value.pop('cover_alert', None)
            value.pop('draft_blocked', None)
            value['detail'] = ('Writing ad copy and generating image 1', 'Generating image 2',
                               'Generating image 3', 'Submitting final handoff', 'Waiting for ad files')[index]
            missing = value.get('unavailable_covers', {})
            if missing:
                value['detail'] += ' · unavailable image(s) ' + ', '.join(str(int(i)+1) for i in missing)
            if index != previous:
                value['last_chat_activity_at'] = time.time()
            if index < 4:
                proof = event.get('cover_stage')
                if isinstance(proof, dict) and proof.get('state') in ('attention', 'uncertain', 'sending'):
                    value['detail'] = f"Check message {index+1}/4 in the saved Ads chat. Waiting for confirmed submission."
                from ads_companion_stages import stage_id
                if (isinstance(proof, dict) and proof.get('index') == index
                        and proof.get('id') == stage_id(value['upload'], index)
                        and event.get('chat_url') == value.get('chat_url') and value.get('chat_url')
                        and proof.get('state') in ('attention','sending','uncertain')
                        and not event.get('generating')):
                    blocked = proof.get('blocked') == 'draft_before_send' and proof['state'] == 'attention'
                    diagnostic = value.get('last_cover_issue') or {}
                    if diagnostic.get('index') != index or diagnostic.get('state') != proof['state']:
                        diagnostic = dict(index=index, state=proof['state'], first_seen=time.time())
                    diagnostic['draft_before_send'] = blocked
                    if proof.get('cause') in ('send_disabled', 'permit_declined', 'attachment', 'destination', 'before_permit'):
                        diagnostic.setdefault('cause', proof['cause'])
                    if proof.get('inspected') is True:
                        diagnostic['inspected'] = True
                    value['last_cover_issue'] = diagnostic
                    age_seconds = proof.get('age')
                    stalled = (time.time()-diagnostic['first_seen'] >= 180 or
                               (type(age_seconds) is int and age_seconds >= 180))
                    if blocked:
                        value['draft_blocked'] = True
                        value['detail'] = (f'Message {index+1}/4 was not sent. Companion detected a draft. '
                                           'Save your draft and leave the saved chat editor empty. Companion will recheck automatically.')
                        value['cover_alert'] = 'Draft detected before sending'
                    if stalled:
                        value['cover_alert'] = f'Needs attention - message {index+1}/4 stalled'
                if time.time() - value['last_chat_activity_at'] > 3600 and not event.get('generating'):
                    raise ValueError(f"Ad message {index+1}/4 could not be confirmed. Check the saved chat before resuming.")
                status = dict(version=2, index=index)
                if (isinstance(proof, dict) and proof.get('prepared_check') is True
                        and proof.get('state') == 'attention' and not value.get('draft_blocked')
                        and value.get('cover_alert') and event.get('finished') is True
                        and event.get('generating') is False and event.get('state') == 'submitted'
                        and index in (1, 2, 3) and not value.get('posting_id') and not value.get('studio_covers')):
                    from recovery_companion import ad_check
                    check = ad_check(connect, value)
                    if check:
                        status['prepared_check'] = check
                reply = dict(id=value['upload'], stage='generating', cover_stage=status)
                if value.get('studio_covers'):
                    status['placed'] = list(value['studio_covers'])
                    # Only reference verified local receipts, never rejected drafts,
                    # temporary links or the separate room-generation conversation.
                    chat = value.get('chat_url', '')
                    names = {str(i): name for i, name in enumerate(COVERS.values())
                             if str(i) in value['studio_covers'] and name in value.get('artifacts', {})}
                    reply['recovery_chat'] = dict(url=chat, files=names)
                    if not chat or event.get('chat_url') != chat:
                        value['detail'] = 'Photoshop saved · pending original Ads chat. Reopen the saved conversation.'
                        value['cover_alert'] = 'Waiting for the original Ads conversation'
                write(key, value)
                return reply
            value['last_chat_activity_at'] = time.time()
            if missing:
                # Collect only successful originals. Rejected slots are never
                # repaired or substituted, and keep their original CSV positions.
                from ads_partial_delivery import advance as collect_available
                names = list(COVERS.values())
                excluded = [names[int(i)] for i in missing]
                reason = 'Unavailable: ' + ', '.join(excluded) + '. See the saved ad chat.'
                value.update(collect_only=True, blocked_collection=dict(excluded=excluded, reason=reason))
                return collect_available(value, event) or {}
            write(key, value)
        if (CHAT.fullmatch(str(event.get('chat_url') or '')) and event.get('chat_url') == value.get('chat_url')
                and isinstance(event.get('generating'), bool)):
            now = time.time()
            if event['generating'] or event.get('activity') != value.get('chat_activity'):
                value['last_chat_activity_at'] = now
            elif not value.get('last_chat_activity_at'):
                value['last_chat_activity_at'] = now - age
            value.update(chat_generating=event['generating'], chat_observed_at=now, chat_activity=event.get('activity'))
            if event.get('finished') is True and not event['generating']:
                value.setdefault('chat_finished_at', now)
                if event.get('activity') != value.get('last_finished_activity'):
                    value.update(last_finished_activity=event.get('activity'), last_finished_at=now)
            write(key, value)
        if float((value.get('catalog_retry') or {}).get('next_at', 0)) > time.time():
            from ads_auto_recovery import schedule
            schedule(value, 'Waiting for the existing Meta catalogue sync', code='catalogue',
                     delay=value['catalog_retry']['next_at']-time.time())
            write(key, value)
            return {}
        transfer_detail = str(event.get('transfer_detail') or '')[:600]
        if transfer_detail and value.get('source') == 'new_ads':
            from ads_companion_transfer import FILES
            for filename in FILES:
                if transfer_detail.startswith(filename + ':'):
                    value.setdefault('transfer_errors', {})[filename] = transfer_detail
        from ads_attachment_repair import advance as advance_repair
        # A desktop can wait forever without reporting a failed download.
        # Restore originals only, in the saved chat, without regenerating art.
        last_progress = max(value.get('last_artifact_at', 0), value.get('last_chat_activity_at', 0),
                            value.get('chat_finished_at', 0))
        idle = time.time() - (last_progress or value['stage_started_at'])
        repair_event = event
        repair = value.get('attachment_repair') or {}
        if (repair.get('state') == 'submitted' and idle > 300 and
                event.get('chat_url') == value.get('chat_url') and
                event.get('finished') is True and event.get('generating') is False and
                event.get('activity') != repair.get('start_activity')):
            repair_event = {**event, 'transfer_failed': True, 'repair_id': repair['id']}
        if (idle > 300 and value.get('chat_generating') is False and
                (value.get('chat_finished_at') or value.get('artifacts')) and
                not value.get('attachment_repair') and CHAT.fullmatch(value.get('chat_url', ''))):
            repair_event = {**event, 'transfer_failed': True}
        if value.pop('completion_needed', False):
            repair_event = {**repair_event, 'complete_missing': True, 'transfer_failed': True}
        repair_send = False if value.get('partial_posting') else advance_repair(value, repair_event)
        if value.get('attachment_repair') and not value.get('partial_posting'):
            write(key, value)
            if value['attachment_repair']['state'] in ('ready', 'sending'):
                from ads_companion_transfer import delivery
                return dict(delivery(value), repair_send=repair_send)
        if transfer_detail and transfer_detail != value.get('detail'):
            value['detail'] = transfer_detail
            write(key, value)
        from ads_companion_targeting import CatalogPending
        try:
            request = _post_request(value)
        except CatalogPending as error:
            now = time.time()
            retry = value.setdefault('catalog_retry', {'started_at': now, 'attempts': 0})
            retry['attempts'] += 1
            delay = min(900, 60 * 2 ** min(retry['attempts'] - 1, 4))
            retry.update(next_at=now + delay, reason=str(error))
            from ads_auto_recovery import schedule
            value['collect_only'] = True
            schedule(value, str(error), code='catalogue', delay=delay)
            write(key, value)
            return {}
        if request:
            if stopped(value['upload']): return {}
            try:
                value['posting_id'] = JOBS.submit(request)
            except PostingBusyError:
                return dict(id=value['upload'], stage=stage)
            value.pop('catalog_retry', None)
            value['detail'] = 'Files verified - creating ads paused for review'
            stage, age = 'posting', 0
            stage_age = 0
            value['stage'] = stage
            value.update(timed_stage=stage, stage_started_at=time.time())
            write(key, value)
        elif stage_age > 21600:
            raise RetryAd('Ad generation exceeded six hours; retrying the saved chat.', code='generation', mode=None if value.get('collect_only') else 'complete_missing')
        elif time.time() - value.get('last_chat_activity_at', value['stage_started_at']) > 7200:
            raise RetryAd('The three covers and ad copy did not arrive; retrying the saved chat.', code='generation', mode=None if value.get('collect_only') else 'complete_missing')
    if stage == 'posting':
        row = JOBS.snapshot(value['posting_id'])
        if _confirm_posting(value, row):
            write(key, value)
        elif row.get('status') in TERMINAL or (row.get('running_here') is False and row.get('lease_active') is False):
            from ads_auto_recovery import catalogue_stop_reason, posting_can_resume, schedule
            from meta_posting_recovery import requires_reconciliation
            reason = catalogue_stop_reason(row)
            if reason and not requires_reconciliation(row):
                raise ValueError(reason)
            if posting_can_resume(row):
                # Rebuild from the same verified file receipts and frozen targeting.
                # The service owns reconciliation and reuses all completed IDs.
                request = _post_request(value)
                if request is None:
                    raise RetryAd('Restoring original posting inputs', code='posting')
                if str(request.submission_id) != value['posting_id']:
                    raise ValueError('The saved posting identity does not match this ad.')
                JOBS.resume(request)
                schedule(value, row.get('safe_error') or 'Continuing saved posting operations', code='posting')
                write(key, value)
            elif requires_reconciliation(row) or row.get('status') == 'AMBIGUOUS':
                # Monitor the durable outcome automatically; never replay a write
                # whose provider acceptance is unknown.
                schedule(value, 'Checking the existing Meta submission for a reconciled outcome; no duplicate ads will be created.', code='reconciliation', delay=900)
                write(key, value)
            else:
                raise ValueError('Meta Posting cannot resume because its saved objects were removed or changed. Open its existing receipt.')
        return {}
    if stage == 'generating':
        from ads_companion_transfer import delivery
        return delivery(value)
    return dict(id=value['upload'], stage=stage)


def tick(token, event, *, studio_event=None):
    from os_accounts import DEFAULT_STORE, can_access_page
    from companion_poll_transaction import connection
    from ads_companion_liveness import heartbeat

    # Contact is independent of claiming work. A busy queue must not make an
    # authenticated, retrying browser appear disconnected.
    heartbeat(connect, digest(token), HEARTBEAT_KEY)
    if event.get('heartbeat_only') is True:
        return {}
    lease = str(uuid4())
    lease_key = PREFIX + 'lease'
    with connection(connect) as conn, conn.cursor() as cur:
        # The existing durable Ads lease serializes claims. Holding the shared
        # desktop credential row here unnecessarily couples independent queues.
        enabled = _enabled(cur)
        reported = str(event.get('id') or '')
        if re.fullmatch(r'[a-f0-9-]{36}',reported):
            cur.execute("SELECT 1 FROM app_settings WHERE key=%s AND value->>'action' IN ('cancel','delete')",('ads_job_control:'+reported,))
            if cur.fetchone(): return {'stop': {'id':reported}}
        cur.execute("""SELECT a.key, a.value,
            CASE WHEN a.value->>'source' IN ('new_ads','creative_refresh') THEN 6 ELSE j.stage END AS stage,
            j.intake_id, j.worker_actor, j.storefront, j.dispatch_id,
            EXTRACT(EPOCH FROM now()-a.updated_at) AS age
            FROM app_settings a LEFT JOIN product_upload_staff_jobs j
                ON a.key=%s || j.id::text
            WHERE (j.id IS NOT NULL OR (a.key LIKE %s AND a.value->>'source' IN ('new_ads','creative_refresh')))
              AND NOT EXISTS (SELECT 1 FROM app_settings c WHERE c.key='ads_job_control:' || (a.value->>'upload')
                              AND c.value->>'action' IN ('cancel','delete'))
              AND (a.value->>'stage' IN ('preparing','opening','generating','posting')
               OR (a.value->>'stage'='waiting' AND
                   ((j.stage=6 OR a.value->>'source' IN ('new_ads','creative_refresh')) AND %s
                    AND (NOT (a.value ? 'auto_recovery') OR
                         COALESCE((a.value->'auto_recovery'->>'next_at')::double precision,0)<=EXTRACT(EPOCH FROM now()))))
               OR (a.value->>'stage'='failed' AND %s AND NOT (a.value ? 'recovery_checked_version')))
            ORDER BY CASE WHEN a.value->>'stage' IN ('preparing','opening','generating','posting') THEN 0
                          WHEN a.value->>'stage'='waiting' AND a.value ? 'blocked_collection' THEN 1
                          WHEN a.value->>'stage'='failed' THEN 2 ELSE 3 END,
                     a.updated_at, a.key LIMIT 1""", (PREFIX, PREFIX + '%', enabled, enabled))
        job = cur.fetchone()
        if not job:
            return {}
        # A durable lease works with the Supabase transaction pool and survives Edge retries.
        cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES (%s,%s::jsonb,now())
            ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()
            WHERE app_settings.updated_at < now()-interval '10 minutes'
            RETURNING key""", (lease_key, json.dumps(lease)))
        if not cur.fetchone():
            return {'busy': True}
        # Read the selected checkpoint after claiming the lease, in case another
        # runner finished between selection and acquisition.
        cur.execute("""SELECT value, EXTRACT(EPOCH FROM now()-updated_at) AS age
                       FROM app_settings WHERE key=%s""", (job['key'],))
        current = cur.fetchone()
        key, value, age = job['key'], current['value'], float(current['age'])
        if studio_event and (reported != value['upload'] or value['stage'] != 'generating'
                             or not value.get('ad_studio')):
            cur.execute('DELETE FROM app_settings WHERE key=%s AND value=%s::jsonb',
                        (lease_key, json.dumps(lease)))
            return {}
        # Repair overlapping checkpoints from older schedulers without losing
        # their saved chats/files. The selected job owns the slot until terminal.
        cur.execute('''UPDATE app_settings a SET value=jsonb_set(
                jsonb_set(a.value, '{resume_stage}', a.value->'stage'),
                '{stage}', '"waiting"'::jsonb)
            WHERE a.key LIKE %s AND a.key<>%s
              AND a.value->>'stage' IN ('preparing','opening','generating','posting')
              AND NOT EXISTS (SELECT 1 FROM app_settings c
                  WHERE c.key='ads_job_control:' || (a.value->>'upload')
                    AND c.value->>'action' IN ('cancel','delete'))''', (PREFIX+'%', key))
        cur.execute('''SELECT value ? 'ad_studio' AS studio FROM app_settings WHERE key=%s
            AND value->>'stage'='waiting' AND value ? 'resume_stage' ''', (PREFIX+reported,))
        deferred_report = cur.fetchone() if reported != value['upload'] else None
        recovering = False
        if value['stage'] == 'waiting':
            _check_receipts(cur, [value])
            if value['stage'] == 'complete':
                cur.execute('UPDATE app_settings SET value=%s::jsonb, updated_at=now() WHERE key=%s',
                            (json.dumps(value), key))
        if value['stage'] == 'failed':
            from ads_auto_recovery import legacy
            legacy(value)
            cur.execute('UPDATE app_settings SET value=%s::jsonb, updated_at=now() WHERE key=%s', (json.dumps(value), key))
        if value['stage'] == 'waiting' and job['stage'] == 6:
            if (value.get('auto_recovery') or {}).get('state') == 'scheduled':
                from ads_auto_recovery import activate
                activate(value)
                recovering = True
            else:
                value['stage'] = value.pop('resume_stage', 'preparing')
            age = 0
            cur.execute('UPDATE app_settings SET value=%s::jsonb, updated_at=now() WHERE key=%s',
                        (json.dumps(value), key))
    try:
        from ads_companion_controls import stopped
        if stopped(value['upload']): return {}
        if deferred_report:
            # Deferring a saved Studio placement must not cancel its chat or
            # destroy the remaining stage journal on the desktop.
            if deferred_report['studio']:
                return {'defer': {'id': reported}}
            return {'stop': {'id': reported}}
        if value['stage'] in ('complete', 'failed'):
            return {}
        requester = DEFAULT_STORE.get_user(value['requester'])
        if not requester or not all(can_access_page(requester, page) for page in ('Ads', 'Posting', 'Files')):
            raise ValueError('The requesting account no longer has Ads, Posting and Files access.')
        if studio_event:
            from ads_studio import transfer
            try:
                result = transfer(value, requester, *studio_event)
            except Exception:
                LOG.warning('Ads Studio transfer interrupted', exc_info=True)
                return {}
            if stopped(value['upload']):
                return {}
            write(key, value)
            return {'studio': result}
        delivered = event if event.get('id') == value['upload'] and not recovering else {}
        delivered = {**delivered, 'ad_outcomes': event.get('ad_outcomes') is True,
                     'staged_ads': event.get('staged_ads') is True,
                     'restore_stages': event.get('restore_stages') is True, 'product_upload_reference': event.get('product_upload_reference') is True}
        if value.get('source') == 'creative_refresh':
            delivered = {**delivered, 'creative_refresh_reference': event.get('creative_refresh_reference') is True}
        contact = event.get('studio_contact')
        if isinstance(contact, dict) and contact.get('id') == value['upload']:
            delivered['studio_contact'] = contact
        response = {'job': _step(key, value, job, delivered, age)}
        if value.pop('dependency_failed_at', None) is not None:
            write(key, value)
        return response
    except RetryAd as error:
        from ads_auto_recovery import schedule
        schedule(value, str(error), code=error.code, mode=error.mode)
        write(key, value)
        return {}
    except ValueError as error:
        value['recovery_checked_version'] = 1
        value.pop('prompt', None)
        value.update(stage='failed', detail=str(error)[:600])
        write(key, value)
        return {}
    except Exception:
        LOG.warning('Publish + ad could not advance; retaining the saved checkpoint', exc_info=True)
        from ads_auto_recovery import schedule
        schedule(value, 'A dependency is unavailable. Retrying the saved checkpoint automatically.', code='dependency')
        write(key, value)
        return {}
    finally:
        with connect() as conn, conn.cursor() as cur:
            cur.execute('DELETE FROM app_settings WHERE key=%s AND value=%s::jsonb',
                        (lease_key, json.dumps(lease)))


async def tick_route(request):
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        authorization = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', authorization):
            raise PermissionError('Desktop credential required.')
        event = await request.json()
        if not isinstance(event, dict):
            raise ValueError('Invalid ad job event.')
        return JSONResponse(await run_in_threadpool(tick, authorization[7:], event), headers=HEADERS)
    except Exception as error:
        return failure(error)
