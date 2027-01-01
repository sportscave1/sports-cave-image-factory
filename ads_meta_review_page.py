"""On-demand live Meta review. Saved decisions are optional Supabase context."""
from table_design import TABLE_ROW_HEIGHT
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from contextlib import nullcontext
from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
import streamlit as st
import meta_ads_client as meta
import meta_review_analysis as analysis
import meta_review_store as store
import meta_review_sync as sync_service
import meta_review_live as live
import meta_review_tables as tables
import meta_review_search as campaign_search
import meta_review_benchmarks as benchmarks
import meta_review_recency as recency
import meta_review_handoff as handoff
import meta_review_creative as creative
from ads_navigation import CREATIVE_REFRESH_PAGE_KEY, CREATIVE_REFRESH_ROUTE

aggregate_ad_metrics = analysis.aggregate_ad_metrics

def object_dict(value):
    return value if isinstance(value,dict) else {}

@st.cache_data(ttl=60, show_spinner=False)
def _load_preferences(account_id):
    return store.load_preferences(account_id)


def include_unavailable_objects(history):
    """Insights can outlive readable Meta objects. Keep those actual results visible."""
    known={kind:{str(row[kind[:-1]+'_id']) for row in history[kind]} for kind in ('campaigns','adsets','ads')}
    for insight in history['daily']:
        raw=object_dict(insight.get('raw'))
        for kind in ('campaigns','adsets','ads'):
            name=kind[:-1]
            identity=str(insight.get(name+'_id') or raw.get(name+'_id') or '')
            if not identity or identity in known[kind]: continue
            row={name+'_id':identity,name+'_name':insight.get(name+'_name') or raw.get(name+'_name'),
                 'status':'Unavailable','raw':{}}
            if kind=='ads':
                row.update(campaign_id=insight.get('campaign_id') or raw.get('campaign_id'),
                           adset_id=insight.get('adset_id') or raw.get('adset_id'),
                           raw={'creative':raw.get('_review_creative') or {}})
            history[kind].append(row)
            known[kind].add(identity)
    return history


def fmt(value, suffix=''):
    return '—' if value is None else f'{value:,.2f}{suffix}'


def build_ads(history, campaign_id=None, market='All'):
    groups = defaultdict(list)
    for row in history['daily']:
        if not row.get('country') and not row.get('placement'):
            groups[str(row['ad_id'])].append(row)
    creatives = {str(r['creative_id']): r for r in history['creatives']}
    adsets = {str(r['adset_id']): r for r in history['adsets']}
    ads = []
    country_delivery = None
    for row in history['ads']:
        if campaign_id is not None and str(row.get('campaign_id')) != str(campaign_id):
            continue
        adset = adsets.get(str(row.get('adset_id')), {})
        countries = object_dict(object_dict(object_dict(adset.get('raw')).get('targeting')).get('geo_locations')).get('countries') or []
        countries = countries if isinstance(countries,list) else []
        if market != 'All' and market not in countries:
            continue
        raw = (creatives.get(str(row.get('creative_id'))) or {}).get('raw') or (row.get('raw') or {}).get('creative') or {}
        daily = sorted(groups[str(row['ad_id'])], key=lambda r: str(r['date']))
        valid = [r['raw'] if isinstance(r.get('raw'),dict) else {} for r in daily]
        observed = [r['_review_creative'] for r in valid if r.get('_review_creative')]
        if observed:
            raw = observed[-1]
        metrics = analysis.aggregate([analysis.normalize_metrics(r) for r in valid])
        benchmark_metrics=benchmarks.graph_metrics(valid[0] if len(valid)==1 else {},website='country_delivery' in history)
        if 'country_delivery' in history:
            # Live range reports also supply the unchanged winner framework with
            # canonical Graph values; historical helper callers retain their contract.
            metrics={**metrics,**benchmark_metrics}
        if country_delivery is None:
            # Build once, only when an ad survives the filters. Retain every
            # delivery row and its order; no cross-call/account cache.
            country_delivery = defaultdict(list)
            for delivery in history.get('country_delivery', []):
                country_delivery[str(delivery.get('ad_id'))].append(delivery)
        country=benchmarks.market(country_delivery.get(str(row['ad_id']), []))
        midpoint = len(valid)//2
        previous = analysis.aggregate([analysis.normalize_metrics(r) for r in valid[:midpoint]]) if midpoint >= 3 else None
        recent = analysis.aggregate([analysis.normalize_metrics(r) for r in valid[midpoint:]]) if previous else metrics
        ads.append({**row, 'creative_metadata': raw, 'winning_creative': creative.normalize(raw), 'assets': analysis.creative_assets(raw), 'metrics': metrics,
                    'benchmark_metrics':benchmark_metrics,
                    'benchmark':benchmarks.evaluate(benchmark_metrics,benchmarks.ad_format(raw),country,history.get('currency','UNKNOWN')),
                    'adset_name': adset.get('adset_name'), 'markets': countries,
                    'previous': previous, 'recent': recent, 'days': len(valid)})
    peer_groups=defaultdict(list)
    for ad in ads: peer_groups[str(ad.get('campaign_id'))].append(ad['metrics'])
    for ad in ads:
        peers=peer_groups[str(ad.get('campaign_id'))]
        ad['decision'] = analysis.analyse(ad['metrics'], peers)
        # Live range reports have no previous period and reuse these exact
        # metrics as recent. A second identical analysis cannot add fatigue.
        if ad['previous'] is not None or ad['recent'] is not ad['metrics']:
            fatigue = analysis.analyse(ad['recent'], peers, ad['previous'])
            if fatigue['label'] == 'REFRESH CREATIVE':
                ad['decision'] = fatigue
    return ads


