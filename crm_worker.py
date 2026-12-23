"""Run explicitly after approval: python crm_worker.py [--once] [--seed]."""
import argparse
import logging
import signal
import threading
import uuid

def _prepare_campaign(store,shop,*,env=None):
    # General worker storage does not expose draft/render/history operations.
    # Reuse its connection factory through the existing campaign repository.
    from crm_campaign_store import CampaignStore
    from crm_campaign_preparation import tick
    return tick(CampaignStore(store.connect),shop,env=env)


def preparation_run(store,shop,stop,wake=None):
    """Only publication verification belongs on this latency-sensitive loop."""
    while not stop.is_set():
        try:worked=_prepare_campaign(store,shop)
        except Exception as exc:
            worked=False
            logging.getLogger(__name__).warning('campaign_preparation_cycle_failed error_class=%s',type(exc).__name__)
        # The preparation transaction has returned. A wake can only cause
        # the dispatcher to reread committed, due campaign work.
        if worked and wake is not None:wake.set()
        stop.wait(0.2 if worked else 2)

def delivery_run(store,shop,stop,owner):
    """Automation completion remains independent of campaign progress."""
    from crm_engine import Engine,WorkerStopping
    engine=Engine(store,shop)
    engine.stop_requested=stop.is_set
    engine.automation_only=True
    while not stop.is_set():
        try:
            worked=engine.delivery_pass(owner)
        except WorkerStopping:break
        except Exception as exc:
            logging.getLogger(__name__).warning('crm_delivery_pass_failed type=%s',type(exc).__name__)
            stop.wait(10)
        else:stop.wait(2 if worked else 10)


