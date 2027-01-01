"""Read-only unit index: filter/seek in PostgreSQL before hydrating a page.

The index returns identities and sort keys, never customer/order JSON or QA
snapshots. Listing counts are a separate operation. Existing presenters and
action handlers remain authoritative for every selected unit.
"""
import base64
import hmac
import json
import secrets
import time

PAGE_SIZE = 50
KINDS = ('all', 'attention', 'progress', 'ready', 'complete')
_SECRET = secrets.token_bytes(32)
_SORT = 'stamp, order_id, line_id, unit_index'


class CursorExpired(ValueError):
    """A saved position needs an explicit restart from the latest page."""


def scope(actor, query, kind):
    from orders_feed import allowed
    return [str(actor.get('id') or ''), actor.get('session_version'),
            bool(allowed(actor)), query, kind]


def encode_cursor(context, boundary=None, anchor=None, page=0, before=False):
    value = dict(scope=context, boundary=boundary, anchor=anchor, page=page,
                 before=before, expires=int(time.time()) + 3600)
    data = json.dumps(value, separators=(',', ':'), default=str).encode()
    signature = hmac.digest(_SECRET, data, 'sha256')
    return base64.urlsafe_b64encode(signature + data).decode().rstrip('=')


def decode_cursor(token, context):
    if token is None or token == '':
        return dict(boundary=None, anchor=None, page=0, before=False)
    try:
        if not isinstance(token, str) or len(token) > 2500:
            raise ValueError()
        raw = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))
        signature, data = raw[:32], raw[32:]
        if not hmac.compare_digest(signature, hmac.digest(_SECRET, data, 'sha256')):
            raise ValueError()
        value = json.loads(data)
        if value['scope'] != context or value['expires'] < time.time():
            raise ValueError()
        if type(value['page']) is not int or not 0 <= value['page'] <= 10000:
            raise ValueError()
        for field in ('boundary', 'anchor'):
            key = value[field]
            if key is not None and (not isinstance(key, list) or len(key) != 4):
                raise ValueError()
        return value
    except (ValueError, KeyError, TypeError, UnicodeError):
        raise CursorExpired('This Orders page expired. Refresh the listing.') from None


# All JSON inspected below stays inside PostgreSQL. The status precedence mirrors
# orders_feed.category / orders_prodigi_grid.review, including customer holds,
# repairs, refunds and the explicit internal fulfilment override.
from orders_completed_guard import matching_failure_sql

def manual_production_sql(v):
    """Display-only confirmation for a specific support handoff, never supplier QA."""
    return f"""({v}#>>'{{production_review,manual_status}}'='in_production'
        AND {v}#>>'{{production_review,manual_order_id}}'={v}->>'order_id'
        AND {v}#>>'{{production_review,manual_item_id}}'={v}->>'item_id'
        AND {v}#>>'{{production_review,manual_handoff}}'='Complete'
        AND {v}#>'{{production_review,support_contacted}}'='true'::jsonb
        AND {v}->>'status'='Needs review'
        AND {v}#>'{{submission,confirmed}}'='true'::jsonb
        AND {v}#>>'{{submission,supplier_status}}'='on_hold'
        AND {v}#>'{{supplier_sync,artwork_issue,active}}'='true'::jsonb
        AND {v}#>>'{{supplier_sync,artwork_issue,kind}}'='artwork_download'
        AND {v}#>>'{{submission,artwork_checkpoint,retrieval}}'='failed')"""


