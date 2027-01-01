"""Morning design jobs, using the existing paired Edge desktop credential."""
import hashlib
import logging
import re
import time
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from product_upload_staff_queue import connect, digest

LABELS = ('Pending', 'Opening ChatGPT', 'Generating', 'Uploaded · checking review metadata',
          'Ready for review', 'Needs attention')
CHAT = re.compile(r'https://chatgpt\.com/g/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?/c/[a-f0-9-]{36}')
LOG = logging.getLogger(__name__)
CANCELLED = 'Cancelled by user.'
DELIVERED = 'Delivered to Dropbox'

# Dropbox scans can outlive the desktop's HTTP deadline. One bounded background
# scan returns on a later poll; the existing prompt snapshot check rejects stale
# results after an explicit retry. Never queue an unbounded backlog of scans.
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
_verification_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='design-receipts')
_verification_lock = Lock()
_verification_future = None
_verification_prompts = {}
_sidecar_cache = OrderedDict()
_sidecar_cache_lock = Lock()


def _receipt_sidecar(provider, metadata):
    """Reuse only content pinned by a fresh listing's complete file identity."""
    from design_review_metadata import _read_sidecar
    key = tuple(metadata.get(field) for field in ('id', 'rev', 'path_display', 'size'))
    cacheable = all(key[:3]) and type(key[3]) is int and key[3] > 0
    if cacheable:
        with _sidecar_cache_lock:
            if key in _sidecar_cache:
                _sidecar_cache.move_to_end(key)
                return deepcopy(_sidecar_cache[key])
    result = _read_sidecar(provider, metadata)
    if cacheable and all(result[1].get(field) == metadata.get(field)
                         for field in ('id', 'rev', 'path_display', 'size')):
        with _sidecar_cache_lock:
            _sidecar_cache[key] = deepcopy(result)
            while len(_sidecar_cache) > 256:
                _sidecar_cache.popitem(last=False)
    return result


def poll_outputs(jobs):
    global _verification_future, _verification_prompts
    with _verification_lock:
        results = {}
        if _verification_future is not None and _verification_future.done():
            try:
                scanned = _verification_future.result()
                current = {str(job['id']): job['prompt'] for job in jobs}
                results = {key: result for key, result in scanned.items()
                           if current.get(str(key)) == _verification_prompts.get(str(key))}
            except Exception:
                LOG.warning('Design receipt scan failed; retrying on a later poll', exc_info=True)
            _verification_future = None
        if _verification_future is None and jobs:
            _verification_prompts = {str(job['id']): job['prompt'] for job in jobs}
            _verification_future = _verification_pool.submit(verify_outputs, jobs)
        return results


def _receipt(job):
    # Keep existing send journals valid; explicit retries get a fresh journal.
    retry = re.search(r'\nQueue retry receipt: ([a-f0-9-]{36})\n', job['prompt'])
    suffix = ':' + retry[1] if retry else ''
    return hashlib.sha256(('design:' + str(job['id']) + suffix).encode()).hexdigest()


def _output_key(job):
    if job.get('section') == 'edit':
        return str(job['id'])
    # Manual repeats must not accept artwork delivered for a previous attempt.
    receipt = re.search(r'\nQueue output receipt: ([a-f0-9-]{36})\n', job.get('prompt', ''))
    return receipt[1] if receipt else str(job['id'])


def _display_title(item):
    for field in ("title", "subject"):
        value = item.get(field)
        if isinstance(value, str) and value.strip():
            return value
    raise ValueError("A design recommendation needs a title or a verified subject.")


def identity(day, section, item):
    # Editorial corrections and reordering do not repeat a design already claimed.
    title = ' '.join(_display_title(item).split()).casefold()
    return str(uuid5(NAMESPACE_URL, f'sports-cave-morning-design:{day}:{section}:{title}'))


def discover(cur):
    from home_brief_calendar import HISTORY_PREFIX
    cur.execute('''SELECT value FROM app_settings, morning_design_control c
        WHERE c.singleton AND c.enabled AND starts_with(key,%s)
        AND value->>'date' >= c.start_date::text AND updated_at >= c.activated_at ORDER BY key''', (HISTORY_PREFIX,))
    editions = cur.fetchall()
    cur.execute('SELECT id FROM morning_design_jobs')
    existing = {str(row['id']) for row in cur.fetchall()}
    for row in editions:
        edition = row['value']
        from home_sports_morning_brief import design_sections
        for section in design_sections(edition):
            for item in edition.get(section, []):
                key = identity(edition['date'], section, item)
                if key in existing:
                    continue
                insert_suggestion(cur, edition['date'], section, item)

def reconcile_published():
    """Ingest accepted briefs while the desktop is offline; never claim or resubmit."""
    from companion_poll_transaction import connection
    with connection(connect) as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        if cur.fetchone() is None:
            return False
        discover(cur)
    return True


def _job_prompt(key, title, recommendation, *, primary_market="", approved_display_title=None, sport=""):
    from home_morning_brief_actions import _prompt
    from design_photo_prompt import creative_prompt, is_nfl
    if is_nfl(recommendation, sport):
        creative = creative_prompt(approved_display_title, recommendation, primary_market, sport=sport, label=title)
    else:
        creative = _prompt(title, recommendation, primary_market=primary_market, approved_display_title=approved_display_title)
    from design_rivalry_confrontation import is_new_rivalry_brief, apply_scope
    if is_new_rivalry_brief(title, recommendation):
        # Keep the existing prompt heading for queue recovery; insert after it.
        heading, sep, body = creative.partition('\n\n')
        creative = heading + sep + apply_scope(body)
    return creative + (
        '\n\nAUTOMATIC DESIGN QUEUE RECEIPT\n'
        f'Include morning_design_job_id = "{key}" in the final .upload.json handoff. '
        'Keep this receipt field exact. Do not put it in the artwork. '
        'Save only to Design Studio Review; do not publish a product. '
        'Always continue the complete design flow without a confirmation or approval pause. Report actual '
        'technical failures accurately and preserve completed work.\n')


