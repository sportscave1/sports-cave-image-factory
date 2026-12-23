"""Aggregate-only operational reporting for one campaign."""
from crm_logic import date


def stamp(value):
    from zoneinfo import ZoneInfo
    return date(value).astimezone(ZoneInfo('Australia/Sydney')).strftime('%d %b %H:%M:%S %Z')


def figures(row):
    submitted = row['submitted']
    delivered = int(row['delivered'])
    bounced = int(row['bounced'])
    other = int(row['undelivered'])
    waiting = max(0, submitted - delivered - bounced - other)
    return {'Queued': row['pending'], 'Submitted': submitted, 'Excluded': row['skipped'],
            'Failed': row['failed'], 'Held': row['held'], 'Delivered': delivered,
            'Bounced': bounced, 'Other failures': other, 'Awaiting receipt': waiting}


def performance(row):
    data = {}
    for label,key in [('Unique opens','unique_opens'), ('Unique clicks','unique_clicks')]:
        if key in row:data[label] = int(row[key])
    start = date(row.get('sending_started_at'))
    first = date(row.get('worker_started_at'))
    last = date(row.get('sent_at'))
    if start and first and first >= start:
        data['First attempt (s)'] = round((first-start).total_seconds(),1)
    if start and last and last >= start:
        data['Processing time (s)'] = round((last-start).total_seconds(),1)
    return data


def report_csv(row):
    import csv
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Metric','Value'])
    writer.writerow(['Checked UTC',date(row['server_now']).isoformat()])
    writer.writerow(['Planned',row['total']])
    writer.writerows(figures(row).items())
    writer.writerows(performance(row).items())
    if row.get('rate'):
        writer.writerow(['Average submissions per second',round(row['rate'],2)])
    return output.getvalue()


def render_report(row):
    import streamlit as st
    counts = figures(row)
    with st.container(border=True):
        for title, labels in [('Submission',list(counts)[:5]), ('Delivery of submitted emails',list(counts)[5:])]:
            st.caption(title)
            tiles = ''.join(f'<div style="flex:1 1 92px"><strong style="font-size:1.3rem">{counts[label]:,}</strong>'
                            f'<div style="font-size:.82rem">{label}</div></div>' for label in labels)
            st.html('<div style="display:flex;gap:12px;flex-wrap:wrap">'+tiles+'</div>')
        extra = performance(row)
        if extra:
            st.caption(' · '.join(f'{label} {value:,}' for label,value in extra.items()))
        if row.get('eta'):
            st.markdown('**Estimated submission finish · '+stamp(row['eta'])+'**')
        if row.get('rate'):
            st.caption(f"Average · {row['rate']:.1f} submissions/sec")
        if counts['Awaiting receipt']:
            st.caption('Delivery is confirmed only by provider events. Other failures include provider suppressions.')
        if row.get('server_now'):
            st.caption('Checked '+stamp(row['server_now']))
            st.download_button('Download delivery report', report_csv(row),
                               file_name=f"delivery-{row['id']}.csv", mime='text/csv',
                               key='campaign-report-'+str(row['id']), on_click='ignore')


def render_health(row):
    import streamlit as st
    if row.get('worker_alert'):
        st.warning(row['worker_alert'])
    elif (row.get('dispatcher') or {}).get('completed'):
        st.caption('Last completed dispatch check · '+stamp(row['dispatcher']['completed']))
    if row.get('last_progress_at'):
        st.caption('Last recipient update · '+stamp(row['last_progress_at']))
    fault = row.get('dispatch_fault') or {}
    if fault:
        reason = {'verification':'Verify Shopify access and the selected audience.',
                  'provider':'Check provider availability and suppression access.'}.get(
                      fault.get('reason'),'Check the CRM worker and database connection.')
        st.warning(f"Dispatch check failed · attempt {fault['attempts']}. {reason}")
        if fault.get('paused'):
            st.caption('Automatic attempts stopped. Review the issue before resuming checks.')
    if row.get('waiting_retry'):
        label = 'Checks can resume after ' if fault.get('paused') else 'Next retry due from '
        st.caption(label+stamp(row['retry_at']))


def recovery_control(store,user,row):
    import streamlit as st
    from crm_campaign_watch import retry_checks
    from crm_store import StoreUnavailable
    fault = row.get('dispatch_fault') or {}
    if not fault.get('paused') or row['held'] or not row['pending']:
        return
    st.caption('Resuming checks can continue the existing send. Accepted recipients stay complete.')
    if st.button('Resume checks and continue campaign', key='resume-checks-'+fault['token'],
                 disabled=bool(row.get('waiting_retry'))):
        try:
            released = retry_checks(store,user,row['id'],row['send_id'],fault['token'])
        except StoreUnavailable:
            st.warning('Could not confirm recovery. Refresh status before trying again.')
        else:
            st.session_state.pop('campaign_progress_cache',None)
            st.caption('Checks queued.' if released else 'Campaign state changed. Refresh status.')