_MEMBERSHIP_SQL = r"""
WITH orders AS MATERIALIZED (
 SELECT o.shopify_order_id,o.created_at,o.raw_json,__order_fields__ AS fields FROM shopify_orders o
 WHERE %s='' OR position(lower(%s) in lower(concat_ws(' ',
   o.order_name,o.order_number,o.customer_name,o.customer_email)))>0
 OR EXISTS(SELECT 1 FROM shopify_order_lines l WHERE l.shopify_order_id=o.shopify_order_id
   AND position(lower(%s) in lower(concat_ws(' ',l.product_title,l.variant_title,l.sku,l.shopify_handle)))>0)
 OR EXISTS(SELECT 1 FROM edition_orders e WHERE e.shopify_order_id=o.shopify_order_id
   AND position(lower(%s) in lower(concat_ws(' ',e.product_title,e.variant_title,e.edition_number::text)))>0)
), lines AS (
 SELECT o.shopify_order_id AS order_id,coalesce(l.shopify_line_item_id,'') AS line_id,
   coalesce(o.created_at,'epoch'::timestamptz) AS stamp,
   CASE WHEN coalesce(l.quantity,0)<>0 THEN greatest(l.quantity,1) ELSE
     greatest(coalesce((SELECT CASE WHEN item->>'quantity' ~ '^-?[0-9]{1,9}$'
         THEN (item->>'quantity')::integer ELSE 1 END
       FROM jsonb_array_elements(coalesce(nullif(o.raw_json->'line_items','null'),'[]')) item
       WHERE regexp_replace(coalesce(nullif(item->>'shopify_line_item_id',''),
         nullif(item->>'admin_graphql_api_id',''),item->>'id',''),'^.*/','')=
         regexp_replace(coalesce(l.shopify_line_item_id,''),'^.*/','') LIMIT 1),1),1) END AS quantity,
   l.shopify_product_id AS product_id,o.raw_json AS raw,o.fields,
   coalesce(nullif(o.fields->>'source_name',''),nullif(o.raw_json->>'source_display',''),
     nullif(o.raw_json->>'source_name',''),'') AS source_name
 FROM orders o LEFT JOIN shopify_order_lines l ON l.shopify_order_id=o.shopify_order_id
), lookup_keys AS MATERIALIZED (
 -- Expand each identity once. A numeric ID and its GID often repeat in
 -- the candidate array, so deduplicate per line to preserve ANY semantics.
 SELECT l.order_id,l.line_id,k.lookup_id
 FROM lines l CROSS JOIN LATERAL (
   SELECT DISTINCT unnest(CASE WHEN l.line_id<>'' THEN
     ARRAY[l.line_id,regexp_replace(l.line_id,'^gid://shopify/LineItem/',''),
           'gid://shopify/LineItem/'||regexp_replace(l.line_id,'^gid://shopify/LineItem/','')]
     ELSE ARRAY[l.order_id,regexp_replace(l.order_id,'^gid://shopify/Order/',''),
           'gid://shopify/Order/'||regexp_replace(l.order_id,'^gid://shopify/Order/','')]
     END) AS lookup_id
 ) k
), matched AS (
 SELECT l.order_id,l.line_id,__normal_columns__
 FROM lookup_keys l JOIN edition_orders normal ON normal.shopify_line_item_id=l.lookup_id
 WHERE l.line_id<>''
 UNION ALL
 SELECT l.order_id,l.line_id,__fallback_columns__
 FROM lookup_keys l JOIN edition_orders fallback ON fallback.shopify_order_id=l.lookup_id
 WHERE l.line_id=''
), assignments AS (
 SELECT e.order_id,e.line_id,e.id::text AS aid,e.edition_number,e.edition_total,
   greatest(coalesce(nullif(e.allocation_index,0),row_number() OVER(
     PARTITION BY e.order_id,e.line_id ORDER BY e.allocation_index NULLS LAST,e.edition_number NULLS LAST)),1)::integer AS unit_index,
   __allocation_fields__ AS allocation
 FROM matched e
), manual AS (
 SELECT l.order_id,l.line_id,'manual-edition:'||m.id::text AS aid,m.edition_number,m.edition_total,
   1 AS unit_index,'{}'::jsonb AS allocation
 FROM lines l JOIN manual_order_line_editions m ON
   regexp_replace(m.external_order_id,'^.*/','')=regexp_replace(l.order_id,'^.*/','')
   AND regexp_replace(m.external_line_item_id,'^.*/','')=regexp_replace(l.line_id,'^.*/','')
   AND regexp_replace(m.canonical_product_gid,'^.*/','')=regexp_replace(l.product_id,'^.*/','')
   AND m.source_channel=CASE WHEN lower(l.source_name) LIKE '%%etsy%%' THEN 'etsy'
      WHEN lower(l.source_name) LIKE '%%ebay%%' OR
        replace(replace(lower(l.source_name),'_',' '),'-',' ') ~ '(^|[[:space:]])e[[:space:]]*bay([[:space:]]|$)'
        THEN 'ebay' ELSE 'shopify' END
 WHERE NOT EXISTS(SELECT 1 FROM assignments a WHERE a.order_id=l.order_id AND a.line_id=l.line_id
   AND coalesce((a.allocation->>'allocation_valid')::boolean,true)
   AND a.edition_number BETWEEN 1 AND a.edition_total)
), ordinary AS (
 SELECT a.* FROM assignments a WHERE NOT EXISTS(SELECT 1 FROM manual m
   WHERE m.order_id=a.order_id AND m.line_id=a.line_id)
 UNION ALL SELECT * FROM manual
), candidates AS (
 SELECT a.*,count(*) OVER(PARTITION BY order_id,line_id,unit_index) AS representations
 FROM ordinary a WHERE edition_number>0
), units AS (
 SELECT DISTINCT ON (l.order_id,l.line_id,a.unit_index)
   l.*,a.aid,a.unit_index,a.allocation
 FROM lines l JOIN candidates a USING(order_id,line_id)
 -- Duplicate representations use the presenter's certificate completeness
 -- precedence. Unique units never query certificate content in this index.
 LEFT JOIN LATERAL (
   SELECT to_jsonb(c) AS data FROM certificates c WHERE a.representations>1 AND
     __certificate_identity_match__
   ORDER BY CASE WHEN coalesce(nullif(to_jsonb(c)->>'shopify_file_url',''),nullif(to_jsonb(c)->>'certificate_file_url',''),
       nullif(to_jsonb(c)->>'certificate_pdf_url',''),nullif(to_jsonb(c)->>'local_file_path','')) IS NOT NULL THEN 0 ELSE 1 END,
     nullif(to_jsonb(c)->>'updated_at','')::timestamptz DESC NULLS LAST,
     nullif(to_jsonb(c)->>'generated_at','')::timestamptz DESC NULLS LAST,c.id DESC LIMIT 1
 ) certificate ON true
 CROSS JOIN LATERAL (SELECT
   coalesce(nullif(certificate.data->>'shopify_file_url',''),nullif(certificate.data->>'certificate_file_url',''),
     nullif(certificate.data->>'certificate_pdf_url','')) AS url) asset
 ORDER BY l.order_id,l.line_id,a.unit_index,
   ((coalesce(certificate.data->>'certificate_id','')<>'')::integer
     +2*(asset.url IS NOT NULL)::integer+(coalesce(certificate.data->>'local_file_path','')<>'')::integer
     +(coalesce(certificate.data->>'shopify_pdf_file_id','')<>'')::integer) DESC,
   ((coalesce(certificate.data->>'certificate_preview_r2_key','')<>'')::integer
     +(coalesce(nullif(certificate.data->>'generated_at',''),a.allocation->>'assigned_at','')<>'')::integer
     +(coalesce(a.allocation->>'source','')<>'')::integer) DESC,
   a.edition_number,CASE WHEN a.aid ~ '^[0-9]+$' THEN length(a.aid) ELSE 0 END,a.aid
), unassigned AS (
 SELECT l.*,''::text AS aid,n AS unit_index,'{}'::jsonb AS allocation
 FROM lines l CROSS JOIN LATERAL generate_series(1,l.quantity) n
 WHERE NOT EXISTS(SELECT 1 FROM ordinary a WHERE a.order_id=l.order_id AND a.line_id=l.line_id)
), frame_sources AS MATERIALIZED (
 -- Resolve the small set of saved frame requests before joining order history.
 -- Otherwise a planner can compare every paid line with every certificate.
 SELECT s.value,f.shopify_customer_id AS request_customer,c.shopify_customer_id AS certificate_customer
 FROM app_settings s
 JOIN collector_frame_requests f ON f.request_reference::text=s.value->>'request_reference'
   AND f.status='ordered' AND f.framed_shopify_order_id=s.value->>'shopify_order_id'
   AND f.frame_variant_id=s.value->>'shopify_variant_id'
   AND f.certificate_row_id::text=s.value->>'certificate_row_id'
 JOIN certificates c ON c.id::text=f.certificate_row_id::text
 WHERE s.key LIKE 'certificate_frame_unit:%%'
   AND (SELECT count(*) FROM shopify_orders mirror
     WHERE mirror.shopify_order_id=ANY(ARRAY[s.value->>'shopify_order_id',
       regexp_replace(s.value->>'shopify_order_id','^gid://shopify/Order/',''),
       'gid://shopify/Order/'||regexp_replace(s.value->>'shopify_order_id','^gid://shopify/Order/','')]))=1
   AND regexp_replace(c.shopify_order_id,'^.*/','')=regexp_replace(f.original_shopify_order_id,'^.*/','')
   AND coalesce(c.certificate_id::text,'')=coalesce(f.certificate_id::text,'')
   AND c.edition_number=(s.value->>'edition_number')::integer
   AND coalesce(nullif(nullif(to_jsonb(c)->>'edition_limit','')::integer,0),
     nullif(to_jsonb(c)->>'edition_total','')::integer,0)=(s.value->>'edition_total')::integer
), frame_matches AS MATERIALIZED (
 SELECT l.*,s.value AS frame_data,s.request_customer,s.certificate_customer
 FROM lines l JOIN frame_sources s ON
   regexp_replace(s.value->>'shopify_order_id','^.*/','')=regexp_replace(l.order_id,'^.*/','')
   AND regexp_replace(s.value->>'shopify_line_item_id','^.*/','')=regexp_replace(l.line_id,'^.*/','')
), frame_units AS (
 SELECT l.order_id,l.line_id,l.stamp,l.quantity,l.product_id,l.raw,l.fields,l.source_name,
   l.frame_data->>'id' AS aid,(l.frame_data->>'unit_ordinal')::integer AS unit_index,'{"_frame":true}'::jsonb AS allocation
 FROM frame_matches l
 CROSS JOIN LATERAL (SELECT l.frame_data AS value,l.request_customer,l.certificate_customer) s
 CROSS JOIN LATERAL (
   SELECT count(*) AS n,jsonb_agg(item)->0 AS item FROM jsonb_array_elements(coalesce(l.raw->'line_items','[]')) item
   WHERE regexp_replace(coalesce(item->>'id',item->>'shopify_line_item_id',''),'^.*/','')=regexp_replace(l.line_id,'^.*/','')
 ) paid_line
 CROSS JOIN LATERAL (
   SELECT coalesce(l.raw#>>'{customer,id}',l.raw->>'shopify_customer_id',l.raw->>'customer_id','') AS customer,
     coalesce(paid_line.item->>'variant_id',paid_line.item->>'variant_admin_graphql_api_id',paid_line.item#>>'{variant,id}','') AS variant,
     coalesce(nullif(nullif(paid_line.item->'properties','[]'),'{}'),
       paid_line.item->'custom_attributes','[]') AS properties
 ) identity
 WHERE lower(l.raw->>'financial_status')='paid' AND coalesce(l.raw->>'cancelled_at','')=''
   AND coalesce(nullif(l.raw->'refunds','null'::jsonb),'[]'::jsonb)='[]'::jsonb
   AND NOT coalesce((l.raw->>'refund_pending')::boolean,false)
   AND NOT coalesce((l.raw#>>'{_orders_refund,blocked}')::boolean,false)
   AND paid_line.n=1 AND (paid_line.item->>'quantity')::integer >= (s.value->>'unit_ordinal')::integer
   AND regexp_replace(identity.variant,'^.*/','')=regexp_replace(s.value->>'shopify_variant_id','^.*/','')
   AND (CASE WHEN jsonb_typeof(identity.properties)='object'
     THEN identity.properties->>'_sports_cave_frame_request'
     ELSE (SELECT coalesce(prop->>'value','') FROM jsonb_array_elements(identity.properties) WITH ORDINALITY p(prop,n)
       WHERE trim(coalesce(prop->>'name',prop->>'key',''))='_sports_cave_frame_request' ORDER BY n DESC LIMIT 1)
     END)=s.value->>'request_reference'
   AND regexp_replace(s.request_customer,'^gid://shopify/Customer/','')=regexp_replace(identity.customer,'^gid://shopify/Customer/','')
   AND (coalesce(s.certificate_customer,'')='' OR
     regexp_replace(s.certificate_customer,'^gid://shopify/Customer/','')=regexp_replace(identity.customer,'^gid://shopify/Customer/',''))
), membership AS (
 SELECT u.* FROM (SELECT * FROM units UNION ALL SELECT * FROM unassigned) u
 WHERE NOT EXISTS(SELECT 1 FROM frame_units f WHERE f.order_id=u.order_id AND f.line_id=u.line_id)
 UNION ALL SELECT * FROM frame_units
)"""

