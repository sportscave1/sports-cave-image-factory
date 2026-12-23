"""Campaign-specific market counts and timing; no infrastructure controls."""
from datetime import date, time as local_time, timedelta
import streamlit as st
from crm_campaign_markets import MARKET_LABELS, audience

@st.fragment
def market_control(shop,store,doc,key):
    # Polling reruns only this small fragment, never the editor or preview.
    from crm_segment_counts import COUNTS
    state=COUNTS.display(shop,store,doc.get('smart_hours',16))
    counts=state['counts'];previous=doc['market']
    advanced=not doc.get('market_audience')
    doc['market']=st.selectbox('Location',list(MARKET_LABELS),index=list(MARKET_LABELS).index(previous),
        format_func=lambda m:MARKET_LABELS[m]+' · '+(format(counts[m],',') if m in counts else '—' if state['error'] else '…'),key=key+'market')
    selected=audience(doc['market'])
    if not advanced:
        if doc.get('audience')!=selected:doc['counts']={}
        doc['audience']=selected
    else:st.caption('Saved advanced audience preserved. Buyer segments require a location-based campaign.')
    from crm_buyer_segments import CATALOGUE
    catalogue=CATALOGUE.display(shop,store)
    options=catalogue['snapshot'];old=list(doc.get('shopify_segment_ids',[]))
    if doc.get('campaign_key','').startswith('sc_journal_'):
        # Catalogue hydration changes widget labels. A Journal audience is bound to
        # its edition, so never round-trip its saved ID through a multiselect.
        tags=doc.get('tags') or []
        if len(old)!=1 or len(tags)!=2 or tags[0]!='Journal' or doc.get('shopify_segment_store')!=shop.namespace:
            st.error('Journal buyer segment missing or changed. Delivery blocked.')
        else:
            st.text('Journal segment · '+tags[1])
            if old[0] not in options:
                st.caption('Saved buyer segment retained while Shopify verifies the audience.')
            elif options[old[0]]['name']!=tags[1]:
                st.warning('Shopify segment name changed. Check the Journal audience before delivery.')
            else:
                st.caption('Only buyers in this segment and the selected location are included.')
    else:
        choices=list(options)+[i for i in old if i not in options]
        current=st.multiselect('Segments',choices,default=old,
            format_func=lambda i:options.get(i,{}).get('name','Unavailable · '+i.rsplit('/',1)[-1]),
            placeholder='None selected · all sporting interests',key=key+'buyer-segments',disabled=advanced)
        if current!=old:
            doc['shopify_segment_ids']=current
            doc['shopify_segment_store']=shop.namespace
            doc['counts']={};doc['copy_reviewed']=False
        if current:
            st.caption(str(len(current))+' selected · match any selected segment')
        if any(i not in options for i in old):st.warning('A saved segment is unavailable or still loading. Selection preserved; sending requires verification.')
    if catalogue['error']:st.caption('Shopify segment sync delayed; cached options may be stale.')
    elif not options:st.caption('Loading Shopify buyer segments…')
    elif any(r.get('missing') for r in options.values()):st.warning('Some expected Shopify buyer segments are missing. Review synchronization before release.')
    if options:
        from datetime import datetime,timezone
        stamp=next(iter(options.values()))['checked_at']
        stale=(datetime.now(timezone.utc)-datetime.fromisoformat(stamp)).total_seconds()>300
        st.caption(('Stale Shopify sync: ' if stale else 'Last Shopify sync: ')+datetime.fromisoformat(stamp).strftime('%d %b %H:%M UTC'))
    delay = verification_control(shop, store, doc, key)
    if state['error']:st.caption('Audience refresh delayed. Last available counts are shown; sending still requires current eligibility.')
    if doc['market']!=previous:
        doc['copy_reviewed']=False
        from crm_campaign_recovery import flush_current
        flush_current()
        st.rerun() # User selection can affect catalogue prices; hydration cannot.
    # Reuse the visible-control timer. Streamlit's periodic fragment event can
    # outlive this lazy tab and keep targeting its removed fragment identifier.
    poll=key+'market-poll'
    st.html('<style>.st-key-'+poll+'{display:none}</style>')
    with st.container(key=poll):st.button('Refresh segment counts',key=poll+'-tick')
    from crm_campaign_home import arm_home_poll
    arm_home_poll(key=poll,seconds=min(delay,2) if state.get('pending') else delay)


def release_forecast(release, stale):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    zone=ZoneInfo('Australia/Sydney')
    def local(stamp):
        return datetime.fromtimestamp(stamp,zone).strftime('%d %b, %I:%M:%S %p %Z')
    if stale:
        st.caption('Updating Smart Sending times…')
        return
    st.caption(f"Smart Sending · {release['hours']}-hour window")
    st.caption(f"Up to {release['total']:,} more eligible by {local(release['last'])}")
    with st.expander('Upcoming eligibility'):
        for stamp,count in release['upcoming']:
            st.caption(f"{local(stamp)} · +{count:,}")
        st.caption('Sydney time. New sends, opt-outs and suppressions can change this forecast.')


def schedule_projection(summary,timing):
    """Forecast only. This number never changes the approved recipient set."""
    from crm_campaign_schedule import due
    from crm_logic import now
    if timing.get('mode')!='schedule' or timing.get('time_basis')!='campaign_timezone':
        return None
    try:
        when=due(timing,timing.get('timezone'))
    except ValueError:
        return None
    if when<=now():return None
    release=summary.get('smart_release') or {}
    if not release:
        return None if summary['excluded'].get('smart_sending') else (summary['eligible'],0)
    # Older summaries carry only the first five release times.
    if when.timestamp()>=release['last']:
        added=release['total']
    elif when.timestamp()<release['first']:
        added=0
    elif 'buckets' in release:
        added=sum(n for expiry,n in release['buckets'] if expiry<=when.timestamp())
    else:
        return None
    return summary['eligible']+added,added


