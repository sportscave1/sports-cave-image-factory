-- One product lock and one numbering pool per artwork release. No backfill.
BEGIN;
ALTER TABLE edition_runs
    ADD COLUMN held_numbers integer[] NOT NULL DEFAULT '{}',
    ADD COLUMN manually_issued_numbers integer[] NOT NULL DEFAULT '{}',
    ADD COLUMN reservation_revision uuid,
    ADD COLUMN reservation_floor integer CHECK (reservation_floor BETWEEN 1 AND 101),
    ADD COLUMN reservation_remaining integer CHECK (reservation_remaining BETWEEN 0 AND 100),
    ADD CONSTRAINT edition_hold_disjoint CHECK (NOT held_numbers && manually_issued_numbers);

ALTER TABLE edition_version_audit ADD COLUMN reservation_request uuid UNIQUE;

-- Keep sparse legacy history, cancellations, previous cursor passes and repair
-- tombstones unavailable. Only a genuinely different design has a new pool.
CREATE FUNCTION public.edition_open_numbers(
    p_run uuid, p_gid text, p_floor integer, p_limit integer, p_excluded integer[]
) RETURNS integer[] LANGUAGE sql STABLE SET search_path=public,pg_temp AS $$
    -- Existing audited pre-issue cancellations explicitly release the number
    -- while the source-line tombstone continues to prevent order replay.
    WITH released AS (
        SELECT e.id, t.source_channel, t.external_order_id, t.external_line_item_id, t.unit_ordinal
        FROM edition_orders e
        JOIN edition_allocation_tombstones t USING (source_channel,external_order_id,external_line_item_id,unit_ordinal)
        JOIN edition_repair_audits a ON a.repair_key=t.repair_key AND a.product_gid=p_gid
        WHERE t.edition_run_id=p_run AND e.edition_run_id=p_run AND t.shopify_product_gid=p_gid
          AND t.former_edition_number=e.edition_number AND e.status='cancelled'
          AND NOT e.allocation_valid AND e.certificate_status='Cancelled'
          AND e.invalidation_reason=t.repair_key AND a.mode='apply' AND a.applied_at IS NOT NULL
          AND a.rolled_back_at IS NULL
          AND t.reason='Cancelled before issue; number released by explicit cursor override'
    )
    SELECT ARRAY(
        SELECT n FROM generate_series(p_floor,p_limit) n
        WHERE NOT n = ANY(p_excluded)
        EXCEPT
        SELECT edition_number FROM edition_orders WHERE edition_run_id=p_run
          AND id NOT IN (SELECT id FROM released)
        EXCEPT
        SELECT edition_number FROM edition_orders
        WHERE edition_run_id IS NULL AND
            COALESCE(NULLIF(shopify_product_gid,''),shopify_product_id)
                IN (p_gid,split_part(p_gid,'/',5))
        EXCEPT
        SELECT former_edition_number FROM edition_allocation_tombstones
        WHERE shopify_product_gid=p_gid AND (edition_run_id=p_run OR edition_run_id IS NULL)
          AND (source_channel,external_order_id,external_line_item_id,unit_ordinal) NOT IN
              (SELECT source_channel,external_order_id,external_line_item_id,unit_ordinal FROM released)
        ORDER BY 1
    )
$$;
REVOKE ALL ON FUNCTION public.edition_open_numbers(uuid,text,integer,integer,integer[])
 FROM PUBLIC,anon,authenticated;

