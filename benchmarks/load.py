"""Concurrent evidence searches through the running HTTP app, against the app at the frozen commit.

    git worktree add .local/baseline 334ee4f
    python -m benchmarks.load --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --baseline .local/baseline

Starts one uvicorn process per system (fresh SQLite database, embedded worker), imports the first 20 CUAD test
contracts as text files, then sends CUAD questions scoped to one contract each. mode=evidence, so no answer model
runs: this measures sign-in, access checks, database reads, retrieval and serialization, not answer generation."""
import argparse
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import numpy as np

from benchmarks.common import write
from eval.cuad_eval import SEED, load, question_for


def drive(base, jobs, workers, seconds):
    times, errors, lock, stop = [], [], threading.Lock(), time.perf_counter() + seconds
    def loop(seed):
        rng = random.Random(seed)
        with httpx.Client(base_url=base, trust_env=False, timeout=60) as c:
            c.headers['X-CSRF-Token'] = c.post('/api/auth/demo', json={'username': 'alex'}).json()['csrf']
            while time.perf_counter() < stop:
                rid, question = rng.choice(jobs); t0 = time.perf_counter()
                status = c.post('/api/questions', json={'question': question, 'mode': 'evidence', 'agreement_ids': [rid]}).status_code
                with lock: (times if status == 200 else errors).append(1000 * (time.perf_counter() - t0))
    started = time.perf_counter(); threads = [threading.Thread(target=loop, args=(SEED + i,)) for i in range(workers)]
    for t in threads: t.start()
    for t in threads: t.join()
    return {'clients': workers, 'requests': len(times), 'errors': len(errors), 'requests_per_second': round(len(times) / (time.perf_counter() - started), 1),
            **{f'p{p}_ms': round(float(np.percentile(times, p)), 1) for p in (50, 95, 99)}}


def measure(name, folder, contracts, args):
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    with tempfile.TemporaryDirectory() as data:
        env = {**os.environ, 'DATA_DIR': data, 'APP_ORIGIN': base, 'QA_MODEL': '', 'QA_PROVIDER': '', 'SESSION_SECRET': 'benchmark-only', 'EMBEDDING_MODEL_DIR': str(Path(args.models).resolve()) if name == 'hybrid' else ''}
        server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'backend.api.main:app', '--port', str(port), '--log-level', 'warning'], cwd=folder, env=env)
        try:
            with httpx.Client(base_url=base, trust_env=False, timeout=60) as c:
                for _ in range(100):
                    try: c.get('/health'); break
                    except httpx.TransportError: time.sleep(.2)
                c.headers['X-CSRF-Token'] = c.post('/api/auth/demo', json={'username': 'alex'}).json()['csrf']; t0 = time.perf_counter()
                ids = [c.post('/api/imports', files=[('files', (f'contract-{i:02d}.txt', x['text'].encode(), 'text/plain'))], data={'scope': 'research'}).json()['results'][0]['id'] for i, x in enumerate(contracts)]
                while any(r['status'] not in ('needs_review', 'failed') for r in c.get('/api/agreements').json()): time.sleep(.25)
                imported = time.perf_counter() - t0; assert all(r['status'] == 'needs_review' for r in c.get('/api/agreements').json())
            jobs = [(rid, question_for(qa)) for rid, x in zip(ids, contracts) for qa in x['qas']]; drive(base, jobs, 2, 3)
            rows = [drive(base, jobs, n, args.seconds) for n in (1, 4, 16)]
        finally:
            server.terminate(); server.wait(15)
    return {'system': name, 'import_20_contracts_seconds': round(imported, 1), 'load': rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True); ap.add_argument('--baseline', required=True); ap.add_argument('--seconds', type=float, default=10)
    args = ap.parse_args(); contracts = load(args.cuad, 'test')[:20]; rows = []
    for name, folder in (('frozen', args.baseline), ('lexical', '.'), ('hybrid', '.')):
        rows.append(measure(name, folder, contracts, args)); print(rows[-1], flush=True)
    write('load', {'stage': 'load', 'dataset': 'first 20 contracts of the CUAD v1 test split', 'seconds_per_level': args.seconds, 'server': 'one uvicorn process, SQLite, client on the same machine', 'systems': rows})


if __name__ == '__main__':
    main()
