# Resume bullets

Every number is a VERIFIED row in CLAIMS.md (row in brackets, remove before use). Hit rate means the relevant clause reached the model. It is not answer accuracy.

## Before using these

Most of this code, including the December 2026 retrieval, benchmark and load-test work, was written by AI agents under your direction. Use a bullet only once you can rebuild and defend that part. The exercise that earns each group is in INTERVIEW_GUIDE.md.

| Bullets | Exercise to finish first |
|---|---|
| 1, 2, 3 | 1 and 2 |
| 4, 5, 6 | 3 and 4 |
| 7, 8 | 5 |
| 9, 10 | 6 |
| 11, 12 | 7 |
| 13, 14 | 9 |

## Bank

1. Built a contract review tool that reads agreements, answers questions about them and links every answer to the exact sentence it came from, using Python, FastAPI and React so reviewers can check each claim in one click.
2. Designed a search pipeline that finds the relevant clause in long contracts by combining keyword ranking with a local embedding model, raising the rate at which the right clause reached the model from 90.2% to 94.9% on 1,244 questions from 102 held-out contracts at the same 20,000-character budget. [1]
3. Raised clause hit rate from 58.2% to 75.9% at a fixed budget of about 3,000 characters by ranking 600-character windows and merging neighbors before sending them. [2]
4. Cut p95 retrieval latency 64% on repeat questions (24.2 to 8.7 ms) while adding embedding search, by replacing per-query rescoring with a content-addressed index and vector cache. [5]
5. Load tested the API, stopped it parsing every stored contract twice per question and cached search indexes, taking evidence search from 27 to 101 requests per second at 16 concurrent clients. [7]
6. Quantized a sentence embedding model to int8 with ONNX Runtime, shrinking it from 90 to 23 MB and embedding documents 1.9 times faster with the same 94.9% hit rate at a 20,000-character budget. [6]
7. Found that most of an earlier 32-point retrieval gain came from sending six times more text, then rebuilt the evaluation around equal context budgets, held-out contracts and contract-level confidence intervals. [1, 2, audit]
8. Tested logistic and boosted-tree rerankers against rank fusion with five-fold cross-validation by contract, and shipped the simpler method after the trained models showed no clear gain and had a lower hit rate on unseen clause types. [negative results]
9. Implemented a citation check that rejects any quote not found word for word in the source, accepting 0 of 6,461 altered or borrowed quotes and all 4,862 genuine ones from real contracts. [8]
10. Built a local redaction step for tax IDs, account numbers and birth dates that caught all 1,326 values injected into real contracts across 13 layouts. [9]
11. Enforced access rules before retrieval and again after inference, so a document deleted or restricted while an answer is being written is never shown.
12. Built an import pipeline for PDF, scanned, Word and Excel agreements with a leased job queue, retries and paragraph-level citations, tested in CI on SQLite and PostgreSQL.
13. Found that search failed across many contracts although it worked on one, then made it recognize the company a question names, raising the rate at which the right clause reached the model from 22.2% to 88.5% when searching 102 held-out contracts at once, at the same 20,000-character budget. [S1]
14. Cut p95 search time over 510 contracts from 8.2 to 0.6 seconds by finding a cache that was too small for the collection, and halved index memory with compact arrays. [S4]

## Three-bullet sets

| Role | Bullets |
|---|---|
| General software engineering | 1, 5, 12 |
| Backend engineering | 1, 5, 4 |
| Full-stack engineering | 1, 11, 5 |
| AI and ML engineering | 2, 7, 6 |
| ML systems and AI infrastructure | 6, 4, 2 |
| MLOps | 7, 6, 5 |
| Data science and research engineering | 7, 8, 2 |
| Data engineering | 12, 10, 4 |
| Cloud infrastructure | 5, 4, 12 |

ClauseTrail does not support embedded, firmware, electrical, hardware, FPGA, automotive, battery, robotics or quantitative roles. Use other projects for those.
