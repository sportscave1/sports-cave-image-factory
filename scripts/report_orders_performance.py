"""Summarise exported Orders timing logs locally; never contacts the application."""
import argparse
import json
import math
import re
from pathlib import Path

FIELDS=re.compile(r'\b([a-z_]+)=([A-Za-z0-9_.-]+)')
TARGETS=dict(api_p95_ms=1500,compact_response_bytes=128*1024,error_rate=.01,counts_p95_ms=2000)


def distribution(values):
    if not values:return dict(samples=0,p50=None,p95=None,max=None)
    values=sorted(values)
    return dict(samples=len(values),p50=round(values[math.ceil(len(values)*.5)-1],2),
        p95=round(values[math.ceil(len(values)*.95)-1],2),max=round(values[-1],2))


def summarise(lines,minimum_samples=30):
    http=[];pages=[];counts=[];failures=0;count_failures=0
    for line in lines:
        fields=dict(FIELDS.findall(line))
        try:
            if 'ORDERS_HTTP ' in line:
                row=dict(status=int(fields['status']),duration=float(fields['duration_ms']),
                    purpose=fields.get('purpose','failure'),bytes=int(fields.get('bytes',0)),review=int(fields.get('review',0)))
                if not math.isfinite(row['duration']) or row['duration']<0:continue
                http.append(row)
            elif 'ORDERS_PAGE ' in line:
                pages.append({key:float(fields[key]) for key in ('index_ms','hydrate_ms','summary_ms','review_ms','review_errors')})
            elif 'ORDERS_COUNTS deferred ' in line:count_failures+=1
            elif 'ORDERS_COUNTS duration_ms=' in line:counts.append(float(fields['duration_ms']))
            elif 'ORDERS_FEED deferred ' in line:failures+=1
        except (ValueError,KeyError,OverflowError):continue
    successes=[r for r in http if r['status']==200]
    errors=sum(r['status']!=200 for r in http)+failures
    attempts=len(http)+failures
    rate=errors/attempts if attempts else None
    latency=distribution([r['duration'] for r in successes])
    by_purpose={purpose:distribution([r['duration'] for r in successes if r['purpose']==purpose])
        for purpose in sorted({r['purpose'] for r in successes})}
    compact=[r['bytes'] for r in successes if not r['review']]
    alerts=[]
    if rate is not None and rate>TARGETS['error_rate']:alerts.append('Orders request error rate exceeds 1%.')
    for purpose,stats in by_purpose.items():
        if stats['samples']>=minimum_samples and stats['p95']>TARGETS['api_p95_ms']:
            alerts.append(purpose+' API p95 exceeds 1500 ms.')
    if compact and max(compact)>TARGETS['compact_response_bytes']:alerts.append('Compact response exceeds 128 KiB.')
    count_latency=distribution(counts)
    if count_latency['samples']>=minimum_samples and count_latency['p95']>TARGETS['counts_p95_ms']:
        alerts.append('Counts p95 exceeds 2000 ms.')
    if any(r['review_errors'] for r in pages):alerts.append('Opened review details failed; inspect ORDERS_REVIEW.')
    if count_failures:alerts.append('Counts requests failed; listing should remain available.')
    return dict(status='insufficient_samples' if len(successes)<minimum_samples else 'attention' if alerts else 'within_targets',
        minimum_samples=minimum_samples,targets=TARGETS,http=latency,
        by_purpose=by_purpose,failed_requests=errors,request_error_rate=round(rate,5) if rate is not None else None,
        compact_bytes=distribution(compact),counts=count_latency,count_failures=count_failures,
        stages={stage:distribution([p[stage+'_ms'] for p in pages]) for stage in ('index','hydrate','summary','review')},
        alerts=alerts,
        scope='Exported log samples only. Browser paint, cache-hit UX, production concurrency and release approval are separate checks.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--minimum-samples',type=int,default=30)
    args=parser.parse_args()
    if args.minimum_samples<1:parser.error('--minimum-samples must be positive')
    with args.input.open(encoding='utf-8-sig',errors='replace') as stream:result=summarise(stream,args.minimum_samples)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return 0 if result['status']=='within_targets' else 1


if __name__=='__main__':raise SystemExit(main())
