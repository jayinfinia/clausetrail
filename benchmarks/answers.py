"""End-to-end answers with a local model, and answer correctness graded by a person. Retrieval hit rate is not this.

    ollama pull qwen2.5:7b
    QA_MODEL=qwen2.5:7b python -m benchmarks.answers run --cuad .local/cuad/data --limit 100 --retriever hybrid
    # open .local/bench/answers_hybrid.csv, fill the grade column: correct, partly, wrong, or correct_abstention
    python -m benchmarks.answers grade --retriever hybrid

The sample is fixed by a seed, half with and half without the clause, so two retrievers see the same questions.
"run" resumes after an interruption. The sheet holds public contract text and stays in .local/; only counts are committed."""
import argparse
import csv
import json
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path

from benchmarks.common import write
from eval.cuad_eval import SEED, load, overlaps, question_for, record_for

ANSWERED = ('answered', 'partial', 'conflicting_evidence')
GRADES = ('correct', 'partly', 'wrong', 'correct_abstention')
COLUMNS = ('id', 'clause_present', 'status', 'question', 'answer', 'quotes', 'lawyer_annotation', 'grade', 'grader_note')


def wilson(k, n, z=1.96):
    if not n: return None
    p = k / n; mid = (p + z * z / (2 * n)) / (1 + z * z / n); half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {'count': k, 'of': n, 'percent': round(100 * p, 1), 'ci95': [round(100 * (mid - half), 1), round(100 * (mid + half), 1)]}