def metrics_card(metrics, compact=False):
    st.dataframe(tables.styled([tables.metrics_row(metrics)]),hide_index=True,width='stretch',placeholder='—',height=72,row_height=30)
    if not compact:
        with st.expander('Funnel and more metrics'):
            labels = [('Add to cart','add_to_cart'),('Cost / ATC','cost_per_atc'),('Initiate checkout','checkout'),
                      ('Cost / checkout','cost_per_checkout'),('Link clicks','inline_link_clicks'),('CTR (all clicks)','click_ctr'),('Outbound clicks','outbound_clicks'),('CPC (all clicks)','cpc'),
                      ('Cost / link click','cost_per_link_click'),('Impressions','impressions'),('Reach (one report only)','reach'),
                      ('Frequency (one report only)','frequency'),('Highest daily frequency','max_daily_frequency'),('CPM','cpm'),
                      ('Engagement','engagement'),('Reactions','reactions'),('Comments','comments'),('Shares','shares'),('Saves','saves'),
                      ('Video views','video_views'),('IE opens','instant_experience_clicks_to_open'),
                      ('IE starts','instant_experience_clicks_to_start'),('IE outbound','instant_experience_outbound_clicks')]
            st.dataframe([{'Metric':label,'Value':fmt(metrics.get(key))} for label,key in labels], hide_index=True, use_container_width=True, row_height=TABLE_ROW_HEIGHT)
            st.caption('— means unavailable. Reach is not summed across dates or ads. Revenue is Meta-attributed, not Shopify store totals.')


def apply_resolved(ad, resolved):
    from copy import deepcopy
    resolved = deepcopy(resolved)
    for card in resolved.get('cards', []):
        card['source_ad_id'] = str(ad['ad_id'])
    resolved['diagnostic'] = creative.diagnostic(resolved, campaign_id=ad.get('campaign_id', ''),
        ad_id=ad['ad_id'], displayed_count=len(resolved.get('cards') or []))
    ad['winning_creative'] = resolved
    ad['creative_metadata'] = resolved['raw']
    ad['assets'] = analysis.creative_assets(resolved['raw'])
    if resolved['creative_format'] in creative.CAROUSEL_FORMATS:
        ad['assets']['carousel'] = True
        ad['assets']['image'] = [{'value': c['image_url'], 'id': c['identity'], 'carousel': True}
                                 for c in resolved['cards'] if c['image_url']]
        texts = resolved.get('shared_primary_texts') or ([resolved['shared_primary_text']] if resolved.get('shared_primary_text') else [])
        if texts:
            ad['assets']['primary_text'] = [{'value': text, 'id': f'shared-{i}'} for i, text in enumerate(texts, 1)]
        if not ad['assets']['headline']:
            ad['assets']['headline'] = [{'value': c['headline'], 'id': c['identity']}
                                       for c in resolved['cards'] if c['headline']]
    elif resolved.get('image_url'):
        ad['assets']['image'] = [{'value': resolved['image_url'], 'id': ad['assets'].get('creative_id')}]


def resolve_selected(ad, config=None):
    config = config or meta.get_meta_config()
    identity = ad['assets'].get('creative_id')
    if not str(identity or '').isdigit():
        return ad
    cache = st.session_state.setdefault('meta-review-live-cache', {})
    entry = live.cached_read(cache, (live.scope(config), 'creative-v3', identity),
                             lambda: creative.resolve(config, identity))
    if entry.get('error'):
        previous = ad.get('winning_creative', {})
        incomplete = (previous.get('carousel_resolution_incomplete', False)
                      or previous.get('creative_format') in (*creative.CAROUSEL_FORMATS, 'DYNAMIC', 'VIDEO')
                      or bool(ad.get('assets', {}).get('carousel')))
        ad['winning_creative'] = {**previous, 'creative_format': 'UNKNOWN',
                                  'creative_format_source': 'full_creative_read_unavailable', 'cards': [],
                                  'carousel_resolution_incomplete': incomplete,
                                  'diagnostic': {**previous.get('diagnostic', {}), 'resolved_image_count': 0}}
        st.warning('Full winning creative could not be retrieved. Retry Refresh From Meta.')
    if entry.get('data') is not None and not entry.get('stale'):
        resolved = entry['data']
        apply_resolved(ad, resolved)
    return ad


def render_creative_diagnostic(ad, advanced=None):
    import os_accounts
    if not os_accounts.is_admin(st.session_state.get('sports_cave_current_user')):
        return
    resolved = ad.get('winning_creative') or {}
    with st.expander('Diagnostics', expanded=False):
        st.json(creative.diagnostic(resolved, campaign_id=ad.get('campaign_id', ''), ad_id=ad['ad_id'],
            displayed_count=len(resolved.get('cards') or []),
            handoff_count=st.session_state.get('meta-review-handoff-count-'+creative.fingerprint([ad['ad_id'], resolved]), 0)))
        st.caption('Displayed count is the complete source. Handoff count is zero until APPLY succeeds in this session.')
        for warning in resolved.get('warnings', []):
            st.caption(warning)
        if advanced and st.checkbox('Show advanced winner tools',key='meta-advanced-winner-'+str(ad['ad_id'])):
            advanced()


