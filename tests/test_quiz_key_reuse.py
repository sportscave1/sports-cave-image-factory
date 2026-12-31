"""Compilation-local normalized identities preserve inputs, lifetime and bounds."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import product_quiz as quiz
from product_quiz_publish import compile_catalogue


class KeyReuse(unittest.TestCase):
    def test_identical_strings_reuse_but_distinct_unicode_inputs_keep_identity(self):
        with patch.object(quiz, '_key', wraps=quiz._key) as normalize:
            with quiz._reuse_keys():
                for value in ('Michael Jordan', 'MICHAEL---JORDAN', 'Ｍｉｃｈａｅｌ Ｊｏｒｄａｎ', 'Michae\u0301l Jordan', '', '日本 🏀'):
                    self.assertEqual(quiz.key(value), quiz._key(value))
                    calls=normalize.call_count
                    self.assertEqual(quiz.key(value), quiz.key(value))
                    self.assertEqual(normalize.call_count,calls)

    def test_entry_and_string_bounds_do_not_change_results(self):
        with quiz._reuse_keys():
            for i in range(800):
                value='Identity '+str(i)
                self.assertEqual(quiz.key(value),quiz._key(value))
            self.assertEqual(len(quiz._key_reuse.get()),512)
        for value in ('x'*200, 'x'*201, 'x'*10000):
            with quiz._reuse_keys():
                self.assertEqual(quiz.key(value),quiz._key(value))
                self.assertEqual(len(quiz._key_reuse.get()),int(len(value)<=200))

    def test_custom_objects_and_string_subclasses_are_evaluated_each_time(self):
        class Changing:
            def __init__(self):self.calls=0
            def __str__(self):self.calls+=1;return 'Edition '+str(self.calls)
        class Special(str):pass
        item=Changing()
        with quiz._reuse_keys():
            self.assertEqual(quiz.key(item),'edition 1')
            self.assertEqual(quiz.key(item),'edition 2')
            self.assertEqual(quiz.key(Special('Jordan')),'jordan')
            self.assertEqual(quiz._key_reuse.get(),{})

    def test_nested_lifetime_exception_and_retry(self):
        self.assertIsNone(quiz._key_reuse.get())
        with quiz._reuse_keys():
            quiz.key('outer');outer=quiz._key_reuse.get()
            with self.assertRaisesRegex(RuntimeError,'failure'):
                with quiz._reuse_keys():
                    quiz.key('inner');raise RuntimeError('failure')
            self.assertIs(quiz._key_reuse.get(),outer)
            self.assertNotIn('inner',outer)
        self.assertIsNone(quiz._key_reuse.get())
        with self.assertRaises(ValueError):compile_catalogue([{'id':'invalid'}],{},{})
        self.assertIsNone(quiz._key_reuse.get())
        self.assertEqual(compile_catalogue([],{},{ } ),([],[]))

    def test_edits_aliases_overrides_and_duplicates_remain_current(self):
        rows=[dict(id='1',title='Michael Jordan',status='ACTIVE',handle='one',online_store_url='https://example.test/one')]
        a=compile_catalogue(rows,{},{} )
        rows[0]['title']='Shane Warne'
        b=compile_catalogue(rows,{},{} )
        self.assertNotEqual(a,b)
        c=compile_catalogue(rows,{'1':{'subjects':['MJ']}},{'MJ':'Kobe Bryant'})
        self.assertEqual(c[1][0]['subjects'],['Kobe Bryant'])
        d=compile_catalogue(rows,{'1':{'subjects':['MJ']}},{'MJ':'Michael Jordan'})
        self.assertEqual(d[1][0]['subjects'],['Michael Jordan'])
        duplicate=compile_catalogue(rows+rows,{},{} )
        self.assertEqual(len(duplicate[0]),1)
        self.assertEqual(len(duplicate[1]),2)
        self.assertIsNone(quiz._key_reuse.get())

    def test_concurrent_compilations_are_independent(self):
        def run(i):
            with quiz._reuse_keys():
                quiz.key(str(i));cache=quiz._key_reuse.get()
                self.assertEqual(cache,{str(i):str(i)})
            self.assertIsNone(quiz._key_reuse.get())
            return compile_catalogue([{'id':str(i+1),'title':'Michael Jordan'}],{},{})
        with ThreadPoolExecutor(max_workers=4) as pool:
            result=list(pool.map(run,range(24)))
        self.assertEqual(len(result),24)
        self.assertIsNone(quiz._key_reuse.get())
