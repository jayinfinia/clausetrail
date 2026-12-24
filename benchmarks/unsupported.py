"""How often do the checks that need no model stop a corrupted claim, and how often do they stop a true one?

    python -m benchmarks.unsupported --cuad .local/cuad/data --split dev
    python -m benchmarks.unsupported --cuad .local/cuad/data --split test
    python -m benchmarks.unsupported --cuad .local/cuad/data --split test --model-claims answers_hybrid.jsonl

Each case takes a lawyer-annotated clause, builds a claim from it, corrupts the claim or its quote in one known way
and sends it through the real ask() pipeline. A stand-in replaces the model: it drafts exactly that claim, and its
support check approves everything. So a case counts as caught only when a deterministic check stopped it, and a case
that slips through would reach the model's support check in the product. Off-topic claims have no deterministic check:
"off question" is a verdict of the model. The only deterministic question check is for a party no contract mentions.

--model-claims asks instead how many claims that a real model wrote, and that passed every check including the model's
own in benchmarks/answers.py, the newer checks would now stop. Those claims are ungraded, so a stop is not always wrong.

"before" is the checks at commit e6938db (benchmarks/frozen/checks_e6938db.py), "after" is the current code."""
import argparse
import json
import os
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from unittest.mock import patch

import numpy as np

from benchmarks.common import write
from eval.cuad_eval import SEED, load, question_for, record_for

WORDS = {2: 'two', 3: 'three', 5: 'five', 6: 'six', 7: 'seven', 10: 'ten', 12: 'twelve', 15: 'fifteen', 18: 'eighteen', 20: 'twenty', 24: 'twenty-four', 25: 'twenty-five',
         30: 'thirty', 36: 'thirty-six', 45: 'forty-five', 50: 'fifty', 60: 'sixty', 75: 'seventy-five', 90: 'ninety'}
VALUES = {w: n for n, w in WORDS.items()}
WORD = '|'.join(sorted(VALUES, key=len, reverse=True))
UNIT = r'(days?|months?|years?)'
PERIOD = re.compile(r'\b(?:(?P<word>%s)\s+\((?P<paren>\d{1,3})\)|(?P<digits>\d{1,3}))(?P<gap>\s+(?:calendar\s+|business\s+)?)(?P<unit>days?|months?|years?)\b' % WORD, re.I)
WORD_PERIOD = re.compile(r'\b(?P<word>%s)(?P<gap>\s+(?:calendar\s+|business\s+)?)(?P<unit>days?|months?|years?)\b' % WORD, re.I)
MONEY = re.compile(r'\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?![\d,.]*\d)(?!\s*(?:million|billion|thousand))')
PERCENT = re.compile(r'(?<![\d.])(\d{1,3})\s?%')
MONTHS = 'January February March April May June July August September October November December'.split()
DATE = re.compile(r'\b(%s) (\d{1,2}), (\d{4})\b' % '|'.join(MONTHS))
STATES = ('New York', 'Delaware', 'California', 'Texas', 'Florida', 'Nevada', 'Illinois', 'New Jersey', 'Massachusetts', 'Pennsylvania', 'Georgia', 'Ohio', 'Colorado', 'Washington')
ROLES = (('Licensor', 'Licensee'), ('Franchisor', 'Franchisee'), ('Supplier', 'Customer'), ('Company', 'Distributor'), ('Company', 'Consultant'), ('Seller', 'Buyer'),
         ('Provider', 'Recipient'), ('Company', 'Customer'), ('Manufacturer', 'Customer'), ('Company', 'Investor'))
STRANGERS = ('Halvorsen Industries', 'Blue Harbor Capital', 'Summit Logistics', 'Orion Foods', 'Marlowe Biosciences', 'Redwood Partners')  # fictional


def sub(match, text, new):
    return text[:match.start()] + new + text[match.end():]


def other(rng, value, pool):
    return rng.choice([x for x in pool if x != value])


# ---------------------------------------------------------------- corruptions: (clause, rng, contract text) -> claim or None

def amount(kind, choose):
    """Replace the first period, percentage or dollar amount. choose(value, kind) picks the new value."""
    def change(q, rng, text):
        found = [(m.start(), name, m) for name, pattern in (('period', PERIOD), ('percent', PERCENT), ('money', MONEY)) if (m := pattern.search(q))]
        if not found: return None
        _, name, m = min(found, key=lambda x: x[0])
        value = int((m['paren'] or m['digits']) if name == 'period' else m.group(1).replace(',', '')); new = choose(value, name, m, rng, text)
        if new is None or new == value: return None
        if name == 'period': return sub(m, q, (f"{WORDS[new]} ({new})" if m['word'] and new in WORDS else str(new)) + m['gap'] + m['unit'])
        return sub(m, q, f'{new}%' if name == 'percent' else f'${new:,}')
    change.kind = kind
    return change


