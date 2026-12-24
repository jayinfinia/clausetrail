"""Finding a clause when the question covers a whole collection, not one chosen contract.

    python -m benchmarks.collection --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split dev     # choose settings here
    python -m benchmarks.collection --cuad .local/cuad/data --models .local/models/all-MiniLM-L6-v2 --split test    # held out: run after settings are committed

Every CUAD question is asked about one contract by naming a party to it ("What does the contract with Antares
Pharma say about governing law?"). The retriever gets the whole collection and no hint which contract is meant.
The name is the first company-like party a lawyer annotated, without its legal suffix. Contracts whose annotated
parties hold no such name are left out and counted. Needs the vectors cached by eval.passages."""
import argparse
import random
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from benchmarks.common import write
from benchmarks.retrieval import difference, score
from eval.cuad_eval import SEED, passages_to_spans, question_for
from eval.passages import contracts_with_vectors

SUFFIX = r"(?:inc(?:orporated)?|corp(?:oration)?|company|co|llc|l\.l\.c|ltd|limited|lp|l\.p|llp|plc|n\.v|b\.v|gmbh|ag|s\.a|n\.a)"
COMPANY = re.compile(rf"[\s,]+{SUFFIX}\b\.?", re.I)
BUDGETS = (10000, 20000)


def party_name(contract):
    """'ANTARES PHARMA, INC.' -> 'Antares Pharma'; None when no annotated party looks like a company name."""
    for start, end, text in next(q['answers'] for q in contract['qas'] if q['category'] == 'Parties'):
        text = re.sub(r'\s+', ' ', text).strip(' ,."“”()'); m = COMPANY.search(text)
        name = text[:m.start()].strip(' ,.') if m else ''
        while (again := re.search(rf"[\s,]+{SUFFIX}\.?$", name, re.I)): name = name[:again.start()]
        if 3 <= len(name) <= 60 and len(name.split()) <= 7:
            return name.title() if name.isupper() and len(name) > 5 else name
    return None


def named_question(qa, name):
    return question_for(qa).replace('What does the contract say', f'What does the contract with {name} say', 1)


def short_question(qa, name):
    """How people type: only the first word of the name, no capitals."""
    return named_question(qa, name.split()[0]).lower()


def normal(text):
    return ' '.join(re.findall(r'[a-z0-9]+', text.casefold()))


def collection(cuad, split, extra):
    """[(contract, record, vectors)] with ids unique across splits; targets first, distractors after."""
    out = []
    for part in (split, *extra):
        for contract, record, index, vectors, _ in contracts_with_vectors(cuad, part, 'int8'):
            record.id = f'{part}{len(out)}'; record.digest = 'cuad-' + record.id; out.append((part, contract, record, index, vectors))
    return out


def systems(names):
    from backend.services import retrieval
    from benchmarks.frozen import retrieval_334ee4f, retrieval_e6938db
    table = {'november': lambda q, r, b: retrieval_334ee4f.retrieve(q, r, budget=b),
             'before_lexical': lambda q, r, b: retrieval_e6938db.retrieve(q, r, budget=b, dense=False),
             'before_hybrid': lambda q, r, b: retrieval_e6938db.retrieve(q, r, budget=b),
             'lexical': lambda q, r, b: retrieval.retrieve(q, r, budget=b, dense=False),
             'hybrid': lambda q, r, b: retrieval.retrieve(q, r, budget=b)}
    return {n: table[n] for n in names}


def run(job):
    args, part = job
    from backend.services import embeddings, retrieval
    from benchmarks.frozen import retrieval_e6938db
    docs = collection(args.cuad, args.split, args.extra); targets = [i for i, d in enumerate(docs) if d[0] == args.split]
    vectors = {d[3].fingerprint: d[4] for d in docs}; model = embeddings.Embedder(args.models, 'int8', threads=1); cache = {}
    def similarities(question, indexes):
        if question not in cache: cache.clear(); cache[question] = model.encode([question])[0]
        return [x for ix in indexes if ix.passages for x in (vectors[ix.fingerprint] @ cache[question]).tolist()]
    embeddings.similarities = similarities
    retrieval.CACHE_DOCUMENTS = retrieval_e6938db.CACHE_DOCUMENTS = 10000  # quality only; time is measured in collection_latency
    texts = [normal(d[1]['text']) for d in docs]; rows = []
    for i in targets[part::args.workers]:
        _, contract, record, _, _ = docs[i]; name = party_name(contract)
        if not name: continue
        others = [j for j in range(len(docs)) if j != i]; random.Random(SEED + i).shuffle(others)
        elsewhere = [j for j in others if normal(name) in texts[j]]
        asked = [qa for qa in contract['qas'] if qa['answers']]
        if args.sample: asked = random.Random(SEED + i).sample(asked, min(args.sample, len(asked)))
        for size in args.sizes:
            scope = sorted([i] + others[:size - 1]); records = [docs[j][2] for j in scope]
            shared = any(j in elsewhere for j in scope)
            for qa in asked:
                question = (short_question if args.short else named_question)(qa, name)
                for budget in BUDGETS:
                    for system, pick in systems(args.systems).items():
                        if system == 'november' and size > 25: continue  # no index, so minutes per contract
                        sent = pick(question, records, budget)[0]; mine = [p for p in sent if p['agreement_id'] == record.id]
                        s = score(passages_to_spans(mine, record), qa['answers']); total = sum(len(p['text']) for p in sent)
                        s |= {'right_document': bool(mine), 'documents_sent': len({p['agreement_id'] for p in sent}), 'share_on_target': sum(len(p['text']) for p in mine) / max(1, total), 'chars': total, 'shared': shared}
                        rows.append((i, qa['category'], (system, size), budget, s))
    return rows


