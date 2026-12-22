"""Publication controls shared between the Blog ideas and Companion pages."""
import streamlit as st
import seo_sales_queue as queue


def email_status(user, job):
    mail = job.get('email')
    if not mail:
        return
    if not mail['finished']:
        st.progress(mail['percent'], text=mail['label'])
    if mail.get('segment'):
        st.caption(mail['segment'] + ' · All locations · 16-hour Smart Sending')
    if 'submitted' in mail:
        st.caption(f"{mail['submitted']} of {mail['total']} accepted · {mail['skipped']} skipped · "
                   f"{mail['held']} held · {mail['failed']} failed")
    if mail.get('campaign'):
        st.link_button('View in Email OS', '/?page=crm_campaigns_manage&campaign='+mail['id'])
    if mail.get('attention'):
        st.warning('Check delivery details in Email OS.')
    if mail['phase'] == 'blocked':
        st.warning(mail['reason'])
        if st.button('Retry email and send', key='email-'+job['id']):
            from seo_sales_email import retry
            retry(user, job['id'])
            st.rerun()


def controls(user, *, manage=False):
    if not queue.permitted(user):
        return
    with st.container(border=True):
        st.subheader('SEO Companion · Sales posts')
        st.caption('New posts publish to Sports Cave Journal and automatically email eligible subscribers '
                   'in the featured sport’s buyer segment. Updates and photo repairs do not send emails.')

        @st.fragment(run_every=12)
        def status():
            try:
                state, rows = queue.dashboard(user)
            except Exception:
                st.warning('Post status unavailable. Reconnecting…')
                return
            current = queue.header(state)
            enabled = current['enabled']
            desktop = 'Desktop connected' if current['online'] else 'Waiting for paired desktop'
            st.caption(' · '.join([desktop, state.get('access', 'Checking Shopify'), 'Active' if enabled else 'Paused']))
            if state.get(queue.REFRESH):
                batch = list(state[queue.REFRESH].values())
                st.caption(f"Journal refresh · {batch.count('done')} of {len(batch)} updated · {batch.count('error')} need attention")
            else:
                st.caption('Refresh 30 older Journal posts with matched products. Each publishes at its current URL when ready.')
                if st.button('Queue and publish 30 Journal updates', key='journal-refresh'):
                    queue.queue_refresh(user)
                    st.rerun()
            if state.get('journal_studio') and current['online']:
                repairs = state.get(queue.ART, {})
                count = len(repairs)
                st.caption(f"Journal photo repairs · {list(repairs.values()).count('done')} of 6 complete")
                if count < 3 and all(s == 'done' for s in repairs.values()):
                    buttons = ['Repair Messi vs Ronaldo photo', 'Repair LeBron photo', 'Repair remaining four photos']
                    if st.button(buttons[count], key=f'journal-photos-{count}'):
                        queue.queue_repairs(user, count)
                        st.rerun()
            if manage:
                if st.button('Pause blog queue' if enabled else 'Resume blog queue'):
                    queue.change(user, enabled=not enabled)
                    st.rerun()
                st.link_button('Open blog ideas', '/?page=seo_blog')
            for i, job in enumerate(rows):
                active = bool(state.get('pending')) and job['id'] == state['pending'][0]['id']
                active = active or bool(job.get('email') and not job['email']['finished'])
                with st.expander(job['idea']['title'] + ' · ' + ('Needs review' if job['error']
                                 else queue.label(job)), expanded=active or bool(job['error']) or i == 0):
                    if job.get('product'):
                        st.text(job['product'])
                    if job.get('copy'):
                        st.write(job['copy']['headline'])
                        st.caption('/blogs/news/' + job['handle'])
                    if job.get('url'):
                        if job.get('publish') is True:
                            from seo_companion_audit import ORIGIN
                            st.link_button('View live post', ORIGIN + '/blogs/news/' + job['handle'], type='primary')
                            st.link_button('Open in Shopify', job['url'])
                            email_status(user, job)
                        else:
                            st.link_button('Review Shopify draft', job['url'], type='primary')
                    elif job['error']:
                        st.warning(job['error'])
                        if job['step'] == 'hero' and not job.get('file'):
                            st.caption('If ChatGPT already generated the image, keep its tab open and collect it here. Retry step starts a new image.')
                            if st.button('Collect existing image', key='collect-'+job['id']):
                                queue.change(user, retry=job['id'], collect_marker=job['marker'])
                                st.rerun()
                        if st.button('Check receipt' if job.get('reserved') else 'Retry step', key='retry-'+job['id']):
                            queue.change(user, retry=job['id'])
                            st.rerun()
                    else:
                        st.progress(queue.PROGRESS[job['step']],
                                    text=queue.label(job) if job['started'] else 'Queued')
        status()


def create_button(action, user, idea):
    if not queue.permitted(user):
        return
    if action.button('Publish & email', type='primary', key='publish-'+queue.identity(idea),
                     help='Publish a new Journal post and send a live campaign to its sport’s eligible buyers.'):
        try:
            queue.change(user, idea=idea)
        except queue.Review as exc:
            st.warning(str(exc))
        except Exception:
            st.warning('Could not confirm the queue. It is safe to try this idea again.')
        else:
            st.rerun()
