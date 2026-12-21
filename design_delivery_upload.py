"""Job-scoped Review delivery independent of the ChatGPT Dropbox file adapter.

The capability grants creation of one immutable PSD/receipt pair only. It cannot
list/download files, overwrite an existing design, publish, or control the queue.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata
from pathlib import PurePosixPath

PREFIX = 'design_delivery_upload:'
CHUNK = 4 * 1024 * 1024


def without_instructions(prompt):
    prompt = re.sub(r'\n\n\*\*COMPANION REVIEW HANDOFF\*\*.*?\*\*END COMPANION REVIEW HANDOFF\*\*\n', '', prompt, flags=re.S)
    return re.sub(r'\n\n\*\*DIRECT APP REVIEW DELIVERY.*?\*\*END DIRECT APP REVIEW DELIVERY\*\*\n', '', prompt, flags=re.S)


def _load(cur, key):
    cur.execute('SELECT value FROM app_settings WHERE key=%s', (key,))
    row = cur.fetchone()
    return row['value'] if row else None


def _save(cur, key, value):
    cur.execute('''INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()''',
        (key, json.dumps(value)))


def _secret(cur):
    key = PREFIX + 'signing_key'
    cur.execute('''INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO NOTHING''', (key, json.dumps(secrets.token_hex(32))))
    return _load(cur, key).encode()


def capability(job, cur):
    from morning_design_queue import _output_key
    body = json.dumps([str(job['id']), _output_key(job), int(time.time()) + 48*3600], separators=(',', ':')).encode()
    encoded = base64.urlsafe_b64encode(body).decode().rstrip('=')
    signature = hmac.new(_secret(cur), encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + '.' + signature


def companion_seen(version, export_pair=False):
    from datetime import datetime, timezone
    from morning_design_queue import connect
    with connect() as conn, conn.cursor() as cur:
        _save(cur, PREFIX+'companion', dict(version=version, seen_at=datetime.now(timezone.utc).isoformat(), library_transfer=True, export_pair=export_pair))


RECOVERY = PREFIX + 'recovery:'
# Legacy chats get two link checks, one request and one final recheck.
LEGACY_CHAT_LIMIT = 4
# Stable technical evidence only. The desktop never receives artwork or chat text.
REVIEW_WARNINGS = {
    'photoshop': 'Photoshop verification repeatedly blocked',
    'host': 'Companion export reader repeatedly unavailable',
    'network': 'Review transfer repeatedly interrupted',
    'sync': 'Export reported but ZIP still missing',
    'stalled': 'No Review transfer progress for five minutes',
}

REASONS = {
    'photo_required': 'Review required. No matching independently approved athlete photo. Approve the exact source for this job before Recover',
    'source_required': 'Review required. The selected PSD or its approved photo, editable background or collector layers could not be verified',
    'sync': 'Waiting for the job ZIP in Dropbox Companion Exports. Check desktop sync',
    'host': 'Companion export reader unavailable. Check the paired native host',
    'links': 'Waiting for the original PSD and JSON Library links',
    'chat': 'Saved chat unavailable. Check the ChatGPT sign-in',
    'ambiguous': 'Multiple originals found. Check the saved chat',
    'identity': 'Original files do not match this job',
    'permission': 'Access denied. Check pairing and file permissions',
    'conflict': 'File conflict or invalid original. Inspect the preserved files',
    'library_json': 'Could not read the private Library JSON',
    'library_psd': 'Could not read the original Library PSD',
    'download': 'Waiting for the matching original PSD in Edge Downloads',
    'photoshop': 'Photoshop verification incomplete. Check that the PSD opens, the desktop processor lock is free and the plaque layers are editable',
    'viewer': 'The Library viewer did not finish loading',
    'network': 'Transfer interrupted. Saved bytes retained',
    'receipt': 'Waiting for verified Review receipts',
}


def edit_export(job):
    from design_edit_delivery import MARKER
    return (job.get('section') == 'edit' and bool(job.get('file_id') and job.get('file_rev'))
            and MARKER in job['prompt'] and EXPORT_MARKER in job['prompt'])


PHOTO_UNAVAILABLE = 'No usable athlete photo found · Review ZIP not created'


def eligible(job):
    from morning_design_queue import CHAT
    return (job['stage'] in (2, 3, 5) and (edit_export(job) if job['section'] == 'edit' else not job['file_id']) and not job['file_path']
            and CHAT.fullmatch(job['chat_url']) is not None
            and not job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n')
            and job['message'] != PHOTO_UNAVAILABLE
            and not job['message'].startswith(('Cancelled by user.', 'Moved to pending by user.')))


FALLBACK = PREFIX + 'photoshop:'
PHOTO_REQUIRED = 'Approved photo needed · review'
SOURCE_REQUIRED = 'Source PSD needs review'


def image_block(event):
    """Only a completed generation rejection, never a generic delivery failure."""
    reason = re.sub(r'\bnot delivered\b', 'pending', str(event.get('reason') or '')[:1600], flags=re.I)
    return (event.get('state') == 'blocked' and event.get('finished') is True
            and event.get('generating') is False and not event.get('files_ready')
            and not re.search(r'\b(?:delivered|resolved|recovered|unblocked|publication|cancelled by user)\b', reason, re.I)
            and bool(re.search(r'\b(?:moderation_blocked|image_generation_blocked|image_gen_blocked)\b|\b(?:image[ _-]?(?:gen(?:eration)?|service|tool|provider)|generation)'
                               r'[^.!?\n]{0,100}\b(?:blocked|rejected|refused|denied)\b|'
                               r'\b(?:blocked|rejected|refused)\b[^.!?\n]{0,60}\bimage generation\b', reason, re.I)))


def request_photoshop(cur, job):
    from morning_design_queue import _output_key
    from design_protected_contract import binding
    output = _output_key(job)
    if (not eligible(job) or binding(job) or EXPORT_MARKER not in job['prompt']
            or _load(cur, PREFIX + output) or _load(cur, FALLBACK + output)):
        return
    request = dict(output=output, title=job['title'], edit=job['section'] == 'edit')
    if request['edit']:
        # Only the server-created trailing source snapshot can identify a Review copy.
        from design_edit_delivery import SHARED, DRAFT
        if without_instructions(job['prompt']).rpartition(SHARED)[2].startswith(DRAFT):
            request['unpublished'] = True
            background = re.fullmatch(r'Image generation blocked[.] Background SHA256 ([0-9a-f]{64})',
                                      job.get('message', '').strip(), re.I)
            if background:
                request['plate_sha256'] = background[1].lower()
        before = job['prompt'].rpartition(SHARED)[0]
        encoded = before.rpartition('as the master: ')[2].split('\n', 1)[0]
        try:
            source = json.loads(encoded)
        except ValueError:
            source = None
        if (isinstance(source, dict) and source.get('id') == job['file_id']
                and source.get('rev') == job['file_rev']):
            request['source'] = source
            portrait = re.fullmatch(
                r'(?:Image provider moderation_blocked[.] )?Image generation blocked[.] '
                r'Portrait (left|right) SHA256 ([0-9a-f]{64})', job.get('message', '').strip(), re.I)
            if portrait and not request.get('unpublished'):
                request.update(portrait_side=portrait[1].lower(), portrait_sha256=portrait[2].lower())
    _save(cur, FALLBACK + output, request)
    cur.execute("UPDATE morning_design_jobs SET message=%s WHERE id=%s AND stage=5",
                ('Image generation blocked. Companion is preparing the Photoshop proof.', job['id']))


def record_attempt(cur, report):
    """Only a paired poll can report a failure. Ignore stale retries and free text."""
    from morning_design_queue import _output_key
    if not isinstance(report, dict) or not isinstance(report.get('code'), str) or report['code'] not in REASONS:
        return
    key = str(report.get('id'))
    if not re.fullmatch(r'[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}', key):
        return
    cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s FOR UPDATE', (key,))
    job = cur.fetchone()
    if not job or not eligible(job) or _output_key(job) != report.get('output'):
        return
    name = RECOVERY + _output_key(job)
    previous = _load(cur, name) or {}
    if previous.get('hold'):
        return  # Only an explicit Recover action can release a paused job.
    if type(report.get('revision')) is not int or report['revision'] != previous.get('revision', 0):
        return
    code = report['code']
    source_checks = previous.get('source_checks', 0)
    retry_source = False
    if code in ('photo_required', 'source_required'):
        fallback = _load(cur, FALLBACK + report['output'])
        if not fallback or _load(cur, PREFIX + report['output']):
            return
        # A new revision may still be hydrating. Recheck only the same queued
        # edit, never a paused transfer, approval gate or changed revision.
        source = fallback.get('source') or {}
        if (code == 'source_required' and job['section'] == 'edit' and job['stage'] == 5
                and source.get('id') == job['file_id'] and source.get('rev') == job['file_rev']):
            source_checks += 1
            retry_source = source_checks < 3
        message = ('Companion is rechecking the selected PSD.' if retry_source else
                   PHOTO_REQUIRED if code == 'photo_required' else SOURCE_REQUIRED)
        cur.execute("UPDATE morning_design_jobs SET message=%s,updated_at=now() WHERE id=%s AND stage=5",
                    (message, key))
    count = previous.get('attempts', 0) + 1
    # A first interrupted ZIP transfer should not inherit Photoshop or sync delays.
    network_attempts = previous.get('network_attempts', 0)
    if code == 'network' and EXPORT_MARKER in job['prompt']:
        network_attempts += 1
    backoff = network_attempts if code == 'network' and network_attempts else count
    delay = (30, 120, 300, 900, 1800, 3600)[min(backoff-1, 5)]
    if retry_source:
        delay = 20 if source_checks == 1 else 90
    if code == 'sync':
        delay = 15 if count < 8 else 60
    # A busy desktop must not inherit the delay or retry count of Dropbox sync.
    checks = 0
    if code == 'photoshop' and EXPORT_MARKER in job['prompt']:
        checks = previous.get('photoshop_checks', 0) + 1
        delay = (30, 60, 120, 300, 600, 900)[min(checks-1, 5)]
    from design_protected_contract import binding
    legacy_chat = job['stage'] == 5 and EXPORT_MARKER not in job['prompt'] and not binding(job)
    hold = (checks >= 6 or code in ('permission', 'identity', 'conflict', 'ambiguous', 'photo_required')
            or (code == 'source_required' and not retry_source)
            or (legacy_chat and count >= LEGACY_CHAT_LIMIT and code in
                ('links', 'chat', 'library_json', 'library_psd', 'viewer', 'download')))
    consecutive = previous.get('consecutive', 1) + 1 if previous.get('code') == code else 1
    _save(cur, name, dict(code=code, attempts=count, consecutive=consecutive,
                          photoshop_checks=checks, network_attempts=network_attempts,
                          source_checks=source_checks,
                          hold=hold, revision=report['revision']+1,
                          due=int(time.time())+delay))


def pending_deliveries(cur, offer=None):
    from design_protected_contract import MARKER, binding, matches
    from morning_design_queue import _output_key
    # A recovery row must not keep an old chat eligible forever. Manual Recover
    # refreshes updated_at. ZIP and signed transfers retain their own lifecycle.
    cur.execute("""SELECT j.id,j.chat_url,j.section,j.prompt,j.stage,j.file_id,j.file_rev,j.file_path,j.message,r.value AS recovery,
        f.value AS fallback FROM morning_design_jobs j
        LEFT JOIN app_settings f ON f.key='design_delivery_upload:photoshop:' ||
            COALESCE(substring(j.prompt from 'Queue output receipt: ([a-f0-9-]{36})'),j.id::text)
        LEFT JOIN app_settings r ON r.key='design_delivery_upload:recovery:' ||
            COALESCE(substring(j.prompt from 'Queue output receipt: ([a-f0-9-]{36})'),j.id::text)
        LEFT JOIN app_settings saved ON saved.key='design_delivery_upload:' ||
            COALESCE(substring(j.prompt from 'Queue output receipt: ([a-f0-9-]{36})'),j.id::text)
        WHERE saved.value->'receipt' IS NULL AND j.stage IN (2,3,5) AND (j.file_id='' OR (j.section='edit' AND strpos(j.prompt,'SC_REVIEW_EDIT_V1')>0)) AND j.file_path='' AND j.chat_url<>''
        AND (j.updated_at>now()-interval '48 hours' OR strpos(j.prompt,%s)>0
             OR starts_with(j.prompt,%s))
        AND j.prompt NOT LIKE 'SPORTS CAVE EXISTING DESIGN REFRESH%%'
        AND j.message NOT LIKE 'Cancelled by user.%%' AND j.message NOT LIKE 'Moved to pending by user.%%'
        AND j.message<>%s AND COALESCE(r.value->>'hold','false')='false'
        AND COALESCE((r.value->>'due')::bigint,0)<=extract(epoch from now())
        AND j.chat_url ~ '^https://chatgpt[.]com/g/g-p-6a1e449948e881919c1e345006d63654(-[a-z0-9-]+)?/c/[a-f0-9-]{36}$'
        ORDER BY COALESCE((r.value->>'due')::bigint,0),j.updated_at DESC,j.id LIMIT 12""", (EXPORT_MARKER, MARKER, PHOTO_UNAVAILABLE))
    jobs = []
    for job in cur.fetchall():
        if eligible(job) and matches(job, offer):
            jobs.append(dict(id=str(job['id']), stage=job['stage'], output=_output_key(job), chat=job['chat_url'],
                             **({"export_pair": True} if EXPORT_MARKER in job['prompt'] else {}),
                             **({"fallback": job['fallback']} if job['stage'] == 5 and job.get('fallback') else {}),
                             **({"protected": binding(job)} if binding(job) else {}),
                             revision=(job['recovery'] or {}).get('revision', 0),
                             request_links=(job['recovery'] or {}).get('code') == 'links'
                                and (job['recovery'] or {}).get('attempts') == 2,
                             capability=capability(job, cur)))
    return jobs


TIMING = PREFIX + 'timing:'


def checkpoint(cur, output, **times):
    """Record first observations only. Retries and duplicate receipts cannot reset clocks."""
    cur.execute("""INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value || app_settings.value,updated_at=now()""",
        (TIMING + output, json.dumps(times)))


def _elapsed(times):
    pairs = [('queued', 'done', 'Total'), ('queued', 'claimed', 'Queue'), ('claimed', 'submitted', 'Opening'),
             ('submitted', 'transfer', 'Preparing'), ('transfer', 'psd', 'PSD'),
             ('psd', 'done', 'Verification')]

    def duration(seconds):
        if seconds < 60:
            return f"{max(0, seconds):.1f}s"
        minutes, seconds = divmod(int(seconds), 60)
        return f"{minutes}m {seconds:02d}s"

    return ' · '.join(f"{label} {duration(times[b]-times[a])}"
                      for a, b, label in pairs if a in times and b in times)


def diagnostics(cur, jobs):
    from datetime import datetime, timezone
    from morning_design_queue import _output_key
    ids = {}
    for job in jobs:
        if job['stage'] >= 1:
            output = job.get('display_output') or ''
            ids[str(job['id'])] = output if re.fullmatch('[a-f0-9-]{36}', output) else _output_key(job)
    if not ids:
        return {}
    keys = [prefix + value for value in ids.values() for prefix in (PREFIX, RECOVERY, TIMING)]
    # Read only the watchdog timestamps. The activity fingerprint stays private.
    keys.extend('design_queue_progress:' + str(job['id']) for job in jobs if job['stage'] == 2)
    cur.execute("""SELECT key, value->'started_at' AS started_at, value->'finished_at' AS finished_at,
        value->>'code' AS code, value->>'attempts' AS attempts,
        value->>'photoshop_checks' AS photoshop_checks, value->>'consecutive' AS consecutive,
        value->>'hold' AS hold, value->>'edit_hold' AS edit_hold, value->>'due' AS due, value->>'offset' AS bytes,
        value->>'applied_source_revision' AS applied_source_revision,
        value->>'size' AS size, value->>'restarted' AS restarted, value->'receipt'->>'rev' AS json_rev,
        value->'metadata'->>'rev' AS psd_rev, updated_at,
        CASE WHEN left(key,%s)=%s THEN value END AS timing
        FROM app_settings WHERE key=ANY(%s::text[])""", (len(TIMING), TIMING, keys))
    rows = {r['key']: r for r in cur.fetchall()}
    details = {}
    now = datetime.now(timezone.utc)
    # The desktop transfers one PSD at a time. A retry behind an active
    # transfer has not missed its turn just because its due time has passed.
    in_flight = {output for output in ids.values()
                 if (saved := rows.get(PREFIX + output)) and not saved['json_rev']
                 and saved['size'] and (now - saved['updated_at']).total_seconds() < 300
                 and (not (pending := rows.get(RECOVERY + output))
                      or saved['updated_at'] > pending['updated_at'])}
    for job in jobs:
        key = str(job['id'])
        if key not in ids:
            continue
        output = ids[key]
        if job['stage'] == 5 and job['message'] == PHOTO_UNAVAILABLE:
            continue  # A pending sync from before the final response is stale.
        state = rows.get(RECOVERY + output)
        upload = rows.get(PREFIX + output)
        times = (rows.get(TIMING + output) or {}).get('timing') or {}
        parts = []
        label, percent = '', 0
        phase, signal = '', None
        watch = rows.get('design_queue_progress:' + key)
        if job['stage'] == 2 and watch and watch['started_at'] == job['updated_at'].timestamp():
            signal = watch['updated_at'].timestamp()
            if watch['finished_at']:
                phase = 'checking'
        active = not job.get('file_path') and not job['message'].startswith(
            ('Cancelled by user.', 'Moved to pending by user.'))
        ready = job['message'].startswith(('Ready for Review.', 'Artwork saved in chat.'))
        takeover = job['stage'] == 5 and job['message'].startswith(
            'Image generation blocked. Companion is preparing the Photoshop proof.')
        recent = (now - (upload or job)['updated_at'].astimezone(timezone.utc)).total_seconds() < 300
        failed = state and (not upload or state['updated_at'] >= upload['updated_at'])
        warning = None
        checks = 0
        blocked = active and ready and job['stage'] == 5
        waiting_turn = bool(in_flight - {output}) and not upload
        if upload and upload['json_rev'] and upload['psd_rev']:
            parts.append(f"Verified PSD revision {upload['psd_rev']} and JSON revision {upload['json_rev']}")
            if active and recent and upload.get('edit_hold') != 'true':
                label, percent, phase = 'Confirming Review', 99, 'confirming'
        elif active and upload and recent and not failed:
            size, offset = int(upload['size'] or 0), int(upload['bytes'] or 0)
            if size and offset >= size:
                label, percent, phase = 'PSD uploaded · verifying JSON', 99, 'metadata'
            elif size:
                phase = 'reupload' if upload.get('restarted') == 'true' else 'upload'
                percent = min(99, max(0, offset * 100 // size))
                operation = 'Re-uploading PSD' if phase == 'reupload' else 'Uploading PSD'
                label = f'{operation} · {percent}%'
            parts.append(f'{offset / 1e6:.1f} / {size / 1e6:.1f} MB' if size >= 1_000_000
                         else f'PSD {offset:,} / {size:,} bytes')
        elif active and recent and not failed and takeover:
            label, phase = 'Companion · preparing Photoshop proof', 'photoshop'
        elif active and ready and recent and (not state or state['code'] == 'sync'):
            phase = 'handoff'
            label = 'Artwork exported · verifying files' if job['message'].startswith('Ready') else 'Artwork saved · checking delivery'
        elif active and failed and state['code'] in REASONS:
            if state['code'] == 'source_required' and state['hold'] != 'true':
                label = 'Companion · rechecking PSD'
            else:
                reason = REASONS[state['code']]
                if state['code'] == 'network' and upload and int(upload['size'] or 0):
                    prior = int(upload['bytes'] or 0) * 100 // int(upload['size'])
                    reason = f'Transfer interrupted at {prior}%'
                checks = int(state.get('photoshop_checks') or 0) if state['code'] == 'photoshop' else int(state.get('consecutive') or 0)
                if state['code'] == 'photoshop' and checks:
                    parts.append(f'{reason} (check {checks} of 6)')
                else:
                    parts.append(f"{reason} (attempt {state['attempts']})")
                if blocked and state['code'] in ('photoshop', 'host', 'network') and checks >= 3:
                    if not upload or (now - upload['updated_at']).total_seconds() >= 300:
                        warning = state['code']
                if blocked and state['code'] == 'sync' and not recent and not upload and not waiting_turn:
                    warning = 'sync'
            if state['hold'] == 'true':
                parts.append('Automatic retries paused for inspection')
            else:
                due = datetime.fromtimestamp(int(state['due']), timezone.utc)
                if state['code'] == 'photoshop' and (ready or takeover) and (now - due).total_seconds() < 90:
                    label = 'Photoshop verification · retry scheduled' if due > now else 'Awaiting Photoshop retry'
                elif state['code'] == 'network' and upload and (now - due).total_seconds() < 90:
                    label = 'PSD transfer · retry scheduled' if due > now else 'Awaiting transfer retry'
                if blocked and waiting_turn and due <= now and state['code'] in ('photoshop', 'sync', 'host', 'network'):
                    label = 'Waiting for current PSD transfer'
                    phase = 'handoff_queue'
                    warning = None
                else:
                    if warning:
                        label = REVIEW_WARNINGS[warning] + (' · retry scheduled' if due > now else ' · retry due')
                    parts.append('Next check from ' + due.strftime('%d %b %H:%M UTC'))
        elif active and upload and not recent:
            parts.append('No transfer progress for five minutes')
            if blocked:
                warning = 'stalled'
        elif blocked and waiting_turn:
            label, phase = 'Waiting for current PSD transfer', 'handoff_queue'
        elif blocked and not recent:
            warning = 'stalled'
            parts.append('No transfer progress for five minutes')
        if times:
            if 'done' in times:
                parts.insert(0, _elapsed(times))
            else:
                parts.append(_elapsed(times))
        if label:
            signal = (state if failed else upload or job)['updated_at'].timestamp()
            phase = phase or 'retry'
        details[key] = dict(label=label, percent=percent, detail=' · '.join(filter(None, parts)),
                            phase=phase, last_signal=signal, started_at=times.get('claimed'))
        if warning:
            details[key].update(review_warning=warning, checks=checks)
        if upload and upload['json_rev'] and upload['psd_rev'] and job.get('section') == 'edit':
            details[key].update(edit_hold=upload.get('edit_hold') == 'true',
                                applied_source_revision=upload.get('applied_source_revision'))
    return details


def companion_prompt(job):
    """Keep edit instructions intact and adapt older new-design delivery text."""
    prompt = job['prompt']
    if prompt.startswith("SC_PROTECTED_V1 "):
        return prompt.partition("\n")[2]
    if job.get('stage') != 1:
        return without_instructions(prompt) if '**DIRECT APP REVIEW DELIVERY' in prompt else prompt
    handoff = instructions(job)
    if not handoff:
        return prompt
    if job.get('section') == 'edit':
        return prompt
    prompt = without_instructions(prompt)
    prompt = re.sub(r'For Dropbox uploads, discover and follow the actual tool input schema.*?(?:without the saved files|visual-quality concerns)\.',
                    'Preserve generation 1. Report any real assembly failure with SC_DESIGN_BLOCKED: and keep completed originals.',
                    prompt, count=1, flags=re.S)
    prompt = re.sub(r'Save just the final \*\*.\[Product Title\]\.psd.\*\* directly in [^\n]*?Reopen that saved revision',
                    'Prepare the local original [Product Title].psd. Reopen that original', prompt, count=1)
    prompt = re.sub(r'After verifying the PSD, create the matching UTF-8 .*?Include design_title,',
                    'Save the matching UTF-8 [Final PSD stem].upload.json privately. Include design_title,', prompt, count=1)
    prompt = prompt.replace('Verify filename, JSON, Dropbox ID, revision and path together.',
                            'Verify the filename and JSON stem. Companion binds the saved Dropbox revision.')
    prompt = prompt.replace('Save only to Design Studio Review;', 'Save privately for the Companion to deliver to Design Studio Review;')
    prompt = prompt.replace('Return only the final artwork and file links on success.',
                            'Use the final Companion response format on success.')
    prompt = prompt.replace('On success, return only the artwork and verified PSD and JSON paths.',
                            'Use the Companion response format below.')
    prompt = prompt.replace('verified final Review PSD', 'verified final local PSD')
    return prompt.replace('report verified PSD and JSON paths', 'follow the final Companion handoff') + handoff


EXPORT_MARKER = "SC_REVIEW_EXPORT_V1"


def instructions(job):
    from morning_design_queue import _output_key
    from design_edit_delivery import MARKER
    edit = job.get('section') == 'edit'
    if edit and (MARKER not in job['prompt'] or not job.get('file_id') or not job.get('file_rev')):
        return ''
    if job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n'):
        return ''
    purpose = ("Review edit, the ZIP fields are transport only. Set existing_shopify_product_id to null. "
               "Design Studio restores the original upload intent, product link and job ID. "
               f'Include review_edit_job_id="{job["id"]}", review_edit_source_id="{job["file_id"]}", '
               f'review_edit_source_revision="{job["file_rev"]}". This' if edit else 'new design this')
    scene = ("" if edit else
             "If a photo is unavailable, use the best accessible alternative and continue. Only if no usable "
             "subject photograph exists after trying alternatives and no ZIP was exported, end with exactly "
             "SC_DESIGN_BLOCKED: PHOTO_SOURCE_UNAVAILABLE on its own line instead of the success receipt. "
             "For another unresolved technical failure, end with SC_DESIGN_BLOCKED: followed by a short cause.\n")
    if "Edit this selected artwork according to the comments above." in job['prompt']:
        scene = f"""If image generation rejects a selected PSD edit, do not retry the rejected edit. Continue with the original layers and available photographs in Photoshop without further subject generation. If you can finish the requested edit locally, use steps 1 to 5.
