"""Shopify boundary for SEO Companion. New posts publish on creation. Older jobs keep their draft intent."""
import html
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import shopify_sync as shop
from seo_sales_blog import Review, photo
from seo_sales_links import linked_body
from seo_sales_metadata import handle_choices, journal_tags, search_description

BLOG = 'gid://shopify/Blog/94725800243'
SHOP = 'sportscave-nb.myshopify.com'
CHECK = """query BlogAccess {
  shop { myshopifyDomain }
  currentAppInstallation { accessScopes {handle} }

}"""
EDITION = """query Edition($handle:String!){
  productByIdentifier(identifier:{handle:$handle}){
    id title handle status onlineStoreUrl productType tags
    editionMetafields:metafields(first:30,namespace:"sports_cave"){nodes{key value}}
    collections(%s){nodes{title handle}}
    variants(first:100){nodes{id price availableForSale selectedOptions{name value}}}
  }
}"""
PRODUCT = EDITION % 'first:10'
# Only check Online Store publication during final linking, leaving creative inputs unchanged.
LINK_PRODUCT = EDITION % 'first:50, query:"published_status:published"'
COLLECTION = """query Editions($handle:String!){
  collectionByIdentifier(identifier:{handle:$handle}){products(first:15){nodes{id title handle status onlineStoreUrl}}}
}"""
FILE = """query Hero($query:String!){
 files(first:3,query:$query){nodes{... on MediaImage{id fileStatus image{url}}}}
}"""
READY = """query Ready($id:ID!){node(id:$id){... on MediaImage{id fileStatus image{url}}}}"""
ARTICLE = """id handle isPublished publishedAt blog{id} templateSuffix
 receipt:metafield(namespace:"sc_companion",key:"job"){value}
 product:metafield(namespace:"sc_companion",key:"edition"){value}"""
FIND = 'query JournalArticle($q:String!){articles(first:10,query:$q){nodes{' + ARTICLE + '}}}'
CREATE = """mutation SaveJournalArticle($article:ArticleCreateInput!){
 articleCreate(article:$article){article{""" + ARTICLE + """} userErrors{field message}}
}"""
ORIGINAL = """query ExistingJournalArticle($id:ID!){
 article(id:$id){""" + ARTICLE + """
   updatedAt title body summary tags image{url altText}
   seoTitle:metafield(namespace:"global",key:"title_tag"){value}
   description:metafield(namespace:"global",key:"description_tag"){value}
 }
}"""
UPDATE = """mutation RefreshJournalArticle($id:ID!,$article:ArticleUpdateInput!){
 articleUpdate(id:$id,article:$article){article{""" + ARTICLE + """} userErrors{field message}}
}"""


def gql(document, **variables):
    return shop.graphql_request(document, variables, timeout=18)[0]


def check():
    data = gql(CHECK)
    if data['shop']['myshopifyDomain'] != SHOP:
        raise Review('Check the Shopify connection to Sports Cave News.')
    scopes = {s['handle'] for s in data['currentAppInstallation']['accessScopes']}
    if not scopes.intersection({'write_content', 'write_online_store_pages'}) or 'write_files' not in scopes:
        raise Review('Shopify needs write_content and write_files to publish blog posts.')
    blog = gql('query News($id:ID!){blog(id:$id){id handle}}', id=BLOG).get('blog')
    if not blog or blog['handle'] != 'news':
        raise Review('Check Shopify News blog access.')


def edition_open(product):
    """Shopify variants can stay orderable after the numbered run is closed."""
    from crm_catalogue import UNAVAILABLE_EDITIONS
    fields = {m['key']: str(m.get('value', '')).strip().lower()
              for m in (product.get('editionMetafields') or {}).get('nodes', [])}
    if (fields.get('edition_enabled') != 'true' or fields.get('is_sold_out', 'false') != 'false'
            or fields.get('edition_status', '') in UNAVAILABLE_EDITIONS | {'inactive', 'disabled'}):
        return False
    try:
        total = int(fields['edition_total'])
        number = int(fields['edition_next_number'])
        # The storefront also closes the purchase controls above number 100.
        return (1 <= number <= min(total, 100)
                and int(fields.get('next_edition_number', number)) == number
                and all(0 < int(fields[k]) <= total for k in ('edition_remaining', 'remaining_count') if k in fields)
                and all(0 <= int(fields[k]) < total for k in ('edition_sold_count', 'sold_count') if k in fields))
    except (ValueError, KeyError):
        return False


class ClosedEdition(Review):
    pass


def listing(handle, *, links=False, promotion=True):
    p = gql(LINK_PRODUCT if links else PRODUCT, handle=handle).get('productByIdentifier') or {}
    if (p.get('status') != 'ACTIVE' or p.get('handle') != handle or not p.get('onlineStoreUrl')
            or urlsplit(p['onlineStoreUrl']).path.rstrip('/') != '/products/' + handle):
        return None
    if promotion and not edition_open(p):
        raise ClosedEdition('Edition closed or availability unverified. Check Edition Ops or choose another product.')
    for v in p['variants']['nodes']:
        options = {o['name'].lower(): o['value'] for o in v['selectedOptions']}
        if (v['availableForSale'] and float(v['price']) > 0 and options.get('size')
                and 'black' in options.get('frame', '').lower()):
            return p
    return None


