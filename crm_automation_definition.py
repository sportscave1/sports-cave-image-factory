"""Native automation definitions around the shared email document contract."""
from copy import deepcopy
import json
import uuid
from crm_campaign_content import new_document, validate_document

FORMAT = 'automation_flow_v1'
# Only sources already supported by the signed event / Shopify read pipeline.
TRIGGERS = {
    'welcome': ('Welcome series', 'Customer subscribes to email', 'customers_email_marketing_consent/update'),
    'post_purchase': ('Post-purchase', 'Order paid', 'orders/paid'),
    'abandoned': ('Abandoned checkout', 'Checkout abandoned', 'checkouts/create + checkouts/update'),
    'fulfilled': ('Fulfilment follow-up', 'Order fulfilled', 'orders/fulfilled'),
    'win_back': ('Win Back', 'Customer inactive', 'Shopify customer / last order polling'),
}
MARKETS = ('Any', 'AU', 'NZ', 'US', 'UK', 'CA')
RULE_FIELDS={'market':'Market','customer_country':'Customer country','checkout_country':'Checkout country','product_purchased':'Product purchased','order_value':'Order value'}


def email_step(document=None, delay_seconds=0):
    return {'step_id': str(uuid.uuid4()), 'delay_seconds': delay_seconds,
            'document': deepcopy(document or new_document())}


LIFECYCLE_ANCHORS = {
    'welcome': ('subscription',),
    'post_purchase': ('payment', 'delivery', 'fulfilment'),
    'win_back': ('last_purchase',),
}


def pos_delay(step):
    """Native product slots have fixed POS timing independent of online edits."""
    request = step.get('review_request')
    if request and 'product_index' in request:
        return (7 + 5 * request['product_index']) * 86400
    return step.get('pos_delay_seconds')


def draft_email(flow, *, source=None, duplicate=False):
    """Build a new step without inheriting product identity or invitation links."""
    previous = source or (flow['emails'][-1] if flow['emails'] else {})
    lifecycle = flow.get('lifecycle_version')
    delay = previous.get('delay_seconds', 86400) if lifecycle or source else 86400
    doc = None
    if duplicate and previous and not previous.get('review_request'):
        # Invitations may also live in custom HTML, banners or compatibility mirrors.
        encoded = json.dumps(previous['document']).lower()
        if not any(marker in encoded for marker in ('trustpilot.com', 'sc_review_', '/reviews/request/')):
            doc = previous['document']
    step = email_step(doc, delay)
    if duplicate and 'enabled' in previous:
        step['enabled'] = previous['enabled']
    if doc is not None:
        step['name'] = (previous.get('name') or 'Email')[:145] + ' copy'
    if lifecycle:
        step['anchor'] = previous.get('anchor', LIFECYCLE_ANCHORS[flow['trigger']][0])
        if flow['trigger'] == 'post_purchase':
            step['requires_fulfilment'] = previous.get('requires_fulfilment', False)
            pos = pos_delay(previous)
            if pos is not None:
                step['pos_delay_seconds'] = pos
    return step


def new_flow(trigger='welcome'):
    if trigger not in TRIGGERS: raise ValueError('Choose a supported trigger.')
    return {'trigger': trigger, 'rules': [], 'reentry_days': 0, 'emails': [email_step()], 'timing_version': 2}