_STATUS_SQL = r""", status AS (
 SELECT u.*,coalesce(CASE WHEN failure.value->>'active'='true' THEN failure.value ELSE p.value END,'{}'::jsonb) AS saved,
   (u.raw#>>'{_orders_refund,closed}'='true'
     OR (lower(coalesce(nullif(u.fields->>'financial_status',''),u.raw->>'financial_status'))='refunded'
       AND u.raw->'_orders_refund' IS NULL)
     OR coalesce(nullif(btrim(u.fields->>'cancelled_at'),''),nullif(btrim(u.raw->>'cancelled_at'),''),
       nullif(btrim(u.raw#>>'{_orders_refund,cancelled_at}'),'')) IS NOT NULL) AS closed,
   coalesce(hold.value->>'blocking','false')='true' AND %s AS customer_hold,
   CASE WHEN u.allocation->>'_frame'='true' THEN false
     WHEN u.raw#>>'{_orders_refund,status}' IN ('Refunded','Refund Pending') THEN false
     WHEN lower(replace(coalesce(dispatch.prodigi_status,''),'_',' ')) IN ('complete','completed','fulfilled','fulfilled in shopify') THEN true
     WHEN coalesce(dispatch.prodigi_status,'')<>'' THEN false
     ELSE lower(replace(coalesce(nullif(u.fields->>'sports_cave_fulfilment_status',''),
       nullif(u.raw->>'sports_cave_fulfilment_status',''),nullif(u.fields->>'sports_cave_fulfillment_status',''),nullif(u.raw->>'sports_cave_fulfillment_status',''),
       nullif(u.fields->>'internal_fulfilment_status',''),nullif(u.raw->>'internal_fulfilment_status',''),
       nullif(u.fields->>'internal_fulfillment_status',''),nullif(u.raw->>'internal_fulfillment_status',''),
       nullif(u.fields->>'marketplace_fulfilment_status',''),nullif(u.raw->>'marketplace_fulfilment_status',''),
       nullif(u.fields->>'marketplace_fulfillment_status',''),nullif(u.raw->>'marketplace_fulfillment_status',''),
       nullif(u.raw#>>'{_orders_refund,fulfillment_status}',''),nullif(u.fields->>'fulfillment_status',''),
       u.raw->>'fulfillment_status',u.raw->>'displayFulfillmentStatus',''),'_',' ')) IN ('complete','completed','fulfilled','fulfilled in shopify') END AS complete,
   (%s AND u.allocation->>'status'='assigned' AND u.allocation->>'allocation_valid'='true'
     AND u.allocation->>'identity_enforced'='true' AND coalesce(u.allocation->>'invalidated_at','')=''
     AND coalesce(u.allocation->>'cancelled_at','')=''
     AND coalesce(u.allocation->>'duplicate_allocation_warning','') IN ('','false')
     AND coalesce(onboarding.reset->>'stage','') NOT IN ('Cancelling','Confirmed')
     AND coalesce(onboarding.replacement->>'manual_required','false')<>'true') AS repair_eligible,
   onboarding.status AS preparation_status,repair.detail AS repair
 FROM membership u
 LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||u.aid AND %s
 LEFT JOIN app_settings failure ON failure.key='prodigi_prepare_failure:'||u.aid AND %s
 LEFT JOIN app_settings hold ON hold.key='inbox_companion_order:'||regexp_replace(u.order_id,'^.*/','')
 LEFT JOIN LATERAL (SELECT d.prodigi_status FROM prodigi_dispatch_rows d
   WHERE d.shopify_line_item_id=ANY(ARRAY[u.line_id,regexp_replace(u.line_id,'^gid://shopify/LineItem/',''),
     'gid://shopify/LineItem/'||regexp_replace(u.line_id,'^gid://shopify/LineItem/','')]) AND u.line_id<>''
   ORDER BY d.updated_at DESC NULLS LAST,d.submitted_at DESC NULLS LAST,d.row_id DESC LIMIT 1) dispatch ON true
 LEFT JOIN LATERAL (SELECT q.status,to_jsonb(q)->'reset_cancellation' AS reset,to_jsonb(q)->'replacement' AS replacement
   FROM auto_edition_onboarding q WHERE q.product_gid=u.allocation->>'shopify_product_gid') onboarding ON true
 LEFT JOIN (SELECT DISTINCT ON (a.product_gid) a.product_gid,a.detail
   FROM auto_edition_onboarding_audit a WHERE a.event='edition_repair_request'
   ORDER BY a.product_gid,a.id DESC) repair ON repair.product_gid=u.allocation->>'shopify_product_gid'
), classified_representations AS (
 SELECT stamp,order_id,line_id,unit_index,aid,
 CASE WHEN closed THEN 'complete'
   WHEN customer_hold THEN 'attention'
   WHEN repair_eligible AND coalesce(saved->>'status','') NOT IN ('Submitted','Complete','Certificate pending','Submission uncertain') AND NOT complete
     AND repair->>'state' IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing') THEN 'progress'
   WHEN repair_eligible AND coalesce(saved->>'status','') NOT IN ('Submitted','Complete','Certificate pending','Submission uncertain') AND NOT complete
     AND (preparation_status IN ('Blocked','Needs PSD Repair') OR (repair->>'state'='Needs help' AND repair->>'jpg_blocked'='true')) THEN 'attention'
   WHEN saved#>>'{submission,supplier_status}' IN ('cancelled','failed') THEN 'attention'
   WHEN """+manual_production_sql('saved')+r""" THEN 'ready'
   WHEN saved->>'status'='Submitted' THEN 'ready'
   WHEN saved->>'status'='Complete' OR (complete AND coalesce(saved->>'status','') NOT IN
     ('Needs QA','Needs review','Needs attention','Submission uncertain','Status unavailable')) THEN 'complete'
   WHEN saved->>'status' IN ('Certificate pending','Ready for manual payment')
     AND coalesce(saved#>>'{signin_wait,state}','')<>'waiting' THEN 'ready'
   WHEN saved->>'upload_retry_pending'='true' AND saved->>'status'='Needs review'
     AND saved#>>'{browser,started}'='false' AND coalesce(saved#>>'{browser,verified}','false')<>'true'
     AND coalesce(saved->'submission','null') IN ('null','{}')
     AND coalesce(saved->'write_intent','null') IN ('null','{}')
     AND coalesce(saved->'document_write_intent','null') IN ('null','{}')
     AND coalesce(saved->>'hidden','false')<>'true'
     AND ((saved#>>'{browser,last_stage}'=ANY(%s) AND saved#>>'{browser,client_error}'=ANY(%s))
       OR (saved#>>'{browser,last_stage}'='readback' AND coalesce(saved#>>'{browser,client_error}','')=''
         AND saved#>'{browser,readback_changed_fields}'='[]'::jsonb
         AND saved#>>'{last_failure,stage}'='artwork.readback' AND saved#>>'{last_failure,error_type}'='ValueError'
         AND saved#>>'{last_failure,message}'=%s)) THEN CASE WHEN complete THEN 'complete' ELSE 'progress' END
   WHEN complete AND ("""+matching_failure_sql('saved')+r""") THEN 'complete'
   WHEN saved->>'status' IN ('Needs QA','Needs review','Needs attention','Submission uncertain','Status unavailable') THEN 'attention'
   WHEN complete THEN 'complete'
   WHEN saved->>'status'='Queued' AND jsonb_typeof(saved#>'{preflight_retry,failures}')='number'
     AND saved#>'{preflight_retry,failures}'>='4'::jsonb THEN 'attention'
   ELSE 'progress' END AS category
 FROM status
)"""
_DISTINCT_SQL = r""", classified AS (
 -- The ledger can retain both numeric and Shopify-GID mirrors of one line.
 -- Hydration uses canonical identities too: collapse aliases before filtering,
 -- counts and LIMIT so every returned position is a distinct fulfilment unit.
 SELECT DISTINCT ON (regexp_replace(order_id,'^.*/',''),regexp_replace(line_id,'^.*/',''),unit_index)
   stamp,order_id,line_id,unit_index,aid,category
 FROM classified_representations
 ORDER BY regexp_replace(order_id,'^.*/',''),regexp_replace(line_id,'^.*/',''),unit_index,
   (order_id LIKE 'gid://shopify/Order/%%') DESC,(line_id LIKE 'gid://shopify/LineItem/%%') DESC,
   stamp DESC,order_id DESC,line_id DESC,aid DESC
)
"""


