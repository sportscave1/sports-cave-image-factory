"""Ticket notices are read-only hints. Only the pinned supplier GET can advance QA."""
from copy import deepcopy
from datetime import datetime
import re

import prodigi_preparation as prep


def pending(value):
    return ('support_ticket' in value and value.get('status') == 'Needs review'
            and ((value.get('supplier_sync') or {}).get('artwork_issue') or {}).get('active') is True)


def bound(value):
    from prodigi_submission_recovery import POLICY
    case = value['support_ticket']
    receipt = value.get('submission') or {}
    before = (value.get('dashboard_qa') or {}).get('before') or {}
    return (isinstance(case, dict) and re.fullmatch(r'[1-9][0-9]{3,11}', str(case.get('number')))
            and all(case.get(k) and case[k] == value.get(k)
                    for k in ('order_id', 'item_id', 'allocation_id', 'fingerprint'))
            and all(case.get(k) and case[k] == receipt.get(k) for k in ('claim_id', 'attempted_at'))
            and case.get('reference') and case['reference'] == str(before.get('merchantReference'))
            and receipt.get('phase') == 'posting' and receipt.get('policy') == POLICY
            and receipt.get('numbered_action') == 'submit' and receipt.get('release_order') == case['order_id']
            and not receipt.get('observed_external'))


def supplier_mail(h):
    address = (h.get('sender') or {}).get('email','').casefold()
    return bool(h.get('sender_verified') is True and not h.get('error') and h.get('message_id')
                and h.get('received_at') and re.fullmatch(r'[^@\s]+@(?:[a-z0-9-]+\.)*prodigi\.com', address))


def record(case, header, body_loader):
    seen = list(case.get('seen', []))
    key = prep.digest(header['message_id'])
    if key in seen or header['received_at'] < datetime.fromisoformat(case['since']):
        return False
    pattern = re.compile(r'(?:#\s*|\b(?:ticket|request)\s*[:#-]?\s*|/requests/|\(\s*|\[\s*)'
                         + re.escape(str(case['number'])) + r'(?![0-9])', re.I)
    text = header.get('subject') or ''
    if not pattern.search(text):
        body = body_loader()
        text += '\n' + (body.get('text') or '')[:32000] + '\n' + (body.get('html') or '')[:32000]
    if not pattern.search(text):
        return False
    case['seen'] = (seen + [key])[-40:]
    case['notice_at'] = header['received_at'].isoformat()
    return True


