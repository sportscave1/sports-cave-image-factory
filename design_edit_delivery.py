"""Companion transports an immutable pair. Only Review can apply it to the selected revision."""
import json
import logging
from pathlib import PurePosixPath

MARKER = 'SC_REVIEW_EDIT_V1'


def brief(comments, source, details):
    from design_photo_prompt import MAIN, SPORT_CHECKS, is_nfl
    original = {k: source[k] for k in ('id', 'rev', 'path_display', 'size', 'content_hash') if k in source}
    checks = MAIN[MAIN.index('Inspect the finished PSD'):]
    sport = details.get('sport') or ''
    extra = SPORT_CHECKS['nfl'] if is_nfl(details.get('product_context') or '', sport) else ''
    return f"""**USER-REQUESTED DESIGN CHANGES**
{comments.strip() or 'Improve the selected collector artwork while preserving its story.'}

{MARKER}
Edit the exact selected Review PSD. The changes above take priority. Keep all unrequested elements and explicit locks. Work continuously without an approval pause.
Selected source (read only): {json.dumps(original, ensure_ascii=False)}
Inherited context (reference only): {json.dumps(details, ensure_ascii=False)}

Download the selected PSD by ID and verify revision, path and size before editing a local copy. Inspect the artwork and layers. Never substitute a new master. For local corrections edit only the affected layers, masks or type. Skip unrelated research and regeneration. For photo changes verify the real original, subject, team and era. Preserve photographic identity and anatomy. Generate only surroundings if needed, once. Apply the following checks only within scope.
{extra}
Keep canvas, profile, resolution and editable layers. Preserve the original visible SC_EDITION_PLAQUE smart object and live SC_EDITION_NUMBER with their original layer IDs, text and alignment. If the plaque and number use older names such as limited-edition-plaque and 001 / 100, rename only those existing layers on the working copy to SC_EDITION_PLAQUE and SC_EDITION_NUMBER. Preserve their IDs and visible pixels. Include collector_source_layers in the export JSON keyed by SC_EDITION_PLAQUE and SC_EDITION_NUMBER, each with its original numeric layer_id and original name. Never duplicate these two layers, even inside a hidden group.
Keep one hidden top-level ORIGINAL REVIEW SOURCE with the pre-edit artwork, one hidden ORIGINAL EDITABLE ARTWORK and one visible FINAL POLISHED ARTWORK. Verify the requested changes explicitly.
{checks}
Use the current title unless changed by request. Include only actual findings. For a missing source, changed revision or unfinished requested change report SC_DESIGN_BLOCKED with the reason and do not export a provisional replacement. Never update, move, back up or delete Dropbox originals. Design Studio handles replacement after Companion verifies the export."""


def source_for(provider, job):
    from design_review_validation import final_psd
    original = provider.metadata_if_present(job['file_id'])
    if (not original or not final_psd(original) or original['id'] != job['file_id']
            or original['rev'] != job['file_rev']):
        raise ValueError('The selected Review revision changed. Original preserved.')
    return original


def staging_path(provider, job):
    from product_upload_dropbox import REVIEW
    path = PurePosixPath(source_for(provider, job)['path_display'])
    if str(path.parent) != REVIEW:
        raise ValueError('Choose a PSD directly in Review.')
    return str(path.with_name(f"{path.stem} - EDIT-{job['file_rev']} - STAGING - {job['id']}.psd"))


