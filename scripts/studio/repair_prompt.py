"""One visible repair request for the signed monitor and Edition PSD handoff."""

NAMES = {'editions': 'Auto Editions', 'design': 'Designs', 'upload': 'Product Uploads', 'seo': 'SEO',
         'ads': 'Ads', 'orders': 'Orders'}

REQUEST = (
    'Diagnose the exact root cause of this failure using the job ID, logs, current workflow state and relevant code. '
    'Fix the underlying issue and strengthen the {name} Companion so this failure is handled automatically next time. '
    'Test the fix and relevant existing workflows. Once verified, push and deploy the scoped changes live, '
    'confirm the deployment, then safely resume the original failed job from its correct stage. '
    'Do not create duplicate products, editions, files or queue jobs. Verify that the original job progresses successfully. '
    'If its state is uncertain or recovery is unsafe, hold it and report the precise blocker instead of repeatedly retrying.'
)


def repair_prompt(lane, job_id, failure, title=''):
    name = NAMES[lane]
    if not job_id or not failure:
        raise ValueError('A repair requires a job and failure')
    heading = ' — '.join(' '.join(str(item).split()) for item in (name.upper(), title, failure) if item)
    return f"{heading}\nJob ID: {job_id}\n\n" + REQUEST.format(name=name)


def monitor_prompt(watch):
    sent = watch.get('sent') or {}
    fields = watch.get('prompt_fields') or {}
    reason = watch.get('reason')
    evidence = sent.get('evidence') or []
    # Prefer the actual guard over secondary checkpoint flags. A stall on a
    # running job must not inherit an earlier failure from the same product.
    failure = reason
    if not reason or reason in ('Failed', 'Blocked'):
        failure = fields.get('failure') or ' · '.join(evidence[:2]) or ' · '.join(sent.get('terms', [])[:3]) or reason
    return repair_prompt(watch['lane'], sent.get('id') or watch.get('id'),
                         failure or 'Needs attention', fields.get('title'))
