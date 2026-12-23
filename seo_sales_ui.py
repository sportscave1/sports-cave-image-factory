"""Publication controls shared between the Blog ideas and Companion pages."""
import streamlit as st
import seo_sales_queue as queue


def distribution_status(user, job):
    pin = job.get('pinterest')
    if not pin:
        return
    trial = job.get('distribution') == 'trial'
    daily = queue.daily_send(job)
    if daily:
        st.caption('Shopify published · Automatic buyer email · ' + ('Sandbox Pin' if trial else 'Live Pin'))
    else:
        st.caption('1 · Shopify published   /   2 · Pinterest   /   3 · Email OS' +
                   ('   ·   Sandbox Pin and email draft only' if trial else ''))
    if job.get('shopify_verified_at'):
        st.caption('Shopify verified at ' + job['shopify_verified_at'][11:19] + ' UTC')
    if pin['status'] == 'published':
        if pin.get('published'):
            st.caption('Pin confirmed at ' + pin['published'][11:19] + ' UTC')
        st.link_button('View ' + pin['sport'] + (' Sandbox Pin' if trial else ' Pin'), pin['pin_url'])
    else:
        st.progress(pin['percent'], text=pin['label'] + ('' if daily else ' · Email waiting'))
        if pin.get('attempts'):
            st.caption(f"Pinterest attempts · {pin['attempts']}")
        if pin['status'] in ('blocked', 'failed', 'review'):
            st.error(pin.get('note') or pin['label'])
        elif pin.get('note'):
            st.caption(pin['note'])
        if pin['status'] == 'review':
            st.warning('Check publishing history in Social Media → Pinterest to recover the Pin receipt.')
        if pin['status'] in ('blocked', 'failed'):
            if st.button('Retry Pinterest' if daily else 'Retry Pinterest and resume workflow', key='retry-pin-'+job['id']):
                from pinterest_queue import retry_pin
                try:
                    retry_pin(user, job['id'])
                except Exception:
                    st.warning('Check your Pinterest connection and sport mapping before retrying.')
                else:
                    st.rerun()


def email_status(user, job):
    mail = job.get('email')
    if not mail:
        return
    if not mail['finished']:
        st.progress(mail['percent'], text=mail['label'])
        if mail.get('attempts'):
            st.caption(f"Retrying email check · {mail['attempts']} unsuccessful attempts")
    elif mail['phase'] == 'empty':
        st.info(mail['label'])
    elif mail['phase'] == 'draft' or mail.get('sent') and not mail.get('attention'):
        st.success(mail['label'])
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
        st.error(mail['reason'])
        retry_label = 'Retry draft' if queue.draft_only(job) else 'Retry email and send'
        if st.button(retry_label, key='email-'+job['id']):
            from seo_sales_email import retry
            retry(user, job['id'])
            st.rerun()


def controls(user, *, manage=False):
    if not queue.permitted(user):
        return
    with st.container(border=True):
        st.subheader('SEO Companion · Sales posts')
        st.caption('Shopify Journal → Pinterest → Email OS. A confirmed Pin unlocks the matching buyer segment. '
                   'Updates and photo repairs do not start this workflow.')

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
                active = active or bool(job.get('pinterest') and not job.get('email'))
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
                            distribution_status(user, job)
                            email_status(user, job)
                        else:
                            st.link_button('Review Shopify draft', job['url'], type='primary')
                    elif job['error']:
                        st.error(job['error'])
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
                                    text=queue.desktop_label(job))
                    if job.get('updated_at'):
                        st.caption('Last update · ' + job['updated_at'][:19].replace('T', ' ') + ' UTC')
        status()


def publication_mode(user):
    if not queue.permitted(user):
        return None
    import pinterest_api as api
    try:
        with queue.connect() as conn, conn.cursor() as cur:
            mode = api.mode(cur)
            account = queue._setting(cur, api.ACCOUNT)
        if account.get('mode') == mode and account.get('mapping') and not account.get('attention'):
            if mode == 'trial' and api.permitted(user):
                boards = account['mapping']
                routing = ('All test sports use the single Sandbox board.' if len(set(boards.values())) == 1
                           else 'Mapped sports · ' + ', '.join(sorted(boards)))
                st.info('Publish test blog makes the Shopify story public, posts one Sandbox Pin and saves an '
                        'Email OS draft. No customer email is sent. ' + routing)
                return mode
            if mode == 'standard' and account.get('enabled'):
                st.caption('Live publishing · Eligible buyers will receive a campaign after Pinterest confirms the Pin.')
                return mode
    except Exception:
        pass
    st.warning('Pinterest is not ready. Check the connection and board mappings in Social Media. '
               'A Shopify-only post will hold Pinterest and email for manual review.')
    return 'hold'


def create_button(action, user, idea, mode):
    if not queue.permitted(user):
        return
    label = {'trial': 'Publish test blog', 'standard': 'Publish, Pin & email', 'hold': 'Publish to Shopify'}
    if mode and action.button(label[mode], type='primary', key='publish-'+queue.identity(idea)):
        try:
            queue.change(user, idea=idea, trial=mode == 'trial', hold=mode == 'hold')
        except queue.Review as exc:
            st.warning(str(exc))
        except Exception:
            st.warning('Could not confirm the queue. It is safe to try this idea again.')
        else:
            st.rerun()