# The unfiltered feed never consumes SQL categories. Retain the exact same
# membership, mirror precedence, sort and cursor without joining status tables.
INDEX_SQL = _MEMBERSHIP_SQL + _STATUS_SQL + _DISTINCT_SQL
_IDENTITIES_SQL = _MEMBERSHIP_SQL + _DISTINCT_SQL.replace(
    'aid,category\n FROM classified_representations', 'aid\n FROM membership')


def index_params(query, permitted):
    import inbox_companion
    from prodigi_upload_recovery import STAGES, ERRORS, LEGACY_READBACK_MESSAGE
    return (query, query, query, query.lstrip('#'), bool(permitted and inbox_companion.available()),
            permitted, permitted, permitted, sorted(STAGES), sorted(ERRORS), LEGACY_READBACK_MESSAGE)


def _key(row):
    return [str(row['stamp']), row['order_id'], row['line_id'], row['unit_index']]


def index_sql(cur, *, identities_only=False, schema=None):
    """Retain optional-feature compatibility without executing any schema DDL."""
    cur.execute("""SELECT to_regclass('public.manual_order_line_editions') IS NOT NULL AS manual,
      ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid='shopify_orders'::regclass
        AND attnum>0 AND NOT attisdropped) AS order_columns,
      EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='shopify_order_lines'::regclass
        AND attname='mapping_method' AND NOT attisdropped) AS mapping_method,
      ARRAY(SELECT attname::text FROM pg_attribute WHERE attrelid='edition_orders'::regclass
        AND attnum>0 AND NOT attisdropped) AS allocation_columns,
      to_regclass('public.collector_frame_requests') IS NOT NULL AS frames,
      to_regclass('public.auto_edition_onboarding') IS NOT NULL AS onboarding,
      to_regclass('public.auto_edition_onboarding_audit') IS NOT NULL AS repair,
      (SELECT atttypid::regtype::text FROM pg_attribute WHERE attrelid='certificates'::regclass
        AND attname='related_edition_order_id' AND NOT attisdropped) AS certificate_related_type,
      (SELECT atttypid::regtype::text FROM pg_attribute WHERE attrelid='certificates'::regclass
        AND attname='edition_order_id' AND NOT attisdropped) AS certificate_edition_type""")
    capabilities = cur.fetchone()
    if schema is not None:
        schema.update(order_columns=capabilities['order_columns'], manual=capabilities['manual'],
                      mapping_method=capabilities.get('mapping_method', False))
    # Compare indexed columns directly. Converting every certificate row to JSON
    # in this predicate forces repeated full scans for duplicate allocations.
    def identity(column, data_type):
        if not data_type:
            return 'NULL::text', 'NULL::text'
        if data_type == 'uuid':
            value = "CASE WHEN a.aid ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$' THEN a.aid::uuid END"
        elif data_type in ('text', 'character varying'):
            value = 'a.aid'
        else:
            return f'c.{column}::text', 'a.aid'
        return f'c.{column}', value
    related, related_value = identity('related_edition_order_id', capabilities['certificate_related_type'])
    edition, edition_value = identity('edition_order_id', capabilities['certificate_edition_type'])
    match = f"({related}={related_value} OR (coalesce({related}::text,'')='' AND {edition}={edition_value}))"
    sql = (_IDENTITIES_SQL if identities_only else INDEX_SQL).replace('__certificate_identity_match__', match)
    # Never serialise complete orders here. The mirror stores the original
    # payload twice, and every materialized line and unit would copy it again.
    # Limit optional fields to a fixed allowlist across legacy schemas.
    def projection(alias, columns):
        return 'jsonb_build_object(' + ','.join(f"'{k}',{alias}.{k}" for k in columns) + ')'
    order_fields = [k for k in (
        'source_name','financial_status','cancelled_at','fulfillment_status',
        'sports_cave_fulfilment_status','sports_cave_fulfillment_status',
        'internal_fulfilment_status','internal_fulfillment_status',
        'marketplace_fulfilment_status','marketplace_fulfillment_status')
        if k in capabilities['order_columns']]
    allocation_fields = [k for k in (
        'allocation_valid','assigned_at','source','status','identity_enforced','invalidated_at',
        'cancelled_at','duplicate_allocation_warning','shopify_product_gid','_frame')
        if k in capabilities['allocation_columns']]
    sql = sql.replace('__order_fields__', projection('o', order_fields))
    sql = sql.replace('__allocation_fields__', projection('e', allocation_fields))
    for alias in ('normal','fallback'):
        columns = ['id','edition_number','edition_total','allocation_index',*allocation_fields]
        sql = sql.replace(f'__{alias}_columns__', ','.join(f'{alias}.{k}' for k in columns))
    empty = {
        'manual': ('manual_order_line_editions', """(SELECT NULL::text AS external_order_id,
          NULL::text AS external_line_item_id,NULL::text AS canonical_product_gid,
          NULL::text AS source_channel,NULL::integer AS edition_number,
          NULL::integer AS edition_total,NULL::bigint AS id WHERE false)"""),
        'frames': ('collector_frame_requests', """(SELECT NULL::text AS request_reference,
          NULL::text AS status,NULL::text AS framed_shopify_order_id,NULL::text AS frame_variant_id,
          NULL::bigint AS certificate_row_id,NULL::text AS original_shopify_order_id,
          NULL::text AS shopify_customer_id,NULL::text AS certificate_id WHERE false)"""),
        'onboarding': ('auto_edition_onboarding ', """(SELECT NULL::text AS product_gid,
          NULL::text AS status WHERE false) """),
        'repair': ('auto_edition_onboarding_audit', """(SELECT NULL::text AS product_gid,
          NULL::text AS event,NULL::bigint AS id,NULL::jsonb AS detail WHERE false)"""),
    }
    for name,(table,replacement) in empty.items():
        if not capabilities[name]:
            sql = sql.replace(table,replacement)
    return sql