def incoming(header, body):
    """Bring forward one passive GET, never disturb an in-flight verification."""
    if not supplier_mail(header):
        return
    with prep.connect() as c, c.cursor() as cur:
        from prodigi_status_sync import budget
        budget(cur)
        cur.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value ? 'support_ticket' AND value->>'status'='Needs review'
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            AND (value#>>'{submission,lease_until}')::timestamptz < now()
            ORDER BY updated_at DESC LIMIT 20 FOR UPDATE SKIP LOCKED""")
        matches = []
        for row in cur.fetchall():
            value = row['value']
            if (pending(value) and bound(value) and row['key'] == prep.PREFIX+str(value['allocation_id'])
                    and record(value['support_ticket'], header, lambda: body)):
                matches.append(value)
        if len(matches) == 1:
            value = matches[0]
            value['supplier_sync']['next_at'] = prep.now()
            prep.save(cur, value)


def scan(case, mailbox):
    """Search from enrolment, including mail delivered during downtime. Never mark it read."""
    since = datetime.fromisoformat(case['since'])
    rows = mailbox.list_headers(limit=20, folder='INBOX', query=str(case['number']), field='TEXT',
                                filters={'sender':'prodigi.com'}, since=since.date().isoformat(),
                                previews=False)['messages']
    for h in sorted(rows, key=lambda row: int(row['uid'])):
        if supplier_mail(h):
            record(case, h, lambda: mailbox.read_message(h, load_inline_images=False))


def mailbox_update(value):
    """Bounded to enrolled cases on the existing leased status cycle, even with Edge closed."""
    if not pending(value) or not bound(value):
        return None
    case = deepcopy(value['support_ticket'])
    try:
        import inbox_companion as inbox
        import os_accounts
        from support_email_provider import ImapProvider, load_configuration
        config = inbox.read(inbox.SETTING) if inbox.available() else {}
        actor = os_accounts.DEFAULT_STORE.get_user(config['actor']) if config.get('enabled') else None
        if not actor or not os_accounts.can_access_page(actor, 'Email'):
            case['mail'] = 'disabled'
        else:
            scan(case, ImapProvider(load_configuration(), background=True))
            case['mail'] = 'checked'
            case['checked_at'] = prep.now()
    except Exception:
        # Mailbox availability never changes the order or authorises a write.
        case['mail'] = 'delayed'
    return case


def notice(case):
    if case.get('mail') in ('disabled', 'delayed'):
        return 'Ticket inbox check ' + case['mail'] + '. Supplier checks continue.'
    if case.get('notice_at'):
        return 'Prodigi ticket update received. Checking the existing order only.'
    return 'Waiting for a Prodigi ticket update or verified production.'


def unique_production(value, order):
    """Require exactly one matching supplier record before leaving an existing hold."""
    from prodigi_order_group import manifest
    if (not bound(value) or value.get('merge_pending') or value.get('hidden')
            or value.get('certificate_url') or value.get('supplier_artwork_recovery')
            or value['dashboard_qa'].get('verified') is not True
            or value['fingerprint'] != prep.digest(value['snapshot'])
            or value['submission'].get('billing_checkpoint', {}).get('state') == 'review'
            or len(order.get('items') or []) != 1 or order.get('issues')):
        return False
    case = value['support_ticket']
    prep.validate_order_identity(order, value['snapshot'], value['order_id'], value['item_id'])
    if manifest(order) != manifest(value['dashboard_qa']['before']):
        return False
    matches = prep.Client().find(case['reference'])
    return (len(matches) == 1 and str(matches[0].get('id')) == case['order_id']
            and str(matches[0].get('merchantReference')) == case['reference']
            and matches[0].get('status') == order['status'] and not matches[0].get('issues'))


def fence_intact(cur, value):
    """Check the original spent permit and any customer stop in the final save transaction."""
    case = value['support_ticket']
    cur.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',
                ('prodigi_submit_order:' + case['order_id'],))
    fence = (cur.fetchone() or {}).get('value') or {}
    if fence.get('retry') or not all(fence.get(k) == case[k] for k in ('claim_id','attempted_at','allocation_id')):
        return False
    identity = str(value['snapshot']['identity']['order_id']).rsplit('/',1)[-1]
    cur.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE', ('inbox_companion_order:' + identity,))
    return not ((cur.fetchone() or {}).get('value') or {}).get('blocking')


def advance(value, order):
    """Only stage certificate work. This adapter has no submit, resume or payment method."""
    import prodigi_submission as submission
    from prodigi_print_transport import verify_item

    class Readback:
        def order(self, order_id):
            if str(order_id) != str(order['id']):
                raise ValueError('Unexpected supplier record.')
            return order

    value['message'] = 'Checking the existing supplier order. Production or billing needs verification. Do not resubmit.'
    if not unique_production(value, order):
        return
    verify_item(value, value['snapshot'], order['items'][0])
    candidate = deepcopy(value)
    submission.run(candidate, Readback(), prep.resolve, lambda _: None, may_post=False, certificate=None)
    if (candidate['status'] != 'Certificate pending' or not candidate['submission'].get('finalised')
            or candidate['submission'].get('confirmed') is not True):
        return
    candidate['supplier_sync']['artwork_issue'].update(active=False, resolved_at=prep.now())
    candidate['support_ticket']['verified_at'] = prep.now()
    value.update(candidate)
