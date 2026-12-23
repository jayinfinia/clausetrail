"""Draw docs/img/hit_rate_by_budget.svg from the committed test result: python -m benchmarks.chart"""
import json
from pathlib import Path

from benchmarks.common import RESULTS

SERIES = (('hybrid', 'Hybrid', '#257de0'), ('frozen_baseline', 'Before (commit 334ee4f)', '#f47230'), ('first_passages', 'First passages only', '#00b894'))
INK, MUTED, GRID = '#191919', '#666666', '#e1e0d9'


def main():
    data = json.loads((RESULTS / 'retrieval_test.json').read_text()); value = {(r['system'], r['budget_chars']): r['hit'] for r in data['by_budget']}
    budgets = sorted({b for _, b in value}); x = lambda b: 70 + 500 * b / 20000; y = lambda v: 330 - 2.5 * v
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 400" font-family="system-ui, sans-serif" font-size="13" role="img" aria-label="Hit rate by context budget on held-out contracts">',
           '<rect width="780" height="400" fill="#ffffff"/>', f'<text x="24" y="30" font-size="16" font-weight="600" fill="{INK}">Hit rate rises with context budget, so compare at the same budget</text>',
           f'<text x="24" y="52" fill="{MUTED}">{data["questions"]:,} questions, {data["contracts"]} held-out CUAD contracts. Hit: any overlap with the lawyer-annotated clause, in %.</text>']
    for v in range(0, 101, 25): out.append(f'<line x1="70" x2="590" y1="{y(v)}" y2="{y(v)}" stroke="{GRID}"/><text x="60" y="{y(v) + 4}" text-anchor="end" fill="{MUTED}">{v}</text>')
    for b in budgets: out.append(f'<text x="{x(b)}" y="352" text-anchor="middle" fill="{MUTED}">{b:,}</text>')
    out.append(f'<text x="330" y="378" text-anchor="middle" fill="{MUTED}">Context budget (characters sent to the model)</text>')
    for key, label, color in SERIES:
        points = [(x(b), y(value[key, b])) for b in budgets]; out.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in points)}"/>')
        out += [f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4.5" fill="{color}" stroke="#ffffff" stroke-width="2"/>' for a, b in points]
        for b in (budgets[0], budgets[-1]):
            below = key == 'frozen_baseline'; end = b == budgets[-1]; dy = (16 if below else -4) if end else (20 if below else -10)
            out.append(f'<text x="{x(b) + (12 if end else 0)}" y="{y(value[key, b]) + dy:.1f}" text-anchor="{"start" if end else "middle"}" fill="{INK}">{value[key, b]}{"  " + label if end else ""}</text>')
    path = Path('docs/img/hit_rate_by_budget.svg'); path.parent.mkdir(exist_ok=True); path.write_text('\n'.join(out) + '\n</svg>\n'); print(path)


if __name__ == '__main__':
    main()