def ad_card(ad, *, resolved=False):
    if not resolved:
        ad = resolve_selected(ad)
    with st.container(border=True):
        st.markdown('**'+escape(str(ad.get('ad_name') or 'Selected creative'))+'**')
        if ad.get('winning_creative', {}).get('creative_format') in creative.CAROUSEL_FORMATS:
            creative.render_cards(st, ad['winning_creative'])
            creative.render_shared_primary_text(st, ad['winning_creative'])
        else:
            st.caption(creative.label(ad.get('winning_creative') or {}))
            left, right = st.columns([1,2])
            with left:
                images = ad['assets']['image']
                if images:
                    for item in images:
                        st.image(item['value'], caption='Video thumbnail' if item.get('video') else 'Thumbnail' if item.get('thumbnail') else 'Original Meta image', use_container_width=True)
                        creative.render_image_actions(st, item['value'], item.get('id') or ad['assets']['creative_id'])
                else:
                    st.caption('Original creative image unavailable. No substitute generated.')
            with right:
                for kind, title in (('primary_text','Primary text'),('headline','Headline'),('description','Description'),('cta','CTA'),('url','Destination URL')):
                    st.markdown('**'+title+'**')
                    for value in ad['assets'][kind]: st.text(value['value'])
                    if not ad['assets'][kind]: st.caption('Unavailable')
                if ad['assets']['dynamic'] or ad['assets']['carousel']:
                    st.caption('Multiple original assets/cards. Ad-level results do not prove which served combination won.')
        with st.expander('Advanced metrics',expanded=False):
            st.dataframe(tables.advanced_rows(ad.get('benchmark_metrics',ad['metrics'])),hide_index=True, row_height=TABLE_ROW_HEIGHT)


def winner_board(ads, history, context, compact=False):
    if compact:
        return simple_winner(ads,history,context)
    winner = analysis.choose_winner(ads)
    st.markdown('**Sports Cave winner**')
    if winner:
        st.caption('Automatic winning ad: '+str(winner.get('ad_name') or winner['ad_id']))
        if not compact: st.write(winner['decision']['reason'])
    else:
        st.warning('INSUFFICIENT DATA for a trustworthy automatic winner. You can explicitly choose a reference below.')
        leaders = analysis.signal_leaders(ads)
        lower, click = leaders['commercial'], leaders['click']
        if lower:
            (st.caption if compact else st.info)(f"Strongest lower-funnel signal: {lower.get('ad_name') or lower['ad_id']} · "
                f"ATC {fmt(lower['metrics'].get('add_to_cart'))} · Checkout {fmt(lower['metrics'].get('checkout'))}. "
                'Low confidence; needs more spend/data. This is not an established commercial winner.')
        if click:
            (st.caption if compact else st.info)(f"Strongest creative/click signal: {click.get('ad_name') or click['ad_id']} · "
                f"Link CTR {fmt(click['metrics'].get('ctr'), '%')} · Cost/link click {fmt(click['metrics'].get('cost_per_link_click'))}. "
                'Click strength alone does not prove purchase intent. Needs more spend/data.')
    scope = hashlib.sha256(json.dumps(context, sort_keys=True, default=str).encode()).hexdigest()[:12]
    saved = next((row['context'] for row in history['selections'] if row['action_type']=='meta_review_selection' and row['context'].get('scope')==scope), {})
    ids = [str(a['ad_id']) for a in ads]
    by_id = dict(zip(ids, ads))
    overall_options = ['Automatic'] + ids
    default = saved.get('overall', 'Automatic')
    overall = st.selectbox('Overall winning ad', overall_options,
        index=overall_options.index(default) if default in overall_options else 0,
        format_func=lambda key: 'Use automatic winner' if key=='Automatic' else str(by_id[key].get('ad_name') or key), key='review-overall-'+scope)
    selected = winner if overall == 'Automatic' else by_id[overall]
    if selected: resolve_selected(selected)
    if not selected: return
    st.caption('Selected reference: '+str(selected.get('ad_name') or selected['ad_id']))
    choices, complete = {}, {}
    component_columns = st.columns(3) if compact else [nullcontext() for _ in range(3)]
    for index, (kind, title) in enumerate((('image','Winning image'),('primary_text','Winning primary text'),('headline','Winning headline'))):
        with component_columns[index]:
            candidates = analysis.component_candidates(ads, kind, history['assets'])
            if not candidates:
                st.warning(title+' unavailable. Handoff requires original image and copy.')
                return
            direct_ads = [{**c,'ad_id':c['key'],'decision':analysis.analyse(c['metrics'], [p['metrics'] for p in candidates])} for c in candidates if c['source']=='DIRECT META ASSET RESULT']
            direct_winner = analysis.choose_winner(direct_ads)
            preferred = next((c for c in candidates if direct_winner and c['key']==direct_winner['key']), None)
            preferred = preferred or next((c for c in candidates if str(c['ad_id'])==str(selected['ad_id'])), candidates[0])
            default_key = saved.get(kind, preferred['key'])
            keys = [c['key'] for c in candidates]
            key = st.selectbox(title, keys, index=keys.index(default_key) if default_key in keys else keys.index(preferred['key']),
                format_func=lambda key, items=tuple(candidates): next((c['value'][:110]+' · Ad '+str(c['ad_id']) for c in items if c['key']==key), str(key)), key='review-'+kind+'-'+scope+'-'+selected['ad_id'])
            choice = next(c for c in candidates if c['key']==key)
            choices[kind] = choice
            if kind=='image': st.image(choice['value'], width=80 if compact else 320)
            else: st.caption(tables.preview(choice['value'],100)) if compact else st.text(choice['value'])
            st.caption(choice['source']+' · Purchases '+fmt(choice['metrics'].get('purchases'))+' · ROAS '+fmt(choice['metrics'].get('roas')))
            if choice.get('evidence_dates'):
                dates=choice['evidence_dates']
                st.caption(f"Asset reports cover {len(dates)} dates, {dates[0]} to {dates[-1]}. Last observed: {choice.get('last_observed') or 'unavailable'}.")
            own = [c for c in candidates if str(c['ad_id'])==str(selected['ad_id'])]
            if len(own)==1: complete[kind] = own[0]
            elif own:
                st.caption('Select the '+kind.replace('_',' ')+' reference from this multi-asset ad. The complete served combination is unconfirmed.')
                own_key=st.selectbox('Complete-ad '+kind.replace('_',' '),[c['key'] for c in own],format_func=lambda k, items=tuple(own):next((c['value'][:100] for c in items if c['key']==k),str(k)),key='review-own-'+kind+'-'+scope+'-'+selected['ad_id'])
                complete[kind]=next(c for c in own if c['key']==own_key)
    actor = str((st.session_state.get('sports_cave_current_user') or {}).get('id') or 'sports_cave_os')
    action_columns = st.columns(3) if compact else [st,st,st]
    if action_columns[0].button('Save winner selection'):
        try:
            store.save_selection({**context,'scope':scope,'overall':overall, **{k:v['key'] for k,v in choices.items()}},actor)
            _load_preferences.clear(context['account_id'])
            st.success('Internal winner selection saved to Supabase.')
        except Exception as error: st.error(sync_service.safe_error(error))
    st.caption('Refresh Winning Ad preserves this ad’s reference. Best Components creates an untested mix. Neither action publishes.')
    for index, (label, mode, values) in enumerate((('Refresh Winning Ad','complete_ad',complete),('Build From Best Components','best_components',choices))):
        if action_columns[index+1].button(label, disabled=len(values)!=3 or (selected.get('winning_creative', {}).get('creative_format') in ('DYNAMIC', 'VIDEO') or selected.get('winning_creative', {}).get('carousel_resolution_incomplete', False)), type='primary' if mode=='complete_ad' else 'secondary'):
            try:
                mapping = next((m for m in history['mapping'] if str(m['ad_id'])==str(selected['ad_id'])), {})
                package = handoff.build_package(selected, values, {**context,'product_mapping':mapping}, mode)
                with st.spinner('Saving original winner reference…'): handoff.queue(package, st.session_state, actor)
                st.session_state['current_page'] = CREATIVE_REFRESH_ROUTE
                st.session_state['selected_page'] = CREATIVE_REFRESH_ROUTE
                st.session_state['current_page_source'] = 'meta-review-winner'
                st.query_params['page'] = CREATIVE_REFRESH_PAGE_KEY
                st.rerun()
            except Exception as error: st.error(sync_service.safe_error(error))


