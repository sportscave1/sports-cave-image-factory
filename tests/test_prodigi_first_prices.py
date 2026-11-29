"""Actual business-fence function isolated from application startup and providers."""
import ast
from copy import deepcopy
from pathlib import Path
import unittest


def business():
    tree=ast.parse(Path('prodigi_browser.py').read_text(encoding='utf-8'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='business')
    ns={'deepcopy':deepcopy};exec(compile(ast.Module(body=[fn],type_ignores=[]),'prodigi_browser.py','exec'),ns)
    return ns['business']


class FirstPriceTests(unittest.TestCase):
    def fixture(self):
        before={'id':'order','charges':[],'recipient':{'name':'Synthetic'},'items':[
            {'id':'target','sku':'A3','quantity':1,'assets':[]},
            {'id':'sibling','sku':'A3','quantity':1,'assets':[]}]}
        after=deepcopy(before)
        after['items'][0]['assets']=[{'url':'saved'}]
        after['items'][1].update(unitPrice={'amount':'37.40','currency':'USD'},lineTotal={'amount':'37.40','currency':'USD'})
        return before,after

    def test_first_price_population_after_save_preserves_the_fence(self):
        before,after=self.fixture();fn=business()
        self.assertEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))
        self.assertNotEqual(fn(before,'target'),fn(after,'target')) # Pre-Save remains strict.
        self.assertIn('amount',after['items'][1]['unitPrice']) # No provider data mutation.

    def test_explicit_null_prices_can_become_quoted_without_changing_identity(self):
        before,after=self.fixture();fn=business()
        before['items'][1].update(unitPrice=None,lineTotal=None)
        self.assertEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))

    def test_existing_currency_changes_are_still_rejected(self):
        before,after=self.fixture();fn=business()
        before['items'][1]['unitPrice']={'amount':'40','currency':'AUD'}
        self.assertNotEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))

    def test_unrelated_mutations_are_still_rejected(self):
        for change in ('address','quantity','sku','artwork','charges'):
            with self.subTest(change=change):
                before,after=self.fixture();fn=business()
                if change=='address':after['recipient']['name']='Changed'
                if change=='quantity':after['items'][1]['quantity']=2
                if change=='sku':after['items'][1]['sku']='different'
                if change=='artwork':after['items'][1]['assets']=[{'url':'changed'}]
                if change=='charges':after['charges']=[{'id':'paid'}]
                self.assertNotEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))

    def test_invalid_new_money_or_extra_metadata_is_not_ignored(self):
        for money in ({'amount':'NaN','currency':'USD'},{'amount':'Infinity','currency':'USD'},
                      {'amount':'-1','currency':'USD'},{'amount':'37','currency':'usd'},
                      {'amount':'37','currency':'USD','unexpected':True}, {'currency':'USD'}):
            with self.subTest(money=money):
                before,after=self.fixture();fn=business();after['items'][1]['unitPrice']=money
                self.assertNotEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))

    def test_existing_amount_repricing_is_allowed_only_after_save(self):
        before,after=self.fixture();fn=business()
        before['items'][1].update(unitPrice={'amount':'50','currency':'USD'},lineTotal={'amount':'50','currency':'USD'})
        self.assertEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))
        self.assertNotEqual(fn(before,'target'),fn(after,'target'))

    def test_both_omitted_quotes_reconcile_artwork_only_and_keep_original_response(self):
        before,after=self.fixture();fn=business()
        before['items'][1].update(unitPrice={'amount':'6.24','currency':'USD'},lineTotal={'amount':'6.24','currency':'USD'})
        after['items'][1].pop('unitPrice');after['items'][1].pop('lineTotal')
        self.assertEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))
        self.assertNotEqual(fn(before,'target'),fn(after,'target'))
        self.assertNotIn('unitPrice',after['items'][1])
        # A fresh post-QA response still differs if prices or currency change.
        quoted=deepcopy(after);quoted['items'][1]['unitPrice']={'amount':'6.24','currency':'AUD'}
        self.assertNotEqual(fn(after,'target'),fn(quoted,'target'))

    def test_omitted_quotes_do_not_hide_partial_null_invalid_or_business_changes(self):
        for change in ('partial','null','invalid_before','different_currencies','recipient','quantity','sku','artwork','charges'):
            with self.subTest(change=change):
                before,after=self.fixture();fn=business()
                before['items'][1].update(unitPrice={'amount':'6.24','currency':'USD'},lineTotal={'amount':'6.24','currency':'USD'})
                after['items'][1].pop('unitPrice');after['items'][1].pop('lineTotal')
                if change=='partial':after['items'][1]['lineTotal']={'amount':'6.24','currency':'USD'}
                if change=='null':after['items'][1].update(unitPrice=None,lineTotal=None)
                if change=='invalid_before':before['items'][1]['unitPrice']['amount']='NaN'
                if change=='different_currencies':before['items'][1]['lineTotal']['currency']='AUD'
                if change=='recipient':after['recipient']['name']='Changed'
                if change=='quantity':after['items'][1]['quantity']=2
                if change=='sku':after['items'][1]['sku']='Changed'
                if change=='artwork':after['items'][1]['assets']=[{'url':'Changed'}]
                if change=='charges':after['charges']=[{'id':'charged'}]
                self.assertNotEqual(fn(before,'target',after_save=True),fn(after,'target',after_save=True,before=before))

    def test_quote_diagnostics_distinguish_absent_null_and_currency_without_exposing_other_fields(self):
        tree=ast.parse(Path('prodigi_browser.py').read_text(encoding='utf-8'))
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='price_differences')
        ns={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'prodigi_browser.py','exec'),ns)
        before,after=self.fixture()
        before['items'][1]['unitPrice']={'amount':'6.24','currency':'USD'}
        after['items'][1]['unitPrice']=None
        after['recipient']['private']='Must never appear'
        diff=ns['price_differences'](before,after)
        self.assertEqual(diff[0],dict(item_id='sibling',field='unitPrice',
            before=dict(state='quoted',amount='6.24',currency='USD'),after=dict(state='null')))
        self.assertEqual(diff[1]['before'],{'state':'absent'})
        self.assertNotIn('Must never appear',str(diff))
        self.assertNotEqual(business()(before,'target',after_save=True),business()(after,'target',after_save=True,before=before))


if __name__=='__main__':unittest.main()
