"""Derive Orders checkpoints from saved work, without reading or starting workers."""

# Stage milestones, never a byte percentage or elapsed-time simulation.
MILESTONES = {
    'Preparing JPG': 15, 'Generating': 20,
    'Queued': 30, 'Awaiting production image': 30, 'Awaiting API original attachment': 55,
    'Awaiting product selection': 35, 'Selecting product': 40,
    'API artwork waiting': 50, 'Awaiting browser upload': 45,
    'API artwork uploading': 50, 'Uploading': 50, 'Browser uploading': 50,
    'Awaiting dashboard QA': 65, 'Checking QA': 70, 'Checking dashboard QA': 75,
    'Ready for manual payment': 80, 'Submitting': 85, 'Certificate pending': 95,
}


PRODUCTION_ISSUES = {
    'artwork_download': 'Supplier artwork download failed',
    'artwork_unconfirmed': 'Production image unconfirmed',
    'supplier_reported_issue': 'Supplier reported a production issue',
    'external_artwork_changed': 'Supplier artwork changed',
    'awaiting_support_verification': 'Replacement artwork verification pending',
}


def api_observations(receipt):
    def count(key):
        record = receipt.get(key)
        return record.get('observations') if isinstance(record, dict) else None
    return receipt.get('phase'), count('original_read_mismatch'), count('saved_read_mismatch')


def api_checkpoint(phase, original_reads, saved_reads):
    if type(saved_reads) is int and saved_reads > 0:
        return 'Checking saved artwork', 60
    if phase == 'patch_intent':
        return 'Attaching verified artwork', 60
    if type(original_reads) is int and original_reads > 0:
        return 'Rechecking supplier original', 55
    label = 'Checking supplier original' if phase == 'ingest_intent' else None
    return label, MILESTONES['API artwork uploading']


def api_read_failure(stage, message, phase, original_reads, saved_reads):
    """A retained mismatch alone can outlive the failed read."""
    if stage != 'api.artwork':
        return None
    if (type(original_reads) is int and original_reads >= 3 and phase in ('ingest_intent', 'patch_intent')
            and message == 'Supplier original repeatedly differs from the archived JPG; automatic writes stopped.'):
        return 'Checking supplier original', api_checkpoint(phase, original_reads, None)[1]
    if (type(saved_reads) is int and saved_reads >= 3 and phase == 'patch_intent'
            and message == 'Supplier saved repeatedly differs from the archived JPG; automatic writes stopped.'):
        return api_checkpoint(phase, original_reads, saved_reads)
    return None


def selection_evidence(labels, stage, message):
    from prodigi_client import transient_read_status
    if 'Supplier read unavailable' not in labels:
        labels.insert(0, 'Supplier read unavailable')
    code = transient_read_status(message)
    if stage == 'Product selection check' and code:
        signal = f'Prodigi HTTP {code} before product selection'
        labels.insert(0, signal)
        return signal
    return None


def selection_read(stage, previous, claimed):
    """Only a matching transition and receipt distinguish the two supplier reads."""
    if stage == 'product_selection' and previous == 'Awaiting product selection' and claimed is False:
        return 'Product selection check', MILESTONES[previous]
    if (isinstance(stage, str) and stage.startswith('product_selection.')
            and previous == 'Selecting product' and claimed is True):
        return 'Product selection readback', MILESTONES[previous]
    return None


def production_review(status, supplier, kind, confirmed, verified):
    """A production issue can follow verification without a last_failure record."""
    if status != 'Needs review' or supplier not in (
            'submitted', 'paused', 'on_hold', 'in_production', 'partially_shipped', 'shipped', 'completed'):
        return None
    if not isinstance(kind, str) or kind not in PRODUCTION_ISSUES:
        return None
    # A confirmed handoff says nothing about download, payment or completion.
    percent = MILESTONES['Awaiting dashboard QA'] if verified is True else 0
    return PRODUCTION_ISSUES[kind], 90 if confirmed is True else percent