def simple_winner(ads,history,context,selected=None):
    winner=analysis.choose_winner(ads)
    scope=hashlib.sha256(json.dumps(context,sort_keys=True,default=str).encode()).hexdigest()[:12]
    key='va-winner-'+str(context['campaign_id'])
    ids=[a['ad_id'] for a in ads]; by_id={a['ad_id']:a for a in ads}
    saved=next((r['context'].get('overall','Automatic') for r in history['selections'] if r['action_type']=='meta_review_selection' and r['context'].get('scope')==scope),'Automatic')
    options=['Automatic']+ids
    if st.session_state.get(key) not in options: st.session_state[key]=saved if saved in options else 'Automatic'
    if selected is not None:
        chosen = selected['ad_id']
    else:
        chosen=st.selectbox('Winner to use',options,key=key,format_func=lambda value:
            ('Automatic Best Ad — '+str(winner.get('ad_name') or winner['ad_id']) if winner else 'Automatic Best Ad — Insufficient data') if value=='Automatic' else str(by_id[value].get('ad_name') or value))
        selected=winner if chosen=='Automatic' else by_id[chosen]
    complete={}
    if selected:
        resolve_selected(selected)
        resolved = selected.get('winning_creative') or {}
        for kind in ('image','primary_text','headline'):
            candidates=[c for c in analysis.component_candidates(ads,kind,history['assets']) if str(c['ad_id'])==str(selected['ad_id'])]
            # The carrier image is for the existing archive contract only. Every
            # fixed carousel card/copy pair is already in the resolved creative.
            if candidates and resolved.get('creative_format') in creative.CAROUSEL_FORMATS: complete[kind]=candidates[0]
            elif len(candidates)==1: complete[kind]=candidates[0]
            elif candidates:
                choice=st.selectbox('Choose original '+kind.replace('_',' '),[c['key'] for c in candidates],
                    format_func=lambda k,items=candidates:next(c['value'][:100] for c in items if c['key']==k),key=key+'-'+selected['ad_id']+'-'+kind)
                complete[kind]=next(c for c in candidates if c['key']==choice)
    else: st.caption('Insufficient data. Select an ad explicitly to use it as a reference.')
    actor=str((st.session_state.get('sports_cave_current_user') or {}).get('id') or 'sports_cave_os')
    reference_key=scope+'-'+hashlib.sha256(json.dumps({'chosen':chosen,'complete':complete,'creative':(selected or {}).get('winning_creative'), 'mapping':history['mapping']},sort_keys=True,default=str).encode()).hexdigest()[:12]
    resolved = (selected or {}).get('winning_creative', {})
    unsupported = resolved.get('creative_format') in ('DYNAMIC', 'VIDEO') or resolved.get('carousel_resolution_incomplete', False)
    if unsupported: st.caption('This format has no supported fixed-card refresh mapping.')
    actions = st.columns(2, gap='small')
    if actions[0].button('APPLY TO CREATIVE REFRESH',type='primary',disabled=not selected or len(complete)!=3 or unsupported,key='va-apply-'+scope):
        try:
            b=selected.get('benchmark') or {}
            mapping=next((m for m in history['mapping'] if str(m['ad_id'])==str(selected['ad_id'])),{})
            package=handoff.build_package(selected,complete,{**context,'product_mapping':mapping,
                'market':b.get('country','UNKNOWN'),'format':b.get('format','UNKNOWN'),
                'recommendation_context':b,'last_sale':selected.get('recency',{})},'complete_ad')
            if handoff.resolve_campaign_type(package)['campaign_type'] == 'Instant Experience':
                from ads_refresh_companion import enqueue_from_review
                user = st.session_state.get('sports_cave_current_user') or {}
                with st.spinner('Adding winning ad to the creative refresh queue…'):
                    receipt = enqueue_from_review(user, package)
                st.session_state['va-refresh-queued-'+reference_key] = receipt
            elif not st.session_state.get('va-handoff-link-'+reference_key):
                with st.spinner('Saving winning image and reference…'):
                    st.session_state['va-handoff-link-'+reference_key]=handoff.queue_link(package,actor)
                    st.session_state['meta-review-handoff-count-'+creative.fingerprint([selected['ad_id'], resolved])] = len(package.get('carousel_cards') or [])
        except Exception as error: st.error(sync_service.safe_error(error))
    url=st.session_state.get('va-handoff-link-'+reference_key)
    receipt = st.session_state.get('va-refresh-queued-'+reference_key)
    if receipt:
        if receipt['active']:
            st.success('Creative refresh added to the Ads queue. The companion uses this winning banner and creates paused Meta ads for review.')
        elif receipt.get('detail'):
            st.warning(receipt['detail'])
        else:
            st.info(receipt['label'])
        actions[1].link_button('VIEW QUEUED REFRESH', '/?page=ads&ads_queue_job='+receipt['id'])
    if url:
        actions[1].link_button('OPEN CREATIVE REFRESH',url)
    if selected:
        ad_card(selected, resolved=True)
        render_creative_diagnostic(selected, advanced=lambda: winner_board(ads,history,context,compact=False))