def _window(sql, position, direction):
    # Seek on order keys first. Keep the boundary order (a page can split
    # its units) and include every mirror for canonical duplicate precedence.
    # Restrict the output to the original window only AFTER canonicalisation.
    predicates, args = [], []
    for field, op in (('anchor', '<='), ('boundary', '>=' if position['before'] else '<=')):
        if position[field]:
            predicates.append(f"(coalesce(created_at,'epoch'::timestamptz),shopify_order_id) {op} (%s::timestamptz,%s)")
            args.extend(position[field][:2])
    where = ' WHERE ' + ' AND '.join(predicates) if predicates else ''
    prefix = f"""WITH page_orders AS MATERIALIZED (
      SELECT shopify_order_id FROM shopify_orders{where}
      ORDER BY coalesce(created_at,'epoch'::timestamptz) {direction},shopify_order_id {direction}
      LIMIT {PAGE_SIZE + 2}
    ), orders AS MATERIALIZED ("""
    sql = sql.replace('WITH orders AS MATERIALIZED (', prefix, 1)
    sql = sql.replace("FROM shopify_orders o\n WHERE", """FROM shopify_orders o
 JOIN (SELECT DISTINCT regexp_replace(shopify_order_id,'^.*/','') AS canonical
       FROM page_orders) page ON page.canonical=regexp_replace(o.shopify_order_id,'^.*/','')
 WHERE""", 1)
    return sql, args


