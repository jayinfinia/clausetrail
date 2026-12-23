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