def unnamed(args):
    """The 41 questions asked of the whole collection without a name: of the contracts that hold the clause, how many
    have it in the evidence, and how many of the contracts sent hold it."""
    from backend.services import embeddings, retrieval
    from benchmarks.frozen import retrieval_e6938db
    docs = collection(args.cuad, args.split, []); vectors = {d[3].fingerprint: d[4] for d in docs}; records = [d[2] for d in docs]; model = embeddings.Embedder(args.models, 'int8')
    embeddings.similarities = lambda question, indexes: (lambda v: [x for ix in indexes if ix.passages for x in (vectors[ix.fingerprint] @ v).tolist()])(model.encode([question])[0])
    retrieval.CACHE_DOCUMENTS = retrieval_e6938db.CACHE_DOCUMENTS = 10000; out = defaultdict(lambda: [0, 0, 0, 0])
    for k in range(len(docs[0][1]['qas'])):
        having = {d[2].id: d[1]['qas'][k]['answers'] for d in docs if d[1]['qas'][k]['answers']}; question = question_for(docs[0][1]['qas'][k])
        for system, pick in systems(args.systems).items():
            sent = pick(question, records, 20000)[0]; shown = {p['agreement_id'] for p in sent}; row = out[system]
            row[0] += sum(score(passages_to_spans([p for p in sent if p['agreement_id'] == d[2].id], d[2]), having[d[2].id])['hit'] for d in docs if d[2].id in having and d[2].id in shown)
            row[1] += len(having); row[2] += len(shown & set(having)); row[3] += len(shown)
    return [{'system': k, 'questions': len(docs[0][1]['qas']), 'contracts_searched': len(docs), 'budget_chars': 20000, 'contracts_with_clause_found_percent': round(100 * a / b, 1), 'sent_contracts_that_have_the_clause_percent': round(100 * c / d, 1), 'contracts_sent_per_question': round(d / len(docs[0][1]['qas']), 1)} for k, (a, b, c, d) in out.items()]


def summary(rows):
    groups = defaultdict(list)
    for _, _, (system, size), budget, s in rows: groups[(size, budget, system)].append(s)
    share = lambda v, m: round(100 * float(np.mean([s[m] for s in v])), 1) if v else None
    return [{'contracts_searched': size, 'budget_chars': budget, 'system': system, 'questions': len(v), **{m: share(v, m) for m in ('hit', 'whole_clause', 'right_document', 'share_on_target')},
             'median_documents_sent': float(np.median([s['documents_sent'] for s in v])), 'median_chars_sent': float(np.median([s['chars'] for s in v])),
             'hit_when_name_is_in_one_contract': share([s for s in v if not s['shared']], 'hit'), 'questions_when_name_is_in_one_contract': sum(not s['shared'] for s in v)} for (size, budget, system), v in sorted(groups.items())]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--models', required=True); ap.add_argument('--split', choices=['dev', 'test'], required=True)
    ap.add_argument('--extra', nargs='*', default=[], choices=['dev', 'test'], help='splits added as contracts to search, never as targets')
    ap.add_argument('--sizes', type=int, nargs='+', default=[1, 10, 25, 102]); ap.add_argument('--systems', nargs='+', default=['before_lexical', 'before_hybrid', 'lexical', 'hybrid'])
    ap.add_argument('--short', action='store_true', help='name the party by its first word only, in lower case'); ap.add_argument('--sample', type=int, default=0, help='questions per contract, 0 for all'); ap.add_argument('--workers', type=int, default=4); ap.add_argument('--name'); args = ap.parse_args()
    rows = []
    with ProcessPoolExecutor(args.workers) as pool:
        for part in pool.map(run, [(args, i) for i in range(args.workers)]): rows += part
    pairs = [(a, b) for a, b in (('hybrid', 'before_hybrid'), ('lexical', 'before_lexical'), ('hybrid', 'lexical')) if a in args.systems and b in args.systems]
    result = {'stage': 'collection retrieval', 'dataset': f'CUAD v1 {args.split} split', 'also_searched': args.extra, 'question_names_party_by': 'first word, lower case' if args.short else 'name without legal suffix', 'contracts_asked_about': len({r[0] for r in rows}), 'embedding': 'all-MiniLM-L6-v2 int8', 'seed': SEED,
              'by_size': summary(rows), 'paired_differences': [difference(rows, ((a, n), budget), ((b, n), budget), m) for n in args.sizes for budget in BUDGETS for a, b in pairs for m in ('hit', 'whole_clause')]}
    if not args.short: result['no_name_in_question'] = unnamed(args); print(result['no_name_in_question'])
    for r in result['by_size']: print(r)
    for d in result['paired_differences']: print(d)
    if args.name: write(args.name, result)


if __name__ == '__main__':
    main()
