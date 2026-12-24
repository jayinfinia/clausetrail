# Claims

Only VERIFIED rows may appear in a resume as measured results. A row is VERIFIED when its number is in a committed result file and can be rerun with the command recorded there. Hit rates always state the context budget.

"Held out" means the 102 contracts of the official CUAD test split, 1,244 answerable questions. Definitions are in `benchmarks/README.md`.

| # | Claim | Status | Evidence | Code and tests |
|---|---|---|---|---|
| 1 | At a 20,000-character budget, hit rate rose from 90.2% to 94.9% on held-out contracts (+4.7 points, 95% interval 3.1 to 6.7) | VERIFIED | `benchmarks/results/retrieval_test.json` | `backend/services/retrieval.py`, `tests/test_hybrid_retrieval.py` |
| 2 | At a 3,157-character budget, hit rate rose from 58.2% to 75.9% (+17.7 points, interval 14.0 to 21.5) | VERIFIED | same | same |
| 3 | On the stricter whole-clause metric, 20,000 characters: 87.7% to 90.9% (+3.2 points, interval 1.5 to 5.1) | VERIFIED | same | same |
| 4 | Embeddings add 2.0 points over the new lexical search at 20,000 characters (92.9% to 94.9%, interval 1.1 to 3.0) | VERIFIED | same | `backend/services/embeddings.py` |
| 5 | Retrieval p95 on repeat questions fell 64%, from 24.2 ms to 8.7 ms, with hybrid search on | VERIFIED | `latency.json` | document index and vector cache |
| 6 | int8 quantization: model file 4 times smaller (90.4 to 22.9 MB), document embedding 1.9 times faster (176 to 335 windows per second), same 94.9% hit rate at 20,000 characters | VERIFIED | `latency.json`, `retrieval_test.json`, `retrieval_test_fp32.json` | `scripts/fetch_embedding_model.py` |
| 7 | At 16 concurrent clients, evidence search rose from 27 to 101 requests per second and p95 fell from 801 to 263 ms, with no errors | VERIFIED | `load.json` | `questions()` and `access_state()` in `backend/api/main.py` |
| 8 | The quote check accepted 0 of 6,461 altered or borrowed quotes and rejected 0 of 4,862 genuine ones | VERIFIED | `eval/results/quote_guard.json` | `backend/services/quotes.py` |
| 9 | Redaction rules caught 1,326 of 1,326 injected values in 13 layouts | VERIFIED, as a regression suite | `eval/results/redaction.json` | `backend/redaction/` |
| 10 | End to end with qwen2.5:7b and hybrid search at a 20,000-character budget, on 100 held-out questions: 44 of 50 absent-clause questions declined (88%, interval 76 to 94), and 26 of 50 answerable ones answered with a citation on the annotated clause (52%, interval 39 to 65) | VERIFIED. Not a correctness figure | `benchmarks/results/answers_hybrid.json` | `benchmarks/answers.py`, `backend/services/grounded_qa.py` |
| 11 | Share of answers that are correct | PROPOSED. The 100 answers exist but nobody has graded them | none yet | `benchmarks/answers.py` |
| 12 | Hybrid search improves end-to-end answers | PROPOSED. Not shown. The previous retriever was not run on the same 100 questions | none yet | `benchmarks/answers.py` |

### Checks on misstated claims

Held-out contracts, one corrupted claim at a time, no model. "Before" is commit e6938db.

| # | Claim | Status | Evidence | Code and tests |
|---|---|---|---|---|
| U1 | Changed amounts stopped before the model rose from 61.7% to 89.9% (92 of 149 to 134 of 149, interval now 84 to 95.5), and swapped units from 0 of 142 to 135 of 142 | VERIFIED, on corruptions made by rules | `benchmarks/results/unsupported_test.json` | `check_literals()` and `replaced_amount()` in `backend/services/quotes.py`, `tests/test_unsupported_claims.py` |
| U2 | Claims naming an invented company stopped: 109 of 109, from 0. Wrong state: 50 of 54, from 0 | VERIFIED, same limit | same | `unknown_name()` in `backend/services/grounded_qa.py` |
| U3 | No false alarm on 960 true claims as written, and none on the reworded ones where the quote covers the fact | VERIFIED, same limit | same | same |
| U4 | The support check of the model catches changed meaning | PROPOSED. Not measured. It needs a local model | none yet | `support_verdict()` |

- **Changed meaning is never stopped without the model.** Added or removed "not" (0 of 493 and 0 of 99), "shall" turned into "may" (0 of 385), dropped conditions (0 of 173), swapped roles (0 of 72), flipped exclusivity (0 of 92) and true but off-topic claims (0 of 643).
- **The stricter amount rule has a cost.** When the quote stops before the fact and states another amount, 24 of 720 true claims are dropped (3.3%). Before, none were.
- **Do not state one overall catch rate.** It would depend only on how many cases of each kind were generated.

