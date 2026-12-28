"""Offline release gate. No deployment, credentials, pairing or supplier actions."""
import argparse,json,os,re,subprocess,sys,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

EMAIL=['test_email_phase4_operations.py','test_email_phase3_experience.py','test_email_phase2_speed.py','test_email_async_read_recovery.py','test_email_inbox_reliability.py','test_email_v2d.py::Search','test_email_v2d.py::InboxTools','test_email_reconnect_recovery.py','test_email_companion_receipts.py','test_inbox_certificate_replies.py','test_support_email.py','test_support_email_live.py',
 'test_support_email_signatures.py','test_support_email_v2.py','test_support_email_idle.py',
 'test_support_email_performance.py','test_support_email_render.py']
PYTHON=['test_orders_api_intake.py','test_prodigi_api_quality.py','test_prodigi_api_artwork.py','test_orders_api_artwork.py','test_prodigi_initial_artwork.py','test_orders_release_gate.py','test_prodigi_signin.py','test_prodigi_upload_recovery.py','test_prodigi_handoff_recovery.py','test_prodigi_first_prices.py','test_prodigi_reset_selection.py',
 'test_prodigi_verified_sibling.py','test_inbox_companion.py','test_prodigi_product_browser.py','test_prodigi_browser.py','test_prodigi_dashboard_qa.py',
 'test_prodigi_order_group.py','test_prodigi_submission.py','test_prodigi_stage.py','test_prodigi_reset.py',
 'test_orders_fast_handoffs.py','test_orders_runtime.py','test_orders_qa_scaling.py','test_orders_prodigi_grid.py',
 'test_orders_feed.py','test_orders_fragment_context.py','test_orders_wake.py','test_orders_auto_jpg.py','test_companion_poll_transaction.py','test_orders_release_package.py','test_orders_customer_hold.py','test_orders_dependency_recovery.py',
 'test_prodigi_missing_save_recovery.py','test_certificate_frame_fulfilment.py','test_collector_collection_offers.py','test_orders_unified.py']
PYTHON += ['test_orders_source_recovery.py','test_auto_editions.py','test_auto_editions_package.py','test_auto_editions_cloud.py','test_auto_editions_memory.py','test_prodigi_reset_missing_save.py','test_orders_execution.py','test_orders_execution_groups.py','test_orders_reconciliation.py',
           'test_prodigi_external_status.py','test_prodigi_status_sync.py','test_orders_backlog.py','test_orders_pagination.py','test_orders_prefetch.py','test_auto_editions_asset_cache.py']
NODE=['test_email_phase4_operations.cjs','test_email_phase3_experience.cjs','test_email_phase2_timing.cjs','test_email_companion_receipts.cjs','test_support_email_component.cjs','test_email_reader_component.cjs','test_email_send_status.cjs',
 'test_prodigi_upload_stall.cjs','test_prodigi_page_recovery.cjs','test_prodigi_signin_recovery.cjs','test_prodigi_upload_recovery.cjs','test_prodigi_signin.cjs','test_inbox_companion.cjs','test_orders_progress.cjs','test_prodigi_wait.cjs','test_orders_fault_soak.cjs','test_prodigi_browser.cjs',
 'test_orders_companion.cjs','test_prodigi_dashboard_qa.cjs','test_orders_wake.cjs','test_queue_wake_lifetime.cjs',
 'test_upload_companion_worker_lifetime.cjs','test_upload_companion_origin.cjs','test_orders_live_feed.cjs',
 'test_orders_row_patching.cjs','test_orders_grid_ui.cjs','test_prodigi_minimized_window.cjs']
NODE += ['test_orders_execution.cjs','test_orders_progress_outbox.cjs','test_orders_pagination.cjs']
PYTHON += ['test_orders_qa_delivery.py','test_orders_handoff_delivery.py','test_orders_product_delivery_recovery.py','test_orders_delivery_recovery.py','test_prodigi_units.py','test_prodigi_units_contract.py','test_prodigi_binding_source.py','test_prodigi_upload_siblings.py','test_prodigi_reset_refresh.py','test_prodigi_consolidation.py','test_auto_editions_curry_source_roles.py','test_auto_editions_ready_reprocess.py','test_auto_editions_reset.py']

PYTHON += ['test_prodigi_execution_ack_incident.py','test_prodigi_expired_save_readback.py']
PYTHON += ['test_auto_editions_final_export.py','test_orders_export_recovery.py','test_orders_artwork_recovery.py']
PYTHON += ['test_prodigi_submission_recovery.py']
PYTHON += ['test_prodigi_preparation.py','test_prodigi_full_qa.py','test_prodigi_documents.py','test_prodigi_document_browser.py']
PYTHON += ['test_orders_database_pagination.py','test_orders_lightweight.py','test_orders_lightweight_frames.py',
           'test_orders_performance_acceptance.py','test_orders_performance_report.py','test_orders_closed_companion.py']
