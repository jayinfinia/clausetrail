"""Deterministic checks on misstated claims, and the benchmark that measures them. Fictional text, no model."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='clausetrail-tests-'))

from backend.services.grounded_qa import unknown_name
from backend.services.quotes import check_literals, replaced_amount
from benchmarks import unsupported
from tests.test_answer_hardening import draft, record, run, verdict
from tests.test_eval_harness import cuad_file

missing = lambda claim, evidence: check_literals(claim, evidence)[0]


class AmountTests(unittest.TestCase):
    def test_a_number_must_count_the_same_thing(self):
        for claim, evidence in [('Notice of 30 months.', 'thirty (30) days notice'), ('A fee of $5,000.', 'a fee of $5,000,000'), ('A cap of $30.', 'within 30 days'),
                                ('A royalty of 10%.', 'ten (10) days'), ('The term is five years.', 'a term of two years')]:
            self.assertTrue(missing(claim, evidence), claim)

    def test_the_same_amount_in_other_words_is_accepted(self):
        for claim, evidence in [('Notice of thirty days.', 'thirty (30) days notice'), ('The term is one year.', 'twelve (12) months'), ('The term is 2 years.', 'twenty-four months'),
                                ('A cap of $1.5 million.', 'a cap of US$1,500,000'), ('A fee of $5000.', 'Five Thousand Dollars'), ('10 percent.', 'ten (10%) percent'), ('Notice of 14 days.', 'two weeks notice'),
                                ('Notice of one hundred eighty days.', '180 days'), ('Notice of 180 days.', 'one hundred and eighty days'), ('Notice of 30 days.', '30 to 60 days'), ('Notice of 30 days.', '30-60 days'),
                                ('A 30-day period.', 'thirty (30) consecutive days'), ('Ends after 2 years.', 'until the second anniversary'), ('See Section 12.3.', 'Section 12.3(a)'), ('It renews for one year.', 'renews annually')]:
            self.assertEqual(missing(claim, evidence), [], claim)

    def test_a_full_date_supports_only_itself(self):
        self.assertTrue(missing('It ends on April 2, 2026.', 'It ends on March 2, 2026.'))
        self.assertTrue(missing('It ends on April 2, 2026.', 'from March 2, 2026 to April 5, 2027'))
        for evidence in ('January 1 through March 31, 2026', 'effective 1/1/26', 'the 1st day of January, 2026'):
            self.assertEqual(missing('It starts on January 1, 2026.', evidence), [], evidence)

    def test_an_amount_replaced_by_one_from_another_passage_is_rejected(self):
        self.assertEqual(replaced_amount('Notice of 60 days is required.', 'upon thirty (30) days notice'), '60 days')
        for claim, quote in [('Notice of 30 days.', 'upon thirty (30) days notice'), ('Notice of 60 days.', 'upon written notice'), ('30 days, or 60 days after renewal.', 'thirty (30) days'),
                             ('A fee of $500 applies.', 'within 30 days'), ('It renews for one year.', 'thirty (30) days notice')]:
            self.assertIsNone(replaced_amount(claim, quote), claim)
        r = record(blocks=[{'id': '1', 'locator': 'Line 1', 'text': 'Either party may terminate upon thirty (30) days notice.'}, {'id': '2', 'locator': 'Line 2', 'text': 'Invoices are payable within sixty (60) days.'}])
        result, mocked = run([draft('Either party may terminate on 60 days notice.', 'terminate upon thirty (30) days notice'), verdict()], [r], 'How can it be terminated?')
        self.assertFalse(result['claims']); self.assertEqual(result['diagnostics']['number_not_in_evidence'], 1); self.assertEqual(mocked.call_count, 1)


class NameTests(unittest.TestCase):
    def test_a_name_the_document_never_mentions(self):
        r = record(text='The laws of England govern. Northfield Labs shall notify the Recipient by 3/2/2026.')
        for claim in ('It may be assigned to Halvorsen Industries.', 'It is governed by the laws of Nevada.'): self.assertTrue(unknown_name(claim, [r]), claim)
        for claim in ('Halted work must resume.', 'English law governs.', "Northfield's notice goes to the Recipient by March 2, 2026.", 'The Non-Compete clause binds Elm Fictional University.', 'THE HALVORSEN CLAUSE'):
            self.assertIsNone(unknown_name(claim, [r]), claim)

    def test_the_claim_is_dropped_before_the_model_is_asked(self):
        result, mocked = run([draft('Transfer to Halvorsen Industries needs consent.', 'without the prior written consent of Provider'), verdict()])
        self.assertFalse(result['claims']); self.assertEqual(result['diagnostics']['name_not_in_document'], 1); self.assertEqual(mocked.call_count, 1)


class CorruptionTests(unittest.TestCase):
    CLAUSE = 'The Company shall not pay the Distributor more than $5,000 within thirty (30) days after March 2, 2026, except with a non-exclusive license under the laws of Nevada.'

    def test_every_corruption_changes_the_clause_and_true_variants_keep_the_facts(self):
        import random
        for name, change in (unsupported.CLAIM | unsupported.QUOTE).items():
            if name == 'amount_from_elsewhere_in_contract': continue
            clause = self.CLAUSE.replace('shall not', 'shall') if 'not_added' in name else self.CLAUSE.replace('thirty (30)', 'thirty') if 'words' in name else self.CLAUSE
            self.assertNotIn(change(clause, random.Random(1), self.CLAUSE), (None, clause), name)
        for name, change in unsupported.TRUE.items():
            claim = change(self.CLAUSE, random.Random(1), self.CLAUSE)
            if claim: self.assertEqual(missing(claim, self.CLAUSE), [], name)

    def test_benchmark_runs_both_versions(self):
        folder = tempfile.mkdtemp(); cuad_file(folder); written = {}
        with patch.object(unsupported, 'write', lambda name, payload: written.update(payload)), patch.dict(os.environ): unsupported.main(['--cuad', folder, '--split', 'test', '--workers', '1'])
        self.assertEqual(written['true_claims_stopped']['verbatim']['after']['stopped'], 0); self.assertGreater(written['true_claims_stopped']['verbatim']['after']['of'], 0)
        json.dumps(written)


if __name__ == '__main__':
    unittest.main()