def validate(flow, *, draft=False):
    if not isinstance(flow, dict) or set(flow)-{'trigger','rules','reentry_days','emails','abandonment_seconds','review_request','timing_version','inactive_days','exit_on_purchase','lifecycle_version','fulfilment_fallback_days'} or not {'trigger','rules','reentry_days','emails'}.issubset(flow):
        raise ValueError('Invalid automation definition.')
    if 'lifecycle_version' in flow:
        if flow['lifecycle_version'] != 1 or flow.get('trigger') not in ('welcome','post_purchase','win_back'):
            raise ValueError('Invalid lifecycle definition.')
        fallback=flow.get('fulfilment_fallback_days')
        if fallback is not None and (type(fallback) is not int or not 14<=fallback<=90):
            raise ValueError('Fulfilment fallback must be disabled or 14–90 days.')
    if flow.get('timing_version',1) not in (1,2) or (flow.get('timing_version')==2 and 'abandonment_seconds' in flow):
        raise ValueError('Use the single Delay setting for this flow.')
    if 'review_request' in flow:
        from reviews_journey import validate_request
        validate_request(flow['review_request'],flow['trigger'])
    if type(flow.get('abandonment_seconds',3600)) is not int or not 60<=flow.get('abandonment_seconds',3600)<=7*86400:
        raise ValueError('Abandonment qualification must be between one minute and seven days.')
    if flow['trigger'] not in TRIGGERS: raise ValueError('Choose a supported trigger.')
    if type(flow.get('inactive_days',180)) is not int or not 1<=flow.get('inactive_days',180)<=3650:raise ValueError('Inactivity must be 1–3650 days.')
    if type(flow.get('exit_on_purchase',True)) is not bool:raise ValueError('Invalid purchase exit.')
    if flow['trigger'] in ('abandoned','win_back') and not flow.get('exit_on_purchase',True):raise ValueError('Recovery flows must exit on purchase.')
    if type(flow['reentry_days']) is not int or flow['reentry_days'] not in (0,7,30,90):
        raise ValueError('Choose once ever or a 7, 30 or 90 day re-entry cooldown.')
    if not isinstance(flow['rules'], list) or len(flow['rules']) > 12:
        raise ValueError('Use at most twelve simple AND rules.')
    for rule in flow['rules']:
        if not isinstance(rule,dict) or set(rule) != {'field','condition','value'} or rule['field'] not in RULE_FIELDS or rule['condition'] != ('at_least' if rule['field']=='order_value' else 'is'):
            raise ValueError('Use a supported exact AND rule.')
        if rule['field']=='market' and rule['value'] not in MARKETS[1:]:raise ValueError('Choose a supported market.')
        if rule['field'] in ('customer_country','checkout_country'):
            import re
            if not isinstance(rule['value'],str) or not re.fullmatch('[A-Z]{2}',rule['value']):raise ValueError('Use an ISO country code.')
        if rule['field']=='checkout_country' and flow['trigger']!='abandoned':raise ValueError('Checkout country requires a checkout trigger.')
        if rule['field'] in ('product_purchased','order_value'):
            import re
            if flow['trigger'] not in ('post_purchase','fulfilled'):raise ValueError('Order rules require a paid/fulfilled order trigger.')
            pattern=r'gid://shopify/Product/\d+' if rule['field']=='product_purchased' else r'[A-Z]{3} [0-9]{1,9}(?:\.[0-9]{1,2})?'
            if not isinstance(rule['value'],str) or not re.fullmatch(pattern,rule['value']):raise ValueError('Use a product GID or currency and amount (for example AUD 100).')
    if not isinstance(flow['emails'],list) or (not draft and not flow['emails']): raise ValueError('Add an email.')
    seen=set()
    for step in flow['emails']:
        if not isinstance(step,dict) or set(step)-{'step_id','delay_seconds','document','name','enabled','anchor','requires_fulfilment','review_request','pos_delay_seconds'} or not {'step_id','delay_seconds','document'}.issubset(step): raise ValueError('Invalid email step.')
        if 'pos_delay_seconds' in step:
            pos = step['pos_delay_seconds']
            if (not step.get('requires_fulfilment') or step.get('anchor') != 'fulfilment'
                    or step.get('review_request') or type(pos) is not int or not 0 <= pos <= 365*86400):
                raise ValueError('POS delays require a verified fulfilment follow-up and a delay of at most one year.')
        if step.get('review_request'):
            from reviews_journey import validate_request
            validate_request(step['review_request'],flow['trigger'])
            if step.get('anchor')!='fulfilment' or not step.get('requires_fulfilment'):raise ValueError('Order review requests must follow verified fulfilment.')
        if 'requires_fulfilment' in step and (not flow.get('lifecycle_version') or flow['trigger']!='post_purchase' or type(step['requires_fulfilment']) is not bool):
            raise ValueError('Fulfilment eligibility requires a Post Purchase lifecycle step.')
        if flow.get('lifecycle_version'):
            allowed=LIFECYCLE_ANCHORS[flow['trigger']]
            if step.get('anchor') not in allowed:raise ValueError('Choose a verified timing event for this flow.')
        elif 'anchor' in step:raise ValueError('Event anchors require a lifecycle flow.')
        if type(step.get('enabled',True)) is not bool:raise ValueError('Invalid email enabled state.')
        if not isinstance(step.get('name',''),str) or len(step.get('name',''))>150:raise ValueError('Email names must be at most 150 characters.')
        try:identity=str(uuid.UUID(step['step_id']))
        except (ValueError,TypeError,AttributeError):raise ValueError('Invalid email step identity.') from None
        if identity in seen: raise ValueError('Duplicate email step identity.')
        seen.add(identity)
        if type(step['delay_seconds']) is not int or not 0 <= step['delay_seconds'] <= 365*86400:
            raise ValueError('Email delay must be between immediately and one year.')
        validate_document(step['document'])
        from crm_recovery_discount import validate as validate_discount
        validate_discount(step['document'],flow['trigger'])
        if not draft:
            from crm_discount_section import validate_presentation
            validate_presentation(step['document'])
        from crm_personalisation import validate as validate_personalisation
        validate_personalisation(step['document'],flow['trigger'],allow_unselected_discount=draft,validate_html=not draft)
    return flow


def qualifies(flow, customer, event_facts=None):
    from crm_campaign_markets import country, COUNTRIES
    from decimal import Decimal,InvalidOperation
    facts=event_facts or {}
    for r in flow['rules']:
        field,value=r['field'],r['value']
        if field in ('market','customer_country'):
            if country(customer)!=(COUNTRIES[value] if field=='market' else value):return False
        elif field=='checkout_country':
            if facts.get(field)!=value:return False
        elif field=='product_purchased':
            if value not in facts.get(field,set()):return False
        elif field=='order_value':
            money=facts.get(field) or {};currency,amount=value.split(' ')
            try:
                measured=Decimal(money.get('amount',''))
                if money.get('currencyCode')!=currency or not measured.is_finite() or measured<Decimal(amount):return False
            except (InvalidOperation,TypeError):return False
        else:return False
    return True


def production_document(doc):
    """Recipient counts are runtime authority, never a bulk audience calculation."""
    from crm_logic import now
    result=deepcopy(doc)
    result.pop('market_audience',None)
    result.pop('send_timing',None)
    result['counts']={'members':1,'eligible':1,'excluded':{},'complete':True,'checked_at':now().isoformat()}
    return result


def status(row):
    cfg=row.get('config') or {}
    return 'ARCHIVED' if cfg.get('archived_at') else row['status']


def native(row):
    return (row.get('config') or {}).get('format') == FORMAT