For a numbered landscape PSD where the brief explicitly asks to replace a portrait, if you cannot assemble the PSD but already have a suitable real photo, hand it to Companion for private Review. Only use this for a portrait occupying the left or right half where the other half holds the title and signature. Use an RGB JPEG at least 720 pixels each side, under 20 MiB, with the subject filling the image and no watermark or other people. Save it create-only as {_output_key(job)}.portrait.jpg in the Companion Exports inbox below, verify its size and SHA-256, and end with exactly this line replacing <side> with left or right (the original portrait side) and <digest> with the lowercase hex SHA-256:
SC_DESIGN_BLOCKED: Image generation blocked. Portrait <side> SHA256 <digest>
Otherwise preserve the subject. For an unnumbered single-scene landscape draft, generate just the empty setting once, matching the original lighting, perspective and subject position. No people, products, text, logos or badge. Save as opaque RGB PNG 1536 x 1086, under 24 MiB. Upload only {_output_key(job)}.background.png create-only to the Companion Exports inbox below. Verify its size, then finish with this single line replacing <digest> with the lowercase SHA-256 of the PNG and no extra punctuation.
SC_DESIGN_BLOCKED: Image generation blocked. Background SHA256 <digest>
If no eligible portrait or separate background is available, report SC_DESIGN_BLOCKED: Image generation blocked. Background unavailable. Never label a provisional proof as complete.
For normal successful artwork only, follow steps 1 to 5.
"""
    return f"""

