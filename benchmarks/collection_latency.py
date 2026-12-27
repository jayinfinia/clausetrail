"""Time and memory of one question over a whole collection, each system alone in its own process.

    python -m benchmarks.collection_latency --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2

Sizes above 102 add dev contracts to the 102 test contracts. Documents are indexed and embedded beforehand, as the
app does at import; "after restart" is the first question with nothing in memory and the vectors on disk. Half the
questions name a party, half name none. Needs the vectors cached by eval.passages."""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import tracemalloc

from benchmarks.collection import collection, named_question, party_name, systems
from benchmarks.common import write
from benchmarks.latency import percentiles
from eval.cuad_eval import SEED, question_for

SYSTEMS = ('before_lexical', 'before_hybrid', 'lexical', 'hybrid')


def child(args):
    import numpy as np
    from backend.services import embeddings
    docs = collection(args.cuad, 'test', ['dev'])[:args.size]; rng = random.Random(SEED); records = [d[2] for d in docs]; asked = []
    for n in range(args.questions):
        _, contract, *_ = docs[rng.randrange(min(102, len(docs)))]; name = party_name(contract); qa = rng.choice(contract['qas'])
        asked.append(named_question(qa, name) if name and n % 2 else question_for(qa))
    folder = embeddings._file('x').parent; folder.mkdir(parents=True, exist_ok=True)
    for _, _, _, index, vectors in docs: np.save(embeddings._file(index.fingerprint), vectors.astype(np.float16))
    from backend.services import retrieval
    retrieval.clear_cache(); windows = sum(len(d[3].passages) for d in docs); del docs
    embeddings.embedder(); pick = systems([args.child])[args.child]
    timed = lambda q: (time.perf_counter(), pick(q, records, 20000), time.perf_counter())
    a, _, b = timed(asked[0]); times = []
    for q in asked[1:]:
        t0, _, t1 = timed(q); times.append(1000 * (t1 - t0))
    from benchmarks.frozen import retrieval_e6938db
    module = retrieval_e6938db if args.child.startswith('before') else retrieval
    module.clear_cache(); module.CACHE_DOCUMENTS = 10000; tracemalloc.start()  # after timing, because tracing is slow
    for record in records: module.document_index(record)
    print(json.dumps({'system': args.child, 'contracts_searched': len(records), 'windows': windows, 'after_restart_ms': round(1000 * (b - a)), 'question': percentiles(times), 'index_memory_mb': round(tracemalloc.get_traced_memory()[0] / 1e6, 1), 'vector_memory_mb': round(windows * 384 * 4 / 1e6, 1) if 'hybrid' in args.child else 0}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True); ap.add_argument('--sizes', type=int, nargs='+', default=[10, 102, 510])
    ap.add_argument('--questions', type=int, default=101); ap.add_argument('--systems', nargs='+', default=SYSTEMS); ap.add_argument('--child'); ap.add_argument('--size', type=int); ap.add_argument('--dry', action='store_true'); args = ap.parse_args()
    if args.child: return child(args)
    rows = []
    for size in args.sizes:
        for name in args.systems:
            with tempfile.TemporaryDirectory() as data:
                env = {**os.environ, 'DATA_DIR': data, 'EMBEDDING_MODEL_DIR': args.models, 'EMBEDDING_VARIANT': 'int8'}
                done = subprocess.run([sys.executable, '-m', 'benchmarks.collection_latency', '--cuad', args.cuad, '--models', args.models, '--questions', str(args.questions), '--child', name, '--size', str(size)], check=False, env=env, capture_output=True, text=True)
                if done.returncode: sys.exit(done.stderr)
                rows.append(json.loads(done.stdout.strip().splitlines()[-1])); print(rows[-1], flush=True)
    if not args.dry: write('collection_latency', {'stage': 'collection latency', 'dataset': 'CUAD v1 test split, plus dev contracts above 102', 'context_budget_chars': 20000, 'seed': SEED, 'systems': rows})


if __name__ == '__main__':
    main()
