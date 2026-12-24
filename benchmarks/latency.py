"""Retrieval latency and memory on the CUAD test contracts: frozen retriever, lexical, hybrid int8 and hybrid fp32.

    python -m benchmarks.latency --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --trials 5

Each configuration runs alone in its own process, one question at a time. "first question" includes indexing the
document; "repeat question" finds the index in memory. The hybrid timings include embedding the question. Document
vectors are computed at import in the app, so their cost is reported separately (embed_document)."""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time

import numpy as np

from benchmarks.common import write
from eval.cuad_eval import SEED, load, question_for, record_for

CONFIGS = ('frozen', 'lexical', 'hybrid_int8', 'hybrid_fp32')


def percentiles(ms):
    return {**{f'p{p}_ms': round(float(np.percentile(ms, p)), 2) for p in (50, 95, 99)}, 'mean_ms': round(float(np.mean(ms)), 2), 'n': len(ms)}


def child(args):
    import psutil
    name = args.child; me = psutil.Process()
    contracts = load(args.cuad, 'test'); records = [record_for(c) for c in contracts]; questions = [[question_for(qa) for qa in c['qas']] for c in contracts]
    del contracts; before = me.memory_info().rss; out = {'system': name}
    if name == 'frozen':
        from benchmarks.frozen.retrieval_334ee4f import retrieve
    else:
        from backend.services import embeddings, retrieval
        dense = None if name.startswith('hybrid') else False
        retrieve = lambda q, r: retrieval.retrieve(q, r, dense=dense)
        if dense is None:
            t0 = time.perf_counter(); embeddings.embedder(); out['model_load_ms'] = round(1000 * (time.perf_counter() - t0))
            times, windows = [], 0
            for record in records:
                index = retrieval.document_index(record); t0 = time.perf_counter(); embeddings.document_vectors(index)
                times.append(1000 * (time.perf_counter() - t0)); windows += len(index.passages)
            out['embed_document'] = {**percentiles(times), 'windows_per_second': round(windows / sum(times) * 1000)}
    order = [(i, q) for i, qs in enumerate(questions) for q in qs]; rng = random.Random(SEED); first, repeat, by_trial = [], [], []
    for _ in range(3):  # first question on each document, with nothing cached for it
        for i in range(len(records)):
            if name != 'frozen': retrieval.clear_cache()
            q = rng.choice(questions[i]); t0 = time.perf_counter(); retrieve(q, [records[i]]); first.append(1000 * (time.perf_counter() - t0))
    for i in range(len(records)): retrieve(questions[i][0], [records[i]])
    for _ in range(args.trials):
        rng.shuffle(order); trial = []
        for i, q in order:
            t0 = time.perf_counter(); retrieve(q, [records[i]]); trial.append(1000 * (time.perf_counter() - t0))
        repeat += trial; by_trial.append(round(float(np.percentile(trial, 95)), 2))
    out |= {'first_question': percentiles(first), 'repeat_question': percentiles(repeat), 'repeat_p95_ms_by_trial': by_trial,
            'memory_added_mb': round((me.memory_info().rss - before) / 1e6, 1), 'peak_rss_mb': round(__import__('resource').getrusage(__import__('resource').RUSAGE_SELF).ru_maxrss / 1024, 1)}
    print(json.dumps(out))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True); ap.add_argument('--trials', type=int, default=5); ap.add_argument('--child')
    args = ap.parse_args()
    if args.child:
        return child(args)
    rows = []
    for name in CONFIGS:
        with tempfile.TemporaryDirectory() as data:
            env = {**os.environ, 'DATA_DIR': data, 'EMBEDDING_MODEL_DIR': args.models if name.startswith('hybrid') else '', 'EMBEDDING_VARIANT': name.split('_')[-1] if name.startswith('hybrid') else 'int8'}
            done = subprocess.run([sys.executable, '-m', 'benchmarks.latency', '--cuad', args.cuad, '--models', args.models, '--trials', str(args.trials), '--child', name], env=env, capture_output=True, text=True, check=False)
            if done.returncode: sys.exit(done.stderr)
            rows.append(json.loads(done.stdout.strip().splitlines()[-1])); print(rows[-1], flush=True)
    base = rows[0]
    change = {r['system']: {k: round(100 * (r[k]['p95_ms'] / base[k]['p95_ms'] - 1), 1) for k in ('first_question', 'repeat_question')} for r in rows[1:]}
    size = {v: round(os.path.getsize(os.path.join(args.models, f)) / 1e6, 1) for v, f in (('fp32', 'model.onnx'), ('int8', 'model.int8.onnx'))}
    write('latency', {'stage': 'latency', 'dataset': 'CUAD v1 test split', 'contracts': 102, 'questions_per_trial': 4182, 'trials': args.trials, 'context_budget_chars': 20000, 'systems': rows,
                      'p95_change_vs_frozen_percent': change, 'model_file_mb': size})


if __name__ == '__main__':
    main()