def legacy_link(provider, source):
    """Recover a missing Review sidecar only from an exact mapped Live twin."""
    from morning_design_queue import connect
    from psd_directory import ROOT, REVIEW_FOLDER
    from design_review_metadata import legacy_metadata
    path = PurePosixPath(source['path_display'])
    if str(path.parent) != REVIEW_FOLDER or not source.get('content_hash') or not source.get('size'):
        raise ValueError('Verify the source Review artwork before editing.')
    live_path = ROOT + '/' + path.name
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT m.shopify_product_gid, m.dropbox_file_id
                       FROM product_psd_mappings m JOIN shopify_products p
                       ON m.shopify_product_gid=p.shopify_product_id
                       WHERE m.file_path=%s AND p.status='ACTIVE' LIMIT 2""", (live_path,))
        matches = cur.fetchall()
    if len(matches) != 1 or not matches[0]['dropbox_file_id']:
        raise ValueError('No unique active product mapping for this legacy Review PSD. Verify its upload JSON.')
    match = matches[0]
    live = provider.metadata_if_present(match['dropbox_file_id'])
    if (not live or live.get('path_display') != live_path or live.get('id') != match['dropbox_file_id']
            or live['id'] == source['id'] or live.get('content_hash') != source['content_hash']
            or live.get('size') != source['size']):
        raise ValueError('The legacy Review PSD differs from its mapped Live file. Verify its upload JSON.')
    details = legacy_metadata(source)
    return dict(design_title=path.stem, sport=details.get('sport'), athletes=details.get('athletes', []),
                intended_collections=[], upload_intent='existing_product_refresh',
                existing_shopify_product_id=match['shopify_product_gid'], review_status='needs_attention',
                review_notes='Legacy Review copy matched to the existing product. Check metadata before publishing.',
                dropbox_file_id=source['id'], dropbox_revision=source['rev'], dropbox_path=str(path))


def restore_legacy_record(provider, source, job):
    from design_review_metadata import handoff_paths, read_handoff_record, _handoff_details
    data = legacy_link(provider, source)
    details = _handoff_details(data, source)
    from design_delivery_upload import without_instructions
    if not without_instructions(job['prompt']).endswith(legacy_marker(details)):
        raise ValueError('The selected legacy product mapping changed. Keep the original.')
    path = handoff_paths(source['path_display'])[0]
    raw = json.dumps(data, ensure_ascii=False).encode()
    session = provider.api.start_upload_session(provider.token)
    saved = provider.api.finish_upload_session(provider.token, session, 0, raw, path)
    record = read_handoff_record(provider, source_for(provider, job))
    if not record or record[0] != data or any(saved.get(k) != record[1][k] for k in ('id','rev','path_display')):
        raise ValueError('Could not verify the recovered Review metadata.')
    return record


def legacy_marker(details):
    return '\nVerified legacy product reference: ' + details['shopify_product_id'] + '\n'


def staged_value(provider, job, payload):
    from design_review_metadata import read_handoff_record
    if (payload.get('review_edit_job_id') != str(job['id'])
            or payload.get('review_edit_source_id') != job['file_id']
            or payload.get('review_edit_source_revision') != job['file_rev']):
        raise ValueError('The exported edit does not match the selected job and revision.')
    source = source_for(provider, job)
    record = read_handoff_record(provider, source)
    if not record:
        record = restore_legacy_record(provider, source, job)
    from design_delivery_upload import without_instructions
    snapshot = without_instructions(job.get('prompt', ''))
    if snapshot.rstrip().split('\n')[-1].startswith('Verified legacy product reference: '):
        from design_review_metadata import _handoff_details
        if not snapshot.endswith(legacy_marker(_handoff_details(record[0], source))):
            raise ValueError('The recovered product link changed.')
    value = record[0].copy()
    for field in ('design_title', 'design_story', 'review_status', 'review_notes', 'psd_sha256', 'collector_source_layers'):
        if field in payload:
            value[field] = payload[field]
    value.update(review_edit_job_id=str(job['id']), review_edit_source_id=job['file_id'],
                 review_edit_source_revision=job['file_rev'])
    return value


def finish(job):
    """Run in the existing background verifier, outside the desktop poll deadline."""
    from morning_design_queue import connect
    from design_delivery_upload import PREFIX, _load, _save, checkpoint, eligible
    from design_review_metadata import read_handoff_record
    from design_review_replace import apply
    from product_upload_services import Dropbox
    import time
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s FOR UPDATE SKIP LOCKED', (job['id'],))
        current = cur.fetchone()
        if not current or current['prompt'] != job['prompt'] or not eligible(current):
            return
        key = PREFIX + str(current['id'])
        state = _load(cur, key)
        if not state or not state.get('receipt') or state.get('edit_hold'):
            return
        # The ordinary 8s idle limit is shorter than a layered PSD download.
        # Keep cancellation serialized with the revision-checked replacement.
        cur.execute("SET LOCAL idle_in_transaction_session_timeout = '10min'")
        try:
            provider = Dropbox()
            original = provider.metadata_if_present(current['file_id'])
            if original and original['rev'] == current['file_rev']:
                original = source_for(provider, current)
                final, _, warnings = apply(provider, original, '', state['path'], companion=state)
            else:
                # A restart after Dropbox committed must never repeat the write.
                final, warnings = original, ['Check temporary files after interrupted replacement.']
            record = read_handoff_record(provider, final) if final else None
            from design_review_validation import final_psd
            if (not record or not final_psd(final) or final['id'] != current['file_id'] or final['rev'] == current['file_rev']
                    or final['content_hash'] != state['content_hash']
                    or record[0].get('review_edit_job_id') != str(current['id'])
                    or record[0].get('review_edit_source_id') != current['file_id']
                    or record[0].get('review_edit_source_revision') != current['file_rev']):
                raise ValueError('Canonical edit verification pending.')
        except Exception:
            logging.getLogger(__name__).exception('Companion edit replacement needs review')
            state['edit_hold'] = True
            _save(cur, key, state)
            cur.execute("""UPDATE morning_design_jobs SET stage=5,message=%s,updated_at=now() WHERE id=%s""",
                        ('Edit saved. Check the selected revision and staged files in Design Studio Editing.', current['id']))
            return
        state.update(metadata=final, receipt=record[1], path=final['path_display'])
        _save(cur, key, state)
        cur.execute("""UPDATE morning_design_jobs SET stage=4,file_rev=%s,file_path=%s,message=%s,
                       updated_at=now() WHERE id=%s""",
                    (final['rev'], final['path_display'], ' '.join(warnings) or 'Done', current['id']))
        checkpoint(cur, str(current['id']), done=time.time())
