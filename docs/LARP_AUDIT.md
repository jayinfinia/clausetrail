# Audit: state of ClauseTrail before the December 2026 work

Audited 2026-12-23 at commit `334ee4f`. No `larp/v1` branch, earlier audit, CLAIMS.md or INTERVIEW_GUIDE.md existed on GitHub or in the local clone, so these documents start here.

## Decision

Category A: already exists, expand it. The FastAPI app, import pipeline, review workflow, cited answers and evaluation harness were working. Nothing was replaced except the retriever, whose previous version is frozen in `benchmarks/frozen/`.

## Reproduction

All model-free results were rerun from a fresh CUAD download and matched the committed files exactly, apart from run times.

| Published result | Reproduced | Notes |
|---|---|---|
| Hit rate 90.2%, 1,244 questions, 102 contracts | Yes, 90.2% | 20,000-character budget |
| Hit rate 58.2% before tuning | Yes, 58.2% | Median 3,157 characters sent, although 20,000 were allowed |
| Altered or borrowed quotes accepted: 0 of 6,461 | Yes | Exact-match check, so this tests the implementation |
| Genuine quotes rejected: 0 of 4,862 | Yes | |
| Injected sensitive values caught: 1,326 of 1,326 | Yes | Layouts written by the same author as the rules |
| Default extractor abstains on 99.7% of fields | Yes | |
| End-to-end answers, qwen2.5:7b, 40 questions | **No** | Needs a local model. Not available in the audit environment |

## Main finding: 58.2% to 90.2% is mostly context, not ranking

The two numbers use different amounts of contract text. The 58.2% configuration sent a median of 3,157 characters, and the 90.2% configuration sent about six times more. Held to the same 3,157 characters, the improved retriever scores 58.2% as well (the match is a coincidence), and the original three-passage version scores 48.5%.

So the honest description is: at an equal small budget, tuning was worth about 10 points, and the rest came from using budget that had been left empty. Using the budget was a real fix, but it is not a 32-point better ranking. **Do not quote "58.2% to 90.2%" without both budgets.**

## Gaps against the brief

| Target capability | Before | Now |
|---|---|---|
| Ingestion, structured blocks, OCR | Present | Unchanged |
| Lexical retrieval | Present | Rebuilt as a cached index with small windows |
| Semantic embeddings, vector and hybrid search | Missing | Added, optional, local |
| Reranking | Missing | Two trained rerankers tested on dev. No clear gain, not shipped |
| Grounded answers, citation check, support check | Present | Unchanged |
| Abstention | Present in the answer pipeline | Also tested from retrieval scores alone. Too weak, not shipped |
| Document-level splits | Present | Added a near-duplicate check and contract-level intervals |
| Inference caching | Missing | Index and vector caches keyed by content |
| Quantization | Missing | int8 against fp32 measured |
| Search across many contracts | Present, never measured. 22.2% hit rate over 102 contracts at 20,000 characters | Focuses on the contract the question names. 88.7% |
| Performance monitoring | Missing | `/api/metrics` |
| Load and latency benchmarks | Missing | Added |
| Answer correctness | Missing. Only "cites the annotated clause" existed | 100-question run done and grading sheet written. **Not graded yet** |
| Reproducible experiment records | Partial | Command, commit, machine and versions in every result |

## Release checklist

- [x] Runs from documented instructions
- [x] Automated tests pass
- [x] Retrieval, latency, memory and load measured against a frozen baseline
- [x] Negative results and limits documented
- [x] End-to-end run with a local model on at least 100 questions
- [ ] Answers graded by a person
- [x] Search measured over a collection of up to 510 public contracts
- [ ] Search tried with a real agreement collection and questions people actually typed
- [ ] Jay has completed the ownership exercises in INTERVIEW_GUIDE.md
