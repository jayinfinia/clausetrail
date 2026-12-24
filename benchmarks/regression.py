"""Small check for pull requests: did retrieval get worse, or much slower, than the committed baseline?

    python -m benchmarks.regression --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2            # compare
    python -m benchmarks.regression --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --update   # new baseline

It runs the shipped retriever, with the real embedding model, on a fixed sample of CUAD dev contracts. The held-out
test contracts are never read, so running this on every change cannot tune on them. This is an alarm, not a
published result: quote the full runs of benchmarks.retrieval instead.

Quality is compared at the same context budgets with the committed file. Speed depends on the machine, so it is
measured as a ratio to the retriever frozen at commit 334ee4f, timed in the same process on the same questions."""
import argparse
import json
import os
import random
import sys
import tempfile
import time
from collections import defaultdict

import numpy as np

from benchmarks.common import RESULTS, write
from benchmarks.frozen.retrieval_334ee4f import retrieve as frozen
from benchmarks.retrieval import score
from eval.cuad_eval import SEED, load, passages_to_spans, question_for, record_for

NAME = 'regression_baseline'
CONTRACTS = 40
BUDGETS = (3157, 20000)
METRICS = ('hit', 'whole_clause')
MAX_DROP = 1.0  # points; the sample and the lexical scores are deterministic, so this only absorbs int8 rounding between CPUs
MAX_P95_RATIO = {'lexical': .15, 'hybrid': .4}  # two to three times the measured ratios, because shared CI machines are noisy
ROUNDS = 3


def sample(cuad, contracts=CONTRACTS):
    dev = load(cuad, 'dev')
    return random.Random(SEED).sample(dev, min(contracts, len(dev)))


def measure(contracts):
    """Hit rates per system and budget, and each system's p95 relative to the frozen retriever."""
    from backend.services import retrieval
    systems = {'lexical': lambda q, r, b: retrieval.retrieve(q, r, budget=b, dense=False)[0],
               'hybrid': lambda q, r, b: retrieval.retrieve(q, r, budget=b)[0]}
    scores = defaultdict(list); times = defaultdict(list); questions = 0
    for contract in contracts:
        record = record_for(contract)
        for system in systems.values(): system('warm up', [record], BUDGETS[-1])  # index and vectors, as after an import
        for qa in contract['qas']:
            if not qa['answers']: continue
            question = question_for(qa); questions += 1
            for name, system in systems.items():
                for budget in BUDGETS:
                    scores[(name, budget)].append(score(passages_to_spans(system(question, [record], budget), record), qa['answers']))
            for name, system in {**systems, 'frozen': lambda q, r, b: frozen(q, r, budget=b)}.items():
                best = []
                for _ in range(ROUNDS):
                    started = time.perf_counter(); system(question, [record], BUDGETS[-1]); best.append(time.perf_counter() - started)
                times[name].append(min(best))  # the fastest round is the least disturbed by other work on the machine
    p95 = {name: 1000 * float(np.percentile(t, 95)) for name, t in times.items()}
    return {'contracts': len(contracts), 'questions': questions,
            'quality': [{'system': name, 'budget_chars': budget, **{m: round(100 * float(np.mean([s[m] for s in rows])), 2) for m in METRICS}} for (name, budget), rows in scores.items()],
            'p95_ms': {name: round(v, 2) for name, v in p95.items()}, 'p95_ratio_to_frozen': {name: round(p95[name] / p95['frozen'], 3) for name in systems}}


def compare(now, baseline):
    """(table rows, problems). Quality is only comparable on the same sample, so a different one is a problem too."""
    rows, problems = [], []
    if (now['contracts'], now['questions']) != (baseline['contracts'], baseline['questions']):
        problems.append(f"The sample changed: {now['questions']} questions against {baseline['questions']} in the baseline")
    before = {(r['system'], r['budget_chars']): r for r in baseline['quality']}
    after = {(r['system'], r['budget_chars']): r for r in now['quality']}
    for key in sorted(before.keys() | after.keys()):
        if key not in before or key not in after:
            problems.append(f'{key[0]} at {key[1]:,} characters is only in one of the two runs'); continue
        for metric in METRICS:
            a, b = before[key][metric], after[key][metric]; bad = a - b > MAX_DROP
            label = f"{key[0]}, {metric.replace('_', ' ')} rate at {key[1]:,} characters"
            rows.append((label, f'{a:.1f}%', f'{b:.1f}%', f'drop of at most {MAX_DROP:g} points', bad))
            if bad: problems.append(f'{label} fell from {a:.1f}% to {b:.1f}%')
    for name, limit in MAX_P95_RATIO.items():
        ratio = now['p95_ratio_to_frozen'][name]; bad = ratio > limit
        rows.append((f'{name}, p95 time relative to the frozen retriever', f"{baseline['p95_ratio_to_frozen'][name]:.2f}", f'{ratio:.2f}', f'at most {limit:g}', bad))
        if bad: problems.append(f'{name} p95 is {ratio:.2f} of the frozen retriever, above the limit of {limit:g}')
    return rows, problems


def report(rows, now):
    lines = [f"### Retrieval check: {now['questions']} questions on {now['contracts']} CUAD dev contracts", '',
             '| Measure | Baseline | Now | Allowed | Result |', '|---|---|---|---|---|']
    lines += [f"| {label} | {a} | {b} | {allowed} | {'**worse**' if bad else 'ok'} |" for label, a, b, allowed, bad in rows]
    return '\n'.join([*lines, '', 'Hit rate says the clause was in the text sent to the model. It is not answer accuracy.', ''])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True)
    ap.add_argument('--update', action='store_true', help='write a new baseline instead of comparing')
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as data:  # vectors are computed again every time, never read from an earlier run
        os.environ |= {'DATA_DIR': data, 'EMBEDDING_MODEL_DIR': args.models, 'EMBEDDING_VARIANT': 'int8'}
        now = measure(sample(args.cuad))
    if args.update:
        write(NAME, {'stage': 'regression', 'dataset': 'CUAD v1 dev split, fixed sample', 'embedding': 'all-MiniLM-L6-v2 int8', 'seed': SEED, **now})
        return 0
    rows, problems = compare(now, json.loads((RESULTS / f'{NAME}.json').read_text(encoding='utf-8')))
    text = report(rows, now); print(text)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f: f.write(text)
    for problem in problems: print('REGRESSION:', problem)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