def _waiting_refresh_prompt(job):
    """Refresh unclaimed jobs from the shared renderer without changing queue receipts."""
    from home_design_refresh import _refresh_prompt

    prompt = job['prompt']
    target = re.search(r'^Shopify product ID: (.+)$', prompt, re.M)
    if not target:
        raise ValueError('The queued refresh is missing its exact Shopify product ID.')
    _, found, tail = prompt.rpartition('\nInclude morning_design_job_id = "')
    if not found:
        raise ValueError('The queued refresh is missing its Review receipt.')
    tail = '\nInclude morning_design_job_id = "' + tail
    # Rebuild the brief as well as the stages: old snapshots explicitly allowed
    # a replacement title/story, which would contradict today's edition lock.
    page = re.search(r'^Product page(?: and current artwork reference)?: (.+)$', prompt, re.M)
    suggestion = re.search(r'^Research hypothesis from the Home recommendation: (.*?)\nDecision context:', prompt, re.M | re.S)
    evidence = re.search(r'^Decision context: (.+)$', prompt, re.M)
    if not page:
        raise ValueError('The queued refresh is missing its existing product reference.')
    rendered = _refresh_prompt(dict(
        title=job['title'], product_id=target[1].strip(),
        suggestion=suggestion[1].strip() if suggestion else 'Upgrade the imagery and collector finish for this existing edition.',
        evidence=evidence[1].strip() if evidence else 'Selected from Designs to Refresh.',
    ), page[1].strip())
    return 'SPORTS CAVE EXISTING DESIGN REFRESH\n' + rendered + tail


def _waiting_prompt(job):
    """Upgrade only unclaimed snapshots, keeping the saved brief and job ID."""
    prompt = job['prompt']
    from design_photo_prompt import HEADING, upgrade_waiting
    if job.get('section') != 'edit' and prompt.startswith(HEADING):
        return upgrade_waiting(prompt)
    if job.get('section') == 'edit':
        from design_edit_delivery import MARKER
        if MARKER in prompt:
            return prompt
        from design_execution_flow import CONTINUOUS_DESIGN_FLOW
        from design_review_prompt import EDIT_EXECUTION_RULES
        if CONTINUOUS_DESIGN_FLOW not in prompt:
            prompt = CONTINUOUS_DESIGN_FLOW + prompt
        if EDIT_EXECUTION_RULES not in prompt:
            prompt = EDIT_EXECUTION_RULES + prompt
        return prompt
    if prompt.startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n'):
        return _waiting_refresh_prompt(job)
    legacy_start = '\n\n**Start the authorised new-design job**\n\n'
    start = '\n\n**Start the new-design job**\n\n'
    if legacy_start in prompt or start in prompt:
        prompt = prompt.replace(legacy_start, start, 1)
        from design_collector_titles import APPROVED_DISPLAY_TITLE, NEW_DESIGN_TITLE_GUIDANCE
        from design_new_composition import (PURPOSEFUL_ABSTRACT, COMPLEMENTARY_IMAGES, POSTER_IMAGE_SELECTION,
                                            COMPLETE_COMPOSITION, CREATIVE_REVIEW, REVIEW_RELATIONSHIPS)
        from design_collector_assets import NEW_BADGE_LAYOUT
        from design_collector_background import NEW_BACKGROUND_RESEARCH, NEW_COLLECTOR_BACKGROUND
        from home_morning_brief_actions import REVIEW_SAVE_NAMING
        from design_execution_flow import CONTINUOUS_DESIGN_FLOW
        from design_photographic_composition import STORY_FIRST_CROP, GENERATE_PHOTOGRAPHIC_UNIT, FINAL_PHOTOGRAPHIC_REVIEW
        from design_subject_authenticity import CREATE_DESIGN_AUTHENTICITY_CHECK
        from design_motorsport import (
            MOTORSPORT_JSON, MOTORSPORT_ARTWORK, MOTORSPORT_PLACEMENT,
            MOTORSPORT_INTEGRATION, MOTORSPORT_FINISH_CHECK,
        )
        has_title_guidance = APPROVED_DISPLAY_TITLE in prompt or NEW_DESIGN_TITLE_GUIDANCE in prompt
        if has_title_guidance and all(rule in prompt for rule in (CONTINUOUS_DESIGN_FLOW, POSTER_IMAGE_SELECTION, PURPOSEFUL_ABSTRACT, COMPLEMENTARY_IMAGES, REVIEW_SAVE_NAMING,
                                          STORY_FIRST_CROP, GENERATE_PHOTOGRAPHIC_UNIT, FINAL_PHOTOGRAPHIC_REVIEW,
                                          COMPLETE_COMPOSITION, CREATIVE_REVIEW, REVIEW_RELATIONSHIPS, NEW_BADGE_LAYOUT,
                                          NEW_BACKGROUND_RESEARCH, NEW_COLLECTOR_BACKGROUND, CREATE_DESIGN_AUTHENTICITY_CHECK,
                                          MOTORSPORT_JSON, MOTORSPORT_ARTWORK, MOTORSPORT_PLACEMENT,
                                          MOTORSPORT_INTEGRATION, MOTORSPORT_FINISH_CHECK)):
            return prompt
        _, _, body = prompt.partition(start)
        if '**CONTINUOUS DESIGN FLOW — NEW, EDIT AND REFRESH**' in body:
            _, _, body = body.partition('Display references/artwork and continue without pausing for approval.\n\n')
        else:
            _, _, body = body.partition('\n\n')  # Legacy workflow introduction.
        brief, found, _ = body.partition('\n\n**1. Research the story, sources and master**')
        if found:
            approved = (prompt.partition(APPROVED_DISPLAY_TITLE)[2].partition('\n\n')[0]
                        if APPROVED_DISPLAY_TITLE in prompt else None)
            upgraded = _job_prompt(_output_key(job), job['title'], brief, approved_display_title=approved)
            retry = re.search(r'\nQueue retry receipt: [a-f0-9-]{36}\n', prompt)
            output = re.search(r'\nQueue output receipt: [a-f0-9-]{36}\n', prompt)
            return upgraded + (retry[0] if retry else '') + (output[0] if output else '')
        return prompt  # Preserve unfamiliar snapshots rather than guessing at their brief.
    # Both legacy versions put the selected brief between these fixed sections.
    for boundary in (
        'Report PSD and JSON delivery separately from successful visual checks.',
        'Never label failed or unverified quality or production checks as passed.',
    ):
        _, found, body = prompt.partition(boundary + '\n\n')
        brief, end, _ = body.partition('\n\n**CHOOSE THE COLLECTOR TITLE AND DESIGN DIRECTION**')
        if found and end:
            return _job_prompt(_output_key(job), job['title'], brief)
    raise ValueError('The original design brief could not be recovered from the waiting prompt.')