**COMPANION REVIEW HANDOFF**
{EXPORT_MARKER}
For this queued {purpose} replaces every previous save, delivery and response instruction. No Library save or persistent links. Never publish. Companion alone writes the Review PSD and JSON.
{scene}1. Reopen the finished layered PSD. Verify the visible original SC_EDITION_PLAQUE smart object and editable SC_EDITION_NUMBER aligned inside it. Preserve creative review notes separately.
2. Use the actual saved PSD stem for both files. Write [Title].psd and [Title].upload.json with morning_design_job_id="{_output_key(job)}", upload_intent="new_product", null Dropbox identity fields and psd_sha256 computed with hashlib.sha256 on the final PSD bytes (lowercase hex). Preserve the requested product metadata. Verify the JSON matches this job.
3. ZIP exactly these two unchanged files at archive root using Python zipfile ZIP_DEFLATED. Name the archive {_output_key(job)}.zip. Verify both members by reading them back.
4. Using the connected Dropbox upload tool, create only the ZIP in this existing export inbox
/Sportscave Team Folder/02_TASKS/03_DESIGNS-LIVE-ONLINE-UPLOADED/99_PSD_NEEDS_REVIEW_DO_NOT_DELETE/Companion Exports
Use create-only, no overwrite or autorename. Check the exact destination and byte size after upload. For an uncertain result check the destination before retrying the same upload once. Never regenerate. If export fails preserve both originals and report the exact export error.
5. On verified export show the final artwork, state Ready for Review and finish with this exact line. Companion confirms delivery separately.
SC_DESIGN_FILES: {_output_key(job)}
**END COMPANION REVIEW HANDOFF**
"""


def _authorize(cur, token, *, now=None, lock=False):
    from morning_design_queue import _output_key, CANCELLED
    try:
        encoded, signature = token.split('.')
        expected = hmac.new(_secret(cur), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        key, output, expires = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
        if type(expires) is not int or not (now or time.time()) < expires <= (now or time.time()) + 49*3600:
            raise ValueError()
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s' + (' FOR UPDATE' if lock else ''), (key,))
        job = cur.fetchone()
        if (not job or _output_key(job) != output or (job['section'] == 'edit' and not (edit_export(job) and eligible(job)))
                or job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n')
                or job['message'].startswith((CANCELLED, 'Moved to pending by user.'))):
            raise ValueError()
        return job
    except (ValueError, TypeError, KeyError):
        raise PermissionError('This design delivery capability is invalid, expired or retired.') from None


def _verified(provider, state):
    meta = provider.metadata_if_present(state['path'])
    if not meta:
        return None
    if (meta.get('size') != state['size'] or meta.get('content_hash') != state['content_hash']
            or not meta.get('id') or not meta.get('rev')):
        raise ValueError('Existing Review artwork differs. Original files are preserved; review the conflict.')
    return meta


def transfer(token, action, payload=None, *, chunk=b'', offset=None, final=False):
    from morning_design_queue import connect, _output_key
    from product_upload_services import Dropbox
    from product_upload_dropbox import REVIEW
    from design_review_metadata import handoff_paths, _handoff_details
    from files_upload_api import UPLOAD_MANAGER, invalidate_directory_cache, invalidate_thumbnail_cache
    with connect() as conn, conn.cursor() as cur:
        # Read authorization under the same lock as writes, so a concurrent
        # cancellation/retry cannot leave a previously read grant usable.
        job = _authorize(cur, token, lock=True)
        from design_protected_contract import binding, verify_start, check_review
        protected = binding(job)
        key = PREFIX + _output_key(job)
        state = _load(cur, key)
        new_transfer = not state
        had_psd = bool(state and state.get('metadata'))
        started = time.time()
        edit = edit_export(job)
        if edit:
            cur.execute("SET LOCAL idle_in_transaction_session_timeout = '2min'")
        if not edit and job['file_id'] and (not state or state.get('metadata', {}).get('id') != job['file_id']):
            raise ValueError('This job already has a delivered artwork. No second file may be created.')
        provider = Dropbox()
        if action == 'start':
            name = payload.get('name', '')
            size = payload.get('size')
            content_hash = payload.get('content_hash', '')
            if (not isinstance(name, str) or not 5 <= len(name) <= 200 or
                    name != PurePosixPath(name).name or name != name.strip(' .') or
                    unicodedata.normalize('NFC', name) != name or
                    any(ord(c) < 32 or c in '\\/:<>"|?*' for c in name) or
                    not name.endswith('.psd') or type(size) is not int or not 26 <= size <= 512*1024*1024 or
                    not isinstance(content_hash, str) or not re.fullmatch('[a-f0-9]{64}', content_hash)):
                raise ValueError('Choose one bounded, named PSD with its exact byte size and Dropbox hash.')
            descriptor = dict(path=REVIEW + '/' + name, size=size, content_hash=content_hash)
            staged = EXPORT_MARKER in job['prompt']
            if edit:
                from design_edit_delivery import staging_path
                descriptor.update(original_name=name, path=staging_path(provider, job), edit_id=str(job['id']))
                name = PurePosixPath(descriptor['path']).name
            elif protected or staged:
                if protected:
                    review_hash = verify_start(job, payload)
                if staged:
                    descriptor["original_name"] = name
                if state:
                    descriptor["path"] = state["path"]
                else:
                    for version in range(1, 101):
                        stem = name[:-4] + (f" - v{version}" if version > 1 else "")
                        candidate = REVIEW + "/" + stem + ".psd"
                        if not any(provider.metadata_if_present(p) for p in (candidate, *handoff_paths(candidate))):
                            descriptor["path"] = candidate
                            break
                    else:
                        raise ValueError("No available Review pair")
                if protected:
                    descriptor.update(binding=protected, review_hash=review_hash)
                name = PurePosixPath(descriptor["path"]).name
            if state and any(state.get(k) != v for k, v in descriptor.items()):
                raise ValueError('This job already has a different transfer. Original files are preserved.')
            state = state or descriptor
            meta = _verified(provider, state)
            if meta:
                state.update(metadata=meta, offset=size, state='complete')
            else:
                current = None
                if state.get('upload_id'):
                    try:
                        current = UPLOAD_MANAGER.status(state['upload_id'], state['upload_secret'])
                    except Exception:
                        pass  # Restart only the same descriptor after process/session loss.
                if not current:
                    # Only report a restart if a lost session had acknowledged bytes.
                    if state.get('offset', 0) > 0:
                        state['restarted'] = True
                    current = UPLOAD_MANAGER.start(access_token=provider.token,
                        root_path=provider.context['root_path'], current_path=REVIEW,
                        relative_path=name, size=size, conflict='cancel',
                        user={'id':'design-queue','display_name':'Design queue'})
                state.update(current)
        elif not state:
            raise ValueError('Start this job transfer first.')
        elif action == 'chunk':
            if not chunk or len(chunk) > CHUNK or type(offset) is not int:
                raise ValueError('Send a bounded chunk with an explicit acknowledged offset.')
            if offset == 0 and not chunk.startswith(b'8BPS\x00\x01'):
                raise ValueError('The original file must be a PSD.')
            if state.get('state') != 'complete':
                state.update(UPLOAD_MANAGER.append(state['upload_id'], state['upload_secret'], offset, chunk, final=final))
        elif action == 'status':
            if state.get('state') != 'complete':
                state.update(UPLOAD_MANAGER.status(state['upload_id'], state['upload_secret']))
        elif action == 'receipt':
            if protected:
                check_review(state, payload)
            if not isinstance(payload, dict) or payload.get('morning_design_job_id') != _output_key(job):
                raise ValueError('The matching original job receipt is required.')
            if payload.get('upload_intent') != 'new_product' or payload.get('existing_shopify_product_id'):
                raise ValueError('This grant creates new-design Review files only; it cannot replace an existing product.')
            meta = _verified(provider, state)
            if not meta:
                raise ValueError('The original PSD is not yet delivered.')
            if edit:
                from design_edit_delivery import staged_value
                plate = payload.get('scene_background_sha256')
                if plate is not None:
                    from design_edit_delivery import SHARED, DRAFT
                    fallback = _load(cur, FALLBACK + _output_key(job))
                    if (not fallback or not fallback.get('edit') or not isinstance(plate, str)
                            or not without_instructions(job['prompt']).rpartition(SHARED)[2].startswith(DRAFT)
                            or not re.fullmatch('[a-f0-9]{64}', plate)
                            or fallback.get('plate_sha256', plate) != plate
                            or payload.get('review_status') != 'needs_attention'):
                        raise ValueError('Invalid blocked scene receipt.')
                    state['scene_background_sha256'] = plate
                payload = staged_value(provider, job, payload)
            value = dict(payload, dropbox_file_id=meta['id'], dropbox_revision=meta['rev'], dropbox_path=meta['path_display'])
            details = _handoff_details(value, meta)
            raw = json.dumps(value, ensure_ascii=False, indent=2).encode()
            if len(raw) > 32768:
                raise ValueError('The artwork receipt exceeds 32 KiB.')
            path = handoff_paths(meta['path_display'])[0]
            existing = provider.metadata_if_present(path)
            if existing:
                from design_review_metadata import _read_sidecar
                saved, actual = _read_sidecar(provider, existing)
                if saved != value:
                    raise ValueError('An existing receipt differs. Original receipt preserved.')
                receipt = actual
            else:
                session = provider.api.start_upload_session(provider.token)
                receipt = provider.api.finish_upload_session(provider.token, session, 0, raw, path)
                from design_review_metadata import _read_sidecar
                saved, actual = _read_sidecar(provider, receipt)
                if saved != value:
                    raise ValueError('The saved receipt could not be verified.')
            if not state.get('receipt') and job['stage'] == 5 and not job['file_id']:
                # Bring older recoveries back into the normal bounded verifier scan.
                cur.execute('UPDATE morning_design_jobs SET updated_at=now() WHERE id=%s', (job['id'],))
            if (protected or EXPORT_MARKER in job["prompt"]) and (not receipt.get("id") or not receipt.get("rev")
                              or receipt.get("path_display") != path):
                raise ValueError("Missing Review sidecar readback")
            state.update(receipt=receipt, metadata=meta, state='complete', offset=state['size'])
            if edit:
                cur.execute('''UPDATE morning_design_jobs SET stage=5, message=%s, updated_at=now()
                               WHERE id=%s''', ('Companion verified the edit. Checking Review replacement.', job['id']))
        else:
            raise ValueError('Unknown design delivery action.')
        if state.get('state') == 'completed':
            state['state'] = 'complete'
        if state.get('state') == 'complete':
            state['metadata'] = _verified(provider, state)
            if not state['metadata']:
                raise ValueError('The completed PSD cannot be verified.')
            invalidate_directory_cache(REVIEW, handoff_paths(state['path'])[0].rsplit('/', 1)[0])
            invalidate_thumbnail_cache(state['path'])
        stamps = {}
        if new_transfer:
            stamps['transfer'] = started
        if state.get('metadata') and not had_psd:
            stamps['psd'] = time.time()
        if action == 'receipt' and EXPORT_MARKER in job['prompt'] and not protected and not edit:
            from design_review_validation import final_psd
            # The sidecar was downloaded and compared above. Recheck the exact
            # PSD after that read, before committing the pair and Done together.
            final_meta = state['metadata']
            if (not final_psd(final_meta) or final_meta['path_display'] != state['path']
                    or any(final_meta[k] != meta[k] for k in ('id', 'rev', 'path_display'))
                    or any(actual.get(k) != receipt[k] for k in ('id', 'rev', 'path_display'))):
                raise ValueError('Review revisions changed during verification.')
            if job['stage'] in (2, 3, 5) and not job['file_id'] and not job['file_path']:
                message = 'Done'
                if details['review_status'] == 'needs_attention':
                    message = ('PSD delivered to Design Studio Review. Delivery is verified; '
                               'check artwork and upload metadata before publishing. ' + details.get('review_notes', '')).strip()
                cur.execute('''UPDATE morning_design_jobs SET stage=4, file_id=%s, file_rev=%s,
                    file_path=%s, message=%s, updated_at=clock_timestamp() WHERE id=%s''',
                    (meta['id'], meta['rev'], state['path'], message, job['id']))
                stamps['done'] = time.time()
        if stamps:
            checkpoint(cur, _output_key(job), **stamps)
        _save(cur, key, state)
        response = {k: state[k] for k in ('state', 'offset', 'size', 'metadata', 'receipt') if k in state}
    if new_transfer or 'done' in stamps:
        # Invalidate only after commit. A cache error cannot undo a real receipt.
        try:
            from product_upload_staff_queue import _HEADER_DISPLAYS
            from companion_display import CACHE
            _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
            CACHE.invalidate_matching(lambda k: k[-1] == 'Design queue')
        except Exception:
            import logging
            logging.getLogger(__name__).warning('Design display refresh failed', exc_info=True)
    return response


def recover_pair(user, key, expected, files):
    """Run the same immutable delivery protocol for a locally saved original pair."""
    from morning_design_queue import connect, _output_key
    from product_upload_staff_queue import can_control_queues
    if not can_control_queues(user):
        raise PermissionError('An administrator must recover design files.')
    if len(files) != 2:
        raise ValueError('Select the original PSD and its matching upload JSON.')
    psd, sidecar = sorted(files, key=lambda f: f.name)
    if (not psd.name.endswith('.psd') or sidecar.name != psd.name[:-4]+'.upload.json'
            or not 26 <= psd.size <= 512*1024*1024 or not 0 < sidecar.size <= 32768):
        raise ValueError('Check the original filenames and sizes.')
    sidecar.seek(0)
    value = json.load(sidecar)
    psd.seek(0)
    if psd.read(6) != b'8BPS\x00\x01':
        raise ValueError('Select a valid original PSD.')
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
        job = cur.fetchone()
        if (not job or job['section'] == 'edit' or not eligible(job) or job['stage'] != 5 or job['updated_at'].isoformat() != expected
                or not isinstance(value, dict) or value.get('morning_design_job_id') != _output_key(job)
                or value.get('upload_intent') != 'new_product' or value.get('existing_shopify_product_id')
                or value.get('design_origin') == 'designs_to_refresh'):
            raise ValueError('The job changed or these files do not match the saved new design.')
        token = capability(job, cur)
    psd.seek(0)
    digest = hashlib.sha256()
    while block := psd.read(CHUNK):
        digest.update(hashlib.sha256(block).digest())
    state = transfer(token, 'start', dict(name=psd.name, size=psd.size, content_hash=digest.hexdigest()))
    while state['state'] != 'complete':
        offset = state['offset']
        psd.seek(offset)
        block = psd.read(CHUNK)
        state = transfer(token, 'chunk', chunk=block, offset=offset, final=offset+len(block)==psd.size)
        if state['offset'] <= offset:
            raise ValueError('Transfer stopped. Retry the same files to resume.')
    return transfer(token, 'receipt', value)


async def route(request):
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    from product_upload_api import HEADERS, failure
    try:
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer ') or len(authorization) > 600:
            raise PermissionError('A job-scoped delivery capability is required.')
        action = request.path_params['action']
        # Authenticate before reading large bodies or making provider requests.
        from morning_design_queue import connect
        def authorize():
            with connect() as conn, conn.cursor() as cur:
                _authorize(cur, authorization[7:])
        await run_in_threadpool(authorize)
        limit = CHUNK if action == 'chunk' else 32768
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > limit:
                raise ValueError('The design delivery request exceeds its bounded size.')
            body.extend(part)
        if action == 'chunk':
            text = request.headers.get('x-upload-offset', '')
            if not text.isdecimal() or len(text) > 12:
                raise ValueError('An explicit upload offset is required.')
            result = await run_in_threadpool(transfer, authorization[7:], action,
                chunk=bytes(body), offset=int(text), final=request.headers.get('x-upload-final') == 'true')
        else:
            result = await run_in_threadpool(transfer, authorization[7:], action, json.loads(body or b'{}'))
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        return failure(error)


ROUTES = (('/api/morning-designs/delivery/{action}', route, ('POST',)),)