-- A hold cannot disappear from a stale replacement list. The caller must name
-- every removal as either a release or an irreversible manual issue.
CREATE FUNCTION public.save_edition_reservations(
    p_handle text, p_run uuid, p_revision uuid, p_expected integer, p_expected_limit integer,
    p_next integer, p_limit integer, p_held integer[], p_release integer[], p_issue integer[],
    p_request uuid, p_actor uuid
) RETURNS jsonb LANGUAGE plpgsql SET search_path=public,pg_temp AS $$
DECLARE
    p edition_products%ROWTYPE;
    r edition_runs%ROWTYPE;
    prior edition_version_audit%ROWTYPE;
    gid text;
    submission jsonb;
    result jsonb;
    available integer[];
    issued integer[];
    floor_number integer;
    cursor_number integer;
    remaining integer;
    sold integer;
    units integer;
    next_status text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM os_users WHERE id=p_actor AND role='admin' AND is_active
                   AND COALESCE(account_status,'active')<>'removed') THEN
        RAISE EXCEPTION 'Active administrator required';
    END IF;
    IF p_request IS NULL OR p_run IS NULL OR p_next IS NULL OR p_limit IS NULL
       OR p_held IS NULL OR p_release IS NULL OR p_issue IS NULL
       OR p_limit NOT BETWEEN 1 AND 100 OR p_next NOT BETWEEN 1 AND p_limit+1 THEN
        RAISE EXCEPTION 'Number must be within the edition limit';
    END IF;
    SELECT COALESCE(NULLIF(shopify_product_gid,''),shopify_product_id) INTO STRICT gid
    FROM edition_products WHERE shopify_handle=p_handle;
    IF gid IS NULL OR gid !~ '^gid://shopify/Product/[0-9]+$' THEN
        RAISE EXCEPTION 'Canonical Shopify product required';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(gid,0));
    SELECT * INTO STRICT p FROM edition_products WHERE shopify_handle=p_handle FOR UPDATE;
    submission := jsonb_build_object('handle',p_handle,'revision',p_revision,'expected',p_expected,
        'expected_limit',p_expected_limit,'next',p_next,'limit',p_limit,'held',p_held,
        'release',p_release,'issue',p_issue);
    SELECT * INTO prior FROM edition_version_audit WHERE reservation_request=p_request;
    IF FOUND THEN
        IF prior.actor_id IS DISTINCT FROM p_actor OR prior.run_id<>p_run
           OR prior.after_state->'submission' IS DISTINCT FROM submission THEN
            RAISE EXCEPTION 'Submission identity reused with different values';
        END IF;
        RETURN prior.after_state->'result';
    END IF;
    SELECT * INTO STRICT r FROM edition_runs WHERE id=p.active_edition_run_id FOR UPDATE;
    IF r.id<>p_run OR r.edition_product_id IS DISTINCT FROM p.id
       OR COALESCE(NULLIF(p.shopify_product_gid,''),p.shopify_product_id) IS DISTINCT FROM gid
       OR r.reservation_revision IS DISTINCT FROM p_revision
       OR p.next_edition_number IS DISTINCT FROM p_expected OR r.next_edition_number IS DISTINCT FROM p_expected
       OR p.edition_total IS DISTINCT FROM p_expected_limit OR r.edition_total IS DISTINCT FROM p_expected_limit
       OR r.status NOT IN ('active','inactive','sold_out') THEN
        RAISE EXCEPTION 'Edition changed; refresh before saving';
    END IF;
    IF EXISTS (SELECT 1 FROM unnest(p_held || p_release || p_issue) n
               GROUP BY n HAVING n IS NULL OR n NOT BETWEEN 1 AND p_limit OR count(*)>1)
       OR EXISTS (SELECT 1 FROM unnest(r.manually_issued_numbers) n WHERE n>p_limit) THEN
        RAISE EXCEPTION 'Invalid or duplicate reservation number';
    END IF;
    IF NOT ((p_release || p_issue) <@ r.held_numbers)
       OR NOT (r.held_numbers <@ (p_held || p_release || p_issue)) THEN
        RAISE EXCEPTION 'Only explicitly selected unissued holds can be released or issued';
    END IF;
    SELECT count(*) INTO units FROM edition_orders WHERE edition_run_id=r.id
       AND identity_enforced AND allocation_valid
       AND COALESCE(status,'') NOT IN ('voided','refunded','cancelled','superseded');
    sold := p.sold_count + cardinality(p_issue);
    IF sold IS NULL OR p.sold_count < units + cardinality(r.manually_issued_numbers)
       OR sold + cardinality(p_held) > p_limit
       OR p.remaining_count IS DISTINCT FROM COALESCE(r.reservation_remaining,p.edition_total-p.sold_count) THEN
        RAISE EXCEPTION 'Insufficient edition capacity or inconsistent sales';
    END IF;

    -- Start at the pre-reservation boundary. A later release can reopen an
    -- earlier skipped number without reopening unrelated historic gaps.
    floor_number := COALESCE(r.reservation_floor,p_expected);
    IF p_next<>p_expected THEN floor_number:=p_next; END IF;
    IF floor_number<r.starting_number THEN RAISE EXCEPTION 'Number precedes the release'; END IF;
    available := edition_open_numbers(r.id,gid,floor_number,p_limit,r.manually_issued_numbers);
    IF NOT ((p_held || p_issue || p_release) <@ available) THEN
        RAISE EXCEPTION 'Reservation already issued or outside available numbering';
    END IF;
    issued := ARRAY(SELECT n FROM unnest(r.manually_issued_numbers || p_issue) n ORDER BY n);
    available := ARRAY(SELECT n FROM unnest(available) n WHERE NOT n=ANY(p_held || p_issue) ORDER BY n);
    remaining := least(cardinality(available),p_limit-sold-cardinality(p_held));
    cursor_number := CASE WHEN remaining=0 THEN p_limit+1 ELSE available[1] END;
    next_status := CASE WHEN r.status='inactive' THEN 'inactive'
                        WHEN remaining=0 THEN 'sold_out' ELSE 'active' END;
    result := jsonb_build_object('revision',p_request,'held',p_held,'issued',issued,
        'next',cursor_number,'remaining',remaining,'sold',sold,'status',next_status);
    INSERT INTO edition_version_audit(run_id,actor_id,action,before_state,after_state,reason,reservation_request)
    VALUES (r.id,p_actor,'RESERVATIONS',
        jsonb_build_object('held',r.held_numbers,'issued',r.manually_issued_numbers,'sold',p.sold_count,
                           'remaining',p.remaining_count,'next',p_expected,'limit',p_expected_limit),
        jsonb_build_object('submission',submission,'result',result),
        format('Held %s, released %s, permanently issued %s',p_held,p_release,p_issue),p_request);

    PERFORM set_config('sports_cave.reservation_request',p_request::text,true);
    PERFORM set_config('sports_cave.cursor_action','override',true);
    UPDATE edition_runs SET held_numbers=p_held,manually_issued_numbers=issued,
        reservation_revision=p_request,reservation_floor=floor_number,reservation_remaining=remaining,
        allocation_baseline_sold_count=sold-units,next_edition_number=cursor_number,
        edition_total=p_limit,status=next_status,sync_attempts=0,sync_retry_at=now(),sync_error='',updated_at=now()
    WHERE id=r.id;
    UPDATE edition_products SET next_edition_number=cursor_number,edition_total=p_limit,
        sold_count=sold,remaining_count=remaining,sold_out=remaining=0,is_sold_out=remaining=0,
        metafields_sync_status='Pending',last_metafield_error='',updated_at=now()
    WHERE id=p.id;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION public.save_edition_reservations(text,uuid,uuid,integer,integer,integer,integer,integer[],integer[],integer[],uuid,uuid)
 FROM PUBLIC,anon,authenticated;

