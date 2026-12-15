"""Small queue composer using the same catalog, metadata and prompt builder as Ads."""
from uuid import UUID, uuid4
from threading import Lock
from time import monotonic
import logging
from crm_cache import DisplayCache
from workspace_display_cache import user_scope
import design_publish_ad as queue
import ads_catalogue


_RECORDS = DisplayCache(limit=8, byte_limit=8_000_000)
_RECORDS_LOCK = Lock()


def records(user=None, *, refresh=False):
    """Share one short-lived catalog read across opening, retrying and submitting."""
    import ads_page as ads
    key = user_scope(user)
    with _RECORDS_LOCK:
        saved = None if refresh else _RECORDS.get(key)
        if saved is not None:
            return saved
        if refresh:
            clear=getattr(ads.load_live_edition_product_rows,'clear',None)
            if clear:clear()
        started = monotonic()
        value = ads.build_ads_product_selector_records(ads.load_edition_ops_product_rows())
        # A transient empty provider result must remain immediately retryable.
        if value:
            _RECORDS.put(key, value, ttl=45)
        logging.getLogger(__name__).info('ads_picker_catalog count=%s elapsed_ms=%s',len(value),round((monotonic()-started)*1000))
        return value


def catalog(user=None, *, refresh=False):
    import ads_page as ads
    from ads_product_catalog import recommend_new_ads_category
    choices=records(user, refresh=refresh)
    products=[]
    for row in choices:
        sport=recommend_new_ads_category(row['row'],row['label'])
        country=queue.country_name(row['row'].get('primary_market')) or {
            'NFL':'USA','Baseball':'USA','Basketball':'USA','NASCAR':'USA','AFL':'Australia','NRL':'Australia',
        }.get(sport,'Australia')
        products.append(dict(id=row['identity'],name=row['label'],sport=sport,country=country))
    return dict(products=products,countries=list(queue.COUNTRIES),
                sports=[s for s in ads.CATEGORY_OPTIONS if s!='Select category'],types=['Instant Experience', ads_catalogue.TYPE])


def enqueue(user, body, *, verified_choices=None):
    import ads_page as ads
    from ads_companion_queue import enqueue as submit
    from product_upload_staff_queue import can_control_queues
    if not can_control_queues(user): raise PermissionError('A companion administrator must add queued ads.')
    request_id=str(UUID(body.get('request_id','')))
    kind=body.get('type','Instant Experience')
    if kind not in ('Instant Experience', ads_catalogue.TYPE):
        raise ValueError('Choose Instant Experience or IA + Catalogue.')
    choices=records(user) if verified_choices is None else verified_choices
    if 'home_draft' in body:
        import home_manual_ads as manual
        if not manual.permitted(user):
            raise PermissionError('Home owner access required.')
        manual.target(body['home_draft'])
        manual.product(choices, body.get('product'))
    record=next((r for r in choices if r['identity']==body.get('product')),None)
    if not record: raise ValueError('Select a current Edition Ops product.')
    selection=ads.resolve_ads_product_selector_value(record['identity'],records=choices)
    sport,country=queue.check_request(user,body.get('sport'),body.get('country'))
    result=ads.build_ads_result_record(ads._product_name_from_edition_ops_row(record['row']),sport,country,'Instant Experience',product_id=record['product_id'],
        product_url=record['product_url'],variation_token=request_id,
        product_metadata=ads.instant_experience_product_metadata_from_selection(selection,category=sport))
    if kind == ads_catalogue.TYPE:
        result = ads_catalogue.with_catalogue(result)
    if 'home_draft' in body:
        return submit(user,result,selection,request_key=request_id,home_draft=body['home_draft'])
    return submit(user,result,selection,request_key=request_id)


def render():
    import streamlit as st
    composer = st.expander('Add to queue', expanded=False, key='cq-ad-composer', on_change='rerun')
    if not composer.open:
        return
    from ads_page import current_ads_user
    with composer:
        try: data=catalog()
        except Exception:
            st.warning('Could not load products. Try again shortly.');return
        products={row['id']:row for row in data['products']}
        if not products: st.info('No eligible Edition Ops products found.');return
        product=st.selectbox('Product',list(products),index=None,format_func=lambda key:products[key]['name'],key='cq-ad-product')
        if not product:return
        row=products[product]
        if st.session_state.get('cq-ad-selected')!=product:
            st.session_state.update({'cq-ad-selected':product,'cq-ad-country':row['country'],
                'cq-ad-sport':row['sport'] or data['sports'][0],'cq-ad-request':str(uuid4())})
        with st.form('cq-ad-add'):
            a,b,c=st.columns(3)
            sport=a.selectbox('Sport',data['sports'],key='cq-ad-sport')
            country=b.selectbox('Country',data['countries'],key='cq-ad-country')
            kind=c.selectbox('Type',data['types'])
            if st.form_submit_button('Add to queue'):
                try:
                    selection=(product,sport,country,kind)
                    if st.session_state.get('cq-ad-last-input')!=selection:
                        st.session_state['cq-ad-request']=str(uuid4())
                        st.session_state['cq-ad-last-input']=selection
                    enqueue(current_ads_user(),dict(product=product,sport=sport,country=country,type=kind,request_id=st.session_state['cq-ad-request']))
                    from companion_display import invalidate
                    invalidate()
                    st.session_state['cq-ad-request']=str(uuid4())
                    st.success('Added to Ads queue.')
                except (ValueError,PermissionError) as error:st.error(str(error))


async def route(request):
    from files_upload_api import _request_user,_same_origin
    from product_upload_staff_queue import can_control_queues
    from product_upload_api import HEADERS,failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        user=await run_in_threadpool(_request_user,request,required_page='Upload Companion')
        if not can_control_queues(user):raise PermissionError('Administrator required.')
        if request.method=='GET':
            result=await run_in_threadpool(catalog, user, refresh=request.query_params.get('refresh')=='1')
        else:
            if not request.headers.get('origin') or not _same_origin(request):raise PermissionError('Request origin rejected.')
            body=await request.json()
            if not isinstance(body,dict):raise ValueError('Invalid ad request.')
            result=await run_in_threadpool(enqueue,user,body)
        return JSONResponse(result,headers=HEADERS)
    except Exception as error:return failure(error)
