"""Small header snapshots derived from the existing companion queue states."""


def enrich_queues(queues, *, include_ads=True):
    from morning_design_queue import list_jobs
    from upload_companion_page import estimated_progress

    queues['upload']['display'] = True
    designs = []
    for job in list_jobs(display_only=True):
        stage = job['stage']
        delivered = stage == 5 and bool(job.get('file_path')) or job['label'] == 'Completed · uploaded'
        state = ('cancelled' if job.get('cancelled') else 'waiting' if stage == 0 else 'running' if stage < 4 or job.get('transferring')
                 else 'complete' if stage == 4 or delivered else 'pending' if job['label'].startswith(('Deferred','Artwork saved ·')) else 'failed')
        if job.get('transferring'):
            percent, label = job['percent'], job['label']
        elif state == 'running':
            percent, label = estimated_progress(job)
        else:
            percent, label = (100 if state == 'complete' else 0), job['label']
        designs.append({**job, 'state': state, 'percent': percent,
                        'label': label, 'estimated': state == 'running' and not job.get('transferring')})
    # Active work first, then the oldest queued job, then the latest outcome.
    designs = (sorted((j for j in designs if j['state'] == 'running'), key=lambda j: j.get('created_at', ''))
               + sorted((j for j in designs if j['state'] == 'waiting'), key=lambda j: j.get('created_at', ''))
               + sorted((j for j in designs if j['state'] not in ('running', 'waiting')),
                        key=lambda j: j.get('updated_at', ''), reverse=True))
    queues['design']['jobs'] = designs[:10]
    if include_ads:
        queues['ads'] = ads_status()
    return queues


def ads_status():
    from design_publish_ad import dashboard
    ads = dashboard()
    jobs = []
    for job in ads['jobs']:
        stage = job['stage']
        state = stage if stage in ('waiting', 'complete', 'failed','cancelled') else 'running'
        # These are stage checkpoints, not a claim about image generation percentage.
        percent = {'waiting': 0, 'preparing': 10, 'opening': 20, 'generating': 40,
                   'posting': 80, 'complete': 100, 'failed': 0,'cancelled':0}[stage]
        jobs.append({**job, 'state': state, 'percent': percent, 'estimated': False})
    return dict(enabled=ads['enabled'], online=ads['online'], jobs=jobs[:10],
                waiting=sum(job['state'] == 'waiting' for job in jobs))