def live_status(entry, label):
    if entry['error']:
        st.warning('Meta connection warning · '+entry['error'], icon='⚠️')
    if entry.get('refreshed_at'):
        stamp = datetime.fromisoformat(entry['refreshed_at']).astimezone(ZoneInfo('Australia/Sydney'))
        source = 'STALE CACHED META' if entry['stale'] else 'LIVE META · brief cache'
        st.caption(f"{label} · {source} · Refreshed {stamp:%d %b %Y %I:%M:%S %p %Z}")


def dismiss_campaign():
    st.session_state['meta-review-table-epoch'] = st.session_state.get('meta-review-table-epoch',0)+1


@st.dialog('Campaign review', width='large', on_dismiss=dismiss_campaign)
def campaign_popup(config, campaign, since, until):
    render_campaign_details(config, campaign, since, until)


def render_campaign_details(config, campaign, since, until):
    cid=campaign['campaign_id']
    cache=st.session_state.setdefault('meta-review-live-cache',{})
    st.markdown('<h3 class="meta-review-modal-marker">'+escape(str(campaign.get('campaign_name') or cid))+'</h3>',unsafe_allow_html=True)
    stamp=tables.started(campaign)
    st.caption(f"{campaign.get('effective_status') or campaign.get('status') or 'Unknown'} · Started {stamp:%d %b %Y}" if stamp else (campaign.get('status') or 'Unknown'))
    with st.spinner('Reading selected campaign…'):
        entry=live.cached_read(cache,(live.scope(config),'campaign',cid,since,until),
            lambda:live.load_campaign(config,cid,since,until))
    live_status(entry, 'Campaign ads')
    if entry['data'] is None: return
    history=entry['data']
    history['currency']=(campaign.get('benchmark') or {}).get('currency','UNKNOWN')
    aid=config['ad_account_id'].removeprefix('act_')
    try:
        preferences=_load_preferences(aid)
        # Persistence may supply decisions/mapping only, never Graph performance.
        for key in ('selections','mapping'): history[key]=preferences.get(key,[])
    except Exception:
        st.warning('Saved Sports Cave selections/mapping are unavailable. Live Meta review remains available; saving a selection or handoff requires storage.')
    ads=build_ads(history,cid)
    for ad in ads:
        key = (live.scope(config), 'creative', ad['assets'].get('creative_id'))
        cached = cache.get(key) or {}
        if cached.get('data') and not cached.get('stale') and cached.get('expires', 0) > live.time.monotonic():
            apply_resolved(ad, cached['data'])
    if not ads:
        st.info('No readable ads returned for this campaign.')
        return
    campaign['creative_format'] = creative.campaign_format([a['winning_creative'] for a in ads])
    formats={ad['benchmark']['format'] for ad in ads}
    format=next(iter(formats)) if len(formats)==1 else 'UNKNOWN'
    current=campaign.get('benchmark') or {}
    campaign['benchmark']=benchmarks.evaluate(campaign.get('metrics') or {},format,current.get('country','UNKNOWN'),current.get('currency','UNKNOWN'))
    sale_entry=live.cached_read(cache,(live.scope(config),'last-sale-ads',cid),
        lambda:recency.load(config,cid,'ad',campaign.get('account_timezone','Australia/Sydney')))
    for ad in ads: ad['recency']=recency.signal({**ad,'metrics':ad.get('benchmark_metrics',ad['metrics'])},sale_entry['data'])
    summary=tables.va_campaign_rows([campaign])[0]
    summary={k:summary[k] for k in ('Spend','Sales','ROAS','CPA','CPC','Last Sale')}
    st.dataframe(tables.va_styled([summary],[campaign]),hide_index=True,placeholder='—',width='stretch',height=72,row_height=30,
        column_config={**{k:st.column_config.Column(width='small',help=tables.HELP.get(k)) for k in ('Spend','Sales','ROAS','CPA','CPC')},
            'Last Sale':st.column_config.Column(width='medium'),'Action':st.column_config.Column(width='medium')})
    # Enrich only this brief live overview cache with already-read format evidence.
    for key,cached in cache.items():
        if key[:2]==(live.scope(config),'overview') and cached.get('data'):
            for item in cached['data'].get('campaigns',[]):
                if item['campaign_id']==cid:
                    item['benchmark']=campaign['benchmark']
                    item['creative_format']=campaign['creative_format']
    render_creative_selection(ads,history,{'account_id':aid,'campaign_id':cid,'campaign_name':campaign.get('campaign_name'),
        'market':'All','date_range':f'{since or "available"} — {until}'})


