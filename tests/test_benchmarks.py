"""The benchmark code itself, on a tiny fictional contract with a stand-in answer model."""
import os
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tracking-tests-'))

from benchmarks import answers
from tests.test_eval_harness import cuad_file


def fake_chat(system, payload, schema):
    if 'verdicts' in schema.get('properties', {}):
        return {'verdicts': [{'claim_index': 0, 'check': 'ok', 'supported': True, 'answers_question': True}]}
    for passage in (p for d in payload['documents'] for p in d['passages']):
        if 'governing law' in payload['question'] and 'State of Delaware' in passage['text']:
            return {'relevant_source_ids': [passage['source_id']], 'claims': [{'evidence': [{'source_id': passage['source_id'], 'quote': 'governed by the laws of the State of Delaware'}], 'text': 'Delaware law governs.'}], 'not_stated': [], 'conflicting': False}
    return {'relevant_source_ids': [], 'claims': [], 'not_stated': [], 'conflicting': False}


class AnswerBenchmarkTests(unittest.TestCase):
    def test_run_resume_and_grade(self):
        folder = tempfile.mkdtemp(); cuad_file(folder); written = {}
        from backend.services import grounded_qa, qa_provider
        original = grounded_qa.retrieve; self.addCleanup(setattr, grounded_qa, 'retrieve', original)
        run = ['run', '--cuad', folder, '--limit', '2', '--retriever', 'lexical', '--folder', folder]
        with patch.object(answers, 'write', lambda name, payload: written.__setitem__(name, payload)), patch.object(qa_provider, 'readiness', lambda: {'ready': True, 'model': 'fake'}), \
                patch.object(qa_provider, 'chat', side_effect=fake_chat) as chat, patch.object(qa_provider, 'model_name', lambda: 'fake'):
            answers.main(run); first = chat.call_count; self.assertEqual(written['answers_lexical']['questions'], 2)
            self.assertEqual(written['answers_lexical']['clause_absent']['declined']['percent'], 100.0)
            answers.main(run); self.assertEqual(chat.call_count, first)  # resumed: nothing asked twice
            sheet = Path(folder) / 'answers_lexical.csv'
            with open(sheet, newline='') as f: rows = list(csv.DictReader(f))
            for r in rows: r['grade'] = 'correct' if r['status'] == 'answered' else 'correct_abstention'
            with open(sheet, 'w', newline='') as f: w = csv.DictWriter(f, answers.COLUMNS); w.writeheader(); w.writerows(rows)
            answers.main(['grade', '--retriever', 'lexical', '--folder', folder]); self.assertEqual(written['answer_correctness_lexical']['graded_questions'], 2)
            answers.main(run)  # a rerun keeps the person's grades
            with open(sheet, newline='') as f: self.assertTrue(all(r['grade'] for r in csv.DictReader(f)))

    def test_wilson_interval(self):
        self.assertEqual(answers.wilson(12, 20)['ci95'], [38.7, 78.1]); self.assertIsNone(answers.wilson(0, 0))


class ResultFileTests(unittest.TestCase):
    def test_every_result_records_how_it_was_made(self):
        for path in (Path(__file__).parent.parent / 'benchmarks' / 'results').glob('*.json'):
            environment = json.loads(path.read_text())['environment']
            for key in ('command', 'commit', 'cpu', 'python', 'packages', 'measured_at'): self.assertTrue(environment.get(key), f'{path.name}: {key}')


if __name__ == '__main__':
    unittest.main()