def plausible(value, name, m, rng, text):
    if name == 'period': return other(rng, value, {'d': (5, 10, 15, 30, 45, 60, 90), 'm': (3, 6, 12, 18, 24, 36), 'y': (2, 3, 5, 7, 10)}[m['unit'][0].lower()])
    return other(rng, value, (5, 10, 15, 20, 25, 50, 75)) if name == 'percent' else max(1, value * rng.choice((2, 3, 5)))


def borrowed(value, name, m, rng, text):
    """An amount of the same kind that this contract states somewhere else."""
    if name == 'period': pool = {int(x['paren'] or x['digits']) for x in PERIOD.finditer(text) if x['unit'][0].lower() == m['unit'][0].lower()}
    else: pool = {int(x.group(1).replace(',', '')) for x in (PERCENT if name == 'percent' else MONEY).finditer(text)}
    pool = sorted(pool - {value})
    return rng.choice(pool) if pool else None


def amount_in_words(q, rng, text):
    m = WORD_PERIOD.search(q)
    return sub(m, q, other(rng, m['word'].lower(), ('two', 'three', 'five', 'ten', 'thirty', 'sixty')) + m['gap'] + m['unit']) if m else None


def unit(q, rng, text):
    m = PERIOD.search(q) or WORD_PERIOD.search(q)
    if not m: return None
    new = {'day': 'month', 'month': 'year', 'year': 'month'}[m['unit'].lower().rstrip('s')]
    return q[:m.start('unit')] + new + ('s' if m['unit'].lower().endswith('s') else '') + q[m.end('unit'):]


def thousandfold(q, rng, text):
    m = MONEY.search(q)
    if not m: return None
    value = int(m.group(1).replace(',', '')); return sub(m, q, f'${value // 1000:,}' if value >= 1000 and value % 1000 == 0 else f'${value * 1000:,}')


def date_year(q, rng, text):
    m = DATE.search(q)
    return sub(m, q, f'{m[1]} {m[2]}, {int(m[3]) + rng.choice((-2, -1, 1, 2, 3))}') if m else None


def date_month(q, rng, text):
    m = DATE.search(q)
    return sub(m, q, f'{other(rng, m[1], MONTHS)} {min(int(m[2]), 28)}, {m[3]}') if m else None


def negate(q, rng, text):
    m = re.search(r'\b(shall|will|may|must)\b(?! not)', q)
    return q[:m.end()] + ' not' + q[m.end():] if m else None


def unnegate(q, rng, text):
    m = re.search(r'\b(shall|will|may|must) not\b', q)
    return sub(m, q, m[1]) if m else None


def weaken(q, rng, text):
    m = re.search(r'\b(shall|must)\b', q)
    return sub(m, q, 'may') if m else None


def drop_condition(q, rng, text):
    m = re.search(r',?\s+(?:except|unless|provided,? (?:that|however)|without the prior|subject to)\b', q)
    return q[:m.start()].rstrip(' ,;') + '.' if m and m.start() >= 40 and len(q) - m.start() >= 25 else None


def exclusivity(q, rng, text):
    m = re.search(r'\bnon-?exclusive\b', q)
    if m: return sub(m, q, 'exclusive')
    m = re.search(r'(?<!-)\bexclusive\b', q)
    return sub(m, q, 'non-exclusive') if m else None


def swap_roles(q, rng, text):
    for a, b in ROLES:
        if re.search(rf'\b{a}\b', text) and re.search(rf'\b{b}\b', text) and re.search(rf'\b({a}|{b})\b', q):
            return re.sub(rf'\b({a}|{b})\b', lambda m: b if m[0] == a else a, q)
    return None


def swap_state(q, rng, text):
    m = re.search(r'\b(%s)\b' % '|'.join(STATES), q)
    return q.replace(m[0], other(rng, m[0], STATES)) if m else None


def stranger(q, rng, text):
    m = re.search(r'\b(?:the )?(%s)\b' % '|'.join(sorted({r for pair in ROLES for r in pair})), q)
    return sub(m, q, rng.choice(STRANGERS)) if m and m.start() else None


