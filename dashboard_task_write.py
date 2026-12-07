"""Existing Home task write contract, reusable inside an audited transaction."""
import json


def create_in_transaction(conn, title, section, *, metadata=None, design_style='', actor='sports_cave_os', audit_writer=None):
    title, section = str(title or '').strip(), str(section or '').strip()
    if not title or not section:
        raise ValueError('Task title and section are required.')
    metadata = metadata or {}
    row = conn.execute('''INSERT INTO dashboard_tasks(title,section,design_style,metadata)
        VALUES(%s,%s,NULLIF(%s,''),%s::jsonb) RETURNING *''',
        (title, section, str(design_style or '').strip(), json.dumps(metadata, default=str))).fetchone()
    values = {'message': 'Task added: ' + title, 'page': 'Dashboard',
              'action_type': 'task_added', 'title': title, 'section': section, 'metadata': metadata}
    actor = str(actor or '').strip() or 'sports_cave_os'
    if audit_writer:
        # Preserve the existing Home actor context and human-activity reporting.
        with conn.cursor() as cur:
            audit_writer(cur, event_type='task_added', entity_type='dashboard_task', entity_id=str(row['id']),
                         new_value=values, reason='Task added: ' + title, actor=actor, source='Dashboard')
    else:
        # Automation has its own actor/policy audit; do not count it as human work.
        conn.execute('''INSERT INTO audit_logs(event_type,entity_type,entity_id,new_value,reason,actor,source)
            VALUES('task_added','dashboard_task',%s,%s::jsonb,%s,%s,'Dashboard')''',
            (str(row['id']), json.dumps(values, default=str), 'Task added: ' + title, actor))
    return row
