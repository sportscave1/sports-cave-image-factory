"""Small header snapshots derived from the existing companion queue states."""


def enrich_queues(queues, *, include_ads=True):
    from morning_design_queue import list_jobs
    from upload_companion_page import design_stage

    queues['upload']['display'] = True
    designs = []
    for job in list_jobs(display_only=True):
        stage = job['stage']
        delivered = stage == 5 and bool(job.get('file_path')) or job['label'] == 'Completed · uploaded'
        state = ('cancelled' if job.get('cancelled') else 'waiting' if stage == 0 else 'running' if stage < 4 or job.get('transferring')
                 else 'complete' if stage == 4 or delivered else 'pending' if job['label'].startswith(('Deferred','Artwork saved ·','Superseded')) else 'failed')
        if state == 'running':
            percent, label = job.get('percent', 0), design_stage(job)
        else:
            percent, label = (100 if state == 'complete' else 0), job['label']
        delivery_error = state == 'failed' and stage == 5 and label == 'Delivery incomplete · needs attention'
        designs.append({**job, 'state': state, 'percent': percent, 'delivery_error': delivery_error,
                        'label': label, 'estimated': state == 'running' and job.get('phase') not in ('upload', 'reupload')})
    # Active work first, then the oldest queued job, then the latest outcome.
    running = sorted((j for j in designs if j['state'] == 'running'), key=lambda j: j.get('created_at', ''))
    waiting = sorted((j for j in designs if j['state'] == 'waiting'), key=lambda j: j.get('created_at', ''))
    outcomes = sorted((j for j in designs if j['state'] not in ('running', 'waiting')),
                      key=lambda j: j.get('updated_at', ''), reverse=True)
    # Leave room for outcomes so a long waiting list cannot swallow completion notices.
    slots = max(1, 10 - len(running) - min(2, len(outcomes)))
    visible = (running + waiting[:slots] + outcomes)[:10]
    # Keep a current missed delivery reachable even if later jobs finish while the tab is hidden.
    missed = next((j for j in outcomes if j['delivery_error']), None)
    if missed and missed not in visible and len(running) < 10:
        visible[-1] = missed
    queues['design']['jobs'] = visible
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
