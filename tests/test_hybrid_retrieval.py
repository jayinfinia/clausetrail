"""Index cache, window merging, rank fusion and the lifecycle of stored vectors. No model file is needed."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp(prefix='tracking-tests-'))

from backend import config, metrics
from backend.services import embeddings, retrieval

try:
    import numpy as np
except ImportError:
    np = None


def record(rid, *texts, **extra):
    blocks = [{'id': str(i + 1), 'locator': f'Line {i + 1}', 'text': t} for i, t in enumerate(texts)]
    return SimpleNamespace(**{'id': rid, 'filename': f'{rid}.txt', 'blocks': blocks, 'source_version': 'v1', 'digest': rid, 'revision': 1,
                              'executed': False, 'parent_id': None, 'approved': {}, 'proposals': {}, **extra})


FILLER = [f'Clause {i}. The parties shall keep records of shipment number {i} and settle invoices on receipt of goods.' for i in range(400)]


class IndexTests(unittest.TestCase):
    def setUp(self): retrieval.clear_cache()

    def test_edited_text_never_uses_a_stale_index(self):
        r = record('a', 'Governing law is Delaware.')
        self.assertIn('Delaware', retrieval.retrieve('governing law', [r])[0][0]['text'])
        r.blocks[0]['text'] = 'Governing law is Ohio.'  # same id, digest and revision
        self.assertIn('Ohio', retrieval.retrieve('governing law', [r])[0][0]['text'])

    def test_cache_is_bounded_and_forgets(self):
        with patch.object(retrieval, 'CACHE_DOCUMENTS', 3):
            records = [record(f'd{i}', f'text {i}') for i in range(5)]
            for r in records: retrieval.document_index(r)
            self.assertEqual(len(retrieval._cache), 3)
            retrieval.forget(records[-1]); self.assertEqual(len(retrieval._cache), 2)

    def test_two_records_with_the_same_text_keep_their_own_identity(self):
        a, b = record('a', 'Notice period is 30 days.'), record('b', 'Notice period is 30 days.')
        self.assertEqual({h['agreement_id'] for h in retrieval.retrieve('notice period', [a, b])[0]}, {'a', 'b'})


def contract(rid, party, law, **extra):
    """A long agreement whose governing-law clause sits far from the opening that names the party."""
    return record(rid, 'SUPPLY AGREEMENT', f'This Agreement is made between Northwind Labs, Inc. and {party} on May 1, 2020.', *FILLER[:60], f'Governing law. The law of {law} governs.', *FILLER[60:120], filename=f'{rid}.txt', **extra)


class NamedPartyTests(unittest.TestCase):
    def setUp(self):
        retrieval.clear_cache()
        names = ['Antares Pharma, Inc.', 'Burger Barn Corporation', 'Dialog Metals Ltd.', 'iPayment Group LLC'] + [f'Vendor{chr(97 + i)}x Trading Co.' for i in range(26)]
        self.records = [contract(f'r{i}', n, f'State{i}') for i, n in enumerate(names)]

    def share(self, question, *wanted):
        hits = retrieval.retrieve(question, self.records, budget=8000, dense=False)[0]
        return sum(len(h['text']) for h in hits if h['agreement_id'] in wanted) / sum(len(h['text']) for h in hits), hits

    def test_party_names_come_from_the_opening_without_suffixes(self):
        found = retrieval.party_names([{'text': 'Agreement dated May 1, 2020 between Antares Pharma, Inc. ("Antares") and AMAG'}, {'text': 'PHARMACEUTICALS, INC., a corporation'}])
        self.assertIn(('antares', 'pharma'), found); self.assertIn(('amag', 'pharmaceuticals'), found)

    def test_a_named_agreement_gets_most_of_the_budget_and_its_clause_is_found(self):
        for question in ('What law governs the contract with Antares Pharma?', 'what law governs the antares contract'):
            share, hits = self.share(question, 'r0')
            self.assertGreater(share, .7); self.assertTrue(any('State0 governs' in h['text'] for h in hits))
            self.assertGreater(len({h['agreement_id'] for h in hits}), 1)  # others stay visible for comparison

    def test_two_named_agreements_share_the_budget(self):
        share, hits = self.share('Compare governing law for Antares Pharma and Burger Barn', 'r0', 'r1')
        self.assertGreater(share, .7)
        for i in (0, 1): self.assertTrue(any(f'State{i} governs' in h['text'] for h in hits))

    def test_the_workspace_owner_found_everywhere_names_nothing(self):
        q = 'What law governs contracts of Northwind Labs?'; indexes = [retrieval.document_index(r) for r in self.records]
        self.assertEqual(retrieval.named_parties(q, indexes), set())
        self.assertEqual(retrieval.named_parties('What law governs Northwind Labs and Dialog Metals?', indexes), {2})

    def test_contract_words_captured_with_a_company_are_not_its_name(self):
        self.records[3].blocks[0]['text'] = 'BRANDING AGREEMENT This Second Amendment Corp. Licensor Company'
        indexes = [retrieval.document_index(r) for r in self.records]
        for q in ('Can the licensor end this agreement?', 'What does this second amendment change?'): self.assertEqual(retrieval.named_parties(q, indexes), set())

    def test_only_records_in_scope_can_be_named(self):
        hits = retrieval.retrieve('governing law for Antares Pharma', self.records[1:], budget=8000, dense=False)[0]
        self.assertNotIn('r0', {h['agreement_id'] for h in hits})

    def test_a_large_collection_is_indexed_once(self):
        many = [record(f'm{i}', f'Agreement {i} about item {i}') for i in range(400)]
        retrieval.retrieve('item 7', many, dense=False)
        with patch.object(retrieval, 'DocumentIndex', side_effect=AssertionError('index rebuilt')): retrieval.retrieve('item 9', many, dense=False)


class SurveyTests(unittest.TestCase):
    def setUp(self): retrieval.clear_cache()

    def test_every_agreement_is_covered_best_match_first(self):
        records = [contract(f'r{i}', f'Vendor{chr(97 + i % 26)}{chr(97 + i // 26)} Trading Co.', f'State{i}') for i in range(60)]
        records[41].blocks[90]['text'] = 'Non-compete. The supplier shall not compete with the buyer for two years.'
        found, coverage = retrieval.survey('Which contracts have a non-compete where the supplier shall not compete?', records, dense=False)
        self.assertEqual(coverage['documents_sent'], 60); self.assertEqual(found[0][0]['agreement_id'], 'r41')
        self.assertIn('Non-compete', ' '.join(p['text'] for p in found[0]))
        for group in found:
            self.assertEqual(len({p['agreement_id'] for p in group}), 1); self.assertLessEqual(sum(len(p['text']) for p in group), 2 * retrieval.SURVEY_MATCHES * retrieval.WINDOW)

    def test_agreements_without_a_shared_word_or_text_are_left_out(self):
        records = [record('a', 'Governing law is Delaware.'), record('b', 'Payment is due monthly.'), record('c')]
        found, coverage = retrieval.survey('governing law', records, dense=False)
        self.assertEqual([g[0]['agreement_id'] for g in found], ['a']); self.assertEqual(coverage['documents_total'], 3)
        self.assertEqual(retrieval.survey('governing law', [])[0], [])

    @unittest.skipUnless(np, 'numpy is not installed')
    def test_embeddings_stay_with_their_own_document(self):
        records = [record('a', 'Alpha one.', 'Alpha two.'), record('empty'), record('b', 'Beta one.', 'Disparaging remarks are forbidden.')]
        with patch.object(embeddings, 'similarities', return_value=[.1, .1, .1, .9]):
            found, _ = retrieval.survey('negative comments', records, matches=1)
        self.assertEqual(found[0][0]['agreement_id'], 'b'); self.assertIn('Disparaging', found[0][0]['text'])


class SelectionTests(unittest.TestCase):
    def test_budget_offsets_and_no_repeated_text(self):
        long = ' '.join(FILLER[:60]); r = record('a', long, *FILLER[60:], 'Audit rights: licensor may audit the books once a year.')
        for budget in (700, 3000, 9000):
            hits, coverage = retrieval.retrieve('Who may audit the books?', [r], budget=budget)
            self.assertLessEqual(sum(len(h['text']) for h in hits), budget); self.assertEqual(coverage['characters_sent'], sum(len(h['text']) for h in hits))
            seen = set()
            for h in hits:
                block = next(b for b in r.blocks if b['id'] == h['block_id'])
                self.assertEqual(block['text'][h['start']:h['end']], h['text']); self.assertLessEqual(len(h['text']), retrieval.MAX_PASSAGE)
                span = {(h['block_id'], i) for i in range(h['start'], h['end'])}
                self.assertFalse(span & seen); seen |= span
            self.assertTrue(any('audit the books' in h['text'] for h in hits))

    def test_match_brings_the_rest_of_its_clause(self):
        clause = 'Escrow. ' + 'The agent holds the source code in escrow for the licensee. ' * 9 + 'Release occurs on day 77.'
        self.assertGreater(len(clause), retrieval.WINDOW - 100)
        r = record('a', *FILLER, clause + ' ' + 'z' * 500)
        hits, _ = retrieval.retrieve('source code escrow agent', [r], budget=3000)
        self.assertTrue(any('Release occurs on day 77.' in h['text'] for h in hits))

    def test_whole_document_is_sent_when_it_fits(self):
        r = record('a', *FILLER[:90]); hits, coverage = retrieval.retrieve('shipment', [r])
        self.assertEqual(len(hits), 90); self.assertFalse(coverage['truncated'])


@unittest.skipIf(np is None, 'numpy is optional (requirements-ml.txt)')
class HybridTests(unittest.TestCase):
    """A stand-in embedder that knows 'disparage' and 'negative remarks' mean the same."""
    class Fake:
        calls = 0
        def encode(self, texts, batch=8):
            HybridTests.Fake.calls += len(texts); out = np.zeros((len(texts), 384), dtype=np.float32)
            for i, t in enumerate(texts): out[i, 0 if 'disparage' in t.lower() or 'negative remarks' in t else 1] = 1
            return out

    def setUp(self):
        retrieval.clear_cache(); embeddings.reset(); HybridTests.Fake.calls = 0; before = config.DATA; config.DATA = Path(tempfile.mkdtemp())
        for p in (patch.dict(os.environ, {'EMBEDDING_MODEL_DIR': '/fake'}), patch.object(embeddings, 'embedder', lambda: self.Fake())): p.start(); self.addCleanup(p.stop)
        self.addCleanup(setattr, config, 'DATA', before); self.addCleanup(embeddings.reset)
        self.record = record('a', *FILLER, 'Neither side may make negative remarks about the other.', *FILLER)

    def test_embeddings_find_a_clause_that_shares_no_words(self):
        ask = lambda **k: any('negative remarks' in h['text'] for h in retrieval.retrieve('Can they disparage us?', [self.record], budget=2000, lead_chars=0, **k)[0])
        self.assertFalse(ask(dense=False)); self.assertTrue(ask())

    def test_vectors_are_reused_then_deleted_with_the_document(self):
        retrieval.warm(self.record); after = HybridTests.Fake.calls; files = list((config.DATA / 'embeddings').iterdir()); self.assertEqual(len(files), 1)
        embeddings.reset(); retrieval.retrieve('disparage', [self.record]); self.assertEqual(HybridTests.Fake.calls, after + 1)  # only the question
        retrieval.forget(self.record); self.assertEqual(list((config.DATA / 'embeddings').iterdir()), []); self.assertFalse(embeddings._vectors)

    def test_damaged_vector_file_is_rebuilt(self):
        retrieval.warm(self.record); path = next((config.DATA / 'embeddings').iterdir()); path.write_bytes(b'broken'); embeddings.reset()
        self.assertTrue(retrieval.retrieve('disparage', [self.record])[0]); self.assertGreater(path.stat().st_size, 1000)

    def test_fusion_prefers_agreement_between_rankings(self):
        fused = retrieval.fuse([9, 8, 7, 0], [0, .9, .8, .1]); self.assertEqual(max(range(4), key=lambda i: fused[i]), 1)


class ConfigurationTests(unittest.TestCase):
    def test_lexical_by_default_and_clear_error_when_the_model_is_missing(self):
        with patch.dict(os.environ, {'EMBEDDING_MODEL_DIR': ''}): self.assertIsNone(embeddings.similarities('q', []))
        embeddings.reset()
        with patch.dict(os.environ, {'EMBEDDING_MODEL_DIR': '/nonexistent'}), self.assertRaises(embeddings.EmbeddingUnavailable): embeddings.embedder()

    def test_metrics_hold_durations_only(self):
        metrics.reset()
        for i in range(100): metrics.record('questions', i / 1000, 'answered')
        self.assertEqual(metrics.summary()['questions'], {'recent': 100, 'p50_ms': 50.0, 'p95_ms': 95.0, 'p99_ms': 99.0, 'outcomes': {'answered': 100}}); metrics.reset()


if __name__ == '__main__':
    unittest.main()
