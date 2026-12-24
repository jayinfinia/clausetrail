"""The deterministic claim checks as they were at commit e6938db: numbers and dates only, matched as digit groups.
Copied from backend/services/quotes.py. Do not edit: benchmarks/unsupported.py measures the current checks against it."""
import re
from datetime import date

MONTHS = {m: i for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                      'september', 'october', 'november', 'december'], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())}); MONTHS['sept'] = 9
_MONTH = r'(%s)\.?' % '|'.join(sorted(MONTHS, key=len, reverse=True))
DATE_FORMS = [
    (re.compile(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b'), ('y', 'm', 'd')),
    (re.compile(r'\b' + _MONTH + r'\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b', re.I), ('mon', 'd', 'y')),
    (re.compile(r'\b(\d{1,2})(?:st|nd|rd|th)?(?:\s+day)?(?:\s+of)?\s+' + _MONTH + r',?\s+(\d{4})\b', re.I), ('d', 'mon', 'y')),
]
UNITS = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90}
WORD_NUMBER = re.compile(r'\b(%s)(?:[\s-]+(%s))?\b|\b(%s)\b' % ('|'.join(TENS), '|'.join(UNITS[1:10]), '|'.join(UNITS)), re.I)


def numbers(text):
    return set(re.findall(r'\b\d+(?:[./-]\d+)*\b', text))


def dates(text):
    """[(literal, ISO date)] for unambiguous written dates. Numeric day/month forms such as 03/04/27 are left
    as plain numbers because their order is ambiguous."""
    found = []
    for pattern, order in DATE_FORMS:
        for m in pattern.finditer(text):
            parts = dict(zip(order, m.groups()))
            month = MONTHS[parts['mon'].lower()] if 'mon' in parts else int(parts['m'])
            try:
                found.append((m.group(), date(int(parts['y']), month, int(parts['d'])).isoformat(), m.span()))
            except ValueError:
                continue
    return found


def _word_numbers(text):
    out = set()
    for m in WORD_NUMBER.finditer(text):
        if m.group(3):
            out.add(str(UNITS.index(m.group(3).lower())))
        else:
            out.add(str(TENS[m.group(1).lower()] + (UNITS.index(m.group(2).lower()) if m.group(2) else 0)))
    return out


DURATION = re.compile(r'\b(?:(\d{1,3})|(%s)(?:[\s-]+(%s))?)(?:\s*\((\d{1,3})\))?\s+(?:calendar\s+)?(day|month|year)s?\b'
                      % ('|'.join([*TENS, *UNITS]), '|'.join(UNITS[1:10])), re.I)


def _add(start, n, unit):
    if unit == 'day':
        return date.fromordinal(start.toordinal() + n)
    months = start.month - 1 + n * (12 if unit == 'year' else 1)
    year, month = start.year + months // 12, months % 12 + 1
    for day in (start.day, 30, 29, 28):  # clamp the 31st to the end of a shorter month
        try:
            return date(year, month, day)
        except ValueError:
            continue


def durations(text):
    """{(n, unit)} for periods such as "thirty (30) days", "18 months", "two years". Business days are excluded:
    they need a holiday calendar."""
    found = set()
    for m in DURATION.finditer(text):
        if re.search(r'business\s+$', text[max(0, m.start() - 10):m.start()], re.I):
            continue
        if m.group(4):
            n = int(m.group(4))
        elif m.group(1):
            n = int(m.group(1))
        else:
            word = m.group(2).lower()
            n = TENS[word] + (UNITS.index(m.group(3).lower()) if m.group(3) else 0) if word in TENS else UNITS.index(word)
        if n:
            found.add((n, m.group(5).lower()))
    return found


def computed_dates(evidence):
    """ISO dates that are a stated period after a stated date, both written in the evidence. Only addition: a
    claim must not move a date backwards from what the text says."""
    starts = {date.fromisoformat(iso) for _, iso, _ in dates(evidence)}
    return {_add(d, n, unit).isoformat() for d in starts for n, unit in durations(evidence)}


def check_literals(claim, evidence):
    """(missing, computed): numbers and dates written in the claim that the evidence does not state, and the
    claim's dates that are only a simple computation from a period and a start date in the evidence.

    A date matches the same calendar date written in another unambiguous form ("March 2, 2026" and 2026-03-02),
    or, as before, when all of its digit groups appear in the evidence. A number matches the same digits or the
    same number written as a word ("eighteen months")."""
    evidence_numbers = numbers(evidence) | _word_numbers(evidence)
    evidence_dates = {iso for _, iso, _ in dates(evidence)}
    missing, computed, spans, derivable = [], [], [], None
    for literal, iso, span in dates(claim):
        if any(a < span[1] and span[0] < b for a, b in spans):
            continue
        spans.append(span)
        if iso in evidence_dates or numbers(literal) <= evidence_numbers:
            continue
        derivable = computed_dates(evidence) if derivable is None else derivable
        (computed if iso in derivable else missing).append(literal)
    masked = ''.join(' ' if any(a <= i < b for a, b in spans) else ch for i, ch in enumerate(claim))
    missing += sorted(n for n in numbers(masked) if n not in evidence_numbers)
    return missing, computed