def select_page(actor, query='', kind='all', cursor=None, *, feed=False):
    if kind not in KINDS:
        raise ValueError('Choose a valid Orders filter.')
    context = scope(actor, query, kind)
    position = decode_cursor(cursor, context)
    params = list(index_params(query, context[2]))
    identities_only = feed and kind == 'all'
    schema = {}
    if identities_only:
        params = params[:4]
        where = ['TRUE']
    else:
        where = ["(%s='all' OR category=%s)"]
        params.extend((kind, kind))
    for name, operator in (('anchor', '<='), ('boundary', '>' if position['before'] else '<')):
        if position[name] is not None:
            where.append(f'({_SORT}) {operator} (%s::timestamptz,%s,%s,%s::integer)')
            params.extend(position[name])
    direction = 'ASC' if position['before'] else 'DESC'
    suffix = ' SELECT * FROM classified WHERE ' + ' AND '.join(where)
    suffix += ' ORDER BY ' + ','.join(f'{k} {direction}' for k in _SORT.split(', ')) + ' LIMIT %s'
    params.append(PAGE_SIZE + 1)
    import supabase_backend as db
    def read(cur):
        sql = index_sql(cur, identities_only=identities_only, schema=schema)
        if kind == 'all' and not query:
            window, args = _window(sql, position, direction)
            page = suffix.replace('FROM classified WHERE ', '''FROM classified WHERE
                order_id IN (SELECT shopify_order_id FROM page_orders) AND ''', 1)
            cur.execute(window + page, (*args, *params))
            rows = cur.fetchall()
            if len(rows) > PAGE_SIZE:
                return rows
            # Aliases or missing allocations can leave too few distinct units
            # to prove exhaustion. Use the full selector for these short pages.
        cur.execute(sql + suffix, tuple(params))
        return cur.fetchall()
    records, diagnostic = db._run_read_operation('orders.page.identities', read)
    more = len(records) > PAGE_SIZE
    chosen = records[:PAGE_SIZE]
    if position['before']:
        chosen.reverse()
    anchor = position['anchor'] or (_key(chosen[0]) if chosen else None)
    page = position['page']
    current = encode_cursor(context, position['boundary'], anchor, page, position['before'])
    previous = encode_cursor(context, _key(chosen[0]), anchor, max(0,page-1), True) if chosen and page else None
    next_ = encode_cursor(context, _key(chosen[-1]), anchor, page+1) if chosen and (more or position['before']) else None
    return dict(keys=chosen, page_info=dict(page=page, page_size=PAGE_SIZE, filter=kind,
        total=None, counts=None, orders=None, has_next=bool(next_),
        cursor=current, next_cursor=next_, previous_cursor=previous), diagnostic=diagnostic, **({'schema': schema} if feed else {}))


