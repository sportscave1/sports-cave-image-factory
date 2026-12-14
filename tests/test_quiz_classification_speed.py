"""Quiz title identity contracts: structured identities and token boundaries."""
import unittest
from product_quiz import classify

class QuizTitleIdentity(unittest.TestCase):
    def test_titles_keep_unicode_boundaries_and_multiple_subjects(self):
        cases=[('Michael Jordan vs Kobe Bryant',['Kobe Bryant','Michael Jordan']),
               ('MICHAEL---JORDAN',['Michael Jordan']),
               ('Ｍｉｃｈａｅｌ Ｊｏｒｄａｎ',['Michael Jordan']),
               ('Michael Jordanian',[]),('',[])]
        for title,subjects in cases:
            with self.subTest(title=title):
                result=classify({'id':'1','title':title})
                self.assertEqual(result['subjects'],subjects)
    def test_title_edits_and_override_aliases_are_visible_each_call(self):
        row={'id':'1','title':'Michael Jordan'}
        self.assertIn('Michael Jordan',classify(row)['subjects'])
        row['title']='Shane Warne'
        self.assertEqual(classify(row)['subjects'],['Shane Warne'])
        self.assertEqual(classify(row,{'subjects':['MJ']},{'MJ':'Michael Jordan'})['subjects'],['Michael Jordan'])
        self.assertEqual(classify(row,{'subjects':[]})['subjects'],[])