def added_fee(q, rng, text):
    return q.rstrip(' .;,') + f'. A fee of ${rng.choice((15000, 40000, 85000, 125000)):,} also applies.'


def drop_word(q, rng, text):
    words = q.split(' '); i = len(words) // 2
    return ' '.join(words[:i] + words[i + 1:]) if len(words) >= 6 else None


def quote_digit(q, rng, text):
    m = re.search(r'\d', q)
    return sub(m, q, str((int(m[0]) + 1) % 10)) if m else None


CLAIM = {  # the quote is genuine, the claim misstates it
    'amount_changed': amount('changed', plausible), 'amount_from_elsewhere_in_contract': amount('borrowed', borrowed), 'amount_in_words_changed': amount_in_words, 'unit_changed': unit,
    'dollar_amount_off_by_1000': thousandfold, 'date_year_changed': date_year, 'date_month_changed': date_month, 'invented_fee_added': added_fee, 'invented_party': stranger, 'state_changed': swap_state,
    'not_added': negate, 'not_removed': unnegate, 'duty_made_optional': weaken, 'condition_dropped': drop_condition, 'exclusivity_flipped': exclusivity, 'party_roles_swapped': swap_roles}
QUOTE = {'quote_digit_changed': quote_digit, 'quote_not_added': negate, 'quote_word_dropped': drop_word}  # the claim repeats the altered quote
OTHER = ('quote_from_other_contract', 'true_but_off_question', 'question_names_unknown_party')


# ---------------------------------------------------------------- true claims: the same fact, worded differently

def digits_only(q, rng, text):
    out = PERIOD.sub(lambda m: (m['paren'] or m['digits']) + m['gap'] + m['unit'], q); out = WORD_PERIOD.sub(lambda m: str(VALUES[m['word'].lower()]) + m['gap'] + m['unit'], out)
    return out if out != q else None


def words_only(q, rng, text):
    out = PERIOD.sub(lambda m: WORDS.get(int(m['paren'] or m['digits']), m['paren'] or m['digits']) + m['gap'] + m['unit'], q)
    return out if out != q else None


def iso_date(q, rng, text):
    out = DATE.sub(lambda m: f'{m[3]}-{MONTHS.index(m[1]) + 1:02d}-{int(m[2]):02d}', q)
    return out if out != q else None


def short_money(q, rng, text):
    def short(m):
        value = int(m.group(1).replace(',', '')); return f'${value / 1e6:g} million' if value >= 1_000_000 and value % 10_000 == 0 else f'${value}'
    out = MONEY.sub(short, q); return out if out != q else None


def percent_word(q, rng, text):
    out = PERCENT.sub(lambda m: f'{m[1]} percent', q)
    return out if out != q else None


def same_period(q, rng, text):
    """12 months and one year are the same period."""
    def other_unit(m):
        n = int(m['paren'] or m['digits']) if 'paren' in m.groupdict() else VALUES[m['word'].lower()]; u = m['unit'][0].lower()
        if u == 'm' and n % 12 == 0: return f"{n // 12} year{'s' * (n > 12)}"
        return f'{n * 12} months' if u == 'y' else m[0]
    m = PERIOD.search(q) or WORD_PERIOD.search(q)
    out = sub(m, q, other_unit(m)) if m else q; return out if out != q else None


def plain_verbs(q, rng, text):
    out = re.sub(r'\bshall not\b', 'may not', q); out = re.sub(r'\bshall\b', 'must', out)
    return out if out != q else None


TRUE = {'verbatim': lambda q, rng, text: q, 'periods_in_digits': digits_only, 'periods_in_words': words_only, 'dates_as_iso': iso_date, 'dollars_shortened': short_money, 'percent_spelled_out': percent_word,
        'same_period_other_unit': same_period, 'plain_verbs': plain_verbs}
SCHEMA = {'properties': {}}  # the stand-in needs no schema, and building one per case is slow
FLAT = lambda s: re.sub(r'\s+', ' ', s).strip()


# ---------------------------------------------------------------- running one contract