NODE += ['test_orders_lightweight.cjs','test_orders_navigation.cjs']
PYTHON += ['test_orders_release_execution.py']
PYTHON += ['test_prodigi_saved_readback_incident.py','test_prodigi_rate_reads.py']
PYTHON += ['test_prodigi_recipient_recovery.py','test_orders_review_reads.py']
PYTHON += ['test_prodigi_original_retention.py']
NODE += ['test_prodigi_original_retention.cjs']
NODE += ['test_upload_project_readiness.cjs']


def python_groups(files,workers):
    """Each module belongs to one independent process; no tests are dropped."""
    return [files[index::workers] for index in range(min(workers,len(files)))]


def run_command(command,root,env,timeout):
    try:
        return subprocess.run(command,cwd=root,env=env,text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=timeout)
    except subprocess.TimeoutExpired as error:
        def decoded(value):return value.decode('utf-8','replace') if isinstance(value,bytes) else value or ''
        return subprocess.CompletedProcess(command,124,stdout=decoded(error.stdout),
            stderr=decoded(error.stderr)+'\nRelease check exceeded its time limit; partial output retained.\n')


def run_python(commands,root,env,timeout):
    with ThreadPoolExecutor(max_workers=len(commands)) as executor:
        results=list(executor.map(lambda command:run_command(command,root,env,timeout),commands))
    return subprocess.CompletedProcess(commands,
        next((r.returncode for r in results if r.returncode),0),
        stdout='\n'.join(f'PYTHON_GROUP {index+1}\n'+r.stdout for index,r in enumerate(results)),
        stderr='\n'.join(r.stderr for r in results))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pglite',default=os.getenv('AUTO_EDITIONS_TEST_PGLITE',''))
    parser.add_argument('--evidence',required=True)
    parser.add_argument('--python-workers',type=int,choices=(1,2),default=1,
        help='Independent synthetic Python test processes; each runs disjoint modules.')
    args=parser.parse_args()
    if not args.pglite or not Path(args.pglite).is_file():parser.error('A disposable local PGlite runtime is required; database tests may not be skipped.')
    root=Path(__file__).resolve().parents[1];out=Path(args.evidence).resolve();out.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'PYTHONPATH':os.pathsep.join([str(root),str(root/'tests')]),'AUTO_EDITIONS_TEST_PGLITE':str(Path(args.pglite).resolve()),'PYTHONIOENCODING':'utf-8'}
    report=dict(version=json.loads((root/'windows-upload-companion/manifest.json').read_text())['version'],
        commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),suites={},benchmarks=[],
        python_groups=python_groups(PYTHON,args.python_workers))
    commands={'email':[sys.executable,'-m','pytest',*[str(root/'tests'/p) for p in EMAIL],'-vv','-s','-o','faulthandler_timeout=60'],
        'python':[sys.executable,'-m','pytest',*[str(root/'tests'/p) for p in PYTHON],'-vv','-s','-o','faulthandler_timeout=60'],
        'node':['node','--test',*[str(root/'tests'/p) for p in NODE]],
        'topology':[sys.executable,str(root/'scripts/validate_render_topology.py')]}
    passed=True
    for name,command in commands.items():
        started=time.monotonic()
        if name=='python' and args.python_workers>1:
            groups=[[sys.executable,'-m','pytest',*[str(root/'tests'/p) for p in group],
                '-vv','-s','-o','faulthandler_timeout=60'] for group in report['python_groups']]
            run=run_python(groups,root,env,2400)
        else:
            run=run_command(command,root,env,300 if name=='email' else 2400 if name=='python' else 900)
        output=run.stdout+'\n'+run.stderr;(out/(name+'.log')).write_text(output,encoding='utf-8')
        skipped=bool(re.search(r'\b\d+ skipped\b',output))
        result=dict(exit_code=run.returncode,elapsed_s=round(time.monotonic()-started,2),skipped=skipped)
        report['suites'][name]=result;passed=passed and run.returncode==0 and not skipped
        for line in output.splitlines():
            if 'QA_BENCH ' in line:report['benchmarks'].append(json.loads(line.split('QA_BENCH ',1)[1]))
        print(name+': '+json.dumps(result),flush=True)
    report['passed']=passed
    (out/'release-gate.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('Evidence: '+str(out/'release-gate.json'))
    return 0 if passed else 1

if __name__=='__main__':raise SystemExit(main())
