"""Companion transports an immutable pair. Only Review can apply it to the selected revision."""
import hashlib
import json
import logging
from pathlib import PurePosixPath

MARKER = 'SC_REVIEW_EDIT_V1'


# Kept in the server snapshot only. The desktop receives the ordinary create job.
SHARED = '\n' + MARKER + ' CREATE_BRIEF_V2\n'


def brief(comments, source):
    """The variable input for the ordinary Create design renderer."""
    original = {k: source[k] for k in ('id', 'rev', 'path_display', 'size', 'content_hash') if k in source}
    return (comments.strip() + '\n\nEdit this selected artwork according to the comments above. '
            'Keep everything else unchanged. Use a local copy of this exact layered PSD as the master: '
            + json.dumps(original, ensure_ascii=False) +
            '\nPreserve the original plaque and editable number layer IDs. Rename those layers in the copy '
            'to SC_EDITION_PLAQUE and SC_EDITION_NUMBER if needed. Keep the pre-edit artwork in a hidden '
            'top-level ORIGINAL REVIEW SOURCE without duplicating the plaque or number. '
            'Use exact top-level names for the hidden ORIGINAL EDITABLE ARTWORK and visible '
            'FINAL POLISHED ARTWORK layer or group. Put descriptions on child layers only.')


def desktop_job(job):
    """Expose only the shared design prompt and receipt to the installed Companion."""
    if job.get('section') != 'edit' or SHARED not in job['prompt']:
        return job
    from design_delivery_upload import without_instructions
    snapshot = without_instructions(job['prompt'])
    creative = snapshot.rsplit(SHARED, 1)[0]
    return dict(job, section='create', prompt=creative + job['prompt'][len(snapshot):])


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


DRAFT = 'Reviewer confirmed unpublished: '