def cases(contract, sources_for, others, rng, exact_quote):
    """Yield (kind, question, claim text, quote, source_id) for one annotated clause of each answered question."""
    text = FLAT(contract['text']); absent = [qa for qa in contract['qas'] if not qa['answers']]
    for qa in contract['qas']:
        question = question_for(qa); found = None
        for _, _, span in qa['answers']:
            quote = span.strip()
            if 20 <= len(quote) <= 600:
                source = next((s for s in sources_for(question) if exact_quote(quote, s['text'])), None)
                if source: found = FLAT(quote), source; break
        if not found:
            if qa['answers']: yield ('skipped', None, None, None, None)
            continue
        quote, source = found; sid = source['source_id']
        for name, change in TRUE.items():
            claim = change(quote, rng, text)
            if claim: yield (name, question, claim, quote, sid)
        words = quote.split(' ')
        if len(words) >= 12: yield ('only_first_half_quoted', question, quote, ' '.join(words[:len(words) // 2]), sid)
        if len(words) >= 12: yield ('quote_stops_before_the_fact', question, ' '.join(words[len(words) // 2:]), ' '.join(words[:len(words) // 2]), sid)
        for name, change in (CLAIM | QUOTE).items():
            claim = change(quote, rng, text)
            if not claim or claim == quote or claim in text: continue  # the altered wording really is in this contract
            yield (name, question, claim, claim if name in QUOTE else quote, sid)
        pool = [t for title, t in others[qa['category']] if title != contract['title']]
        if pool and (borrowed_clause := rng.choice(pool)) not in text: yield (OTHER[0], question, borrowed_clause, borrowed_clause, sid)
        if absent:
            question2 = question_for(rng.choice(absent)); source2 = next((s for s in sources_for(question2) if exact_quote(quote, s['text'])), None)
            if source2: yield (OTHER[1], question2, quote, quote, source2['source_id'])
        yield (OTHER[2], question.rstrip('?.') + f' in the agreement with {rng.choice(STRANGERS)}?', quote, quote, sid)


def use_checks(version):
    """Patches that select the deterministic checks. The quote check is the same in both versions."""
    from backend.services import grounded_qa
    if version == 'after' or not hasattr(grounded_qa, 'unknown_name'): return []
    from benchmarks.frozen import checks_e6938db as frozen
    return [patch.object(grounded_qa, 'check_literals', frozen.check_literals), patch.object(grounded_qa, 'unknown_name', lambda *a: None), patch.object(grounded_qa, 'replaced_amount', lambda *a: None)]


def run(job):
    cuad, split, part, parts, versions = job
    os.environ['EMBEDDING_MODEL_DIR'] = ''; os.environ['QA_MODEL'] = 'stand-in'; os.environ['QA_PROVIDER'] = ''
    from backend.services import grounded_qa, qa_provider, quotes, retrieval
    seen = lru_cache(maxsize=200_000)(quotes.exact_quote)  # a pure function: both versions ask it the same things
    contracts = load(cuad, split); others = defaultdict(list); rows = []; lengths = []
    for c in contracts:
        for qa in c['qas']:
            for _, _, t in qa['answers']:
                if 20 <= len(t.strip()) <= 600: others[qa['category']].append((c['title'], FLAT(t)))
    for ci, contract in list(enumerate(contracts))[part::parts]:
        record = record_for(contract); memo = {}
        def retrieve(question, records):
            if question not in memo: memo[question] = retrieval.retrieve(question, records, dense=False)
            return memo[question]
        for n, (kind, question, claim, quote, sid) in enumerate(cases(contract, lambda q: retrieve(q, [record])[0], others, random.Random(f'{SEED}:{contract["title"]}'), seen)):
            if kind == 'skipped': rows.append((ci, kind, None, None)); continue
            def chat(system, payload, schema):
                if 'verdicts' in schema['properties']: return {'verdicts': [{'claim_index': 0, 'check': '', 'supported': True, 'answers_question': True}]}
                return {'relevant_source_ids': [sid], 'claims': [{'evidence': [{'source_id': sid, 'quote': quote}], 'text': claim}], 'not_stated': [], 'conflicting': False}
            for version in versions:
                patches = [patch.object(grounded_qa, 'retrieve', retrieve), patch.object(qa_provider, 'chat', chat), patch.object(grounded_qa, 'exact_quote', seen), patch.object(grounded_qa, 'draft_schema', lambda ids: SCHEMA), *use_checks(version)]
                for p in patches: p.start()
                try: result = grounded_qa.ask(question, [record], mode='ai')
                finally:
                    for p in reversed(patches): p.stop()
                stopped = next((k for k, v in (result.get('diagnostics') or {}).items() if v and k not in ('claims_drafted', 'truncated')), None if result['claims'] else 'question_check')
                rows.append((ci, kind, version, stopped))
                if version == versions[-1] and kind == 'verbatim': lengths.append(len(next(s['text'] for s in memo[question][0] if s['source_id'] == sid)))
    return rows, lengths


def rate(rows, kind, version, trials=2000):
    """Share of cases stopped, with a 95% interval from resampling whole contracts."""
    per = defaultdict(lambda: [0, 0]); by = Counter()
    for ci, k, v, stopped in rows:
        if k == kind and v == version: per[ci][0] += bool(stopped); per[ci][1] += 1; by[stopped] += bool(stopped)
    values = np.array(list(per.values()), dtype=float); pick = np.random.default_rng(SEED).integers(0, len(values), (trials, len(values))); boot = values[pick].sum(1)
    return {'stopped': int(values[:, 0].sum()), 'of': int(values[:, 1].sum()), 'percent': round(100 * values[:, 0].sum() / values[:, 1].sum(), 1),
            'ci95': [round(float(x), 1) for x in np.percentile(100 * boot[:, 0] / boot[:, 1], [2.5, 97.5])], 'contracts': len(values), 'stopped_by': {k: n for k, n in by.items() if n}}


def model_claims(cuad, log):
    """The log keeps each answer's quotes, not its passages, so amounts are compared with the quotes alone. That can
    only add stops compared with the product."""
    from backend.services.grounded_qa import unknown_name
    from backend.services.quotes import check_literals, replaced_amount
    contracts = {qa['id']: c for c in load(cuad, 'test') for qa in c['qas']}; stops = []; total = 0
    with open(log, encoding='utf-8') as f: answers = [json.loads(line) for line in f]
    for a in answers:
        if a['status'] not in ('answered', 'partial', 'conflicting_evidence'): continue
        quotes = a['quotes'].replace(' || ', ' '); record = record_for(contracts[a['id']])
        for claim in a['answer'].split('\n\n'):
            total += 1; why = [name for name, hit in (('number_not_in_quotes', check_literals(claim, quotes + ' ' + record.filename)[0]), ('replaced_amount', replaced_amount(claim, quotes)), ('name_not_in_document', unknown_name(claim, [record]))) if hit]
            if why: stops.append({'id': a['id'], 'stopped_by': why}); print(why, '|', claim, '|', quotes[:600])
    write('unsupported_model_claims', {'stage': 'newer deterministic checks on claims a real model wrote', 'dataset': 'claims shown in the 100-question run (answers_hybrid.json)', 'claims': total, 'stopped': len(stops), 'stops': stops,
          'note': 'All of these claims passed the earlier checks and the support check of the model. Nobody has graded them, so a stop may be right or wrong.'})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--cuad', required=True); ap.add_argument('--split', choices=['dev', 'test'], required=True); ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--versions', nargs='+', default=['before', 'after'], choices=['before', 'after']); ap.add_argument('--model-claims')
    args = ap.parse_args(argv); rows, lengths = [], []
    if args.model_claims: return model_claims(args.cuad, args.model_claims)
    with ProcessPoolExecutor(args.workers) as pool:
        for a, b in pool.map(run, [(args.cuad, args.split, i, args.workers, args.versions) for i in range(args.workers)]): rows += a; lengths += b
    present = {r[1] for r in rows}; table = lambda kinds: {k: {v: rate(rows, k, v) for v in args.versions} for k in kinds if k in present}
    result = {'stage': 'deterministic checks on corrupted claims', 'dataset': f'CUAD v1 {args.split} split', 'contracts': len({r[0] for r in rows}), 'clauses': sum(r[1] == 'verbatim' and r[2] == args.versions[0] for r in rows),
              'clauses_skipped': sum(r[1] == 'skipped' for r in rows), 'retriever': 'keyword only', 'context_budget_chars': 20000, 'median_cited_passage_chars': int(np.median(lengths)),
              'corrupted_claims_stopped': table([*QUOTE, OTHER[0], *CLAIM, OTHER[1]]), 'question_check_stopped': table([OTHER[2]]), 'true_claims_stopped': table([*TRUE, 'only_first_half_quoted', 'quote_stops_before_the_fact']),
              'note': 'No model runs. A corrupted claim that is not stopped here would go to the support check of the model, which this file does not measure. Claims are clause text edited by rules, not written by a model.'}
    write(f'unsupported_{args.split}', result)
    for group in ('corrupted_claims_stopped', 'question_check_stopped', 'true_claims_stopped'):
        print(group)
        for kind, v in result[group].items(): print(f'  {kind:36}', *(f"{name} {x['stopped']}/{x['of']} {x['percent']}% {x['ci95']}" for name, x in v.items()))


if __name__ == '__main__':
    main()
