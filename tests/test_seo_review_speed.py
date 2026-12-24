"""Preserve saved review decisions while bounding full-record revision work."""
import copy
import unittest
from unittest.mock import patch
import seo_phase1 as model

class ReviewRevisionTests(unittest.TestCase):
    def test_latest_matching_revision_and_stale_decisions(self):
        row={'id':'one','body':'first'};digest=model.revision(row)
        state={'review_decisions':[{'target':'one','revision':digest,'decision':'Approved'},{'target':'one','revision':'stale','decision':'Rejected'},{'target':'one','revision':digest,'decision':'Changes requested'}]}
        with patch.object(model,'revision',wraps=model.revision) as calculate:
            self.assertEqual(model.valid_decision(state,row),'Changes requested');self.assertEqual(calculate.call_count,1)
        self.assertEqual(model.valid_decision(state,{**row,'body':'edited'}),'Needs review')
    def test_no_matching_target_keeps_revision_lazy(self):
        # This value cannot serialize, but no matching target must inspect it.
        row={'id':'one','body':{1:'int','a':'text'}}
        with patch.object(model,'revision',side_effect=AssertionError('unneeded')):
            self.assertEqual(model.valid_decision({'review_decisions':[{'target':'other'}]},row),'Needs review')
    def test_fresh_calls_observe_history_and_record_edits(self):
        row={'id':'one','body':'first'};state={'review_decisions':[{'target':'one','revision':model.revision(row),'decision':'Approved'}]}
        self.assertEqual(model.valid_decision(state,row),'Approved');row['body']='second';self.assertEqual(model.valid_decision(state,row),'Needs review')
        state['review_decisions'].append({'target':'one','revision':model.revision(row),'decision':'Rejected'});self.assertEqual(model.valid_decision(state,row),'Rejected')
    def test_input_immutability(self):
        row={'id':'one','body':['first']};state={'review_decisions':[{'target':'one','revision':model.revision(row),'decision':'Approved'}]};before=copy.deepcopy((state,row));model.valid_decision(state,row);self.assertEqual((state,row),before)
    def test_matching_malformed_revision_precedes_serialization(self):
        with patch.object(model,'revision',side_effect=AssertionError('must fail key first')):
            with self.assertRaises(KeyError):model.valid_decision({'review_decisions':[{'target':'one'}]},{'id':'one'})
    def test_unmatched_malformed_fields_and_last_decision_only(self):
        row={'id':'one'};digest=model.revision(row)
        self.assertEqual(model.valid_decision({'review_decisions':[{'target':'elsewhere'},{'target':'one','revision':digest},{'target':'one','revision':digest,'decision':'Approved'}]},row),'Approved')
        with self.assertRaises(KeyError):model.valid_decision({'review_decisions':[{}]},row)
    def test_serialization_failure_preserved_for_match(self):
        with self.assertRaises(TypeError):model.valid_decision({'review_decisions':[{'target':'one','revision':'x'}]},{'id':'one','body':{1:1,'a':2}})

if __name__=='__main__':unittest.main()