def counts(actor, query=''):
    context = scope(actor, query, 'all')
    import supabase_backend as db
    def read(cur):
        cur.execute(index_sql(cur) + '''SELECT count(*) AS "all",
          count(*) FILTER(WHERE category='attention') AS attention,
          count(*) FILTER(WHERE category='progress') AS progress,
          count(*) FILTER(WHERE category='ready') AS ready,
          count(*) FILTER(WHERE category='complete') AS complete,
          count(DISTINCT regexp_replace(order_id,'^.*/','')) AS orders FROM classified''', index_params(query, context[2]))
        return cur.fetchone()
    result, diagnostic = db._run_read_operation('orders.page.counts', read)
    return dict(counts={k:int(result[k]) for k in KINDS}, orders=int(result['orders']),
                duration_ms=diagnostic.get('duration_ms',0))


def review_keys(actor, query, allocation, *, order_id=None):
    """Bound the open review and its saved supplier group independently."""
    context = scope(actor,query,'all')
    import supabase_backend as db
    def read(cur):
        sql = index_sql(cur)
        params = ()
        # Narrow before the materialized history index expands allocations and
        # certificates. Retain the same canonical-unit and search rules below.
        if str(allocation).isdigit() or order_id:
            sql = sql.replace('WITH orders AS MATERIALIZED (', '''WITH review_order_ids AS MATERIALIZED (
              SELECT e.shopify_order_id AS id FROM edition_orders e
              LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||e.id::text
              WHERE e.id::text=%s OR (%s AND coalesce(p.value->>'order_id','')<>''
                AND p.value->>'order_id'=(SELECT value->>'order_id' FROM app_settings
                  WHERE key='prodigi_prepare:'||%s))
              UNION
              SELECT f.value->>'shopify_order_id' FROM app_settings f
              LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||(f.value->>'id')
              WHERE f.key LIKE 'certificate_frame_unit:%%' AND
                (f.value->>'id'=%s OR (%s AND coalesce(p.value->>'order_id','')<>''
                AND p.value->>'order_id'=(SELECT value->>'order_id' FROM app_settings
                  WHERE key='prodigi_prepare:'||%s)))
              UNION SELECT %s::text WHERE %s::text IS NOT NULL
            ), orders AS MATERIALIZED (''', 1)
            sql = sql.replace('FROM shopify_orders o\n WHERE', '''FROM (SELECT * FROM shopify_orders mirror WHERE mirror.shopify_order_id IN (
              SELECT variant FROM review_order_ids r CROSS JOIN LATERAL unnest(ARRAY[
                r.id,regexp_replace(r.id,'^gid://shopify/Order/',''),
                'gid://shopify/Order/'||regexp_replace(r.id,'^gid://shopify/Order/','')]) variant
            )) o
 WHERE''', 1)
            params = (allocation,context[2],allocation,allocation,context[2],allocation,order_id,order_id)
        cur.execute(sql + """
          SELECT c.* FROM classified c
          LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||c.aid
          WHERE c.aid=%s OR (%s AND coalesce(p.value->>'order_id','')<>'' AND
            p.value->>'order_id'=(SELECT value->>'order_id' FROM app_settings
              WHERE key='prodigi_prepare:'||%s))
          ORDER BY (c.aid=%s) DESC,c.stamp DESC,c.order_id DESC,c.line_id DESC,c.unit_index DESC
          LIMIT 100""",(*params,*index_params(query,context[2]),allocation,context[2],allocation,allocation))
        return cur.fetchall()
    return db._run_read_operation('orders.page.review_identities',read)[0]
