"""Questions that name no contract, over 102 contracts: is the clause among the passages shown for each contract that has it?

    python -m benchmarks.survey --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split dev     # choose settings here
    python -m benchmarks.survey --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split test    # held out

The systems do NOT share a context budget, on purpose: one_budget is the normal retriever with 20,000 characters for
the whole collection, each_* gives every contract its own closest passages, so its text grows with the collection.
The total is reported with every result. openings shows the start of each contract, as many characters as
each_hybrid showed for it. Needs the vectors cached by eval.passages."""
import argparse
import time
from collections import defaultdict

import numpy as np

from benchmarks.collection import collection
from benchmarks.common import write
from benchmarks.retrieval import difference, score
from eval.cuad_eval import SEED, all_chunks, fill_budget, passages_to_spans, question_for

SIZE = 102


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True); ap.add_argument('--split', choices=['dev', 'test'], required=True); args = ap.parse_args()
    from backend.services import embeddings, retrieval
    retrieval.CACHE_DOCUMENTS = 10000; docs = collection(args.cuad, args.split, []); vectors = {d[3].fingerprint: d[4] for d in docs}; model = embeddings.Embedder(args.models, 'int8')
    embeddings.similarities = lambda question, indexes: (lambda v: [x for ix in indexes if ix.passages for x in (vectors[ix.fingerprint] @ v).tolist()])(model.encode([question])[0])
    systems = {'one_budget': lambda q, r: (retrieval.retrieve(q, r)[0], None), **{f'each_hybrid_{n}': lambda q, r, n=n: groups(retrieval.survey(q, r, matches=n)[0]) for n in (1, 3, 5)},
               'each_keyword_3': lambda q, r: groups(retrieval.survey(q, r, matches=3, dense=False)[0])}
    def groups(found): return [p for g in found for p in g], [g[0]['agreement_id'] for g in found]
    rows, chars, times, halves = [], defaultdict(list), defaultdict(list), defaultdict(list)
    for at in range(0, len(docs) - SIZE + 1, SIZE):
        group = docs[at:at + SIZE]; records = [d[2] for d in group]; chunks = {d[2].id: all_chunks(d[2]) for d in group}
        for k, qa in enumerate(group[0][1]['qas']):
            question = question_for(qa); sent = {}
            for name, pick in systems.items():
                t0 = time.perf_counter(); passages, order = pick(question, records); times[name].append(1000 * (time.perf_counter() - t0))
                sent[name] = defaultdict(list)
                for p in passages: sent[name][p['agreement_id']].append(p)
                having = {d[2].id for d in group if d[1]['qas'][k]['answers']}
                if order and having: halves[name].append((sum(i in having for i in order[:SIZE // 2]), len(having)))
            sent['openings'] = {i: fill_budget(chunks[i], sum(len(p['text']) for p in ps), len(chunks[i])) for i, ps in sent['each_hybrid_3'].items()}
            for name, by_id in sent.items():
                chars[name].append(sum(len(p['text']) for ps in by_id.values() for p in ps))
                for n, (_, contract, record, _, _) in enumerate(group):
                    answers = contract['qas'][k]['answers']
                    if answers: rows.append((at + n, qa['category'], name, 0, score(passages_to_spans(by_id.get(record.id, []), record), answers)))
    def rate(name, metric): return round(100 * float(np.mean([s[metric] for _, _, system, _, s in rows if system == name])), 1)
    result = {'stage': 'every contract, no name in the question', 'dataset': f'CUAD v1 {args.split} split', 'contracts_searched': SIZE, 'groups_of_contracts': len(docs) // SIZE, 'questions': len(docs[0][1]['qas']),
              'contract_question_pairs_with_the_clause': sum(r[2] == 'one_budget' for r in rows), 'seed': SEED,
              'systems': [{'system': n, 'hit': rate(n, 'hit'), 'whole_clause': rate(n, 'whole_clause'), 'mean_chars_for_all_contracts': round(float(np.mean(chars[n]))), 'p50_ms': round(float(np.percentile(times[n], 50)), 1) if n in times else None, 'p95_ms': round(float(np.percentile(times[n], 95)), 1) if n in times else None,
                           'contracts_with_clause_in_first_half_of_list_percent': round(100 * sum(a for a, _ in halves[n]) / sum(b for _, b in halves[n]), 1) if n in halves else None} for n in [*systems, 'openings']],
              'paired_differences': [difference(rows, (a, 0), (b, 0), m) for a, b in (('each_hybrid_3', 'one_budget'), ('each_hybrid_3', 'each_keyword_3'), ('each_hybrid_3', 'openings')) for m in ('hit', 'whole_clause')]}
    for r in result['systems'] + result['paired_differences']: print(r)
    write(f'survey_{args.split}', result)


if __name__ == '__main__':
    main()
