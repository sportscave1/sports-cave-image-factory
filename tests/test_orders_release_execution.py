"""Release orchestration must preserve coverage, failures and performance output."""
from collections import Counter
from pathlib import Path
import os
import sys

from scripts.check_orders_release import PYTHON,python_groups,run_python


def test_parallel_groups_preserve_every_existing_module_exactly_once():
    groups=python_groups(PYTHON,2)
    assert len(groups)==2 and Counter(sum(groups,[]))==Counter(PYTHON)
    assert not set(groups[0]).intersection(groups[1])


def test_independent_processes_report_all_results_and_propagate_a_failed_group(tmp_path):
    commands=[[sys.executable,'-c',"import os;print('PROCESS='+str(os.getpid()));print('QA_BENCH {}')"],
              [sys.executable,'-c',"import os,sys;print('PROCESS='+str(os.getpid()));print('failure retained',file=sys.stderr);sys.exit(7)"]]
    result=run_python(commands,Path.cwd(),dict(os.environ),10)
    assert result.returncode==7 and 'failure retained' in result.stderr
    pids=[line for line in result.stdout.splitlines() if line.startswith('PROCESS=')]
    assert len(set(pids))==2 and 'QA_BENCH {}' in result.stdout


def test_timed_out_group_is_a_failure_and_keeps_other_groups_output():
    commands=[[sys.executable,'-u','-c',"import time;print('started');time.sleep(3)"],
              [sys.executable,'-c',"print('completed')"]]
    result=run_python(commands,Path.cwd(),dict(os.environ),1)
    assert result.returncode==124 and 'time limit' in result.stderr
    assert 'completed' in result.stdout and 'started' in result.stdout