def main(argv=None):
    logging.basicConfig(level=logging.WARNING,format='%(asctime)s %(levelname)s %(message)s')
    # Enable only the safe batch counters/timings, not third-party debug output.
    logging.getLogger('crm_campaign_dispatch').setLevel(logging.INFO)
    for name in ('crm_automation_runtime','crm_shopify_automation_events','crm_engine','crm_checkout_analytics','wall_preview_archive','wall_preview_crm_store','crm_thumbnail_cache'):
        logging.getLogger(name).setLevel(logging.INFO)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true');parser.add_argument('--seed',action='store_true',help='Insert draft definitions only; requires applied migration.')
    args=parser.parse_args(argv)
    from wall_preview_archive import configuration_diagnostic
    configuration_diagnostic()
    from crm_store import Store
    store=Store()
    if args.seed:store.seed();return 0
    from crm_shopify import Shopify
    from crm_engine import Engine,WorkerStopping
    engine=Engine(store,Shopify());stop=threading.Event();owner=str(uuid.uuid4())
    engine.stop_requested=stop.is_set
    signal.signal(signal.SIGTERM,lambda *_:stop.set());signal.signal(signal.SIGINT,lambda *_:stop.set())
    # Durable manual enrollment validation shares this worker process, but a
    # slow Shopify lookup must not block either its peers or the email cycle.
    from crm_checkout_enrollment_requests import Processor
    logging.getLogger('crm_checkout_enrollment_requests').setLevel(logging.INFO)
    enrollment=Processor(store,Shopify())
    enrollment_thread=threading.Thread(target=enrollment.run,args=(stop,),name='checkout-enrollment-poll',daemon=True)
    enrollment_thread.start()
    # The existing publication queue must not wait behind external maintenance.
    # --once retains the synchronous Engine tick for administrative/test callers.
    publication_thread=None
    # Review media downloads and reward providers have their own bounded loop;
    # slow file transfers must not delay the existing email delivery cycle.
    def reviews_run():
        from reviews_worker import tick
        from reviews_reward_delivery import delivery_configured
        logger=logging.getLogger('reviews_worker')
        logger.setLevel(logging.INFO)
        try:
            logger.info('review_reward_delivery_configured=%s',delivery_configured())
        except Exception:
            logger.warning('review_reward_configuration_unavailable')
        while not stop.is_set():
            try:tick()
            except Exception as exc:logging.getLogger(__name__).warning('review_worker_cycle_failed type=%s',type(exc).__name__)
            stop.wait(2)
    review_thread=None
    if not args.once:
        review_thread=threading.Thread(target=reviews_run,name='review-collection-poll',daemon=True)
        review_thread.start()
    # External verification is isolated from delivery ticks. The thread owns no
    # durable state: DB leases and fenced publication recover across processes.
    def lifecycle_run():
        from crm_lifecycle_sync import tick
        shop=Shopify()
        while not stop.is_set():
            try:tick(store,shop)
            except Exception as exc:
                logging.getLogger(__name__).warning('lifecycle_audience_sync_failed error_class=%s',type(exc).__name__)
            stop.wait(2)
    lifecycle_thread=None
    preparation_thread=None
    buyer_thread=None
    if args.once:_prepare_campaign(store,Shopify())
    else:
        lifecycle_thread=threading.Thread(target=lifecycle_run,name='lifecycle-audience-sync',daemon=True)
        lifecycle_thread.start()
        from crm_buyer_segments import run as buyer_sync_run
        buyer_thread=threading.Thread(target=buyer_sync_run,args=(store,Shopify(),stop),name='buyer-segment-sync',daemon=True)
        buyer_thread.start()
        from crm_campaign_audience_jobs import run as verify_audiences
        threading.Thread(target=verify_audiences, args=(store, Shopify(), stop),
                         name='campaign-audience-verification',daemon=True).start()
        campaign_wake=threading.Event()
        preparation_thread=threading.Thread(target=preparation_run,args=(store,Shopify(),stop,campaign_wake),name='campaign-preparation-poll',daemon=True)
        preparation_thread.start()
        # Run public-page and segment lookups independently of delivery and
        # campaign preparation. All work and leases live in the SEO queue.
        from crm_delivery_recovery import run as recover_deliveries
        threading.Thread(target=recover_deliveries, args=(store, stop),
                         name='campaign-delivery-status', daemon=True).start()
        from seo_sales_email import run as journal_email_run
        threading.Thread(target=journal_email_run, args=(store, Shopify(), stop),
                         name='journal-email-poll', daemon=True).start()
    if not args.once:
        from crm_automation_publication import run as publication_run
        from crm_automation_store import AutomationStore
        logging.getLogger('crm_automation_publication').setLevel(logging.INFO)
        publication_thread=threading.Thread(target=publication_run,
            args=(AutomationStore(store.connect),owner+'-publication',stop),
            name='automation-publication-poll',daemon=True)
        engine.publication_background=True
        publication_thread.start()
        # Keep the original delivery lease fenced across rolling deploys.
        # Use a separate store object so other background workers are unchanged.
        engine.store=Store(store.connect)
        engine.store.lease_key='crm_maintenance_lease'
        engine.maintenance_only=True
        from crm_campaign_dispatcher import run as dispatch_run
        logging.getLogger('crm_campaign_dispatcher').setLevel(logging.INFO)
        delivery_owner=str(uuid.uuid4())
        campaign_thread=threading.Thread(target=dispatch_run,args=(store,Shopify(),stop,campaign_wake,delivery_owner),
                                         name='crm-campaign-dispatch',daemon=True)
        campaign_thread.start()
        delivery_thread=threading.Thread(target=delivery_run,args=(store,Shopify(),stop,delivery_owner),
                                         name='crm-delivery',daemon=True)
        delivery_thread.start()
    while not stop.is_set():
        try:
            from wall_preview_archive import tick as archive_tick
            archive_tick()
        except Exception as exc:logging.getLogger(__name__).warning('wall_preview_archive_cycle_failed type=%s',type(exc).__name__)
        try:
            from wall_preview_email import tick as wall_preview_tick
            wall_preview_tick()
        except Exception as exc:logging.getLogger(__name__).warning('wall_preview_worker_cycle_failed type=%s',type(exc).__name__)
        try:
            from wall_preview_customer import tick as wall_preview_customer_tick
            wall_preview_customer_tick()
        except Exception as exc:logging.getLogger(__name__).warning('wall_preview_customer_cycle_failed type=%s',type(exc).__name__)
        # Durable review imports are independent of marketing delivery gates.
        if args.once:
            try:
                from reviews_worker import tick as review_import_tick
                review_import_tick()
            except Exception as exc:logging.getLogger(__name__).warning('review_worker_cycle_failed type=%s',type(exc).__name__)
        try:engine.tick(owner)
        except WorkerStopping:break
        except Exception as exc:logging.getLogger(__name__).warning('crm_worker_cycle_failed type=%s',type(exc).__name__)
        try:
            from crm_flow_tests import tick as flow_test_tick
            flow_test_tick(store)
        except Exception as exc:logging.getLogger(__name__).warning('crm_flow_test_cycle_failed type=%s',type(exc).__name__)
        if args.once:break
        stop.wait(30)
    stop.set()
    if not args.once:
        campaign_wake.set()
        delivery_thread.join(timeout=12)
        campaign_thread.join(timeout=8)
        if not delivery_thread.is_alive() and not campaign_thread.is_alive():
            store.release(delivery_owner)
    enrollment_thread.join(timeout=6)
    if publication_thread:publication_thread.join(timeout=6)
    if preparation_thread:preparation_thread.join(timeout=6)
    if buyer_thread:buyer_thread.join(timeout=6)
    if lifecycle_thread:lifecycle_thread.join(timeout=6)
    if review_thread:review_thread.join(timeout=6)
    return 0

if __name__=='__main__':raise SystemExit(main())
