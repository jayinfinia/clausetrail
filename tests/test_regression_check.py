"""The pull request retrieval check: it must pass on itself and fail on each kind of regression it promises to catch."""
import copy
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tracking-tests-'))

from benchmarks import regression
from eval import cuad_eval
from tests.test_eval_harness import cuad_file

BASELINE = {'contracts': 2, 'questions': 100, 'p95_ratio_to_frozen': {'lexical': .05, 'hybrid': .17},
            'quality': [{'system': s, 'budget_chars': b, 'hit': 90.0, 'whole_clause': 80.0} for s in ('lexical', 'hybrid') for b in regression.BUDGETS]}


class RegressionCheckTests(unittest.TestCase):
    def problems(self, change):
        now = copy.deepcopy(BASELINE); change(now)
        return regression.compare(now, BASELINE)[1]

    def test_same_or_better_passes(self):
        self.assertEqual(self.problems(lambda now: None), [])
        self.assertEqual(self.problems(lambda now: now['quality'][0].update(hit=95.0)), [])
        self.assertEqual(self.problems(lambda now: now['quality'][0].update(hit=89.5)), [])  # inside the tolerance

    def test_each_regression_fails(self):
        self.assertIn('hit rate at 3,157', self.problems(lambda now: now['quality'][0].update(hit=88.5))[0])
        self.assertIn('whole clause', self.problems(lambda now: now['quality'][3].update(whole_clause=70.0))[0])
        self.assertIn('p95', self.problems(lambda now: now['p95_ratio_to_frozen'].update(hybrid=.9))[0])
        self.assertIn('sample changed', self.problems(lambda now: now.update(questions=99))[0])
        self.assertIn('only in one', self.problems(lambda now: now['quality'].pop())[0])

    def test_measures_a_contract(self):
        folder = tempfile.mkdtemp(); cuad_file(folder)
        with patch.dict(os.environ, {'EMBEDDING_MODEL_DIR': ''}):  # hybrid falls back to lexical without a model
            now = regression.measure(cuad_eval.load(folder))
        self.assertEqual(now['questions'], 2)
        self.assertEqual({r['hit'] for r in now['quality'] if r['budget_chars'] == 20000}, {100.0})
        self.assertIn('| ok |', regression.report(regression.compare(now, now)[0], now))

    def test_sample_never_reads_held_out_contracts(self):
        with patch.object(regression, 'load', return_value=[]) as load:
            regression.sample('folder')
        load.assert_called_once_with('folder', 'dev')


if __name__ == '__main__':
    unittest.main()