def _suggestion_prompt(key, item):
    from home_brief_calendar import display_markets
    markets = display_markets(item)
    title = _display_title(item)
    brief = item['recommendation']
    subject = (item.get('subject') or '').strip()
    if subject and subject != title.strip():
        brief = f"Subject: {subject}\n\n{brief}"
    return _job_prompt(key, title, brief, primary_market=markets[0] if markets else '',
                       sport=item.get('sport'), approved_display_title=item.get('approved_display_title'))


def insert_suggestion(cur, day, section, item, *, key=None):
    key = key or identity(day, section, item)
    title = _display_title(item)
    prompt = _suggestion_prompt(key, item)
    cur.execute('''INSERT INTO morning_design_jobs(id,edition_date,section,title,prompt)
        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
        (key, day, section, title, prompt))



def settings(enabled=None):
    from database_read_pool import display_connection
    with (connect() if enabled is not None else display_connection(connect)) as conn, conn.cursor() as cur:
        if enabled is not None:
            cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
            cur.execute('''UPDATE morning_design_control SET enabled=%s,
                activated_at=CASE WHEN %s THEN COALESCE(activated_at,now()) ELSE activated_at END
                WHERE singleton''', (bool(enabled), bool(enabled)))
        cur.execute('SELECT * FROM morning_design_control WHERE singleton')
        return cur.fetchone()


def _live_artwork_key(path):
    from psd_directory import REVIEW_FOLDER, ROOT
    file = PurePosixPath(path)
    if file.parent.as_posix() not in (ROOT, REVIEW_FOLDER) or file.suffix.lower() != '.psd':
        return ''
    return (ROOT + '/' + file.name).lower().translate(str.maketrans('–—', '--'))


def _published_designs(cur, jobs):
    from psd_directory import ROOT
    saved = [job for job in jobs if job['file_id'] and job['file_path']]
    if not saved:
        return set()
    cur.execute('''SELECT m.dropbox_file_id, m.file_path,
            translate(lower(m.file_path), '–—', '--') AS artwork_key,
            s.status, s.online_store_url,
            h.operation_id IS NOT NULL AND NOT COALESCE(
                public.product_upload_mapping_complete(h.operation_id,h.product_gid,h.file_id), false
            ) AS pending_mapping,
            (SELECT max(u.created_at) FROM product_upload_staff_jobs u
             WHERE u.source_id=m.dropbox_file_id AND u.stage=6
               AND u.storefront=s.online_store_url) AS publish_upload_created
        FROM product_psd_mappings m
        LEFT JOIN shopify_products s ON s.shopify_product_id=m.shopify_product_gid
        LEFT JOIN product_upload_mapping_holds h ON h.product_gid=m.shopify_product_gid
        WHERE m.dropbox_file_id=ANY(%s)
           OR translate(lower(m.file_path), '–—', '--')=ANY(%s)''',
        (list({job['file_id'] for job in saved}),
         list({_live_artwork_key(job['file_path']) for job in saved} - {''})))
    by_file, by_title = {}, {}
    for mapping in cur.fetchall():
        by_file[mapping['dropbox_file_id']] = mapping
        by_title.setdefault(mapping['artwork_key'], []).append(mapping)

    published = set()
    for job in saved:
        mapping = by_file.get(job['file_id'])
        if mapping is None:
            # A separately saved PSD can fulfil the same design brief. Require
            # one exact artwork filename and a successful upload started after
            # that brief entered the queue.
            candidates = by_title.get(_live_artwork_key(job['file_path']), [])
            if len(candidates) != 1:
                continue
            mapping = candidates[0]
            receipt = mapping['publish_upload_created']
            if not receipt or receipt < job['created_at']:
                continue
        if (mapping['status'] == 'ACTIVE' and mapping['online_store_url'] and not mapping['pending_mapping']
                and PurePosixPath(mapping['file_path']).parent.as_posix() == ROOT):
            published.add(job['id'])
    return published


def _release_delivered(cur):
    """Legacy stage 3 already holds a verified PSD/receipt, not ongoing generation."""
    cur.execute("""UPDATE morning_design_jobs SET stage=5,
        message=concat_ws(' ', NULLIF(message,''),
            'PSD delivered to Design Studio Review. Upload metadata needs review; delivery is verified and the queue continues.'),
        updated_at=now()
        WHERE stage=3 AND file_id<>'' AND file_rev<>'' AND file_path<>'' """)


def _deleted_designs(jobs, published, *, exact_live_identity=False):
    """Only confirmed absence permits redo; IDs survive Dropbox moves/renames."""
    from product_upload_services import Dropbox
    from psd_directory import ROOT
    candidates = [job for job in jobs if job['id'] not in published
                  and job['stage'] in (4, 5) and (job['file_id'] or job['file_path'])]
    if not candidates:
        return set()
    missing = set()
    try:
        provider = Dropbox()
        for job in candidates:
            paths = [job['file_id'], job['file_path']]
            if any(provider.metadata_if_present(path) is not None for path in dict.fromkeys(paths) if path):
                continue
            if job['file_path']:
                live = provider.metadata_if_present(ROOT + '/' + PurePosixPath(job['file_path']).name)
                # An older live product PSD is not the deleted refresh output.
                if live and (not exact_live_identity or not job['file_id'] or live.get('id') == job['file_id']):
                    continue
            missing.add(job['id'])
    except Exception as error:
        LOG.warning('design_deletion_check_unavailable type=%s', type(error).__name__)
        return set()
    return missing


def _posted_designs(cur, jobs, published):
    """Retain successful publication receipts even if a product is later archived."""
    saved = [job for job in jobs if job['file_id']]
    if not saved:
        return published
    cur.execute('''SELECT source_id FROM product_upload_staff_jobs
        WHERE stage=6 AND source_id=ANY(%s)''', ([job['file_id'] for job in saved],))
    posted = {row['source_id'] for row in cur.fetchall()}
    return published | {job['id'] for job in saved if job['file_id'] in posted}


def incomplete_deliveries():
    """List unresolved delivery incidents for backend diagnostics only."""
    from design_delivery_upload import PHOTO_UNAVAILABLE
    return [job for job in list_jobs(display_only=True)
            if job['stage'] == 5 and not job.get('file_path') and not job.get('cancelled')
            and job['label'] in ('Delivery incomplete · needs attention', PHOTO_UNAVAILABLE)]


def _superseded_edits(jobs, progress):
    """Show an older held attempt as history only after its exact source was replaced."""
    applied = {}
    for row in jobs:
        revision = progress.get(str(row['id']), {}).get('applied_source_revision')
        if revision and row['stage'] == 4 and row['file_path'] and row['file_rev'] != revision:
            applied[row['file_id'], revision] = row['created_at']
    return {row['id'] for row in jobs
            if row['stage'] == 5 and row['section'] == 'edit' and not row['file_path']
            and progress.get(str(row['id']), {}).get('edit_hold')
            and applied.get((row['file_id'], row['file_rev']), row['created_at']) > row['created_at']}


def list_jobs(day=None, *, display_only=False):
    from companion_read_connection import read_connection
    with (read_connection(connect) if display_only else connect()) as conn, conn.cursor() as cur:
        if not display_only:
            cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
            _release_delivered(cur)
        # The display needs the refresh prefix and retry identity, never the
        # full creative briefs. Limit the projected payload even on history pages.
        cur.execute(r'''SELECT id,title,stage,section,message,chat_url,file_id,file_rev,file_path,
                    created_at,updated_at,CASE WHEN section='edit' THEN
                        CASE WHEN strpos(prompt,'SC_REVIEW_EDIT_V1')>0 AND strpos(prompt,'SC_REVIEW_EXPORT_V1')>0
                             THEN 'SC_REVIEW_EDIT_V1 SC_REVIEW_EXPORT_V1' ELSE '' END
                        ELSE left(prompt,64) END AS prompt,
                    nullif(split_part(split_part(prompt,E'\nQueue output receipt: ',2),E'\n',1),'') AS display_output
                    FROM morning_design_jobs WHERE (%s::date IS NULL OR edition_date=%s::date)
            ORDER BY (stage BETWEEN 0 AND 3) DESC,
                     CASE WHEN stage>3 THEN updated_at END DESC,edition_date,created_at,id LIMIT 100''', (day, day))
        jobs = cur.fetchall()
        from design_delivery_upload import diagnostics, eligible, PHOTO_REQUIRED, SOURCE_REQUIRED, PHOTO_UNAVAILABLE
        progress = diagnostics(cur, jobs)
        published = _published_designs(cur, jobs)
        posted = _posted_designs(cur, jobs, published)
    # Network checks must not hold the desktop claim lock.
    if display_only:
        from design_deletion_status import deleted as cached_deleted
        deleted = cached_deleted(jobs, posted)
    else:
        deleted = _deleted_designs(jobs, posted)
    superseded = _superseded_edits(jobs, progress)
    return [dict(id=str(r['id']), title=r['title'],
                     label=('Completed · uploaded' if r['id'] in published
                            else 'Deleted · ready to redo' if r['id'] in deleted
                            else 'Cancelled' if r['message'].startswith(CANCELLED)
                            else 'Superseded by a newer edit' if r['id'] in superseded
                            else 'Deferred · queue continues' if r['stage'] == 5 and not r['file_path'] and r['message'].startswith('Moved to pending by user.')
                            else 'Done' if r['file_id'] and r['file_rev'] and r['file_path']
                            and (r['message'].startswith('PSD delivered to Design Studio Review. Delivery is verified;')
                                 or r['message'] == 'Done')
                            else status['label'] if status.get('label')
                            else r['message'] if r['stage'] == 5 and r['message'] in (PHOTO_REQUIRED, SOURCE_REQUIRED, PHOTO_UNAVAILABLE)
                            else 'Delivery incomplete · needs attention' if r['stage'] == 5 and not r['file_path']
                            else DELIVERED if r['stage'] == 4 and r['message'] == DELIVERED
                            else 'Uploaded · needs review' if r['stage'] == 5 and (r['file_id'] or r['file_path']) else LABELS[r['stage']]), stage=r['stage'],
                     transferring=bool(status.get('label')), percent=status.get('percent', 0),
                     phase=status.get('phase') or {1:'opening', 2:'editing' if r['section']=='edit' else 'creating',
                                                   3:'metadata'}.get(r['stage'], ''),
                     started_at=status.get('started_at') or r['updated_at'].timestamp(),
                     last_signal=status.get('last_signal'),
                     cancelled=r['message'].startswith(CANCELLED),
                     can_cancel=(r['stage'] < 4 or r['stage'] == 5 and not r['file_path'])
                     and not r['message'].startswith(CANCELLED) and r['id'] not in superseded,
                     can_defer=1 <= r['stage'] <= 3,
                     chat_url=r['chat_url'], file_path=r['file_path'],
                     detail='Earlier staged files retained.' if r['id'] in superseded else
                     ' · '.join(filter(None, ('' if status.get('label') or r['message'] == 'Done'
                                                  or r['message'].startswith('Ready for Review.') and status.get('detail') else r['message'],
                                              status.get('detail')))),
                     can_recover=r['stage'] == 5 and r['id'] not in superseded and not status.get('label') and eligible(r),
                     updated_at=r['updated_at'].isoformat(), created_at=r['created_at'].isoformat()) for r in jobs for status in [progress.get(str(r['id']), {})]]


def verify_outputs(jobs):
    """Read actual Dropbox metadata; chat text alone cannot mark a design complete."""
    from product_upload_services import Dropbox
    from design_review_page import _folder_entries, final_psd
    from design_review_metadata import _handoff_details, handoff_paths
    from psd_directory import REVIEW_METADATA_FOLDER, REVIEW_FOLDER
    if not jobs:
        return {}
    wanted = {_output_key(job): str(job['id']) for job in jobs if job.get('section') != 'edit'}
    staged = {str(job['id']): _output_key(job) for job in jobs if 'SC_REVIEW_EXPORT_V1' in job.get('prompt', '')}
    # Only scan staged jobs as a fallback when both receipt revisions already
    # exist. While rendering or transferring, folder scans cannot confirm them.
    records = {}
    if staged:
        from design_delivery_upload import PREFIX
        with connect() as conn, conn.cursor() as cur:
            cur.execute('''SELECT key,value->'receipt' AS receipt,value->'metadata' AS metadata
                FROM app_settings WHERE key=ANY(%s::text[]) AND value->'receipt'->>'rev' IS NOT NULL''',
                        ([PREFIX + output for output in staged.values()],))
            records = {row['key'][len(PREFIX):]: row for row in cur.fetchall()}
        if not records and len(staged) == len(jobs):
            return {}
    from design_edit_delivery import finish
    for job in jobs:
        if job.get('section') == 'edit' and str(job['id']) in records:
            finish(job)
    jobs = [j for j in jobs if j.get('section') != 'edit' or str(j['id']) not in staged]
    if not jobs:
        return {}
    protected = {str(job["id"]): job for job in jobs if job.get("prompt", "").startswith("SC_PROTECTED_V1 ")}
    edits, edit_ids = {}, {}
    for job in jobs:
        if job.get('section') == 'edit':
            edits.setdefault(job['file_id'], []).append(job)
            edit_ids[str(job['id'])] = job
    created = [job['created_at'] for job in jobs if isinstance(job.get('created_at'), datetime)]
    cutoff = min(created) - timedelta(minutes=5) if created else None
    provider, results, candidates = Dropbox(), {}, []
    for folder in (REVIEW_METADATA_FOLDER, REVIEW_FOLDER):
        try:
            candidates.extend(_folder_entries(provider, folder))
        except Exception as error:
            LOG.warning('design_receipt_folder_unavailable type=%s', type(error).__name__)
    seen = set()
    for metadata in candidates:
        if not metadata.get('name', '').endswith('.upload.json'):
            continue
        stamp = tuple(metadata.get(field) for field in ('id', 'rev', 'path_display', 'name'))
        if stamp in seen:
            continue
        seen.add(stamp)
        # Old sidecars cannot contain a newly allocated job receipt. Listing is
        # paginated, but only recent candidates need file-content downloads.
        modified = metadata.get('server_modified')
        if cutoff and isinstance(modified, str):
            try:
                timestamp = datetime.fromisoformat(modified.replace('Z', '+00:00'))
                if timestamp.replace(tzinfo=timestamp.tzinfo or timezone.utc) < cutoff:
                    continue
            except ValueError:
                pass
        try:
            value, actual = _receipt_sidecar(provider, metadata)
            key = value.get('morning_design_job_id')
            edit_candidates = edits.get(value.get('dropbox_file_id'), [])
            edit_receipt = value.get('review_edit_job_id')
            if edit_receipt:
                edit = edit_ids.get(edit_receipt)
                if (not edit or value.get('review_edit_source_id') != edit['file_id']
                        or value.get('review_edit_source_revision') != edit['file_rev']
                        or value.get('dropbox_file_id') != edit['file_id']):
                    continue
            elif len(edit_candidates) > 1:
                # Never pick an arbitrary edit when old attempts share a PSD.
                LOG.warning('design_receipt_ambiguous_edit count=%s', len(edit_candidates))
                continue
            else:
                edit = edit_candidates[0] if edit_candidates else None
            if edit:
                if value.get('dropbox_revision') == edit['file_rev']:
                    continue
                key = str(edit['id'])
            elif not isinstance(key, str) or key not in wanted:
                continue
            else:
                key = wanted[key]
            source = provider.metadata_if_present(value.get('dropbox_file_id', ''))
            if not source or not final_psd(source) or source.get('size', 0) <= 0:
                continue
            if actual.get('path_display') not in handoff_paths(source['path_display']):
                continue
            if key in protected:
                from design_protected_contract import saved_pair
                if not saved_pair(protected[key], source, actual, value):
                    continue
            if any(value.get(field) != source.get(key) for field, key in (
                    ('dropbox_file_id', 'id'), ('dropbox_revision', 'rev'), ('dropbox_path', 'path_display'))):
                continue
            # Verified delivery releases the slot, including provisional proofs
            # where creative generation failed. Quality remains a review concern.
            try:
                details = _handoff_details(value, source)
                stage = 4 if details['review_status'] in ('delivered', 'ready_for_review') else 5
                message = DELIVERED if details['review_status'] == 'delivered' else details.get('review_notes', '')
                if stage == 5:
                    message = ('PSD delivered to Design Studio Review. Delivery is verified; '
                               'check artwork and upload metadata before publishing. ' + message).strip()
            except ValueError as error:
                stage = 5
                message = 'PSD delivered to Design Studio Review. Upload metadata needs review: ' + str(error)
            if key in staged:
                # Only the exact two revisions read back by the upload service
                # may complete this export. A chat marker is never a receipt.
                state = records.get(staged[key], {})
                psd, side = state.get('metadata') or {}, state.get('receipt') or {}
                if (not actual.get('id') or not actual.get('rev')
                        or psd.get('id') != source.get('id') or psd.get('rev') != source.get('rev')
                        or side.get('id') != actual['id'] or side.get('rev') != actual['rev']):
                    continue
                if stage == 4:
                    message = 'Done'
                elif message.startswith('PSD delivered to Design Studio Review. Delivery is verified;'):
                    stage = 4
            result = dict(stage=stage, source=source, message=message)
            if key in results and results[key]['source']['id'] != source['id']:
                result = dict(stage=5, source=source, message='Multiple final PSDs claim this job. Review them manually.')
            elif key in results and results[key]['stage'] == 5:
                result = results[key]
            results[key] = result
        except ValueError:
            continue
        except Exception as error:
            LOG.warning('design_receipt_unavailable type=%s', type(error).__name__)
    return results


def tick(token, events, capacity=1, recovery=None, library_transfer=True, version="", protected=None):
    from companion_poll_transaction import connection
    # Accept older two-slot clients so existing work can report and finish.
    # Admission is always one design, regardless of the advertised capacity.
    if type(capacity) is not int or capacity not in (1, 2):
        raise ValueError('Choose one or two design slots.')
    if not isinstance(events, list) or len(events) > 2 or any(not isinstance(e, dict) for e in events):
        raise ValueError('Send at most two existing design reports.')
    with connection(connect) as conn, conn.cursor() as cur:
        # Same singleton lock as Product Uploads serializes all desktop claims.
        cur.execute('''UPDATE product_upload_desktop SET seen_at=now()
            WHERE singleton AND token_hash=%s RETURNING actor_id''', (digest(token),))
        if not cur.fetchone():
            raise PermissionError('Pair the existing Upload Companion first.')
        from design_protected_contract import offer_for, enroll, matches
        offer = offer_for(version, protected) if library_transfer else None
        _release_delivered(cur)
        cur.execute("""SELECT * FROM morning_design_jobs
            WHERE stage BETWEEN 1 AND 3 OR
              (stage=5 AND file_path='' AND message NOT LIKE 'Cancelled by user.%'
               AND message NOT LIKE 'Moved to pending by user.%')
            ORDER BY (stage BETWEEN 1 AND 3) DESC,updated_at DESC,id LIMIT 100""")
        active = cur.fetchall()
    # Provider calls are deliberately outside the claim transaction.
    try:
        verified = poll_outputs(active)
    except Exception:
        verified = {}  # Connectivity failure is not proof of completion or failure.
    with connection(connect) as conn, conn.cursor() as cur:
        cur.execute('''SELECT actor_id FROM product_upload_desktop
            WHERE singleton AND token_hash=%s FOR UPDATE''', (digest(token),))
        if not cur.fetchone():
            raise PermissionError('The desktop pairing changed.')
        if recovery:
            from design_delivery_upload import record_attempt
            record_attempt(cur, recovery)
        from design_delivery_upload import checkpoint
        snapshots = {str(job['id']): job['prompt'] for job in active}
        for key, result in verified.items():
            cur.execute('SELECT prompt FROM morning_design_jobs WHERE id=%s', (key,))
            current = cur.fetchone()
            if not current or current['prompt'] != snapshots.get(str(key)):
                continue  # An explicit repeat superseded this provider lookup.
            source = result['source']
            cur.execute('''UPDATE morning_design_jobs SET stage=%s,file_id=%s,file_rev=%s,file_path=%s,
                message=%s,updated_at=CASE WHEN stage<>%s THEN now() ELSE updated_at END
                WHERE id=%s AND (stage BETWEEN 1 AND 3 OR (stage=5 AND (%s=4 OR file_path='')))''',
                (result['stage'], source['id'], source['rev'], source['path_display'], result['message'], result['stage'], key, result['stage']))
            if result['stage'] == 4 or result['message'].startswith('PSD delivered to Design Studio Review. Delivery is verified;'):
                checkpoint(cur, _output_key(dict(id=key, prompt=current['prompt'])), done=time.time())
        for event in events:
            try:
                key = str(UUID(str(event.get('id'))))
            except ValueError:
                continue
            state = event.get('state')
            from design_queue_watchdog import observe
            observe(cur,key,event)
            stage = 2 if state == 'submitted' else 5 if state in ('failed', 'uncertain', 'blocked') else None
            if (state == 'submitted' and event.get('finished') is True and event.get('generating') is False
                    and CHAT.fullmatch(str(event.get('chat_url', ''))) and event.get('files_ready')):
                cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
                original = cur.fetchone()
                if (original and original['stage'] in (1, 2) and (not original['file_id'] or original['section'] == 'edit')
                        and '**COMPANION REVIEW HANDOFF**' in original['prompt']
                        and event['files_ready'] == _output_key(original)
                        and original['chat_url'] in ('', event['chat_url'])):
                    cur.execute('''UPDATE morning_design_jobs SET stage=5,chat_url=%s,message=%s,updated_at=now()
                        WHERE id=%s AND stage IN (1,2)''', (event['chat_url'],
                        ('Ready for Review. Companion is verifying both originals.'
                         if 'SC_REVIEW_EXPORT_V1' in original['prompt'] else
                         'Artwork saved in chat. Companion is verifying both originals for Review.'), key))
                    checkpoint(cur, _output_key(original), ready=time.time())
                    continue
            if stage is None:
                continue
            chat = event.get('chat_url', '')
            chat = chat if isinstance(chat, str) and CHAT.fullmatch(chat) else ''
            from design_delivery_upload import image_block, request_photoshop, PHOTO_UNAVAILABLE
            photo_missing = state == 'blocked' and event.get('reason') == 'PHOTO_SOURCE_UNAVAILABLE'
            if photo_missing and (not chat or event.get('finished') is not True
                                  or event.get('generating') is not False or event.get('files_ready')):
                continue
            fallback = bool(chat and image_block(event))
            if fallback or photo_missing:
                cur.execute('SELECT stage,chat_url FROM morning_design_jobs WHERE id=%s FOR UPDATE', (key,))
                bound = cur.fetchone()
                if not bound or bound['stage'] not in (1, 2, 3) or bound['chat_url'] not in ('', chat):
                    continue
            if chat:
                cur.execute('UPDATE morning_design_jobs SET chat_url=%s WHERE id=%s AND stage BETWEEN 1 AND 5', (chat, key))
            cur.execute('''UPDATE morning_design_jobs SET stage=%s,message=%s,
                chat_url=CASE WHEN %s<>'' THEN %s ELSE chat_url END,updated_at=now()
                WHERE id=%s AND (stage=1 OR (stage BETWEEN 2 AND 3 AND %s=5)) RETURNING id,prompt''',
                (stage, PHOTO_UNAVAILABLE if photo_missing else str(event.get('reason') or '')[:1600], chat, chat, key, stage))
            changed = cur.fetchone()
            if changed and fallback:
                cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
                request_photoshop(cur, cur.fetchone())
            if changed and stage == 2:
                checkpoint(cur, _output_key(changed), submitted=time.time())
        from design_queue_watchdog import release_stalled
        release_stalled(cur)
        cur.execute('''UPDATE morning_design_jobs SET stage=5,
            message='Timed out. Inspect the saved ChatGPT conversation and Review folder; Queue continues; automatic resubmission is disabled.',
            updated_at=now() WHERE stage=1 AND updated_at < now()-interval '5 minutes' ''')
        discover(cur)
        cur.execute('SELECT enabled FROM morning_design_control WHERE singleton')
        enabled = cur.fetchone()['enabled']
        cur.execute('SELECT slot FROM morning_design_jobs WHERE stage BETWEEN 1 AND 3')
        occupied = {row['slot'] for row in cur.fetchall()}
        from design_edit_delivery import desktop_job
        for slot in (1,) if enabled else ():
            if occupied:
                break
            if slot in occupied:
                continue
            cur.execute('''SELECT id,title,prompt,section,file_id,file_rev,created_at,updated_at FROM morning_design_jobs
                WHERE stage=0 ORDER BY edition_date,created_at,id LIMIT 1 FOR UPDATE''')
            waiting = cur.fetchone()
            if waiting:
                if not library_transfer and not waiting['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH'):
                    break  # An old desktop cannot collect Library originals.
                try:
                    from design_delivery_upload import instructions, without_instructions
                    prompt = _waiting_prompt(dict(waiting, prompt=without_instructions(waiting['prompt'])))
                    short = enroll(dict(waiting, prompt=prompt), offer)
                    prompt = short or prompt + instructions(desktop_job(dict(waiting, prompt=prompt)))
                except ValueError as error:
                    cur.execute('''UPDATE morning_design_jobs SET stage=5,message=%s,updated_at=now()
                        WHERE id=%s AND stage=0''', (str(error), waiting['id']))
                else:
                    cur.execute('''UPDATE morning_design_jobs SET stage=1,slot=%s,prompt=%s,updated_at=now()
                        WHERE id=%s AND stage=0''', (slot, prompt, waiting['id']))
                    checkpoint(cur, _output_key(waiting), queued=waiting['updated_at'].timestamp(), claimed=time.time())
                    occupied.add(slot)
        cur.execute('SELECT * FROM morning_design_jobs WHERE stage BETWEEN 1 AND 3 ORDER BY slot')
        jobs = cur.fetchall()
        from design_delivery_upload import pending_deliveries, companion_prompt
        deliveries = pending_deliveries(cur, offer) if enabled else []
        # Preserve the send journal across a transient native-host outage.
        # Omitting a running job would tell the extension to cancel its tab.
    from home_morning_brief_actions import PROJECT_URL
    return dict(enabled=enabled, jobs=[dict(id=str(r['id']), stage=r['stage'], kind=outbound['section'], project=PROJECT_URL,
        prompt=companion_prompt(outbound) if matches(r, offer) else "",
        receipt=_receipt(r)) for r in jobs for outbound in [desktop_job(r)]], capacity=1, delivery_jobs=deliveries)


async def tick_route(request):
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        authorization = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', authorization):
            raise PermissionError('Desktop credential required.')
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Invalid design report.')
        result = await run_in_threadpool(tick, authorization[7:], body.get('events', []), body.get('capacity', 1),
                                         body.get('recovery'), body.get('library_transfer') is True,
                                         body.get('version'), body.get('protected'))
        version = body.get('version', '')
        if body.get('library_transfer') is True and isinstance(version, str) and re.fullmatch(r'\d{1,3}\.\d{1,3}\.\d{1,3}', version):
            from design_delivery_upload import companion_seen
            await run_in_threadpool(companion_seen, version, body.get('export_pair') is True)
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        return failure(error)


def control(key, user, expected, action, *, recovery=False):
    from product_upload_staff_queue import can_control_queues
    if not can_control_queues(user):
        raise PermissionError('An administrator must control design jobs.')
    key = UUID(str(key))
    if action not in ('cancel', 'defer', 'recover') or not isinstance(expected, str) or not expected:
        raise ValueError('Refresh the design status before changing this job.')
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s FOR UPDATE', (key,))
        job = cur.fetchone()
        allowed = job and (job['stage'] in (1, 2, 3) if action == 'defer' else
                          (job['stage'] < 4 or job['stage'] == 5 and not job['file_path'])
                          and not job['message'].startswith(CANCELLED))
        if not allowed or job['updated_at'] != datetime.fromisoformat(expected):
            raise ValueError('This design changed. Refresh its status and try again.')
        if recovery:
            cur.execute('SELECT enabled FROM morning_design_control WHERE singleton')
            if action != 'recover' or not (cur.fetchone() or {}).get('enabled') or job['section'] == 'edit':
                raise ValueError('Design recovery requires an enabled original delivery.')
        if action == 'recover':
            from design_delivery_upload import RECOVERY, eligible, _load, _save
            if job['stage'] != 5 or not eligible(job):
                raise ValueError('Only an incomplete design with its original chat can be recovered.')
            if job['section'] == 'edit':
                from design_delivery_upload import PREFIX
                saved = _load(cur, PREFIX + str(key))
                if saved and saved.pop('edit_hold', False):
                    _save(cur, PREFIX + str(key), saved)
            name = RECOVERY + _output_key(job)
            state = _load(cur, name) or {}
            _save(cur, name, dict(revision=state.get('revision', 0)+1, due=0))
            from design_delivery_upload import SOURCE_REQUIRED
            cur.execute("""UPDATE morning_design_jobs SET updated_at=now(),
                        message=CASE WHEN message=%s THEN 'Companion is rechecking the selected PSD.'
                                     ELSE message END WHERE id=%s""", (SOURCE_REQUIRED, key))
            return dict(id=str(key), stage=5)
        message = (CANCELLED if action == 'cancel' else 'Moved to pending by user.') + (
            ' Queue continues. Saved chat and files retained; no automatic resubmission. Late verified delivery will still be checked.')
        cur.execute('UPDATE morning_design_jobs SET stage=5,message=%s,updated_at=now() WHERE id=%s', (message, key))
    return dict(id=str(key), stage=5)


async def control_route(request):
    from product_upload_api import HEADERS, actor, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        user = await actor(request, write=True)
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Choose a design job.')
        job = await run_in_threadpool(control, body.get('id'), user, body.get('updated_at'), body.get('action'))
        return JSONResponse({'job': job}, headers=HEADERS)
    except Exception as error:
        return failure(error)


ROUTES = (('/api/morning-designs/tick', tick_route, ('POST',)),
          ('/api/morning-designs/control', control_route, ('POST',)))


def current_suggestions():
    from home_sports_morning_brief import SETTING_KEY, design_sections
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (SETTING_KEY,))
        row = cur.fetchone()
    edition = row['value'] if row else {}
    return [dict(id=identity(edition['date'], section, item), date=edition['date'], section=section, item=item)
            for section in design_sections(edition) for item in edition.get(section, [])]


def enqueue_selected(key):
    suggestion = next((entry for entry in current_suggestions() if entry['id'] == key), None)
    if not suggestion:
        raise ValueError('The suggestion changed. Refresh the current Morning Brief.')
    with connect() as conn, conn.cursor() as cur:
        # Serialize with desktop claims and competing homepage clicks.
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s FOR UPDATE', (key,))
        job = cur.fetchone()
        if job:
            if job['stage'] in (0, 1, 2):
                return False  # Already queued/running; do not interrupt an active attempt.
            receipt = str(uuid4())
            prompt = _suggestion_prompt(receipt, suggestion['item'])
            prompt += f'\nQueue retry receipt: {receipt}\nQueue output receipt: {receipt}\n'
            cur.execute('''UPDATE morning_design_jobs SET stage=0,prompt=%s,message='',
                chat_url='',file_id='',file_rev='',file_path='',updated_at=now() WHERE id=%s''', (prompt, key))
            return True
        insert_suggestion(cur, suggestion['date'], suggestion['section'], suggestion['item'])
        return True
