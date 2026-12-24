"""Design experiments behind the retriever, on CUAD dev only. The test split is never read here.

    python -m benchmarks.experiments --cuad .local/cuad/data

windows    size of the ranked text window (lexical ranking, every second contract)
expansion  which neighbouring windows to add to a match (hybrid ranking, every fourth contract)
rerankers  rank fusion against two trained rerankers, five folds by contract. "unseen" models are also scored on
           clause types they were not trained on, because CUAD asks the same 41 questions of every contract"""
import argparse
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from benchmarks.common import write
from benchmarks.retrieval import BUDGETS, score
from eval.cuad_eval import load, overlaps, passages_to_spans, question_for, record_for
from eval.passages import contracts_with_vectors

WINDOWS = ((1800, 1400), (900, 700), (600, 450))
EXPANSIONS = {'none': (), 'next': (1,), 'both': (1, -1), 'next_two': (1, 2)}


def windows(cuad, size, stride):
    from backend.services import retrieval
    retrieval.WINDOW, retrieval.STRIDE = size, stride; out = defaultdict(list)
    for contract in load(cuad, 'dev')[::2]:
        record = record_for(contract)
        for qa in contract['qas']:
            if qa['answers']:
                for b in BUDGETS: out[f'{size}/{stride}', b].append(score(passages_to_spans(retrieval.retrieve(question_for(qa), [record], budget=b, dense=False, expand_by=(), limit=200)[0], record), qa['answers']))
    return {'windows': dict(out)}


def expansion(cuad, name):
    from backend.services import embeddings, retrieval
    out = defaultdict(list)
    for contract, record, _index, vectors, questions in list(contracts_with_vectors(cuad, 'dev', 'int8'))[::4]:
        embeddings.similarities = lambda q, _: (vectors @ questions[q]).tolist()
        for qa in contract['qas']:
            if qa['answers']:
                for b in BUDGETS: out[name, b].append(score(passages_to_spans(retrieval.retrieve(question_for(qa), [record], budget=b, expand_by=EXPANSIONS[name])[0], record), qa['answers']))
    return {'expansion': dict(out)}


def ranks(x):
    out = np.empty(len(x)); out[np.argsort(-x, kind='stable')] = np.arange(len(x)); return out


def around(x, k=2):
    out = np.zeros_like(x)
    for s in range(1, k + 1):
        if len(x) > s: out[s:] = np.maximum(out[s:], x[:-s]); out[:-s] = np.maximum(out[:-s], x[s:])
    return out


def features(lexical, cosine, length):
    top = lexical.max() or 1; before = np.cumsum(length) - length; n = len(length)
    return np.stack([lexical / top, lexical / 10, 5 / (5 + ranks(lexical)), cosine, (cosine - cosine.mean()) / (cosine.std() + 1e-6) / 3, 5 / (5 + ranks(cosine)), around(lexical / top), around(cosine),
                     before / max(1, length.sum()), (before < 1500) * 1.0, np.log(length + 1) / 6, np.full(n, np.log(n) / 6)], 1).astype(np.float32)


def rerankers(cuad, fold):
    warnings.filterwarnings('ignore')
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from backend.services import retrieval
    rows, out = [], defaultdict(list)
    for ci, (contract, record, index, vectors, questions) in enumerate(contracts_with_vectors(cuad, 'dev', 'int8')):
        offset = {b['id']: b['offset'] for b in record.blocks}; spans = [(offset[p[0]] + p[3], offset[p[0]] + p[3] + len(p[2])) for p in index.passages]; length = np.array([b - a for a, b in spans])
        for qi, qa in enumerate(contract['qas']):
            if qa['answers']:
                q = question_for(qa); lexical = np.array(retrieval.lexical_scores(set(retrieval.terms(q)), [index])[0]); cosine = vectors @ questions[q]
                rows.append((ci, qi, qa['category'], spans, length, features(lexical, cosine, length), np.array([any(overlaps(a, b, x, y) for a, b, _ in qa['answers']) for x, y in spans]),
                             1 / (retrieval.RRF_K + ranks(lexical)) + 1 / (retrieval.RRF_K + ranks(cosine)), qa['answers']))
    held = set(sorted({r[2] for r in rows})[fold::5]); test = [r for r in rows if r[0] % 5 == fold]
    def fit(make, skip=()):
        X, y = [], []
        for ci, qi, category, _, _, x, relevant, _, _ in rows:
            if ci % 5 != fold and category not in skip:
                keep = relevant | (np.random.default_rng(ci * 41 + qi).random(len(relevant)) < .25); X.append(x[keep]); y.append(relevant[keep])
        model = make().fit(np.vstack(X), np.concatenate(y)); return lambda r: model.predict_proba(r[5])[:, 1]
    trees = lambda: HistGradientBoostingClassifier(max_leaf_nodes=8, max_iter=150, learning_rate=.08, min_samples_leaf=100); linear = lambda: LogisticRegression(max_iter=300, class_weight='balanced')
    def record_scores(name, scorer, subset):
        for r in subset:
            order = np.argsort(-scorer(r), kind='stable'); spans, length = r[3], r[4]; opening = []
            for i in range(len(spans)):
                if sum(length[j] for j in opening) >= 1500: break
                opening.append(i)
            for b in BUDGETS:
                chosen, used = [], 0
                for i in dict.fromkeys([*opening, *order.tolist()]):
                    if used + length[i] <= b: chosen.append(spans[i]); used += length[i]
                out[name, b].append(score(chosen, r[8]))
    unseen = [r for r in test if r[2] in held]; fused = lambda r: r[7]; seen_trees = fit(trees)
    record_scores('all types: rank fusion', fused, test); record_scores('all types: boosted trees', seen_trees, test); record_scores('all types: logistic', fit(linear), test)
    record_scores('held-out types: rank fusion', fused, unseen); record_scores('held-out types: boosted trees trained on them', seen_trees, unseen); record_scores('held-out types: boosted trees that never saw them', fit(trees, held), unseen)
    return {'rerankers': dict(out)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--workers', type=int, default=4); args = ap.parse_args(); merged = defaultdict(lambda: defaultdict(list))
    with ProcessPoolExecutor(args.workers, max_tasks_per_child=1) as pool:
        jobs = [pool.submit(rerankers, args.cuad, f) for f in range(5)] + [pool.submit(windows, args.cuad, *w) for w in WINDOWS] + [pool.submit(expansion, args.cuad, n) for n in EXPANSIONS]
        for job in jobs:
            for stage, groups in job.result().items():
                for key, values in groups.items(): merged[stage][key] += values
    result = {stage: [{'setting': name, 'budget_chars': b, 'questions': len(v), **{m: round(100 * float(np.mean([s[m] for s in v])), 1) for m in ('hit', 'whole_clause', 'all_spans')}} for (name, b), v in sorted(groups.items(), key=lambda g: (g[0][1], g[0][0]))] for stage, groups in merged.items()}
    write('experiments_dev', {'stage': 'design experiments', 'dataset': 'CUAD v1 dev split', **result})
    for stage, rows in result.items():
        for r in rows: print(stage, *r.values())


if __name__ == '__main__':
    main()