def verification_control(shop, store, doc, key):
    from crm_campaign_audience_jobs import DISPLAY, ERRORS, ATTEMPTS
    from crm_logic import date as parse_date
    # The button event reruns its own widget owner, including on full app loads.
    flag = key+'audience-refresh'
    job = DISPLAY.read(shop,store,doc,refresh=st.session_state.pop(flag,False))
    summary = job.get('summary')
    state = job['status']
    pending = state in ('queued','running')
    with st.container(border=True):
        title = 'Ready' if state=='ready' else 'Failed' if state=='failed' else 'Calculating'
        if summary:
            stale = state!='ready'
            st.markdown(f"**{summary['eligible']:,} eligible** · {'Stale · ' if stale else ''}{title}")
            checked = parse_date(summary['checked_at']).strftime('%d %b %Y, %H:%M UTC')
            st.caption(f"{summary['members']:,} members · {sum(summary['excluded'].values()):,} excluded")
            st.caption('Last checked '+checked)
            if summary.get('smart_release'):
                release_forecast(summary['smart_release'],stale)
            timing=doc.get('send_timing') or {}
            if not stale and timing.get('mode')=='schedule':
                forecast=schedule_projection(summary,timing)
                if forecast:
                    eligible,additional=forecast
                    st.markdown(f"**Projected at send time · {eligible:,} eligible**")
                    st.caption(f"Up to {additional:,} Smart Sending holds expire by then. "
                               "Review again after expiry to include them. Scheduled lists cannot grow.")
                else:
                    st.caption('One forecast requires a valid future campaign timezone. Each local send is checked when due.')
            if summary['excluded']:
                with st.expander('Exclusion details'):
                    for reason, count in sorted(summary['excluded'].items()):
                        st.caption(f"{reason.replace('_',' ').capitalize()} · {count:,}")
        else:
            st.markdown('**Audience verification · '+title+'**')
        if pending:
            if job.get('attempt'):
                st.caption(f"Checking eligibility · Attempt {job['attempt']} of {ATTEMPTS}")
            else: st.caption('Checking consent, suppressions and duplicate addresses…')
        if job.get('error'):
            st.caption(ERRORS.get(job['error'],ERRORS['service']))
        if not pending:
            st.button('Retry verification' if state=='failed' else 'Refresh eligibility',
                      key=key+'audience-retry',on_click=st.session_state.__setitem__,args=(flag,True))
        st.caption('Sending requires a fresh recipient review.')
    if pending:
        import time
        return .4 if time.time()-job.get('requested',time.time())<6 else 1
    if summary and state=='ready' and summary.get('smart_release'):
        import time
        return max(1,min(10,summary['smart_release']['first']-time.time()))
    return 10


def timing_control(doc,key,*,schedule_only=False):
    from crm_campaign_schedule import ZONES,DEFAULTS,summary
    value=doc.get('send_timing',{'mode':'now'})
    selected='Schedule'
    if not schedule_only:
        with st.container(key='crm-send-timing'):
            selected=st.radio('Send timing',('Send now','Schedule'),index=int(value['mode']=='schedule'),key=key+'timing',horizontal=True)
    if selected=='Send now':doc['send_timing']={'mode':'now'};return
    a,b=st.columns(2)
    day=a.date_input('Date',date.fromisoformat(value['date']) if value.get('date') else date.today()+timedelta(days=1),key=key+'date')
    hour=b.time_input('Send time',local_time.fromisoformat(value.get('time','07:00')),key=key+'time')
    # Existing recipient-local drafts remain explicitly labelled until edited.
    old_local=value.get('mode')=='schedule' and value.get('time_basis','recipient_local')=='recipient_local'
    basis=st.selectbox('Time basis',('Campaign timezone','Each recipient’s own timezone'),index=int(old_local),key=key+'basis')
    timing={'mode':'schedule','policy_version':2,'time_basis':'campaign_timezone' if basis=='Campaign timezone' else 'recipient_local',
            'date':day.isoformat(),'time':hour.strftime('%H:%M')}
    if basis=='Campaign timezone':
        market=doc.get('market','AU');zones=ZONES.get(market)
        if zones:
            choices=['Choose timezone']+list(zones);preferred=value.get('timezone')
            if preferred not in zones:preferred=DEFAULTS.get(market,'')
            zone=st.selectbox('Timezone',choices,index=choices.index(preferred) if preferred in choices else 0,key=key+'zone-'+market)
            timing['timezone']=zone if zone!='Choose timezone' else ''
        else:timing['timezone']=st.text_input('IANA timezone',value=value.get('timezone',''),placeholder='Choose an explicit timezone, e.g. Europe/London',key=key+'zone-global').strip()
    else:st.caption('Send at this time in each recipient’s own timezone. Delivery can span many hours; review the UTC window before confirming.')
    policy=st.selectbox('Daylight-saving repeated time',('Reject ambiguous time','Earlier occurrence','Later occurrence'),
        index={'reject':0,'earlier':1,'later':2}[value.get('ambiguity','reject')],key=key+'ambiguity')
    timing['ambiguity']={'Reject ambiguous time':'reject','Earlier occurrence':'earlier','Later occurrence':'later'}[policy]
    doc['send_timing']=timing
    try:st.caption('Scheduled · '+summary(timing))
    except ValueError as exc:st.caption(str(exc))