def featured_product(job):
    """Resolve only the active edition bound to the verified Journal receipt."""
    handle = job.get('product_handle', '')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', handle):
        raise Review('Check the featured product handle.')
    product = listing(handle)
    if not product or product['id'] != job['gid'] or product['handle'] != handle:
        raise Review('The featured product is no longer available.')
    return product


def product_url(product):
    from seo_companion_audit import ORIGIN
    return ORIGIN + '/products/' + product['handle']


def check_journal_destination(doc):
    """Recheck the live edition even for a previously saved or scheduled draft."""
    if not doc.get('campaign_key', '').startswith('sc_journal_product_'):
        return
    from seo_companion_audit import ORIGIN
    url = doc.get('content', {}).get('cta_url') or ''
    match = re.fullmatch(re.escape(ORIGIN) + r'/products/([a-z0-9][a-z0-9_-]*)', url)
    if not match or not listing(match[1]):
        raise ClosedEdition('Journal edition unavailable. Check the product before delivery.')


def select(idea, *, promotion=True):
    from ads_product_catalog import verify_live_black_frame_variant
    from seo_blog_ideas import TARGET
    if not TARGET.fullmatch(idea['target_url']):
        raise Review('Select a verified Sports Cave product or collection.')
    kind, handle = urlsplit(idea['target_url']).path.strip('/').split('/')
    candidates = [handle]
    if kind == 'collections':
        group = gql(COLLECTION, handle=handle).get('collectionByIdentifier')
        if not group:
            raise Review('The linked collection could not be found.')
        terms = set(re.findall(r'\w{4,}', (idea['title'] + ' ' + idea['question']).casefold()))
        rows = [p for p in group['products']['nodes'] if p['status'] == 'ACTIVE' and p['onlineStoreUrl']]
        rows.sort(key=lambda p: -len(terms.intersection(re.findall(r'\w+', p['title'].casefold()))))
        candidates = [p['handle'] for p in rows[:4]]
    for handle in candidates:
        try:
            p = listing(handle, promotion=promotion)
        except ClosedEdition:
            if kind == 'products':
                raise
            continue
        if not p:
            continue
        try:
            ref = verify_live_black_frame_variant(p['id'], handle)
        except ValueError:
            continue
        if ref.get('original_black_image_url'):
            return p, ref['original_black_image_url']
    raise Review('No available edition with frame, size and a verified Black-frame photo was found.')


def upload(job, raw):
    encoded = photo(raw, hero=True)
    name = 'sc-journal-' + job['id'] + '.webp'
    prior = gql(FILE, query='filename:' + name)['files']['nodes']
    if prior:
        if len(prior) != 1 or not prior[0].get('id'):
            raise Review('Ambiguous Shopify file receipt. Review Files before retrying.')
        return prior[0]['id']
    target = gql(shop.STAGED_UPLOADS_CREATE_MUTATION, input=[dict(resource='IMAGE', filename=name,
                 mimeType='image/webp', httpMethod='POST')])['stagedUploadsCreate']
    if target['userErrors'] or not target['stagedTargets']:
        raise Review('Shopify declined the image upload. Check Files access.')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(encoded)
        resource = shop.upload_to_staged_target(target['stagedTargets'][0], path, 'image/webp')
    result = gql(shop.FILE_CREATE_MUTATION, files=[dict(originalSource=resource['resource_url'],
                 contentType='IMAGE', filename=name, alt=job['copy']['alt'],
                 duplicateResolutionMode='RAISE_ERROR')])['fileCreate']
    if result['userErrors'] or not result['files']:
        raise Review('Shopify could not save the hero. Retry to reconcile the file receipt.')
    return result['files'][0]['id']


def article_input(job, url, product):
    c = job['copy']
    description = search_description(c, product) if job.get('publish') is True else c['description']
    fields = [('global', 'title_tag', c['seo_title'], 'single_line_text_field'),
              ('global', 'description_tag', description, 'single_line_text_field'),
              ('sc_companion', 'job', job['id'], 'single_line_text_field'),
              ('sc_companion', 'edition', job['gid'], 'product_reference')]
    if job.get('publish') is True:
        body = linked_body(c['story'], product)
        tags = journal_tags(c['tags'], product)
    else:
        body = ''.join('<p>' + html.escape(p) + '</p>' for p in c['story'])
        tags = c['tags']
    return dict(blogId=BLOG, handle=job['handle'], title=c['headline'], isPublished=job.get('publish') is True,
                author={'name': 'Sports Cave Editorial Team'}, templateSuffix='sc-edition',
                body=body, summary=html.escape(c['description']), tags=tags,
                image=dict(url=url, altText=c['alt']),
                metafields=[dict(namespace=ns, key=k, value=v, type=t) for ns,k,v,t in fields])


