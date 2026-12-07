"""Emit the application's bounded read queries for connector-only reconciliation.

Does not open a database, read credentials, start the app, or fetch data.
"""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from os_ai.data import BusinessTools,TOOLS
from os_ai.common import period
from datetime import date,timedelta

def plan():
    queries={}
    class Capture(BusinessTools):
        def rows(self, sql, args=()):
            for value in args:
                # All parameters are generated date/time bounds, never user SQL.
                assert all(c in '0123456789-:+T.' for c in value)
                sql=sql.replace('%s',"'"+value+"'",1)
            queries.setdefault(sql,'q'+str(len(queries)))
            return []
    tool=Capture()
    for offset in range(8):
        day=(date(2026,11,1)-timedelta(days=offset)).isoformat()
        for name in TOOLS:getattr(tool,'_'+name)(period(day,day))
    return [{'key':key,'sql':sql} for sql,key in queries.items()]

if __name__=='__main__':
    target=ROOT/'.tmp-ai-verification/query-plan.json'
    target.write_text(json.dumps(plan()),encoding='utf-8')
    print(str(target))
