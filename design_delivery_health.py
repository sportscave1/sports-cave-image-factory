"""Read-only delivery evidence for the daily designs, separate from brief publishing."""
from datetime import datetime, timedelta, timezone
import logging

LOG = logging.getLogger(__name__)


def summarize(day, edition, control, desktop, jobs, now=None):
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
    return dict(date=str(day), available=True, publication_verified=published,
                queue_enabled=enabled, companion_online=online,
                companion_seen_at=seen.isoformat() if seen else None,
                counts=counts, failures=failures,
                # User cancellations are respected, but are never counted as deliveries.
                ready=published and counts['delivered'] == counts['expected'],
                needs_attention=bool(published and (failures or outstanding and (not enabled or not online))))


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
            cur.execute('''SELECT id,title,stage,file_id,file_rev,file_path,message,chat_url
                FROM morning_design_jobs WHERE edition_date=%s AND section<>'edit' ''', (day,))
            jobs = cur.fetchall()
        return summarize(day, edition, control, desktop, jobs, now)
    except Exception as error:
        LOG.warning('design_delivery_health_unavailable type=%s', type(error).__name__)
        return dict(date=str(day), available=False, ready=False, needs_attention=True,
                    error='Design delivery status unavailable; publication alone does not verify artwork delivery.')