@st.fragment
def render_creative_selection(ads,history,context):
    """Selection reruns only the ad UI, not campaign loading/aggregation."""
    cid=context['campaign_id']
    st.caption('Select an ad to use as your creative reference.')
    event=st.dataframe(tables.va_styled(tables.va_ad_rows(ads),ads),hide_index=True,width='stretch',placeholder='—',
        height=min(285,36+48*len(ads)),row_height=48,on_select='rerun',selection_mode='single-row',
        key='meta-review-creative-table-'+cid,
        column_order=['Creative','Ad','Format','Sales','ROAS','CPA','CTR','ATC','Checkout','Last Sale','Action'],
        column_config={**{k:st.column_config.Column(help=v) for k,v in tables.HELP.items()},'Creative':st.column_config.ImageColumn(width=76,pinned=True),
            'Ad':st.column_config.TextColumn(width=180,pinned=True),
            'Primary Text':st.column_config.TextColumn(width=210),
            'Headline':st.column_config.TextColumn(width=170),
            'Result':st.column_config.TextColumn(width=190)})
    selected=tables.selected_row(event,ads)
    if selected:
        selection_key='va-table-selected-'+cid
        if st.session_state.get(selection_key)!=selected['ad_id']:
            st.session_state['va-winner-'+cid]=selected['ad_id']
            st.session_state[selection_key]=selected['ad_id']
    with st.container(key='meta-review-winner-controls'):
        simple_winner(ads,history,context,selected=selected)
    saved=[r for r in history['selections'] if r['action_type']=='meta_review_handoff' and str(r['context'].get('campaign_id'))==str(cid)]
    if saved:
        with st.expander('Saved winner handoffs'):
            chosen=st.selectbox('Saved reference',range(len(saved)),format_func=lambda i:f"{saved[i]['context'].get('ad_name')} · {saved[i].get('created_at')}")
            if st.button('Open saved winner in Creative Refresh'):
                st.session_state[handoff.PENDING]=saved[chosen]['context']
                st.session_state['current_page']=CREATIVE_REFRESH_ROUTE
                st.session_state['selected_page']=CREATIVE_REFRESH_ROUTE
                st.query_params['page']=CREATIVE_REFRESH_PAGE_KEY
                st.rerun()


def refresh_saved_performance(authorize, days):
    """Explicit local reporting write; recheck current OS access before any I/O."""
    import os_accounts
    if not callable(authorize) or not os_accounts.can_access_page(authorize(), 'ads_meta_review'):
        raise PermissionError('Current Meta Review access is required.')
    if type(days) is not int or not 1 <= days <= 31:
        raise ValueError('Choose 1–31 completed account-calendar days.')
    return sync_service.sync_reporting(days=days)


def render_saved_performance(config, authorize):
    if authorize is None:
        return
    with st.expander('Saved daily performance', expanded=False):
        st.caption('Explicitly refresh OS reporting data from Meta. Uses completed days in the ad account timezone; today is excluded. The live campaign report has its own refresh.')
        days = st.number_input('Completed account days', min_value=1, max_value=31, value=1, step=1)
        if st.button('Sync saved performance', disabled=not config.get('configured')):
            try:
                with st.spinner('Saving completed daily performance…'):
                    result = refresh_saved_performance(authorize, days)
                st.session_state['meta-review-saved-result'] = (live.scope(config), result)
            except PermissionError:
                st.error('Current Meta Review access is required. Sign in again or contact an administrator.')
            except Exception as error:
                st.error(sync_service.safe_error(error))
        saved = st.session_state.get('meta-review-saved-result')
        if saved and saved[0] == live.scope(config):
            report = saved[1]['reporting']
            st.success(f"Last successful save: {report['since']} — {report['until']} · {report['timezone']} · {report['currency']}")
            st.caption(f"Captured {report['captured_at']} · Meta-attributed revenue, impression reporting time. {report['attribution_windows']}")
            for warning in saved[1].get('warnings', []):
                st.warning(warning)