def apply_progress(job, row, edition, held):
    """Update the header and flag a matching product-check diagnosis, if present."""
    value = row['value']
    snapshot = value.get('snapshot') or {}
    ref = (snapshot.get('order_reference') or value.get('order_reference')
           or row.get('artwork_ref') or row.get('order_name'))
    title = snapshot.get('product') or value.get('title') or row.get('artwork_title')
    job['title'] = ' · '.join(str(x) for x in (ref, title) if x) or f"Order unit {job['id']}"
    receipt = value.get('submission') or {}
    if not held and not value.get('closed_order') and value.get('status') == 'Submitted':
        # The submit worker is done. A supplier hold isn't production, and
        # should neither show 100% nor keep the fast polling cycle running.
        if receipt.get('supplier_status') in ('on_hold','paused','submitted'):
            job.update(percent=90, can_restart=False)
        elif receipt.get('supplier_status') == 'failed':
            job.update(state='failed', label='Supplier reported failure', can_restart=False, percent=90)
        return
    if held or job['state'] == 'complete' or value.get('closed_order'):
        return

    status = value.get('status')
    failure = value.get('last_failure') or {}
    if status == 'Needs review' and job['state'] == 'failed' and receipt and not failure.get('stage'):
        issue = (value.get('supplier_sync') or {}).get('artwork_issue') or {}
        if isinstance(issue, dict) and issue.get('active') is True:
            review = production_review(status, receipt.get('supplier_status'), issue.get('kind'),
                                       receipt.get('confirmed'), (value.get('api_artwork') or {}).get('phase') == 'verified')
            if review:
                _, percent = review
                job.update(percent=percent, can_restart=False)
                return
    from orders_import_status import checkpoint
    lookup = checkpoint(value)
    if lookup:
        job.update(label=lookup['label'], state='failed' if lookup['failed'] else 'waiting',
                   detail=lookup['detail'], percent=30, can_restart=False)
        return
    from orders_diagnostics import recovery_step
    step, problem = recovery_step(status, failure, value.get('psd_recovery'))
    if step or problem:
        job.update(label=step or 'PSD recovery needs attention', percent=65, can_restart=False,
                   state='failed' if problem else 'waiting' if value['psd_recovery']['state'] in ('Queued', 'Retry') else 'running',
                   detail=problem or 'Checking the current numbered JPG against the saved supplier original before QA.')
        return
    if status == 'Certificate pending' and failure.get('stage') == 'certificate_after_submission':
        job.update(label='Certificate retry pending', percent=95, can_restart=False,
                   detail='Submission confirmed. Only the certificate needs a retry.')
        return
    blocked = (status == 'Needs review' and failure.get('stage') == 'request'
               and failure.get('code') == 'request.PreparationBlocked')
    if (blocked or status == 'Repairing') and not any(value.get(k) for k in (
            'submission', 'write_intent', 'document_write_intent', 'browser',
            'product_browser', 'document_browser', 'api_artwork', 'merge_pending')):
        # A JPG intake journal can say "Repairing" indefinitely. Only the live
        # preparation feed proves that the matching product is actually active.
        job.update(can_restart=False, label='PSD needs review', state='failed',
                   detail='Open the edition checklist for the artwork diagnosis.')
        if edition and edition['state'] in ('running', 'waiting'):
            label = edition['label']
            checkpoint = 15 if 'JPG' in label else 10 if 'Verifying' in label else 5
            job.update(label=label, state=edition['state'], percent=checkpoint,
                       updated_at=edition['updated_at'], detail='')
        elif edition and edition['state'] == 'complete':
            job.update(label='PSD verified · waiting for JPG', state='waiting', percent=15, detail='')
        return

    if job['state'] == 'failed' and not value.get('submission'):
        from orders_diagnostics import ALLOCATION_CONFLICT, STAGES, evidence, queued_guard, supplier_match_signal
        labels = evidence(value.get('message')) or evidence(failure.get('code'))
        stage = STAGES.get(failure.get('stage'), 'Order checks')
        durations = value.get('stage_durations')
        previous = (durations[-1].get('stage') if isinstance(durations, list) and durations
                    and isinstance(durations[-1], dict) else None)
        was_queued = previous == 'Queued'
        artwork = value.get('api_artwork') or {}
        readback = (status == 'Needs review' and previous == 'API artwork uploading'
                    and 'submission' not in value and 'write_intent' not in value
                    and failure.get('error_type') == 'ValueError' and failure.get('message') == value.get('message')
                    and api_read_failure(failure.get('stage'), failure.get('message'), *api_observations(artwork)))
        selection = (status in ('Needs review', 'Needs attention') and failure.get('error_type') == 'ReadUnavailable'
                     and 'submission' not in value and 'write_intent' not in value
                     and artwork.get('phase') != 'verified'
                     and selection_read(failure.get('stage'), previous, 'product_browser' in value))
        matched = False
        if readback:
            stage, job['percent'] = readback
            job['can_restart'] = False
        elif selection:
            stage, job['percent'] = selection
            signal = selection_evidence(labels, stage, failure.get('message'))
            diagnosis = row.get('diagnosis') or {}
            matched = bool(signal and diagnosis.get('stage') == stage and diagnosis.get('signal') == signal)
        elif status == 'Needs review' and failure.get('stage') == 'supplier_match':
            guard = supplier_match_signal(failure.get('message'))
            if guard and guard not in labels:
                labels.insert(0, guard)
            if was_queued:
                job['percent'] = MILESTONES['Queued']
        elif (status == 'Needs review' and was_queued and 'submission' not in value
              and artwork.get('phase') != 'verified'):
            conflict = 'write_intent' not in value and value.get('message') == ALLOCATION_CONFLICT
            queued = queued_guard(failure.get('stage'), conflict)
            if queued:
                stage, guard = queued
                if not labels:
                    labels.append(guard)
                job['percent'] = MILESTONES['Queued']
                if conflict and not failure.get('stage'):
                    job['can_restart'] = False
        job['detail'] = ' · '.join([stage, *labels])
        if artwork.get('phase') == 'verified':
            # Retain the last confirmed milestone when a later QA check fails.
            job['percent'] = 65
        if 'Dropbox revision changed' in labels:
            job.update(label='PSD revision needs review', can_restart=False,
                       detail=stage + ' · Recheck the mapped PSD before restarting QA.')
            return
        return matched
    if job['state'] in ('running', 'waiting'):
        job['percent'] = MILESTONES.get(status, 0)
        if status == 'Queued' and not snapshot:
            job.update(label='Numbered JPG queued', percent=15)
        if status in ('API artwork waiting', 'API artwork uploading'):
            label, job['percent'] = api_checkpoint(*api_observations(value.get('api_artwork') or {}))
            if label:
                job['label'] = label
            if label == 'Rechecking supplier original':
                job['detail'] = 'The supplier file is still settling. The same JPG will be checked again.'