-- An old editor, reconciliation job or release transition may not overwrite
-- a live reservation, and issued numbers may never be removed.
CREATE FUNCTION public.guard_edition_reservations() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_temp AS $$
BEGIN
    IF NEW.status='expired' AND cardinality(OLD.held_numbers)>0 THEN
        RAISE EXCEPTION 'Release or issue outstanding reservations before changing artwork';
    END IF;
    IF NEW.reservation_revision IS DISTINCT FROM OLD.reservation_revision THEN
        IF NEW.reservation_revision IS NULL
           OR NEW.reservation_revision::text IS DISTINCT FROM current_setting('sports_cave.reservation_request',true)
           OR NOT OLD.manually_issued_numbers <@ NEW.manually_issued_numbers THEN
            RAISE EXCEPTION 'Explicit reservation action required';
        END IF;
    ELSIF NEW.held_numbers IS DISTINCT FROM OLD.held_numbers
       OR NEW.manually_issued_numbers IS DISTINCT FROM OLD.manually_issued_numbers
       OR NEW.reservation_floor IS DISTINCT FROM OLD.reservation_floor
       OR (OLD.reservation_revision IS NOT NULL AND (
           NEW.manual_override_id IS DISTINCT FROM OLD.manual_override_id
           OR NEW.edition_total IS DISTINCT FROM OLD.edition_total
           OR ((NEW.next_edition_number IS DISTINCT FROM OLD.next_edition_number
                OR NEW.reservation_remaining IS DISTINCT FROM OLD.reservation_remaining)
               AND current_setting('sports_cave.atomic_edition_allocation',true) IS DISTINCT FROM '1'))) THEN
        RAISE EXCEPTION 'Edition changed; refresh reservations before saving';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER edition_reservation_guard BEFORE UPDATE ON edition_runs
 FOR EACH ROW EXECUTE FUNCTION public.guard_edition_reservations();