_first_sale_reads = ThreadPoolExecutor(max_workers=2, thread_name_prefix='meta-first-sales')


def _overview_entry(cache, config, account_scope, since, until):
    overview_key = (account_scope, 'overview', since, until)
    sale_key = (account_scope, 'last-sale-campaigns')
    pending = None

    def start_sales(zone):
        nonlocal pending
        # Only a private dict crosses into the worker. Publish its result on
        # the UI thread after the primary report succeeds. Refresh and stale
        # cases keep their previous sequencing and fallback rules.
        pending = _first_sale_reads.submit(live.cached_read, {}, sale_key,
            lambda: recency.load(config, config['ad_account_id'], 'campaign', zone))

    first = overview_key not in cache and sale_key not in cache
    token = live.AFTER_COUNTRY.set(start_sales if first else None)
    try:
        entry = live.cached_read(cache, overview_key, lambda: live.load_overview(config, since, until))
    finally:
        live.AFTER_COUNTRY.reset(token)
    if entry['error'] and pending is not None:
        pending.cancel()
        pending = None
    return entry, pending


def render_page(authorize=None):
    st.markdown('<span class="meta-review-page-marker"></span>',unsafe_allow_html=True)
    st.title('Meta Review')
    st.markdown("""<style>
    .stMainBlockContainer:has(.meta-review-page-marker) { padding-top:calc(var(--sc-topbar-height, 0px) + .75rem) !important; padding-inline:clamp(20px,2vw,32px); max-width:none; }
    .stMainBlockContainer:has(.meta-review-page-marker) > [data-testid="stVerticalBlock"] { gap:.65rem; }
    [data-testid="stElementContainer"]:has(.meta-review-page-marker) { display:none; }
    .stMainBlockContainer:has(.meta-review-page-marker) h1 { padding-top:0; padding-bottom:.4rem; font-size:1.8rem; }
    .st-key-meta-review-toolbar [data-testid="stHorizontalBlock"] { gap:.65rem; align-items:end; }
    .st-key-meta-review-toolbar button, .st-key-meta-review-toolbar input { min-height:38px; }
    .stMainBlockContainer:has(.meta-review-page-marker) { font-family:'Segoe UI',system-ui,sans-serif; }
    .stMainBlockContainer:has(.meta-review-page-marker) [data-testid="stDataFrame"] { border:1px solid #dedede; border-radius:4px; overflow:hidden; }
    .st-key-meta-review-toolbar { padding:8px 0; border-bottom:1px solid #e5e5e5; }
    .st-key-meta-review-toolbar button:focus-visible { outline:2px solid #96732e; outline-offset:2px; }
    .st-key-meta-review-toolbar [data-baseweb="input"], .st-key-meta-review-toolbar [data-baseweb="select"] > div { background:#fff; border-color:#d8d8d8; border-radius:4px; }
    .st-key-meta-review-toolbar [data-baseweb="input"]:focus-within { border-color:#96732e; box-shadow:0 0 0 1px #96732e; }
    .stMainBlockContainer:has(.meta-review-page-marker) [data-testid="stAlert"] { padding:.4rem .65rem; border:1px solid #e4ddc9; background:#faf8f0; border-radius:4px; }
    .st-key-meta-review-toolbar button[kind="primary"] { background:#b99448; border-color:#b99448; color:#171510; white-space:nowrap; }
    .st-key-meta-review-winner-controls button[kind="primary"] { background:#b99448; border-color:#b99448; color:#171510; }
    @media (max-width:1100px) {
      .st-key-meta-review-toolbar [data-testid="stHorizontalBlock"] { flex-wrap:wrap; }
      .st-key-meta-review-toolbar [data-testid="stColumn"] { min-width:220px; flex:1 1 40%; }
    }
    @media (max-width:600px) {
      .st-key-meta-review-toolbar [data-testid="stColumn"] { min-width:0; flex:1 1 100%; }
      .stMainBlockContainer:has(.meta-review-page-marker) { padding-inline:12px; }
    }
    div[role="dialog"]:has(.meta-review-modal-marker) {
        width:min(96vw,1380px); max-width:96vw; max-height:92vh; overflow-y:auto;
    }
    div[role="dialog"]:has(.meta-review-modal-marker) [data-testid="stVerticalBlock"] { gap:.45rem; }
    div[role="dialog"]:has(.meta-review-modal-marker) h3 { font-size:1.2rem;padding:.15rem 0; }
    div[role="dialog"]:has(.meta-review-modal-marker) [data-testid="stVerticalBlockBorderWrapper"] { padding:.45rem; }
    div[role="dialog"]:has(.meta-review-modal-marker) [data-testid="stCaptionContainer"] p { margin-bottom:.15rem; }
    </style>""",unsafe_allow_html=True)
    config=meta.get_meta_config()
    render_saved_performance(config, authorize)
    account_scope=live.scope(config)
    cache=st.session_state.setdefault('meta-review-live-cache',{})
    if st.session_state.get('meta-review-live-scope')!=account_scope:
        cache.clear()
        st.session_state['meta-review-live-scope']=account_scope
        dismiss_campaign()
    today=datetime.now(ZoneInfo('Australia/Sydney')).date()
    period=st.session_state.get('meta-review-period',campaign_search.reporting_default(today))
    if len(period)!=2:
        render_campaign_list([],config,account_scope,period,today)
        return
    since,until=period
    if not config.get('configured'):
        render_campaign_list([],config,account_scope,period,today,failed=True)
        st.caption('Meta connection unavailable · Configure the existing account connection.')
        st.dataframe([],column_order=['Campaign','Status','Started']+[label for label,_ in tables.METRICS],hide_index=True,width='stretch',placeholder='—', row_height=TABLE_ROW_HEIGHT)
        return
    # Page-scoped only: metadata and one campaign-level Insights edge. Never startup/ad downloads.
    with st.spinner('Reading campaign overview…'):
        entry, pending_sales = _overview_entry(cache, config, account_scope, since, until)
    data=entry['data']
    account=(data or {}).get('account',{})
    live_status(entry, 'Campaign report')
    if data is None or not data['campaigns']:
        render_campaign_list([],config,account_scope,period,today,failed=bool(entry['error']),cached_empty=bool(entry['stale']))
        return
    if entry['stale']:
        # Keep the complete prior view; don't combine failed-period totals with
        # newly fetched supplemental observations or trigger optional reads.
        render_campaign_list(data['campaigns'],config,account_scope,period,today)
        return
    preview=st.empty()
    sale_key=(account_scope,'last-sale-campaigns')
    if (cache.get(sale_key) or {}).get('expires',0)<=live.time.monotonic():
        # Stream complete primary metrics before the optional conversion-hour
        # request. This temporary read-only grid is replaced in-place below.
        with preview.container():
            st.caption('Campaign totals loaded · Checking recent sales…')
            pending=tables.va_campaign_rows(tables.sort_campaigns(data['campaigns']))
            for item in pending:
                item['Last Sale']='Checking…'
                item['Action']='Checking recent sales…'
            st.dataframe(tables.va_styled(pending,[]),hide_index=True,width='stretch',
                         placeholder='—',height=min(660,40+32*len(pending)),row_height=32)
    if pending_sales is not None:
        sale_entry = live.store_entry(cache, sale_key, pending_sales.result())
    else:
        sale_entry=live.cached_read(cache,sale_key,
            lambda:recency.load(config,config['ad_account_id'],'campaign',account.get('timezone_name') or 'Australia/Sydney'))
    for row in data['campaigns']:
        row['recency']=recency.signal(row,sale_entry['data'])
        row['account_timezone']=account.get('timezone_name') or 'Australia/Sydney'
    cache[(account_scope,'overview',since,until)]['data']=deepcopy(data)
    preview.empty()
    render_campaign_list(data['campaigns'],config,account_scope,period,today)


