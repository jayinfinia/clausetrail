"""Shared, cached inputs for ranking experiments: passages, gold spans and embeddings per CUAD contract.

    python -m eval.passages --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split dev --variant int8

Embeddings are cached in .local/bench/ (never committed) so experiments do not re-run the model."""
import argparse
import sys
import time
from pathlib import Path

from eval.cuad_eval import load, question_for, record_for

CACHE = Path('.local/bench')


def cache_path(split, variant):
    return CACHE / f'minilm-{variant}-{split}.npz'


def build(cuad, models, split, variant, threads=4):
    import numpy as np
    from backend.services.embeddings import Embedder
    from backend.services.retrieval import DocumentIndex
    embedder = Embedder(models, variant, threads=threads); contracts = load(cuad, split)
    texts, sizes = [], []
    for c in contracts:
        passages = DocumentIndex('', record_for(c).blocks).passages
        texts += [p[2] for p in passages]; sizes.append(len(passages))
    questions = sorted({question_for(qa) for c in contracts for qa in c['qas']})
    CACHE.mkdir(parents=True, exist_ok=True); t0 = time.time(); parts = []
    for at in range(0, len(texts), 4096):
        parts.append(embedder.encode(texts[at:at + 4096]))
        print(f'{split} {variant}: {min(at + 4096, len(texts))}/{len(texts)} {time.time() - t0:.0f}s', file=sys.stderr, flush=True)
    np.savez(cache_path(split, variant), passages=np.vstack(parts).astype(np.float16), sizes=np.array(sizes),
             questions=embedder.encode(questions), question_text=np.array(questions))


def contracts_with_vectors(cuad, split, variant):
    """Yield (contract, record, index, passage vectors, {question: vector}) for every contract of a split."""
    import numpy as np
    from backend.services.retrieval import document_index
    data = np.load(cache_path(split, variant)); at = 0
    questions = dict(zip(data['question_text'].tolist(), data['questions'])); vectors = data['passages']
    for contract, size in zip(load(cuad, split), data['sizes'].tolist()):
        record = record_for(contract); index = document_index(record)
        assert len(index.passages) == size, 'Stale embedding cache: rebuild it with python -m eval.passages'
        yield contract, record, index, vectors[at:at + size].astype(np.float32), questions
        at += size


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True)
    ap.add_argument('--split', choices=['dev', 'test'], required=True); ap.add_argument('--variant', choices=['fp32', 'int8'], default='int8')
    args = ap.parse_args(); build(args.cuad, args.models, args.split, args.variant)
