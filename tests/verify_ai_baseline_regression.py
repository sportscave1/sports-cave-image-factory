"""Execute the exact failing test body and reporting source from the starting SHA."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

ROOT=Path(__file__).resolve().parents[1]
BASE='6e2805d058713cc64cfa70e7a85ee23ea66db7e1'
METHOD='test_reporting_tables_are_paginated_and_detail_driven'
def main():
    def source(path):return subprocess.check_output(['git','show',BASE+':'+path],cwd=ROOT).decode('utf-8')
    baseline=ROOT/'.tmp-ai-verification/baseline'
    baseline.mkdir(exist_ok=True)
    reporting=source('reporting_page.py')
    (baseline/'reporting_page.py').write_text(reporting,encoding='utf-8')
    test=source('tests/test_planning_ai_reporting_upgrade.py')
    method=next(n for n in ast.walk(ast.parse(test)) if isinstance(n,ast.FunctionDef) and n.name==METHOD)
    cls=ast.ClassDef(name='UnchangedBaselineTest',bases=[ast.Attribute(value=ast.Name(id='unittest',ctx=ast.Load()),attr='TestCase',ctx=ast.Load())],keywords=[],body=[method],decorator_list=[])
    module=ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[]))
    ns={'ROOT':baseline,'unittest':unittest}
    exec(compile(module,BASE+':tests/test_planning_ai_reporting_upgrade.py','exec'),ns)
    result=unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromTestCase(ns['UnchangedBaselineTest']).run(result)
    assert len(result.failures)==1 and not result.errors
    trace=result.failures[0][1]
    assert "'list_activity_entries_page' not found" in trace
    (baseline/'failure.log').write_text(trace,encoding='utf-8')
    current=(ROOT/'reporting_page.py').read_text(encoding='utf-8')
    assert current==reporting
    summary={'starting_revision':BASE,'method':METHOD,'baseline_tests_run':result.testsRun,
             'baseline_failures':len(result.failures),'baseline_errors':len(result.errors),
             'reason':'list_activity_entries_page absent from reporting_page.py',
             'working_reporting_equals_baseline':True,'source_sha256':hashlib.sha256(reporting.encode()).hexdigest(),
             'daily_brief_imports_reporting_page':any('reporting_page' in p.read_text() for p in (ROOT/'os_ai').glob('*.py'))}
    (baseline/'summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary))

if __name__=='__main__':main()