@st.fragment
def render_campaign_list(campaigns,config,account_scope,period,today,failed=False,cached_empty=False):
    with st.container(key='meta-review-toolbar'):
        controls=st.columns([1.1,2.5,1.1,1.8],vertical_alignment='bottom',gap='small')
        refresh=controls[0].button('Refresh From Meta',type='primary',disabled=not config.get('configured'))
        query=controls[1].text_input('Search campaigns',placeholder='Search campaigns…',label_visibility='collapsed',key='meta-review-search')
        sort_by=controls[2].selectbox('Sort By',tables.SORT_OPTIONS,key='meta-review-sort')
        selected_period=controls[3].date_input('Reporting period',value=campaign_search.reporting_default(today),max_value=today,format='DD/MM/YYYY',key='meta-review-period')
    if refresh:
        live.invalidate(st.session_state['meta-review-live-cache'],account_scope)
        dismiss_campaign()
        st.rerun()
    if tuple(selected_period)!=tuple(period):
        dismiss_campaign()
        st.rerun()
    if len(selected_period)!=2:
        st.info('Select both the start and end of the reporting period.')
        return
    since,until=selected_period
    rows=campaign_search.search_campaigns(tables.sort_campaigns(campaigns,sort_by),query)
    if not rows:
        if failed:
            st.caption('The cached report contains no campaigns; the current request failed. Use Refresh From Meta to check this scope again.' if cached_empty else
                       'No complete report is available for this account and reporting period. Use Refresh From Meta to retry.')
        else:
            st.info('No matching campaigns.' if query.strip() else 'No campaigns matched the selected reporting scope.')
        return
    search_key='-'+hashlib.sha256(query.encode()).hexdigest()[:12] if query else ''
    key=f"meta-review-campaign-table-{sort_by}-{since}-{until}-{st.session_state.get('meta-review-table-epoch',0)}{search_key}"
    event=st.dataframe(tables.va_styled(tables.va_campaign_rows(rows),rows),hide_index=True,width='stretch',placeholder='—',
        height=min(660,40+32*len(rows)),row_height=32,on_select='rerun',selection_mode=['single-row','single-cell'],key=key,
        column_config={'Campaign':st.column_config.TextColumn(width=280,pinned=True),
            **{label:st.column_config.NumberColumn(width=65) for label,_ in tables.VA_CAMPAIGN_METRICS},
            'Status':st.column_config.TextColumn(width=90),'Last Sale':st.column_config.TextColumn(width=155,help='Supplemental Meta conversion-hour report. Approximate hour ranges; unavailable when unsupported.'),
            'Action':st.column_config.TextColumn(width=150,help='Recommendation only. Never changes Meta status.')})
    with st.expander('Advanced metrics',expanded=False):
        advanced=[{'Campaign':r.get('campaign_name'),**{x['Metric']:x['Value'] for x in tables.advanced_rows(r.get('metrics') or {},campaign=True)}} for r in rows]
        st.dataframe(advanced,hide_index=True,placeholder='—',width='stretch', row_height=TABLE_ROW_HEIGHT)
    selected=tables.selected_row(event,rows)
    if selected:
        campaign_popup(config,selected,since,until)
