"""A failed modern match cannot erase an identity-bound completed dispatch."""
from copy import deepcopy
import json

POLICY='completed-dispatch-before-matching-v1'


def ledger_sql(d='d',e='e'):
    return f"""LOWER(BTRIM({d}.prodigi_status)) IN ('complete','completed','fulfilled in shopify')
      AND COALESCE(to_jsonb({e})->>'allocation_valid','true')<>'false'
      AND COALESCE(to_jsonb({e})->>'invalidated_at','')=''
      AND regexp_replace(NULLIF({d}.shopify_order_id,''),'^.*/','')=regexp_replace(NULLIF(to_jsonb({e})->>'shopify_order_id',''),'^.*/','')
      AND regexp_replace(NULLIF({d}.shopify_line_item_id,''),'^.*/','')=regexp_replace(NULLIF(to_jsonb({e})->>'shopify_line_item_id',''),'^.*/','')
      AND {d}.edition_number::text=to_jsonb({e})->>'edition_number'"""


def matching_failure(value):
    return (value.get('status')=='Needs review' and (value.get('last_failure') or {}).get('stage') in ('request','supplier_match') and untouched(value))


def matching_failure_sql(v):
    return f"""{v}->>'status'='Needs review' AND {v}#>>'{{last_failure,stage}}' IN ('request','supplier_match')
      AND NOT {v} ? 'submission' AND NOT {v} ? 'api_artwork'
      AND NOT COALESCE(({v}->>'write_intent')::boolean,false)
      AND NOT COALESCE(({v}->>'document_write_intent')::boolean,false)
      AND NOT COALESCE(({v}#>>'{{browser,started}}')::boolean,false)
      AND NOT COALESCE(({v}#>>'{{product_browser,started}}')::boolean,false)
      AND NOT COALESCE(({v}#>>'{{document_browser,started}}')::boolean,false)
      AND COALESCE({v}->'merge_pending','null'::jsonb) IN ('null'::jsonb,'false'::jsonb,'{{}}'::jsonb,'[]'::jsonb,'0'::jsonb,'\"\"'::jsonb)"""


def lookup(cur,allocation_id):
    # Some isolated component databases intentionally omit the historical ledger.
    cur.execute("SELECT to_regclass('public.prodigi_dispatch_rows') AS dispatch,to_regclass('public.edition_orders') AS editions")
    tables=cur.fetchone()
    if not tables or not tables['dispatch'] or not tables['editions']:return None
    cur.execute("""SELECT d.row_id,d.date_sent_to_prodigi,d.submitted_at,d.prodigi_status
      FROM edition_orders e JOIN prodigi_dispatch_rows d ON d.row_id='edition-order|'||e.id::text
      WHERE e.id=%s AND """+ledger_sql(),(int(allocation_id),))
    row=cur.fetchone()
    return dict(policy=POLICY,row_id=row['row_id'],sent_date=row['date_sent_to_prodigi'],
        submitted_at=str(row['submitted_at']) if row['submitted_at'] else None) if row else None


def untouched(value):
    return (not any(value.get(k) for k in ('submission','write_intent','document_write_intent','merge_pending','api_artwork'))
        and not any((value.get(k) or {}).get('started') for k in ('browser','product_browser','document_browser')))


def apply(value,proof):
    if not proof or not untouched(value):return False
    failure=value.pop('last_failure',None)
    evidence={**proof}
    if failure:evidence['suppressed_matching_failure']=failure
    value.update(status='Complete',message='This edition already has a completed historical dispatch. Matching failure cannot reopen it; no upload or submission was scheduled.',historical_completion=evidence)
    return True


def request_result(connect,allocation_id):
    with connect() as conn,conn.cursor() as cur:
        proof=lookup(cur,allocation_id)
        if not proof:return None
        key='prodigi_prepare:'+str(int(allocation_id))
        cur.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,));row=cur.fetchone()
        value=deepcopy(row['value']) if row else dict(allocation_id=int(allocation_id))
        if apply(value,proof) and row:
            cur.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',
                        (json.dumps(value),key))
        # Existing writes/submissions remain untouched, including real supplier
        # incidents after production. They still cannot start another match.
        cur.execute("UPDATE app_settings SET value=value||jsonb_build_object('active',false,'resolved_by',%s::text),updated_at=now() WHERE key=%s AND value->'last_failure'->>'stage' IN ('request','supplier_match')",
                    (POLICY,'prodigi_prepare_failure:'+str(int(allocation_id))))
        return value
