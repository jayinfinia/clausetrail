"""Can retrieval scores alone tell that a contract has no such clause? (No answer model runs here.)

    python -m benchmarks.abstention --cuad .local/cuad/data

A logistic model over four retrieval signals is fitted on CUAD dev and scored once on test. CUAD asks the same 41
questions of every contract, so a model could score well by learning which clause types are common. The within-type
AUROC removes that shortcut: it only compares contracts that were asked the same question."""
import argparse
from collections import defaultdict

import numpy as np

from benchmarks.common import write
from eval.cuad_eval import question_for
from eval.passages import contracts_with_vectors

SIGNALS = ('best_similarity', 'similarity_margin', 'best_lexical', 'question_words_found')  # document length is scored too, only as a control


def signals(cuad, split):
    from backend.services import retrieval
    X, y, groups, names = [], [], [], []
    for ci, (contract, record, index, vectors, questions) in enumerate(contracts_with_vectors(cuad, split, 'int8')):
        for qa in contract['qas']:
            question = question_for(qa); q = set(retrieval.terms(question)); cosine = vectors @ questions[question]; lexical = retrieval.lexical_scores(q, [index])[0]
            X.append([cosine.max(), (cosine.max() - cosine.mean()) / (cosine.std() + 1e-6), max(lexical) / 10, len(q & index.terms) / len(q), np.log(len(index.passages))])
            y.append(bool(qa['answers'])); groups.append(ci); names.append(qa['category'])
    return np.array(X), np.array(y), np.array(groups), np.array(names)


def auroc(score, label):
    order = np.argsort(score, kind='stable'); s = score[order]; ranks = np.empty(len(s)); _, start, count = np.unique(s, return_index=True, return_counts=True)
    for a, n in zip(start, count): ranks[a:a + n] = a + (n + 1) / 2
    pos = label[order]; n1, n0 = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def within(score, y, names, least=5):
    values = [auroc(score[names == n], y[names == n]) for n in np.unique(names) if min(y[names == n].sum(), (~y[names == n]).sum()) >= least]
    return round(float(np.mean(values)), 3), len(values)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); args = ap.parse_args()
    from sklearn.linear_model import LogisticRegression
    X, y, _, names = signals(args.cuad, 'dev'); Z, t, _, tnames = signals(args.cuad, 'test'); length, tlength = X[:, 4], Z[:, 4]; X, Z = X[:, :4], Z[:, :4]; mean, std = X.mean(0), X.std(0)
    model = LogisticRegression(max_iter=500).fit((X - mean) / std, y); fitted, held = (model.decision_function((A - mean) / std) for A in (X, Z))
    prior = {n: y[names == n].mean() for n in np.unique(names)}; base = np.array([prior[n] for n in tnames])
    threshold = float(np.quantile(fitted[y], .05))  # chosen on dev: keep 95% of answerable questions
    w, types = within(held, t, tnames)
    result = {'stage': 'abstention_from_retrieval', 'dataset': 'fit on CUAD v1 dev, scored on test', 'questions': len(t), 'answerable': int(t.sum()), 'signals': SIGNALS, 'weights': [round(float(x), 3) for x in model.coef_[0]],
              'test_auroc_pooled': round(auroc(held, t), 3), 'test_auroc_clause_frequency_only': round(auroc(base, t), 3), 'test_auroc_within_clause_type': w, 'clause_types_scored': types,
              'test_auroc_within_clause_type_document_length_only': within(tlength, t, tnames)[0],
              'dev_auroc_within_clause_type': within(fitted, y, names)[0],
              'single_signals_within_clause_type': {s: within(Z[:, i], t, tnames)[0] for i, s in enumerate(SIGNALS)},
              'at_dev_threshold_keeping_95_percent': {'answerable_kept': round(100 * float((held[t] >= threshold).mean()), 1), 'unanswerable_declined': round(100 * float((held[~t] < threshold).mean()), 1)}}
    write('abstention', result); print(result)


if __name__ == '__main__':
    main()
