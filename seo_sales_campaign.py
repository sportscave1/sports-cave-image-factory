"""Build the standard Email OS document from a verified Journal publication."""
from html import escape, unescape
from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

import requests

from crm_buyer_segments import definitions, snapshot_key
from crm_campaign_content import new_document
from crm_campaign_markets import audience
from crm_collector_sports import classifications, definition_sport, specific
from seo_companion_audit import ORIGIN
from seo_sales_blog import Review
import seo_sales_shopify as articles


class Pending(Exception):
    """The public storefront has not caught up with the Shopify receipt yet."""


class Storefront(HTMLParser):
    def __init__(self, url, filename):
        super().__init__()
        self.url, self.filename = url, filename
        self.canonical = self.hero = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'link' and fields.get('rel') == 'canonical':
            self.canonical = fields.get('href') == self.url
        if tag == 'img' and any(self.filename in (fields.get(k) or '') for k in ('src', 'srcset')):
            self.hero = True


def live_post(job):
    article_id = 'gid://shopify/Article/' + job['url'].rsplit('/', 1)[-1]
    row = articles.gql(articles.ORIGINAL, id=article_id).get('article')
    url, image = verify_storefront(job, row)
    # Use the final Shopify-hosted artwork (including Photoshop recoveries).
    params = [(k, v) for k, v in parse_qsl(image.query) if k == 'v']
    hero = image._replace(query=urlencode(params + [('width', '1000'), ('format', 'jpg')]), fragment='').geturl()
    asset = requests.get(hero, timeout=15, allow_redirects=False, headers={'Accept':'image/jpeg'})
    if asset.status_code != 200 or not asset.content.startswith(b'\xff\xd8\xff'):
        raise Pending()
    return url, hero


def verify_storefront(job, row):
    article_id = 'gid://shopify/Article/' + job['url'].rsplit('/', 1)[-1]
    if not row or articles.verify(job, row) != job['url'] or row['id'] != article_id:
        raise Review('Check the published article and linked edition.')
    copy = job['copy']
    story = [unescape(re.sub('<[^>]*>', '', p)) for p in re.findall(r'<p>(.*?)</p>', row['body'], re.S)]
    if row['title'] != copy['headline'] or story != copy['story']:
        raise Review('The published story changed. Check the article before sending.')
    image = urlsplit((row.get('image') or {}).get('url', ''))
    filename = 'sc-journal-' + job['id'] + '.webp'
    if not image.path:
        raise Pending()
    if (image.scheme != 'https' or image.netloc != 'cdn.shopify.com'
            or not image.path.endswith('/articles/' + filename)):
        raise Review('Check the live article image before sending.')
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', row['handle']):
        raise Review('Check the public article URL.')
    url = ORIGIN + '/blogs/news/' + row['handle']
    page = requests.get(url, timeout=15, allow_redirects=False)
    proof = Storefront(url, filename)
    proof.feed(page.text)
    if page.status_code != 200 or not proof.canonical or not proof.hero:
        raise Pending()
    return url, image


def segment(shop, store, job, *, product=None):
    if product is None:
        product = articles.featured_product(job)
    sports = specific(classifications(product))
    if len(sports) != 1:
        raise Review('Check the product’s sport tags. A single sport is required.')
    sport = sports.pop()
    name = ('Combat Sports' if sport == 'Combat' else sport) + ' Buyers'
    matches = [s for s in definitions(shop).values() if s['name'] == name]
    if len(matches) != 1 or definition_sport(matches[0]) != sport:
        raise Review('Check the matching Shopify buyer segment. No wider audience was selected.')
    identity = matches[0]['id']
    # Respect Email OS's saved segment ID even when someone reuses its old name.
    binding = store.q("""SELECT value->'bindings'->>%s::text AS id FROM crm_runtime_state
                         WHERE key=%s""", (name, snapshot_key(shop)), True)
    if binding and binding['id'] and binding['id'] != identity:
        raise Review('The saved buyer segment changed. Check Email OS.')
    return name, identity


def delivery_details(shop, store, job):
    article, hero = live_post(job)
    product = articles.featured_product(job)
    name, sid = segment(shop, store, job, product=product)
    target = articles.product_url(product) if job.get('product_destination') else article
    return target, hero, name, sid


def document(job, url, hero, name, segment_id, namespace):
    copy = job['copy']
    title, alt = copy['headline'], copy['alt']
    subject = copy.get('email_subject', title)
    preview = copy.get('email_preview', copy['description'])
    if any('{{' in text or '}}' in text for text in (title, alt, subject, preview, *copy['story'])):
        raise Review('Check the Journal text for email template placeholders.')
    # In-flight jobs must reproduce their original document on a review retry.
    if job.get('product_destination'):
        background, body, heading, accent, button = ('#ffffff', '#000000', '#000000', '#000000', '#ffffff')
        button_style = 'border:1px solid #000000;'
        button_text = '#000000'
    else:
        background, body, heading, accent, button = ('#101012', '#efece4', '#fffaf0', '#e5ba60', '#e5ba60')
        button_style = ''
        button_text = '#101012'
    paragraphs = ''.join(
        f'<p style="margin:0 0 16px;font-family:Georgia,serif;font-size:18px;line-height:28px;color:{body}">{escape(p)}</p>'
        for p in copy['story'])
    cta = 'Claim your edition'
    markup = f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{background}">
<tr><td><a href="{escape(url)}"><img src="{escape(hero)}" width="600" alt="{escape(alt)}"
 style="display:block;width:100%;height:auto;border:0"></a></td></tr>
<tr><td style="padding:26px 24px 32px">
<p style="margin:0 0 12px;color:{accent};font-family:Arial,sans-serif;font-size:12px;font-weight:bold;letter-spacing:2px">SPORTS CAVE JOURNAL</p>
<h1 style="margin:0 0 18px;font-family:Arial,sans-serif;font-size:28px;line-height:34px;color:{heading}">{escape(title)}</h1>
{paragraphs}
<table role="presentation" cellspacing="0" cellpadding="0"><tr><td bgcolor="{button}" style="{button_style}border-radius:5px">
<a href="{escape(url)}" style="display:inline-block;padding:15px 24px;font-family:Arial,sans-serif;font-size:16px;font-weight:bold;color:{button_text};text-decoration:none">{cta}</a>
</td></tr></table></td></tr></table>'''
    doc = new_document()
    if job.get('journal_text_version') == 1 and job.get('product_destination'):
        doc['journal_text_version'] = 1
        # Keep the product identifiable when the email client blocks images.
        markup = markup.replace('style="display:block;width:100%;height:auto;border:0"',
                                'style="display:block;width:100%;height:auto;border:0;color:#000000;'
                                'font-family:Arial,sans-serif;font-size:16px;line-height:24px"')
    prefix = 'sc_journal_product_' if job.get('product_destination') else 'sc_journal_'
    doc.update(type='Collector Newsletter', objective='Purchase', campaign_key=prefix+job['id'],
               market='Global', market_audience=True, audience=audience('Global'),
               shopify_segment_ids=[segment_id], shopify_segment_store=namespace,
               tags=['Journal', name], send_timing={'mode': 'now'}, content_mode='HTML',
               custom_html=markup, middle_sections=[dict(id='journal', type='html', html_number=1,
                                                         visible=True, html=markup, name='Journal story')])
    doc['content'].update(subject=subject, headline=title, preheader=preview,
                          body='\n\n'.join(copy['story']), hero_url=hero, hero_alt=alt,
                          cta_label=cta, cta_url=url)
    return doc
