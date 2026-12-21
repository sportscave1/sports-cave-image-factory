"""Read-only delivery evidence for the daily designs, separate from brief publishing."""
from datetime import datetime, timedelta, timezone
import logging

LOG = logging.getLogger(__name__)


def summarize(day, edition, control, desktop, jobs, now=None, *, transfer=None):
    from home_sports_morning_brief import design_sections
    from morning_design_queue import identity

    now = now or datetime.now(timezone.utc)
    expected = {identity(str(day), section, item): item['title']
                for section in design_sections(edition)
                for item in edition.get(section, [])}
    indexed = {str(job['id']): job for job in jobs}
    counts = dict(expected=len(expected), delivered=0, pending=0, active=0,
                  incomplete=0, deferred=0, cancelled=0, missing=0)
    failures = []
    for key, title in expected.items():
        job = indexed.get(key)
        if job is None:
            state = 'missing'
        elif job.get('file_id') and job.get('file_rev') and job.get('file_path'):
            state = 'delivered'  # Bound receipts are written only by the verifier.
        elif job.get('message', '').startswith('Cancelled by user.'):
            state = 'cancelled'
        elif job.get('message', '').startswith('Moved to pending by user.'):
            state = 'deferred'
        elif job.get('delivery_transfer_active'):
            state = 'active'
        elif job['stage'] == 5:
            state = 'incomplete'
        elif job['stage'] in (1, 2, 3):
            state = 'active'
        else:
            state = 'pending'
        counts[state] += 1
        if state in ('missing', 'incomplete'):
            failures.append(dict(id=key, title=title, state=state,
                                 reason=job.get('message', '')[:1600] if job else
                                 'Published recommendation has no generation queue entry.',
                                 chat_url=job.get('chat_url', '') if job else ''))
    seen = desktop.get('seen_at') if desktop else None
    online = bool(seen and now - seen <= timedelta(minutes=5))
    enabled = bool(control and control.get('enabled'))
    published = edition.get('date') == str(day)
    outstanding = counts['pending'] + counts['active'] + counts['missing'] + counts['incomplete']
    transfer_seen = (transfer or {}).get('seen_at')
    try:
        transfer_online = bool(online and transfer_seen and (transfer or {}).get('library_transfer')
            and now-datetime.fromisoformat(transfer_seen) <= timedelta(minutes=5))
    except (ValueError, TypeError):
        transfer_online = False
    return dict(date=str(day), available=True, publication_verified=published,
                queue_enabled=enabled, companion_online=online,
                companion_transfer_ready=transfer_online,
                companion_transfer_version=(transfer or {}).get('version'),
                companion_seen_at=seen.isoformat() if seen else None,
                counts=counts, failures=failures,
                # User cancellations are respected, but are never counted as deliveries.
                ready=published and counts['delivered'] == counts['expected'],
                needs_attention=bool(published and (failures or outstanding and
                    (not enabled or not online or transfer is not None and not transfer_online))))


def status(day, edition, *, connect=None, now=None):
    """No provider requests, queue claims, token reads, or writes on the status path."""
    try:
        if connect is None:
            from morning_design_queue import connect
        from companion_read_connection import read_connection
        with read_connection(connect) as conn, conn.cursor() as cur:
            cur.execute('SELECT enabled FROM morning_design_control WHERE singleton')
            control = cur.fetchone()
            cur.execute('SELECT seen_at FROM product_upload_desktop WHERE singleton')
            desktop = cur.fetchone()
            cur.execute('''SELECT j.id,j.title,j.stage,j.file_id,j.file_rev,j.file_path,j.message,j.chat_url,
                j.updated_at, j.section, substring(j.prompt from 'Queue output receipt: ([a-f0-9-]{36})') AS display_output
                FROM morning_design_jobs j WHERE j.edition_date=%s AND j.section<>'edit' ''', (day,))
            jobs = cur.fetchall()
            # Use the same bound retry and byte receipts as the Companion header.
            # A reported export isn't delivery. A queued transfer isn't a failure.
            from design_delivery_upload import diagnostics, REVIEW_WARNINGS
            progress = diagnostics(cur, jobs)
            for job in jobs:
                if job['stage'] != 5 or job.get('file_path'):
                    continue
                status = progress.get(str(job['id']), {})
                warning = status.get('review_warning')
                job['delivery_transfer_active'] = bool(status.get('label') and not warning)
                if warning:
                    job['message'] = REVIEW_WARNINGS[warning]
                elif not job['delivery_transfer_active'] and status.get('detail'):
                    job['message'] = status['detail']
            cur.execute("SELECT value FROM app_settings WHERE key='design_delivery_upload:companion'")
            row = cur.fetchone()
            transfer = row['value'] if row else {}
        return summarize(day, edition, control, desktop, jobs, now, transfer=transfer)
    except Exception as error:
        LOG.warning('design_delivery_health_unavailable type=%s', type(error).__name__)
        return dict(date=str(day), available=False, ready=False, needs_attention=True,
                    error='Design delivery status unavailable; publication alone does not verify artwork delivery.')