CREATE FUNCTION public.guard_reserved_edition_order() RETURNS trigger LANGUAGE plpgsql
SET search_path=public,pg_temp AS $$
DECLARE r edition_runs%ROWTYPE;
BEGIN
    IF TG_TABLE_NAME='manual_order_line_editions' THEN
        -- The expired-series certificate tool cannot bypass a current hold.
        SELECT er.* INTO r FROM edition_products ep JOIN edition_runs er ON er.id=ep.active_edition_run_id
        WHERE COALESCE(NULLIF(ep.shopify_product_gid,''),ep.shopify_product_id)=NEW.canonical_product_gid
        FOR UPDATE OF ep,er;
    ELSE
        IF TG_OP='UPDATE' AND NEW.edition_number IS NOT DISTINCT FROM OLD.edition_number
           AND NEW.edition_run_id IS NOT DISTINCT FROM OLD.edition_run_id THEN RETURN NEW; END IF;
        SELECT er.* INTO r FROM edition_products ep JOIN edition_runs er ON er.id=ep.active_edition_run_id
        WHERE er.id=NEW.edition_run_id OR (NEW.edition_run_id IS NULL AND
              COALESCE(NULLIF(ep.shopify_product_gid,''),ep.shopify_product_id)=NEW.shopify_product_gid)
        FOR UPDATE OF ep,er;
    END IF;
    IF NEW.edition_number=ANY(r.held_numbers || r.manually_issued_numbers) THEN
        RAISE EXCEPTION 'Edition number held or permanently issued';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER edition_reserved_order_guard BEFORE INSERT OR UPDATE OF edition_number,edition_run_id
 ON edition_orders FOR EACH ROW EXECUTE FUNCTION public.guard_reserved_edition_order();
DO $$
BEGIN
    IF to_regclass('public.manual_order_line_editions') IS NOT NULL THEN
        CREATE TRIGGER reserved_manual_certificate_guard BEFORE INSERT OR UPDATE OF edition_number
        ON public.manual_order_line_editions FOR EACH ROW EXECUTE FUNCTION public.guard_reserved_edition_order();
    END IF;
END $$;
REVOKE ALL ON FUNCTION public.guard_edition_reservations(),public.guard_reserved_edition_order()
 FROM PUBLIC,anon,authenticated;

CREATE OR REPLACE FUNCTION public.allocate_edition_line_units_atomic(
    p_source_channel TEXT,
    p_external_order_id TEXT,
    p_external_line_item_id TEXT,
    p_shopify_product_gid TEXT,
    p_quantity INTEGER,
    p_shopify_order_id TEXT,
    p_shopify_order_name TEXT,
    p_shopify_line_item_id TEXT,
    p_shopify_variant_id TEXT DEFAULT '',
    p_product_title TEXT DEFAULT '',
    p_variant_title TEXT DEFAULT '',
    p_sku TEXT DEFAULT '',
    p_customer_name TEXT DEFAULT '',
    p_customer_email TEXT DEFAULT '',
    p_allocation_status TEXT DEFAULT 'assigned'
)
RETURNS SETOF JSONB
LANGUAGE plpgsql SET search_path=public,pg_temp
AS $$
DECLARE
    v_product edition_products%ROWTYPE;
    v_run edition_runs%ROWTYPE;
    v_allocation edition_orders%ROWTYPE;
    v_existing_count INTEGER;
    v_existing_min_ordinal INTEGER;
    v_existing_max_ordinal INTEGER;
    v_existing_product_count INTEGER;
    v_total INTEGER;
    v_next INTEGER;
    v_ordinal INTEGER;
    v_sold INTEGER;
    v_ledger_count INTEGER;
    v_missing INTEGER;
    v_expected_baseline INTEGER;
    v_available integer[];
    v_remaining integer;
    v_created integer := 0;
    v_last integer;
