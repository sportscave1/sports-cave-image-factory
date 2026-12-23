"""Diagnosis and single-use recovery for the paired SEO queue."""
import re

from seo_sales_queue import KEY, PREFIX, STEPS, Review, _setting, authorize, header, locked, put


def recovery_feed(connect, tracked):
    """A failed SEO job has left pending, but still owns its original receipt."""
    from companion_read_connection import read_connection
    with read_connection(connect) as conn, conn.cursor() as cur:
        feed = header(_setting(cur, KEY), history=False)
        # Email delivery has a separate owner and may never be re-sent here.
        feed['jobs'] = [j for j in feed['jobs'] if not j.get('email') and re.fullmatch('[a-f0-9]{32}',j['id'])]
        cur.execute("""SELECT key, value->>'id' AS id, value->>'step' AS step,
            value->>'updated_at' AS updated_at, left(value->>'error',500) AS failure,
            value->>'sent' AS sent, value->>'recovery_used' AS used
            FROM app_settings WHERE key LIKE %s AND
            (key=ANY(%s::text[]) OR COALESCE(value->>'error','')<>'' AND updated_at>now()-interval '1 day')
            ORDER BY updated_at DESC LIMIT 80""",(PREFIX+'%', [PREFIX+i for i in tracked]))
        for row in cur.fetchall():
            step = row['step']
            if (not re.fullmatch('[0-9a-f]{32}', row['id'] or '') or row['key']!=PREFIX+row['id']
                    or step not in STEPS or not row['updated_at']
                    or any(j['id']==row['id'] for j in feed['jobs'])):
                continue
            if not row['failure'] and step!='done':
                continue
            feed['jobs'].append(dict(id=row['id'],stage=step,label=STEPS[step],detail=row['failure'],
                state='failed' if row['failure'] else 'complete',updated_at=row['updated_at'],
                can_recover=step=='prepare' and row['sent']=='false' and not row['used']
                    and row['failure']==PREPARE_FAILURE))
    return feed


PREPARE_FAILURE = STEPS['prepare']+' failed. Check access and retry.'


def resume_preflight(key, stamp):
    """Only the original unsent, unleased read-only preparation step, once."""
    with locked() as (cur,state):
        job = _setting(cur, PREFIX+key) or {}
        if (not state.get('enabled', True) or job.get('id')!=key or job.get('updated_at')!=stamp
                or job.get('step')!='prepare' or job.get('error')!=PREPARE_FAILURE
                or job.get('sent') is not False or job.get('lease') or job.get('until')
                or job.get('recovery_used') or job.get('reserved') or job.get('url') or job.get('file')
                or job.get('email') or job.get('copy') or job.get('repair') or job.get('refresh')
                or any(j['id']==key for j in state.get('pending', []))):
            raise Review('SEO preflight changed or retry already used.')
        authorize(job)
        job.update(error='', started=0, recovery_used=True)
        put(cur,state,job)
