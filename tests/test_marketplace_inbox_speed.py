"""Bounded inbox query regression, access, failure and freshness contracts."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from uuid import UUID

import marketplace_chat as chat
from marketplace_store import PREFIX, read
from crm_store import StoreUnavailable
from tests.test_marketplace import FakeDatabase, FakeConnection

UID=str(UUID(int=1));SELLER=str(UUID(int=2));OTHER=str(UUID(int=3))

def populate(db,count=100):
    db.values[PREFIX+'account:'+UID]=dict(id=UID,status='active',email='buyer@example.invalid')
    for i in range(count):
        key=str(UUID(int=100+i))
        db.values[PREFIX+'thread:'+key]=dict(id=key,buyer_id=UID,seller_id=SELLER,
            item_title='Synthetic '+str(i),buyer_name='Buyer',seller_name='Seller',seq=i,
            blocked_by=[],private_secret='must remain private')
        db.values[PREFIX+'member-thread:'+UID+':'+key]=dict(id=key)

def legacy(store,uid):
    with store.db() as conn:
        profile=store._active(conn,uid);store._claim(conn,profile)
        indexes=chat.scan(conn,'member-thread:'+uid+':',recent=True,limit=100)
        threads=[read(conn,'thread:'+row['id']) for row in indexes]
        return [store._public_thread(t,uid) for t in threads if t and uid in (t['buyer_id'],t.get('seller_id'))]

class InboxTests(unittest.TestCase):
    def setUp(self):
        self.db=FakeDatabase();populate(self.db)
        self.queries=[]
        original=FakeConnection.execute
        def execute(conn,sql,args=()):
            self.queries.append((sql,deepcopy(args)));return original(conn,sql,args)
        self.patcher=patch.object(FakeConnection,'execute',execute);self.patcher.start();self.addCleanup(self.patcher.stop)
        self.store=chat.ChatStore(self.db.connect)

    def test_populated_outputs_and_bounded_query_count(self):
        expected=legacy(self.store,UID);self.queries.clear()
        self.assertEqual(self.store.inbox(UID),expected)
        self.assertEqual(len(self.queries),4)
        batch=self.queries[-1];self.assertEqual(len(batch[1][0]),100)
        self.assertNotIn('private_secret',expected[0]);self.assertEqual(len(expected),100)

    def test_missing_nonmember_and_seller_access(self):
        keys=[k for k in self.db.values if k.startswith(PREFIX+'thread:')]
        del self.db.values[keys[0]]
        self.db.values[keys[1]]['buyer_id']=OTHER
        self.db.values[keys[2]].update(buyer_id=OTHER,seller_id=UID,blocked_by=[UID],report={'status':'new'})
        expected=legacy(self.store,UID);self.assertEqual(self.store.inbox(UID),expected)
        self.assertEqual(len(expected),98)
        seller=next(r for r in expected if r['role']=='seller')
        self.assertTrue(seller['blocked_by_me']);self.assertTrue(seller['reported'])

    def test_index_order_and_duplicate_ids_survive_unordered_sql(self):
        ids=[str(UUID(int=i)) for i in (199,102,199,100)]
        def scan(conn,prefix,**kw):return [{'id':key} for key in ids] if prefix.startswith('member-thread:') else []
        with patch.object(chat,'scan',scan):
            self.assertEqual([r['id'] for r in self.store.inbox(UID)],ids)

    def test_empty_inbox_skips_batch(self):
        for k in list(self.db.values):
            if k.startswith(PREFIX+'member-thread:'):del self.db.values[k]
        self.assertEqual(self.store.inbox(UID),[])
        self.assertEqual(len(self.queries),3)

    def test_blocked_and_missing_account_deny_before_thread_query(self):
        self.db.values[PREFIX+'account:'+UID]['status']='blocked'
        for uid in (UID,OTHER):
            self.queries.clear()
            with self.assertRaises(PermissionError):self.store.inbox(uid)
            self.assertEqual(len(self.queries),1)

    def test_changed_thread_is_fresh_and_outputs_are_independent(self):
        result=self.store.inbox(UID);result[0]['item_title']='Caller modification'
        key=PREFIX+'thread:'+result[0]['id']
        self.db.values[key]['item_title']='Server edit'
        self.assertEqual(self.store.inbox(UID)[0]['item_title'],'Server edit')
        self.assertEqual(self.store.inbox(UID),legacy(self.store,UID))

    def test_batch_failure_propagates_then_retry_reads_fresh(self):
        original=FakeConnection.execute
        def fail(conn,sql,args=()):
            if 'key=ANY' in sql:raise OSError('Synthetic timeout')
            return original(conn,sql,args)
        with patch.object(FakeConnection,'execute',fail),self.assertRaises(StoreUnavailable):self.store.inbox(UID)
        self.assertEqual(self.store.inbox(UID),legacy(self.store,UID))

    def test_limit_and_parameterised_malformed_legacy_id(self):
        populate(self.db,125)
        self.assertEqual(len(self.store.inbox(UID)),100)
        raw="legacy' OR true --"
        self.db.values[PREFIX+'thread:'+raw]=dict(id=raw,buyer_id=UID,seller_id=None,item_title='Legacy',blocked_by=[])
        def scan(conn,prefix,**kw):return [{'id':raw}] if prefix.startswith('member-thread:') else []
        with patch.object(chat,'scan',scan):
            self.assertEqual(self.store.inbox(UID),legacy(self.store,UID))
        self.assertNotIn(raw,self.queries[-1][0])

if __name__=='__main__':unittest.main()
