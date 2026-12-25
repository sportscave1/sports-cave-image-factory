"""Pure CSV reuse only; executable importer/session/failure contracts."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import unittest
from unittest.mock import patch

import reviews_page as page
from reviews_import import read_csv,preview
from reviews_model import auto_mapping


def csv(body='Detailed synthetic review',rating='5'):
    return ('review_id;stars;review_body;customer;handle\n42;'+rating+';'+body+';Collector;café\n').encode('utf-8-sig')


class CsvReuseTests(unittest.TestCase):
    def setUp(self):
        self.state={};self.stub=patch.object(page,'state',return_value=self.state);self.stub.start();self.addCleanup(self.stub.stop)

    def test_equal_bytes_parse_once_and_preserve_unicode_mapping(self):
        data=csv();expected=read_csv(data)
        with patch('reviews_import.read_csv',wraps=read_csv) as parser:
            self.assertEqual(page.import_csv(data),expected)
            self.assertEqual(page.import_csv(bytes(bytearray(data))),expected)
            self.assertEqual(parser.call_count,1)
        self.assertEqual(auto_mapping(expected[0])['body'],'review_body')

    def test_changed_file_replaces_single_entry_and_switch_back_reparses(self):
        a,b=csv(),csv('Edited same filename')
        with patch('reviews_import.read_csv',wraps=read_csv) as parser:
            for data in (a,b,a):self.assertEqual(page.import_csv(data),read_csv(data))
            self.assertEqual(parser.call_count,3)
        self.assertEqual(set(self.state),{'import_csv'});self.assertEqual(self.state['import_csv'][0],a)

    def test_invalid_changed_input_discards_old_success_and_is_never_cached(self):
        for data in (b'\xff',b'a,a\n1,2',b'a,b\n1,2,3',b'a\0',b'x'*(10*1024*1024+1),b'a\n'+b'1\n'*10001):
            page.import_csv(csv())
            for _ in range(2):
                with self.assertRaises(ValueError):page.import_csv(data)
                self.assertNotIn('import_csv',self.state)

    def test_store_failure_and_edits_do_not_become_parsed_file_validation(self):
        from unittest.mock import Mock
        data=csv();headers,rows=page.import_csv(data);before=deepcopy(rows);store=Mock()
        store.match_products.return_value=[None];store.q.return_value=[]
        first=preview(rows,auto_mapping(headers),store)
        store.q.return_value=[{'dedupe_key':first['items'][0]['dedupe_key'],'source_fingerprint':None}]
        second=preview(page.import_csv(data)[1],auto_mapping(headers),store)
        self.assertEqual((first['ready'],second['ready']),(1,0));self.assertEqual(rows,before)
        store.q.side_effect=RuntimeError('Synthetic unavailable')
        with self.assertRaises(RuntimeError):preview(rows,auto_mapping(headers),store)
        self.assertEqual(page.import_csv(data),(headers,before))

    def test_mapping_and_source_changes_revalidate_and_do_not_mutate_raw(self):
        from unittest.mock import Mock
        headers,rows=page.import_csv(csv());before=deepcopy(rows);store=Mock();store.q.return_value=[];store.match_products.return_value=[None]
        for source in ('csv','judgeme'):
            for published_only in (False,True):
                self.assertEqual(preview(rows,auto_mapping(headers),store,source,published_only=published_only),preview(deepcopy(before),auto_mapping(headers),store,source,published_only=published_only))
        self.assertEqual(rows,before)

    def test_concurrent_sessions_and_bounded_soak_do_not_share_cache(self):
        # Thread-local state models independent Streamlit sessions.
        import threading
        local=threading.local()
        def work(index):
            local.state={};data=csv('Session '+str(index));expected=read_csv(data)
            for _ in range(40):self.assertEqual(page.import_csv(data),expected)
            self.assertEqual(len(local.state),1)
            return local.state['import_csv'][0]
        with patch.object(page,'state',side_effect=lambda:local.state):
            with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(work,range(24)))
        self.assertEqual(len(set(results)),24);self.assertEqual(self.state,{})

    def test_removed_upload_releases_parse_entry_and_unauthorised_page_denies_access(self):
        from streamlit.testing.v1 import AppTest
        script='''
import streamlit as st
from unittest.mock import Mock,patch
import reviews_page as p
st.session_state['reviews-tabs']='Import reviews'
store=Mock();store.q.return_value=[];store.imports.return_value=[]
user={'id':'synthetic','role':'admin','is_active':True,'page_permissions':[]}
st.session_state.setdefault('reviews_state',{})['import_csv']=(b'synthetic',[],[])
with patch.object(p,'read',side_effect=lambda state,key,fn,ttl=60:(fn(),'READY')):
 p.render_page(user,store=store)
assert 'import_csv' not in st.session_state['reviews_state']
'''
        self.stub.stop()
        try:
            app=AppTest.from_string(script).run();self.assertFalse(app.exception)
        finally:self.stub.start()
        for user in ({'role':'admin','is_active':False},{'role':'worker','is_active':True,'page_permissions':[]}):
            with self.assertRaises(PermissionError):page.render_page(user)


if __name__=='__main__':unittest.main()
