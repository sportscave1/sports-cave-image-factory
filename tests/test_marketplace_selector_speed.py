"""Staff selector identity, order, fresh detail reads and access remain unchanged."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from scripts.benchmark_marketplace_selector import fixture, exercise, Selector, Store
import marketplace_page as page


class SelectorContracts(unittest.TestCase):
    def test_all_options_and_last_detail(self):
        rows=fixture(600);before=deepcopy(rows)
        labels,reads=exercise(page,rows,True)
        self.assertEqual(len(labels),600)
        self.assertEqual(labels[-1],rows[-1]['title']+' · '+page.money(rows[-1]['price_cents']))
        self.assertEqual(reads,['599'])
        self.assertEqual(rows,before)

    def test_duplicate_identity_preserves_first_label_and_order(self):
        rows=fixture(2);duplicate=deepcopy(rows[0]);duplicate['title']='Later duplicate';rows.append(duplicate)
        labels,reads=exercise(page,rows,True)
        self.assertEqual(labels[0],labels[-1]);self.assertEqual(reads,['0'])

    def test_edits_visible_next_render_and_status_filter(self):
        rows=fixture(2);first=exercise(page,rows)[0]
        rows[0]['title']='Changed title';rows[1]['status']='published'
        second=exercise(page,rows)[0]
        self.assertEqual(len(second),1);self.assertNotEqual(first[0],second[0])

    def test_failed_detail_read_is_honest(self):
        rows=fixture(1);st=Selector();st.error=lambda message:errors.append(message);errors=[]
        store=Store(rows)
        with patch.object(store,'review_listing',side_effect=TimeoutError):
            page.render_listings(st,store,rows,{'id':'synthetic','role':'admin'})
        self.assertEqual(len(errors),1);self.assertIn('temporarily unavailable',errors[0]);self.assertFalse(store.writes)

    def test_non_admin_does_not_read_listings(self):
        from unittest.mock import Mock
        store=Mock()
        with patch('os_accounts.is_admin',return_value=False),patch('streamlit.error'):
            page.render_page({'id':'synthetic','role':'staff'},store)
        store.listings.assert_not_called();store.enquiries.assert_not_called()


if __name__=='__main__':unittest.main()