def verify(job, row):
    live = job.get('publish') is True
    if (not row or row.get('isPublished') is not live or bool(row.get('publishedAt')) != live
            or row['blog']['id'] != BLOG or row['handle'] != job['handle']
            or (job.get('refresh') and row['id'] != job['refresh']['article_id'])
            or row['templateSuffix'] != 'sc-edition'
            or (row.get('receipt') or {}).get('value') != job['id']
            or (row.get('product') or {}).get('value') != job['gid']
            or not re.fullmatch(r'gid://shopify/Article/\d+', row.get('id',''))):
        raise Review('Shopify did not confirm the expected article and visibility for this idea. Check News.')
    return 'https://admin.shopify.com/store/sportscave-nb/articles/' + row['id'].split('/')[-1]


def check_original(job):
    target = job['refresh']
    row = gql(ORIGINAL, id=target['article_id']).get('article')
    if (not row or row['id'] != target['article_id'] or row['blog']['id'] != BLOG
            or row['handle'] != target['handle'] or row['handle'] != job['handle']
            or not row['isPublished'] or not job.get('publish')):
        raise Review('Journal post moved or is no longer live. Check the original in Shopify.')
    if (row.get('receipt') or {}).get('value') == job['id'] and job.get('reserved'):
        return row
    if (row['updatedAt'] != target['updated_at'] or row['templateSuffix'] not in ('', None, 'article')
            or row.get('receipt') or row.get('product')):
        raise Review('The original post changed since matching. No content was overwritten.')
    return row


def existing_post(job):
    for handle in handle_choices(job):
        existing = gql(FIND, q='blog_id:' + BLOG.split('/')[-1] + ' handle:' + handle)['articles']['nodes']
        match = next((a for a in existing if a['handle'] == handle and a['blog']['id'] == BLOG), None)
        if not match:
            job['handle'] = handle
            break
        if (match.get('receipt') or {}).get('value') == job['id']:
            job['handle'] = handle
            return verify(job, match)
    else:
        raise Review('The Journal URL is already in use. Check the existing article in News.')


def repair_target(job):
    target = job['repair']
    row = gql(ORIGINAL, id=target['article_id']).get('article')
    # Preserve the original publication receipt and linked edition.
    verify(dict(job, id=target['receipt'], refresh=target), row)
    image = (row.get('image') or {}).get('url', '')
    if job.get('reserved'):
        if '/sc-journal-' + job['id'] + '.webp' not in image:
            raise Review('Awaiting confirmation of the replacement photo. Check receipt again.')
    elif row['updatedAt'] != target['updated'] or '/sc-journal-' + target['receipt'] + '.webp' not in image:
        raise Review('The published post changed. No photo was replaced.')
    return row


def save(job, reserve):
    # A durable pre-send fence survives an uncertain response, process death and delayed search indexing.
    refresh = job.get('refresh')
    if job.get('repair'):
        if job.get('reserved'):
            repair_target(job)
            return job['original_url']
    elif refresh:
        if refresh['product_id'] != job['gid'] or refresh['product_handle'] != job['product_handle']:
            raise Review('The Journal product match has changed.')
        if job.get('reserved'):
            return verify(job, check_original(job))
    else:
        existing = existing_post(job)
        if existing:
            return existing
    if job.get('reserved'):
        raise Review('Awaiting Shopify confirmation. Retry checks the receipt only, never submits twice.')
    media = gql(READY, id=job['file']).get('node') or {}
    if media.get('fileStatus') in ('UPLOADED', 'PROCESSING'):
        return None
    url = (media.get('image') or {}).get('url')
    if media.get('fileStatus') != 'READY' or not url:
        raise Review('Shopify has not confirmed the hero image. Review Files.')
    p = listing(job['product_handle'], links=job.get('publish') is True,
                promotion=not (refresh or job.get('repair')))
    if not p or p['id'] != job['gid']:
        raise Review('Edition availability changed. Check the linked product.')
    if job.get('repair'):
        original = repair_target(job)
        reserve(original)
        image = dict(url=url, altText=original['image']['altText'])
        result = gql(UPDATE, id=original['id'], article=dict(image=image))['articleUpdate']
        if result['userErrors'] and not result.get('article'):
            job['reserved'] = False
            raise Review('Shopify declined the replacement photo.')
        repair_target(job)
        return job['original_url']
    payload = article_input(job, url, p)
    if refresh:
        original = check_original(job)
        # No handle, blog, author or publication fields. The live article stays at the same URL.
        changes = {k: payload[k] for k in ('title', 'body', 'summary', 'templateSuffix', 'tags', 'image', 'metafields')}
        changes['tags'] = list(dict.fromkeys(original['tags'] + changes['tags']))
        reserve(original)
        result = gql(UPDATE, id=original['id'], article=changes)['articleUpdate']
    else:
        if job.get('daily_date'):
            from seo_daily_journal import check_before_publish
            check_before_publish(job)
        reserve()
        result = gql(CREATE, article=payload)['articleCreate']
    if result['userErrors'] and not result.get('article'):
        job['reserved'] = False
        field = '.'.join(result['userErrors'][0].get('field') or ['article'])
        raise Review('Shopify rejected the article field ' + field + '. Check blog permissions and metadata.')
    return verify(job, result.get('article'))
