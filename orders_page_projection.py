"""Small SQL projections for listing reads; action reads retain their defaults."""

ORDER_FIELDS = (
    'processed_at', 'processedAt', 'created_at', 'createdAt', 'customer_name',
    'customer_email', 'email', 'source_display', 'source_name', 'customer_id',
    'shopify_customer_id', 'legacy_resource_id', 'shipping_lines', 'shippingLines',
    'shipping_address', 'shippingAddress', 'shipping_method', 'shippingMethod',
    '_orders_workflow_status', 'financial_status', 'cancelled_at', 'refund_pending',
    'fulfillment_status', 'displayFulfillmentStatus',
)
LINE_FIELDS = (
    'id', 'shopify_line_item_id', 'admin_graphql_api_id', 'quantity',
    'product_title', 'title', 'variant_title', 'variantTitle', 'product_handle',
    'handle', 'shopify_product_id', 'product_id', 'shopify_variant_id', 'variant_id',
)


def order_json(source, line_ids, *, frames=False):
    """Return parameterised SQL and parameters, projecting only selected lines."""
    source = f"(CASE WHEN jsonb_typeof({source})='object' THEN {source} ELSE '{{}}'::jsonb END)"
    refund = f"(CASE WHEN jsonb_typeof({source}->'_orders_refund')='object' THEN {source}->'_orders_refund' ELSE '{{}}'::jsonb END)"
    quantities = f"(CASE WHEN jsonb_typeof({refund}->'line_current_quantities')='object' THEN {refund}->'line_current_quantities' ELSE '{{}}'::jsonb END)"
    fields = ','.join("'" + name + "'" for name in ORDER_FIELDS)
    line_fields = LINE_FIELDS + (('variant_admin_graphql_api_id','variant','properties','custom_attributes') if frames else ())
    names = ','.join("'" + name + "'" for name in line_fields)
    identity = "coalesce(nullif(item->>'id',''),item->>'shopify_line_item_id','')" if frames else """coalesce(
        nullif(item->>'shopify_line_item_id',''),nullif(item->>'admin_graphql_api_id',''),item->>'id','')"""
    expression = f"""coalesce((SELECT jsonb_object_agg(key,value)
        FROM jsonb_each(coalesce({source},'{{}}'::jsonb)) WHERE key=ANY(ARRAY[{fields}])),'{{}}'::jsonb)
      || jsonb_build_object(
        'customer',jsonb_build_object('id',{source}#>'{{customer,id}}'),
        'refunds',CASE WHEN coalesce(nullif({source}->'refunds','null'::jsonb),'[]'::jsonb) IN ('[]','{{}}','false','""')
            THEN '[]'::jsonb ELSE '[{{}}]'::jsonb END,
        'line_items',coalesce((SELECT jsonb_agg(
            (SELECT jsonb_object_agg(key,value) FROM jsonb_each(item) WHERE key=ANY(ARRAY[{names}])))
          FROM jsonb_array_elements(coalesce(nullif({source}->'line_items','null'::jsonb),'[]')) item
          WHERE regexp_replace({identity},'^.*/','')=ANY(%s::text[])),'[]'::jsonb),
        '_orders_refund',{refund}-'line_current_quantities'
          || jsonb_build_object('line_current_quantities',coalesce(
            (SELECT jsonb_object_agg(key,value) FROM jsonb_each({quantities})
              WHERE key=ANY(%s::text[])),'{{}}'::jsonb)))"""
    return expression, (line_ids, line_ids)