BEGIN
    p_source_channel := LOWER(BTRIM(COALESCE(p_source_channel, '')));
    p_external_order_id := BTRIM(COALESCE(p_external_order_id, ''));
    p_external_line_item_id := BTRIM(COALESCE(p_external_line_item_id, ''));
    p_shopify_product_gid := BTRIM(COALESCE(p_shopify_product_gid, ''));
    p_quantity := COALESCE(p_quantity, 0);

    IF p_source_channel NOT IN ('shopify', 'etsy', 'ebay') THEN
        RAISE EXCEPTION 'Unsupported edition source channel: %', p_source_channel;
    END IF;
    IF p_external_order_id = '' OR p_external_line_item_id = '' THEN
        RAISE EXCEPTION 'Durable external order and line item identities are required';
    END IF;
    IF p_shopify_product_gid !~ '^gid://shopify/Product/[0-9]+$' THEN
        RAISE EXCEPTION 'A canonical Shopify product GID is required';
    END IF;
    IF p_quantity < 1 OR p_quantity > 100 THEN
        RAISE EXCEPTION 'Edition line quantity must be between 1 and 100';
    END IF;

    IF p_source_channel = 'shopify' THEN
        p_external_order_id := 'gid://shopify/Order/' || regexp_replace(p_external_order_id, '^.*/', '');
        p_external_line_item_id := 'gid://shopify/LineItem/' || regexp_replace(p_external_line_item_id, '^.*/', '');
    END IF;

    PERFORM set_config('sports_cave.atomic_edition_allocation', '1', TRUE);
    PERFORM pg_advisory_xact_lock(hashtextextended(p_shopify_product_gid, 0));

    SELECT ep.* INTO STRICT v_product
    FROM edition_products ep
    WHERE COALESCE(NULLIF(ep.shopify_product_gid, ''), NULLIF(ep.shopify_product_id, '')) = p_shopify_product_gid
    FOR UPDATE;

    SELECT COUNT(*), MIN(eo.unit_ordinal), MAX(eo.unit_ordinal),
           COUNT(*) FILTER (WHERE eo.shopify_product_gid = p_shopify_product_gid)
    INTO v_existing_count, v_existing_min_ordinal, v_existing_max_ordinal, v_existing_product_count
    FROM edition_orders eo
    WHERE eo.source_channel = p_source_channel
      AND eo.external_order_id = p_external_order_id
      AND eo.external_line_item_id = p_external_line_item_id;

    IF EXISTS (
        SELECT 1
        FROM edition_allocation_tombstones tombstone
        WHERE tombstone.source_channel = p_source_channel
          AND tombstone.external_order_id = p_external_order_id
          AND tombstone.external_line_item_id = p_external_line_item_id
    ) THEN
        RAISE EXCEPTION 'Source line was archived by an approved repair and may not be reallocated: %:%:%',
            p_source_channel, p_external_order_id, p_external_line_item_id;
    END IF;

    IF v_existing_count > 0 THEN
        IF v_existing_count > p_quantity
           OR v_existing_min_ordinal < 1
           OR v_existing_max_ordinal > p_quantity THEN
            RAISE EXCEPTION 'Source line quantity/ordinal mismatch for %:%:%; existing %, requested %',
                p_source_channel, p_external_order_id, p_external_line_item_id,
                v_existing_count, p_quantity;
        END IF;
        IF v_existing_product_count <> v_existing_count THEN
            RAISE EXCEPTION 'Source line is already allocated to a different Shopify product GID';
        END IF;
        IF EXISTS (
            SELECT 1 FROM edition_orders eo
            WHERE eo.source_channel = p_source_channel
              AND eo.external_order_id = p_external_order_id
              AND eo.external_line_item_id = p_external_line_item_id
            GROUP BY eo.unit_ordinal
            HAVING COUNT(*) <> 1
        ) OR EXISTS (
            SELECT 1 FROM edition_orders eo
            WHERE eo.source_channel = p_source_channel
              AND eo.external_order_id = p_external_order_id
              AND eo.external_line_item_id = p_external_line_item_id
              AND (NOT COALESCE(eo.allocation_valid, FALSE)
                   OR eo.edition_number NOT BETWEEN 1 AND eo.edition_total
                   OR COALESCE(eo.status, '') IN ('voided', 'refunded', 'cancelled', 'superseded')
                   OR regexp_replace(COALESCE(eo.shopify_variant_id, ''), '^.*/', '') <> regexp_replace(COALESCE(p_shopify_variant_id, ''), '^.*/', ''))
        ) THEN
            RAISE EXCEPTION 'Existing source units have conflicting identities or invalid allocations';
        END IF;
        IF v_existing_count = p_quantity THEN
        FOR v_allocation IN
            SELECT eo.*
            FROM edition_orders eo
            WHERE eo.source_channel = p_source_channel
              AND eo.external_order_id = p_external_order_id
              AND eo.external_line_item_id = p_external_line_item_id
            ORDER BY eo.unit_ordinal
        LOOP
            RETURN NEXT jsonb_build_object(
                'allocation', to_jsonb(v_allocation),
                'was_created', FALSE
            );
        END LOOP;
        RETURN;
        END IF;
    END IF;

    SELECT er.* INTO v_run
    FROM edition_runs er
    WHERE er.id = v_product.active_edition_run_id
    FOR UPDATE;

    IF v_run.id IS NULL THEN
        RAISE EXCEPTION 'Edition product % has no active edition run', p_shopify_product_gid;
    END IF;

    IF v_run.status IS DISTINCT FROM 'active'
       OR NOT COALESCE(v_product.active, FALSE)
       OR COALESCE(v_product.sold_out, FALSE)
       OR COALESCE(v_product.is_sold_out, FALSE) THEN
        RAISE EXCEPTION 'Edition run is disabled, archived or sold out';
    END IF;
    v_total := v_run.edition_total;
    v_next := v_product.next_edition_number;
    v_missing := p_quantity - v_existing_count;
    IF v_total IS NULL OR v_total NOT BETWEEN 1 AND 100
       OR v_product.edition_total IS DISTINCT FROM v_total
       OR v_next IS NULL OR v_next < 1
       OR v_run.next_edition_number IS DISTINCT FROM v_next THEN
        RAISE EXCEPTION 'Product/run total or allocation cursor mismatch';
    END IF;
    IF v_existing_count > 0 AND EXISTS (
        SELECT 1 FROM edition_orders eo
        WHERE eo.source_channel = p_source_channel
          AND eo.external_order_id = p_external_order_id
          AND eo.external_line_item_id = p_external_line_item_id
          AND (eo.edition_run_id IS DISTINCT FROM v_run.id
               OR NOT COALESCE(eo.identity_enforced, FALSE)
               OR eo.quantity IS DISTINCT FROM p_quantity)
    ) THEN
        RAISE EXCEPTION 'Partial source line requires review: run or quantity mismatch';
    END IF;

    -- Only actual unit counts contribute to sales. Legacy sales baselines are
    -- retained independently of any manually chosen numbering cursor.
    SELECT COUNT(*) INTO v_ledger_count FROM edition_orders eo
    WHERE eo.edition_run_id = v_run.id AND eo.identity_enforced
      AND eo.allocation_valid
      AND COALESCE(eo.status, '') NOT IN ('voided', 'refunded', 'cancelled', 'superseded');
    v_sold := v_product.sold_count;
    v_expected_baseline := v_sold - v_ledger_count;
    IF v_sold IS NULL OR v_sold NOT BETWEEN 0 AND v_total
       OR v_expected_baseline < cardinality(v_run.manually_issued_numbers)
       OR v_product.remaining_count IS DISTINCT FROM COALESCE(v_run.reservation_remaining,v_total-v_sold) THEN
        RAISE EXCEPTION 'Sales unit counters require review; cursor is independent';
    END IF;
    v_available := edition_open_numbers(v_run.id,p_shopify_product_gid,v_next,v_total,
                                       v_run.held_numbers || v_run.manually_issued_numbers);
    v_remaining := least(cardinality(v_available),v_total-v_sold-cardinality(v_run.held_numbers));
    IF v_run.reservation_revision IS NOT NULL AND
       (v_remaining<>v_product.remaining_count OR v_available[1] IS DISTINCT FROM v_next) THEN
        RAISE EXCEPTION 'Reservation counters require review';
    END IF;
    IF v_missing > v_remaining THEN
        RAISE EXCEPTION 'Edition limit reached: next %, missing units %, total %', v_next, v_missing, v_total;
    END IF;
    RAISE LOG 'edition_allocation order=% line=% product=% run=% next=% missing=% existing=%',
        p_shopify_order_id, p_external_line_item_id, p_shopify_product_gid,
        v_run.id, v_next, v_missing, v_existing_count;

    FOR v_ordinal IN 1..p_quantity LOOP
        SELECT eo.* INTO v_allocation
        FROM edition_orders eo
        WHERE eo.source_channel = p_source_channel
          AND eo.external_order_id = p_external_order_id
          AND eo.external_line_item_id = p_external_line_item_id
          AND eo.unit_ordinal = v_ordinal;

        IF FOUND THEN
            RETURN NEXT jsonb_build_object(
                'allocation', to_jsonb(v_allocation),
                'was_created', FALSE
            );
            CONTINUE;
        END IF;

        v_created := v_created + 1;
        v_next := v_available[v_created];
        INSERT INTO edition_orders (
            source_channel, external_order_id, external_line_item_id, unit_ordinal, identity_enforced,
            allocation_key, shopify_product_gid,
            shopify_order_id, shopify_order_name, shopify_line_item_id,
            shopify_product_id, shopify_variant_id, shopify_handle,
            product_title, edition_run_id, edition_name, variant_title, sku,
            customer_name, customer_email, shopify_customer_name, shopify_customer_email,
            edition_number, edition_total, allocation_index, quantity,
            assigned_at, certificate_status, status, source, mirror_status, updated_at
        ) VALUES (
            p_source_channel, p_external_order_id, p_external_line_item_id, v_ordinal, TRUE,
            p_source_channel || ':' || p_external_order_id || ':' || p_external_line_item_id || ':' || v_ordinal::text,
            p_shopify_product_gid,
            p_shopify_order_id, p_shopify_order_name, p_shopify_line_item_id,
            p_shopify_product_gid, p_shopify_variant_id, v_product.shopify_handle,
            COALESCE(NULLIF(p_product_title, ''), v_product.product_title), v_run.id,
            COALESCE(NULLIF(v_run.edition_name, ''), 'Original Edition'), p_variant_title, p_sku,
            p_customer_name, p_customer_email, p_customer_name, p_customer_email,
            v_next, v_total, v_ordinal, p_quantity,
            now(), 'Certificate Missing', p_allocation_status,
            p_source_channel || '_atomic_ledger', 'pending', now()
        )
        RETURNING * INTO v_allocation;

        RETURN NEXT jsonb_build_object(
            'allocation', to_jsonb(v_allocation),
            'was_created', TRUE
        );
        v_last := v_next;
    END LOOP;

    v_sold := v_sold + v_missing;
    v_remaining := v_remaining - v_missing;
    v_next := CASE WHEN v_remaining=0 THEN v_total+1 ELSE v_available[v_missing+1] END;

    UPDATE edition_products
    SET next_edition_number = v_next,
        last_assigned_edition = v_last,
        sold_count = v_sold,
        remaining_count = CASE WHEN v_run.reservation_revision IS NULL THEN v_total-v_sold ELSE v_remaining END,
        sold_out = v_remaining=0,
        is_sold_out = v_remaining=0,
        metafields_sync_status = CASE WHEN v_run.reservation_revision IS NULL THEN metafields_sync_status ELSE 'Pending' END,
        updated_at = now()
    WHERE id = v_product.id;

    UPDATE edition_runs
    SET next_edition_number = v_next,
        reservation_remaining = CASE WHEN reservation_revision IS NOT NULL THEN v_remaining END,
        sync_retry_at = CASE WHEN reservation_revision IS NOT NULL THEN now() ELSE sync_retry_at END,
        sync_attempts = CASE WHEN reservation_revision IS NOT NULL THEN 0 ELSE sync_attempts END,
        allocation_baseline_sold_count = v_expected_baseline,
        allocation_baseline_recorded_at = COALESCE(allocation_baseline_recorded_at, now()),
        allocation_baseline_reason = 'Sales baseline retained independently of edition cursor',
        status = CASE WHEN v_next > v_total OR v_sold >= v_total THEN 'sold_out' ELSE 'active' END,
        updated_at = now()
    WHERE id = v_run.id;

    RETURN;
END;
$$;

COMMIT;
