"""Retrieval quality at fixed context budgets, against the retriever frozen at commit 334ee4f.

    python -m eval.passages --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split dev    # once per split
    python -m benchmarks.retrieval --cuad .local/cuad/data --split dev      # choose settings here
    python -m benchmarks.retrieval --cuad .local/cuad/data --split test     # held out: run after settings are committed

Every comparison gives each system the same maximum number of characters. See benchmarks/README.md for definitions."""
import argparse
import random
import re
import zlib
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from benchmarks.common import write
from benchmarks.frozen.retrieval_334ee4f import retrieve as frozen
from eval.cuad_eval import SEED, all_chunks, fill_budget, load, overlaps, passages_to_spans, question_for
from eval.passages import contracts_with_vectors

BUDGETS = (3157, 5000, 10000, 20000)  # 3,157 is the median the original 58.2% configuration sent
K = (1, 3, 5, 10)


def union(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def score(spans, answers):
    merged = union(spans); sent = sum(b - a for a, b in merged); gold = union([(a, b) for a, b, _ in answers])
    touched = [any(overlaps(a, b, x, y) for x, y in merged) for a, b, _ in answers]
    whole = [any(x <= a and b <= y for x, y in merged) for a, b, _ in answers]
    inside = sum(max(0, min(b, y) - max(a, x)) for a, b in gold for x, y in merged)
    return {'hit': any(touched), 'whole_clause': any(whole), 'all_spans': all(touched),
            'char_recall': inside / max(1, sum(b - a for a, b in gold)), 'char_precision': inside / max(1, sent), 'chars': sent}


def run(job):
    cuad, split, variant, part, parts = job
    from backend.services import embeddings, retrieval
    rows, ranks = [], []
    for ci, (contract, record, index, vectors, questions) in enumerate(contracts_with_vectors(cuad, split, variant)):
        if ci % parts != part:
            continue
        # Same vectors the app would compute; read from the experiment cache instead of running the model again.
        embeddings.similarities = lambda question, indexes: (vectors @ questions[question]).tolist()
        offsets = {b['id']: b['offset'] for b in record.blocks}; chunks = all_chunks(record)
        starts = [(offsets[p[0]] + p[3], offsets[p[0]] + p[3] + len(p[2])) for p in index.passages]
        for qi, qa in enumerate(contract['qas']):
            if not qa['answers']:
                continue
            question = question_for(qa); rng = random.Random(SEED + ci * 100 + qi)
            shuffled = chunks[:]; rng.shuffle(shuffled)
            systems = {'original_3_passages': lambda b: frozen(question, [record], budget=b, per_doc_limit=3, lead_chars=0)[0],
                       'frozen_baseline': lambda b: frozen(question, [record], budget=b)[0],
                       'lexical': lambda b: retrieval.retrieve(question, [record], budget=b, dense=False)[0],
                       'hybrid': lambda b: retrieval.retrieve(question, [record], budget=b)[0],
                       'first_passages': lambda b: fill_budget(chunks, b, len(chunks)),
                       'random_passages': lambda b: fill_budget(shuffled, b, len(chunks))}
            for budget in BUDGETS:
                for name, pick in systems.items():
                    rows.append((ci, qa['category'], name, budget, score(passages_to_spans(pick(budget), record), qa['answers'])))
            relevant = [any(overlaps(a, b, x, y) for a, b, _ in qa['answers']) for x, y in starts]
            lexical = retrieval.lexical_scores(set(retrieval.terms(question)), [index])[0]; dense = embeddings.similarities(question, [index])
            for name, values in (('lexical', lexical), ('embedding', dense), ('hybrid', retrieval.fuse(lexical, dense))):
                order = sorted(range(len(values)), key=lambda i: -values[i]); hits = [relevant[i] for i in order]
                first = next((i for i, h in enumerate(hits) if h), None)
                ranks.append((name, {'mrr': 0 if first is None else 1 / (first + 1), **{f'hit@{k}': any(hits[:k]) for k in K},
                                     **{f'precision@{k}': sum(hits[:k]) / k for k in K}, **{f'recall@{k}': sum(hits[:k]) / max(1, sum(hits)) for k in K}}))
    return rows, ranks


def sampled(run):
    """One 8-word run in eight, the same ones every time: Python's own hash() differs between processes."""
    return zlib.crc32(' '.join(run).encode()) % 8 == 0


def near_duplicates(cuad, threshold=.2):
    """Test contracts that share many 8-word runs with some dev contract (renewed deals, form agreements)."""
    def runs(text):
        words = re.findall(r'\w+', text.lower()); return {tuple(words[i:i + 8]) for i in range(len(words) - 7)}
    where = defaultdict(set)
    for i, c in enumerate(load(cuad, 'dev')):
        for r in runs(c['text']):
            if sampled(r): where[r].add(i)
    out = []
    for i, c in enumerate(load(cuad, 'test')):
        mine = [r for r in runs(c['text']) if sampled(r)]; count = defaultdict(int)
        for r in mine:
            for j in where.get(r, ()): count[j] += 1
        if mine and max(count.values(), default=0) / len(mine) > threshold: out.append(i)
    return out


def difference(rows, a, b, metric='hit', trials=2000):
    """Mean of a minus b in points, with a 95% interval from resampling whole contracts (questions about one
    contract are not independent). a and b are (system, budget)."""
    per = defaultdict(lambda: [0, 0])
    for ci, _, name, budget, s in rows:
        if (name, budget) == a: per[ci][0] += s[metric]; per[ci][1] += 1
        if (name, budget) == b: per[ci][0] -= s[metric]
    values = np.array([per[c] for c in sorted(per)], dtype=float)  # sorted, so the interval does not depend on how work was split
    rng = np.random.default_rng(SEED)
    pick = rng.integers(0, len(values), (trials, len(values))); boot = values[pick].sum(1); boot = 100 * boot[:, 0] / boot[:, 1]
    return {'a': list(a), 'b': list(b), 'metric': metric, 'points': round(float(100 * values[:, 0].sum() / values[:, 1].sum()), 1),
            'ci95': [round(float(x), 1) for x in np.percentile(boot, [2.5, 97.5])]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--split', choices=['dev', 'test'], required=True)
    ap.add_argument('--variant', choices=['int8', 'fp32'], default='int8'); ap.add_argument('--workers', type=int, default=4)
    args = ap.parse_args(); rows, ranks = [], []
    with ProcessPoolExecutor(args.workers) as pool:
        for a, b in pool.map(run, [(args.cuad, args.split, args.variant, i, args.workers) for i in range(args.workers)]):
            rows += a; ranks += b
    def table(rows):
        groups = defaultdict(list)
        for _, _, name, budget, s in rows: groups[(budget, name)].append(s)
        return [{'budget_chars': budget, 'system': name, **{m: round(100 * float(np.mean([s[m] for s in v])), 1) for m in ('hit', 'whole_clause', 'all_spans', 'char_recall', 'char_precision')},
                 'median_chars_sent': float(np.median([s['chars'] for s in v]))} for (budget, name), v in sorted(groups.items())]
    ranking = defaultdict(list)
    for name, s in ranks: ranking[name].append(s)
    categories = defaultdict(lambda: defaultdict(list))
    for _, category, name, budget, s in rows:
        if name in ('frozen_baseline', 'hybrid') and budget in (10000, 20000): categories[category][f'{name}@{budget}'].append(s['hit'])
    contracts = len({r[0] for r in rows}); questions = len(ranks) // 3
    pairs = [(('hybrid', b), ('frozen_baseline', b)) for b in BUDGETS] + [(('lexical', b), ('frozen_baseline', b)) for b in BUDGETS] + \
            [(('hybrid', b), ('lexical', b)) for b in BUDGETS] + [(('hybrid', 10000), ('frozen_baseline', 20000)), (('frozen_baseline', 3157), ('original_3_passages', 3157))]
    result = {'stage': 'retrieval', 'dataset': f'CUAD v1 {args.split} split', 'contracts': contracts, 'questions': questions, 'embedding': f'all-MiniLM-L6-v2 {args.variant}', 'seed': SEED,
              'by_budget': table(rows), 'paired_differences': [difference(rows, a, b, m) for a, b in pairs for m in ('hit', 'whole_clause')],
              'ranking_of_600_char_windows': {n: {m: round(100 * float(np.mean([s[m] for s in v])), 1) for m in v[0]} for n, v in ranking.items()},
              'by_category': sorted(({'category': c, 'questions': len(v['hybrid@20000']), **{k: round(100 * float(np.mean(x)), 1) for k, x in v.items()}} for c, v in categories.items()), key=lambda r: (r['hybrid@10000'], r['category']))}
    if args.split == 'test':
        skip = set(near_duplicates(args.cuad)); kept = [r for r in rows if r[0] not in skip]
        result['without_near_duplicates_of_dev'] = {'removed_contracts': len(skip), 'by_budget': [r for r in table(kept) if r['system'] in ('frozen_baseline', 'lexical', 'hybrid')]}
    write(f'retrieval_{args.split}' + ('' if args.variant == 'int8' else '_fp32'), result)
    for r in result['by_budget']: print(r)
    for d in result['paired_differences']: print(d)
    print(result['ranking_of_600_char_windows']); print(result.get('without_near_duplicates_of_dev'))


if __name__ == '__main__':
    main()
