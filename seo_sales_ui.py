"""Publication controls shared between the Blog ideas and Companion pages."""
import streamlit as st
import seo_sales_queue as queue


def controls(user, *, manage=False):
    if not queue.permitted(user):
        return
    with st.container(border=True):
        st.subheader('SEO Companion · Sales posts')
        st.caption('New sales posts publish automatically to Sports Cave Journal. Existing drafts stay hidden.')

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
            if manage:
                if st.button('Pause blog queue' if enabled else 'Resume blog queue'):
                    queue.change(user, enabled=not enabled)
                    st.rerun()
                st.link_button('Open blog ideas', '/?page=seo_blog')
            for i, job in enumerate(rows):
                with st.expander(job['idea']['title'] + ' · ' + ('Needs review' if job['error']
                                 else queue.label(job)), expanded=i == 0 or job['step'] != 'done'):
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
                        st.progress((list(queue.STEPS).index(job['step'])+1)*20,
                                    text=queue.label(job) if job['started'] else 'Queued')
        status()


def create_button(action, user, idea):
    if not queue.permitted(user):
        return
    if action.button('Create and publish', type='primary', key='publish-'+queue.identity(idea)):
        try:
            queue.change(user, idea=idea)
        except queue.Review as exc:
            st.warning(str(exc))
        except Exception:
            st.warning('Could not confirm the queue. It is safe to try this idea again.')
        else:
            st.rerun()