def sample(contracts, limit):
    rng = random.Random(SEED); pool = [(c, qa) for c in contracts for qa in c['qas']]
    present = [x for x in pool if x[1]['answers']]; absent = [x for x in pool if not x[1]['answers']]
    return [x for pair in zip(rng.sample(present, limit // 2), rng.sample(absent, limit // 2)) for x in pair]


def use_retriever(name):
    from backend.services import embeddings, grounded_qa, retrieval
    if name == 'frozen':
        from benchmarks.frozen.retrieval_334ee4f import retrieve
    elif name == 'hybrid':
        if not embeddings.enabled(): sys.exit('Set EMBEDDING_MODEL_DIR (see scripts/fetch_embedding_model.py)')
        retrieve = retrieval.retrieve
    else:
        retrieve = lambda q, r: retrieval.retrieve(q, r, dense=False)
    grounded_qa.retrieve = retrieve


def one(contract, qa):
    from backend.services.grounded_qa import ask
    record = record_for(contract); offsets = {b['id']: b['offset'] for b in record.blocks}; t0 = time.time()
    try:
        result, error = ask(question_for(qa), [record], mode='ai'), None
    except Exception as exc:  # a failed call is reported and counts as no answer
        result, error = {'status': 'error'}, type(exc).__name__
    cites = [c for c in result.get('citations', []) if c.get('kind') == 'document']
    on_gold = sum(any(overlaps(offsets[c['block_id']] + c['start'], offsets[c['block_id']] + c['end'], a, b) for a, b, _ in qa['answers']) for c in cites)
    return {'id': qa['id'], 'category': qa['category'], 'clause_present': bool(qa['answers']), 'status': result['status'], 'question': question_for(qa), 'answer': result.get('answer', ''),
            'quotes': ' || '.join(c['text'] for c in cites), 'lawyer_annotation': ' || '.join(t for *_, t in qa['answers']), 'citations': len(cites), 'citations_on_annotation': on_gold,
            'seconds': round(time.time() - t0, 1), 'error': error, 'diagnostics': result.get('diagnostics')}


def summarize(rows):
    present = [r for r in rows if r['clause_present']]; absent = [r for r in rows if not r['clause_present']]; answered = lambda r: r['status'] in ANSWERED
    seconds = sorted(r['seconds'] for r in rows); at = lambda p: seconds[min(len(seconds) - 1, int(p * len(seconds)))]; diagnostics = Counter()
    for r in rows: diagnostics.update({k: v for k, v in (r['diagnostics'] or {}).items() if k != 'truncated'})
    return {'questions': len(rows), 'errors': sum(bool(r['error']) for r in rows),
            'clause_present': {'answered': wilson(sum(map(answered, present)), len(present)), 'answered_and_cites_annotated_clause': wilson(sum(answered(r) and r['citations_on_annotation'] > 0 for r in present), len(present))},
            'clause_absent': {'declined': wilson(sum(not answered(r) and not r['error'] for r in absent), len(absent))},
            'claims_dropped_by_check': dict(diagnostics), 'seconds': {'p50': at(.5), 'p95': at(.95), 'p99': at(.99)}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['run', 'grade']); ap.add_argument('--cuad'); ap.add_argument('--limit', type=int, default=100)
    ap.add_argument('--retriever', choices=['frozen', 'lexical', 'hybrid'], default='hybrid'); ap.add_argument('--folder', default='.local/bench')
    args = ap.parse_args(argv); folder = Path(args.folder); log = folder / f'answers_{args.retriever}.jsonl'; sheet = log.with_suffix('.csv')
    if args.step == 'grade':
        with open(sheet, newline='', encoding='utf-8') as f: graded = [r for r in csv.DictReader(f) if r['grade'].strip()]
        unknown = {r['grade'] for r in graded} - set(GRADES)
        if unknown or not graded: sys.exit(f'Grades must be one of {GRADES}; found {sorted(unknown)} in {len(graded)} graded rows')
        shown = [r for r in graded if r['status'] in ANSWERED]
        return write(f'answer_correctness_{args.retriever}', {'stage': 'answer correctness, graded by a person', 'graded_questions': len(graded), 'grades': dict(Counter(r['grade'] for r in graded)),
                     'correct_of_all': wilson(sum(r['grade'] in ('correct', 'correct_abstention') for r in graded), len(graded)), 'wrong_of_answers_shown': wilson(sum(r['grade'] == 'wrong' for r in shown), len(shown))})
    from backend.services import qa_provider
    status = qa_provider.readiness()
    if not status.get('ready'): sys.exit(f"This needs a local model: {status.get('reason')}")
    use_retriever(args.retriever); folder.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(l) for l in open(log, encoding='utf-8')] if log.exists() else []; done = {r['id'] for r in rows}
    chosen = sample(load(args.cuad, 'test'), args.limit)
    for contract, qa in chosen:
        if qa['id'] in done: continue
        rows.append(one(contract, qa)); print(f"{len(rows)}/{len(chosen)} {rows[-1]['status']} {rows[-1]['seconds']}s", flush=True)
        with open(log, 'a', encoding='utf-8') as f: f.write(json.dumps(rows[-1], ensure_ascii=False) + '\n')
    if sheet.exists() and any(r['grade'].strip() for r in csv.DictReader(open(sheet, newline='', encoding='utf-8'))): sheet = sheet.with_name(sheet.stem + '_new.csv')  # never overwrite grades
    with open(sheet, 'w', newline='', encoding='utf-8') as f:
        out = csv.DictWriter(f, COLUMNS, extrasaction='ignore'); out.writeheader(); out.writerows({'grade': '', 'grader_note': '', **r} for r in rows)
    write(f'answers_{args.retriever}', {'stage': 'end-to-end answers', 'dataset': 'CUAD v1 test split, seeded sample', 'model': status.get('model'), 'retriever': args.retriever, 'context_budget_chars': 20000, **summarize(rows),
          'note': 'Citing the annotated clause is not proof that the answer is right. Correctness is graded by a person (python -m benchmarks.answers grade).',
          'rows': [{k: r[k] for k in ('id', 'clause_present', 'status', 'citations', 'citations_on_annotation', 'seconds', 'error')} for r in rows]})
    print(f'Grade the answers in {sheet}')


if __name__ == '__main__':
    main()
