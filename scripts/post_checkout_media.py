"""Build a Post Checkout draft from the existing incentive-free Trustpilot email. No I/O."""
from copy import deepcopy
from html import escape
import uuid

from crm_automation_definition import draft_email, validate
from crm_collector_images import ACCOUNT
from crm_middle_sections import commit_middle
from reviews_submission import TRUSTPILOT_URL, review_destination

DAY = 86400


def prepare(flow):
    result = deepcopy(validate(flow, draft=True))
    emails = result['emails']
    if (result['trigger'] != 'post_purchase' or not result.get('lifecycle_version')
            or len(emails) != 5 or result.get('review_request')):
        raise ValueError('Expected the five-step Post Checkout draft.')
    first = emails[1]
    request = first.get('review_request', {})
    if (request.get('product_index') != 0 or first['delay_seconds'] != 14 * DAY
            or not first.get('enabled', True)
            or review_destination(first['document'], request) != TRUSTPILOT_URL):
        raise ValueError('Check the first Trustpilot request and timing.')

    # Start clean. Only the shared header and compliance footer carry over.
    step = draft_email(result, source=first)
    step.update(name='Share a photo or video', delay_seconds=16 * DAY, pos_delay_seconds=9 * DAY)
    doc = step['document']
    doc.update(content_mode='HTML', objective='Engagement', smart_hours=24,
               notes='My Collection verifies the purchase. Reward eligibility requires approved media.')
    if 'html_sections' in first['document']:
        doc['html_sections'] = deepcopy(first['document']['html_sections'])
    title = 'Show us your setup'
    intro = ('Sign in to My Collection, choose your edition and add a photo or short video '
             'to your product review.')
    body = ('Eligible buyers get 30% off their next order once we approve the photo or video. '
            'Any star rating qualifies. You don’t need to leave feedback on Trustpilot.')
    terms = 'One code per order. Single use. Valid for 30 days. Cannot be combined with other discounts.'
    label = 'Open My Collection'
    doc['content'].update(subject='How does your edition look at home?',
                          preheader='Eligible buyers get 30% off after photo or video approval.',
                          headline=title, intro=intro, body=body, ps=terms, cta_label=label, cta_url=ACCOUNT)
    html = f"""<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto">
<tr><td align="center" style="background:#fff;color:#202020;padding:32px 24px;font:16px/24px Arial,sans-serif">
<h1 style="font:normal 32px/38px Georgia,serif;margin:0 0 16px">{title}</h1>
<p style="margin:0 0 16px">{intro}</p>
<p style="margin:0 0 22px">{body}</p>
<a href="{escape(ACCOUNT, quote=True)}" style="display:inline-block;background:#151515;color:#fff;padding:14px 26px;border-radius:5px;text-decoration:none;font-weight:bold">{label}</a>
<p style="margin:22px 0 0;font-size:14px;line-height:21px;color:#555">{terms}</p>
</td></tr></table>"""
    commit_middle(doc, [dict(id=str(uuid.uuid4()), type='html', visible=True, html_number=1, html=html)])
    emails.insert(2, step)
    return validate(result, draft=True)