### Searching a whole collection

Held-out contracts, 20,000-character budget for the whole collection. The question names a party and nothing says which contract is meant. "Before" is commit e6938db, the version merged on 2026-12-23.

| # | Claim | Status | Evidence | Code and tests |
|---|---|---|---|---|
| S1 | With 102 contracts searched at once, hit rate rose from 22.2% to 88.5% (+66.4 points, interval 61.2 to 71.7) on 1,213 questions that give the company name | VERIFIED. Names came from the lawyers' annotations, so real questions may be harder | `benchmarks/results/collection_test.json` | `named_parties()` and `fill()` in `backend/services/retrieval.py`, `NamedPartyTests` |
| S2 | With only the first word of the name, in lower case: 30.4% to 79.5% (+49.1, interval 43.1 to 54.4) | VERIFIED | `collection_test_short.json` | same |
| S3 | With 510 contracts searched: 16.5% to 87.1% (+70.6, interval 63.9 to 77.8) on 194 questions. 408 of the 510 are dev contracts, searched but never asked about | VERIFIED | `collection_test_510.json` | same |
| S4 | With 510 contracts, p95 retrieval time per question fell from 8.2 s to 0.6 s, and index memory from 307 to 161 MB | VERIFIED, 40 questions per system | `collection_latency.json` | `CACHE_DOCUMENTS`, `DocumentIndex` |
| S5 | "Check each agreement" shows the annotated clause for 55.9% of the contracts that have it, over 102 held-out contracts and questions that name nobody. Normal search shows it for 26.6% (+29.3, interval 26.0 to 32.7) | VERIFIED. **Not the same budget:** about 172,000 characters for a person to read, against 20,000 for a model | `survey_test.json` | `survey()` in `backend/services/retrieval.py`, `SurveyTests` |

- **The slow and weak starting point was ours.** Every earlier number searched one contract at a time, so this failure had not been noticed. The 8.2 s came from a 256-document cache limit added on 2026-12-23. Never quote S1 to S4 without saying that the question names the party.
- **It is still worse than choosing the contract first.** The same questions reach 95.1% when only the right contract is searched, against 88.5% for 102.
- **Embeddings are not a proven gain here.** Over 102 contracts, hybrid beats keyword only by 1.4 points, interval -0.1 to 2.9.
- **Normal search did not improve for questions that name nobody** (26.6% before and after). 20,000 characters cannot hold a useful passage from each of 102 contracts, so S5 is a separate mode without a model.
- **S5 still misses 44%, and its order is weak.** The first half of the list holds 69.4% of the contracts with the clause, where a random order would hold 50%. It cannot tell anyone that a contract lacks a clause.

## Results that must be told with the good ones

- **First question on a document is slower.** Hybrid p95 is 25.8 ms against 23.0 ms before (12.5% slower). Claim 5 is about repeat questions only.
- **Memory went up.** The process grew by 214 MB with hybrid search and all 102 contracts loaded, against 5 MB before. int8 needs less than fp32 (301 MB).
- **Imports are slower.** 20 contracts took 33.8 s with embeddings, against 21.5 s.
- **Half the context is not free.** Hybrid at 10,000 characters scores 0.8 points below the old retriever at 20,000 (interval -2.6 to 1.1) and 2.2 below on whole clauses (interval -4.2 to -0.3).
- **Trained rerankers gave no clear gain.** Boosted trees were within 1 point of rank fusion on hit rate, ahead by up to 2.0 points on whole clauses, and had a lower hit rate on clause types they had not seen (`experiments_dev.json`).
- **Retrieval scores cannot decide abstention.** At a threshold keeping 94.3% of answerable questions, only 32.5% of absent-clause questions were declined (`abstention.json`).
- **The frozen version sent slightly less text under the 20,000 cap** (median 17,748 characters against 19,981), because it hit a passage limit and sent overlapping text. Part of claim 1 is that the new version fills its budget.

- **The model leaves many answerable questions unanswered.** With the clause present, it answered 36 of 50 (72%). Ten of those 36 did not cite the annotated clause. With the clause absent, it still answered 6 of 50.
- **No end-to-end gain is shown.** The earlier 40-question run with the previous retriever had 12 of 20 answers citing the annotated clause (60%) and 17 of 20 absent clauses declined (85%), in `eval/results/live.json`. The questions differ and the intervals overlap, so the two runs cannot be ranked either way.
- **Answers are slow on a laptop.** Median 35.4 s and p95 67.7 s per question on an Apple M4 Pro.

## Claims not to make

- "Improved accuracy from 58% to 90%". It was hit rate, not accuracy, and the two numbers used different context budgets. See `docs/LARP_AUDIT.md`.
- "95% accurate" or "answers 95% of questions". Hit rate says the clause was available to the model, nothing more.
- "Production deployment", "used by lawyers" or any user count.