def draft_candidate(provider, source):
    """Exclude linked or uploaded sources before asking for positive reviewer confirmation."""
    from morning_design_queue import connect
    from psd_directory import ROOT, REVIEW_FOLDER
    from design_review_validation import final_psd
    path = PurePosixPath(source['path_display'])
    if (not final_psd(source) or str(path.parent) != REVIEW_FOLDER
            or not source.get('content_hash') or not source.get('size')):
        raise ValueError('Verify the source Review artwork before editing.')
    live_path = ROOT + '/' + path.name
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT 1 FROM product_psd_mappings
                       WHERE dropbox_file_id=%s OR lower(file_path) IN (lower(%s),lower(%s))
                       UNION ALL SELECT 1 FROM product_upload_staff_jobs WHERE source_id=%s
                       LIMIT 1""", (source['id'], str(path), live_path, source['id']))
        if cur.fetchone():
            return None
    if provider.metadata_if_present(live_path) is not None:
        return None
    identity = [source[k] for k in ('id', 'rev', 'path_display', 'content_hash', 'size')]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def confirmed_draft(provider, source, job):
    from design_delivery_upload import without_instructions
    marker = without_instructions(job['prompt']).rpartition(SHARED)[2]
    if not marker.startswith(DRAFT):
        return None
    candidate = draft_candidate(provider, source)
    if not candidate or marker != DRAFT + candidate:
        raise ValueError('The confirmed unpublished artwork changed. Original preserved.')
    return dict(design_title=PurePosixPath(source['name']).stem, upload_intent='new_product',
                intended_collections=[], review_status='needs_attention',
                review_notes='Unpublished Review artwork. Check metadata before publishing.',
                dropbox_file_id=source['id'], dropbox_revision=source['rev'],
                dropbox_path=source['path_display'])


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
    from design_review_metadata import _handoff_details
    data = legacy_link(provider, source)
    details = _handoff_details(data, source)
    from design_delivery_upload import without_instructions
    if not without_instructions(job['prompt']).endswith(legacy_marker(details)):
        raise ValueError('The selected legacy product mapping changed. Keep the original.')
    return _save_missing_record(provider, source, job, data)


def _save_missing_record(provider, source, job, data):
    from design_review_metadata import handoff_paths, read_handoff_record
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
    # The shared ZIP carries the ordinary job ID. Never infer a target from
    # generated metadata. Older exports still require all three edit fields.
    expected = dict(review_edit_job_id=str(job['id']), review_edit_source_id=job['file_id'],
                    review_edit_source_revision=job['file_rev'])
    if SHARED in job.get('prompt', ''):
        if payload.get('morning_design_job_id') != str(job['id']):
            raise ValueError('The exported design does not match the selected job.')
        expected_fields = set(expected).intersection(payload)
    else:
        expected_fields = expected.keys()
    if any(payload.get(k) != expected[k] for k in expected_fields):
        raise ValueError('The exported edit does not match the selected job and revision.')
    source = source_for(provider, job)
    record = read_handoff_record(provider, source)
    draft = confirmed_draft(provider, source, job)
    if draft:
        if record and record[0] != draft:
            raise ValueError('Review metadata changed after draft confirmation.')
        record = record or _save_missing_record(provider, source, job, draft)
    elif not record:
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
    value.update(expected)
    return value


def finish(job):
    """Run in the existing background verifier, outside the desktop poll deadline."""
    from morning_design_queue import connect
    from design_delivery_upload import PREFIX, _load, _save, checkpoint, eligible
    from design_review_metadata import read_handoff_record
    from design_review_replace import ArtworkStructureError, apply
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
                draft = confirmed_draft(provider, original, current)
                if draft:
                    before = read_handoff_record(provider, original)
                    if not before or before[0] != draft:
                        raise ValueError('Review metadata changed after draft confirmation.')
                request = dict(state, confirmed_draft=bool(draft))
                final, _, warnings = apply(provider, original, '', state['path'], companion=request)
                repair = request.get('label_repair')
                if repair and repair['source_hash'] == state['content_hash']:
                    state.update(label_repair=repair, content_hash=repair['content_hash'],
                                 size=repair['size'], offset=repair['size'])
                    warnings.append('Companion repaired and verified the artwork layer names.')
            else:
                # A restart after Dropbox committed must never repeat the write.
                final, warnings = original, ['Check temporary files after interrupted replacement.']
            record = read_handoff_record(provider, final) if final else None
            from design_review_validation import final_psd
            if (not record or not final_psd(final) or final['id'] != current['file_id'] or final['rev'] == current['file_rev']
                    or final['content_hash'] != state['content_hash']
                    or record[0].get('review_edit_job_id') != str(current['id'])
                    or record[0].get('review_edit_source_id') != current['file_id']
                    or record[0].get('review_edit_source_revision') != current['file_rev']
                    or state.get('label_repair') and record[0].get('psd_sha256') != state['label_repair']['sha256']):
                raise ValueError('Canonical edit verification pending.')
        except Exception as error:
            logging.getLogger(__name__).exception('Companion edit replacement needs review')
            state['edit_hold'] = True
            _save(cur, key, state)
            reason = str(error) if isinstance(error, ArtworkStructureError) else (
                'Check the selected revision and staged files in Design Studio Editing.')
            cur.execute("""UPDATE morning_design_jobs SET stage=5,message=%s,updated_at=now() WHERE id=%s""",
                        ('Review delivery failed. Staged edit retained. ' + reason, current['id']))
            return
        state.update(metadata=final, receipt=record[1], path=final['path_display'],
                     applied_source_revision=current['file_rev'])
        _save(cur, key, state)
        if record[0].get('review_status') == 'needs_attention' and not state.get('scene_background_sha256'):
            warnings.insert(0, 'Saved to Review. Check the artwork notes before publishing.')
        if state.get('scene_background_sha256'):
            warnings.insert(0, 'Background placed. Original subject and uniform retained. Check outstanding edits in Review.')
        cur.execute("""UPDATE morning_design_jobs SET stage=4,file_rev=%s,file_path=%s,message=%s,
                       updated_at=now() WHERE id=%s""",
                    (final['rev'], final['path_display'], ' '.join(warnings) or 'Done', current['id']))
        checkpoint(cur, str(current['id']), done=time.time())
