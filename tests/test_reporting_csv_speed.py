from copy import deepcopy
import csv,io,unittest
from datetime import datetime,timezone
from unittest.mock import patch
import daily_activity_reporting as r


def snapshot(count=10):
    return dict(staff=[dict(id='s',display_name='Synthetic staff',role='worker',timezone='Australia/Sydney')],
        activities=[dict(created_at=datetime(2026,12,28,tzinfo=timezone.utc),staff_id='s',
        action='files_uploaded',page='Files',item='Synthetic item '+str(i),
        details='Ordinary detail',status='success') for i in range(count)])


class CSVSpeedTests(unittest.TestCase):
    def test_repeated_strings_are_sanitized_once_per_export(self):
        s=snapshot(100);before=deepcopy(s)
        with patch.object(r,'csv_safe_cell',wraps=r.csv_safe_cell) as cell:
            a=r.render_report_csv(s)
        self.assertEqual(sum(c.args==('Ordinary detail',) for c in cell.call_args_list),1)
        self.assertEqual(s,before)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(a)))),100)
        s['activities'][0]['details']='Edited detail'
        b=r.render_report_csv(s)
        self.assertNotEqual(a,b);self.assertEqual(r.render_report_csv(before),a)

    def test_formula_and_secret_protection_is_identical_for_repeated_cells(self):
        s=snapshot(40)
        values=['=SUM(A1)','+1','-2','@formula','api_key=synthetic-only',
                'Traceback (most recent call last): private',' a\n b ','']
        for i,row in enumerate(s['activities']):row['details']=values[i%len(values)]
        rows=list(csv.DictReader(io.StringIO(r.render_report_csv(s))))
        self.assertEqual([x['Details'] for x in rows],[r.csv_safe_cell(values[i%len(values)]) for i in range(40)])
        self.assertNotIn('synthetic-only',r.render_report_csv(s))

    def test_cache_saturation_retains_no_unbounded_unique_cells(self):
        s=snapshot(100)
        for i,row in enumerate(s['activities']):
            for key in ('action','page','item','details','status'):row[key]=key+str(i)
        s['activities'][-1]['details']=s['activities'][-2]['details']='late uncached value'
        with patch.object(r,'csv_safe_cell',wraps=r.csv_safe_cell) as cell:r.render_report_csv(s)
        self.assertEqual(sum(c.args==('late uncached value',) for c in cell.call_args_list),2)

    def test_long_strings_and_custom_objects_are_always_evaluated(self):
        class Changing:
            def __init__(self):self.n=0
            def __str__(self):self.n+=1;return 'value '+str(self.n)
        s=snapshot(2);value=Changing()
        for row in s['activities']:row['details']=value;row['item']='x'*2001
        with patch.object(r,'csv_safe_cell',wraps=r.csv_safe_cell) as cell:out=r.render_report_csv(s)
        self.assertEqual(value.n,2)
        self.assertEqual(sum(c.args==('x'*2001,) for c in cell.call_args_list),2)
        self.assertIn('value 1',out);self.assertIn('value 2',out)

    def test_failure_retry_and_timezone_fallback(self):
        s=snapshot();s['staff'][0]['timezone']='Invalid/Zone'
        before=deepcopy(s);out=r.render_report_csv(s)
        self.assertIn('+11:00',out);self.assertEqual(s,before)
        s['activities'][0]['created_at']=None
        with self.assertRaises(AttributeError):r.render_report_csv(s)
        self.assertEqual(r.render_report_csv(before),out)

if __name__=='__main__':unittest.main()
