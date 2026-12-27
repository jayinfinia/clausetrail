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
| 13, 14, 15 | 9 |

## Bank

A `Short:` line is the approved shorter version of the bullet above it. The resume builder uses it only when a resume runs past one page.

1. Built a contract review tool that reads agreements, answers questions about them and links every answer to the exact sentence it came from, using Python, FastAPI and React so reviewers can check each claim in one click.
    - Short: Built a contract review tool that answers questions and links every answer to the exact sentence it came from
2. Designed a search pipeline that finds the relevant clause in long contracts by combining keyword ranking with a local embedding model, raising the rate at which the right clause reached the model from 90.2% to 94.9% on 1,244 questions from 102 held-out contracts at the same 20,000-character budget. [1]
3. Raised clause hit rate from 58.2% to 75.9% at a fixed budget of about 3,000 characters by ranking 600-character windows and merging neighbors before sending them. [2]
    - Short: Raised clause hit rate from 58.2% to 75.9% at a fixed budget of about 3,000 characters by ranking small windows
4. Cut p95 retrieval latency 64% on repeat questions (24.2 to 8.7 ms) while adding embedding search, by replacing per-query rescoring with a content-addressed index and vector cache. [5]
5. Load tested the API, stopped it parsing every stored contract twice per question and cached search indexes, taking evidence search from 27 to 101 requests per second at 16 concurrent clients. [7]
6. Quantized a sentence embedding model to int8 with ONNX Runtime, shrinking it from 90 to 23 MB and embedding documents 1.9 times faster with the same 94.9% hit rate at a 20,000-character budget. [6]
7. Found that most of an earlier 32-point retrieval gain came from sending six times more text, then rebuilt the evaluation around equal context budgets, held-out contracts and contract-level confidence intervals. [1, 2, audit]
8. Tested logistic and boosted-tree rerankers against rank fusion with five-fold cross-validation by contract, and shipped the simpler method after the trained models showed no clear gain and had a lower hit rate on unseen clause types. [negative results]
    - Short: Tested two trained rerankers against rank fusion and shipped the simpler method after they showed no clear gain
9. Implemented a citation check that rejects any quote not found word for word in the source, accepting 0 of 6,461 altered or borrowed quotes and all 4,862 genuine ones from real contracts. [8]
10. Built a local redaction step for tax IDs, account numbers and birth dates that caught all 1,326 values injected into real contracts across 13 layouts. [9]
    - Short: Built local redaction that caught all 1,326 tax IDs, account numbers and birth dates planted in real contracts
11. Enforced access rules before retrieval and again after inference, so a document deleted or restricted while an answer is being written is never shown.
    - Short: Enforced access rules before retrieval and after inference, so newly deleted or restricted documents never show
12. Built an import pipeline for PDF, scanned, Word and Excel agreements with a leased job queue, retries and paragraph-level citations, tested in CI on SQLite and PostgreSQL.
    - Short: Built an import pipeline for PDF, scanned, Word and Excel agreements with a job queue, retries and citations
13. Found that search failed across many contracts although it worked on one, then made it recognize the company a question names, raising the rate at which the right clause reached the model from 22.2% to 88.5% when searching 102 held-out contracts at once, at the same 20,000-character budget. [S1]
14. Cut p95 search time over 510 contracts from 8.2 to 0.6 seconds by finding a cache that was too small for the collection, and halved index memory with compact arrays. [S4]
15. Added a mode that checks every contract in a collection for a clause and shows a reviewer the closest passages of each, finding the clause in 55.9% of the contracts that have it, against 26.6% for normal search, across 102 held-out contracts. It shows about 172,000 characters in total, against 20,000 for normal search. [S5]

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

## Goals, not results yet

**Do not put these on a resume.** They show where the project is heading. Each blank gets a number only after it is measured and has a VERIFIED row in CLAIMS.md. The bullet then moves into the bank with the real number, even if that number is disappointing. If a goal is missed, its bullet is rewritten to say what happened or dropped.

The brief set one numeric target for ClauseTrail: p95 latency down 30% without losing more than one point of retrieval. Bullet 4 already meets it on repeat questions (down 64%, and hit rate went up). The first question on a document is still 12.5% slower. The brief gave no number for the goals below, so their blanks are left open instead of guessed.

| Goal | Bullet it could become | Measured today | What is missing |
|---|---|---|---|
| G1 | Measured how often the tool's answers are right by grading [N] of them by hand on contracts it was never tuned on: [__%] were correct. | Nothing. 100 answers are written and none are graded [11] | You grade the answer sheet (exercise 8) |
| G2 | Raised the share of correct answers from [__%] to [__%] on the same questions by adding embedding search. | Not shown. Only search is known to be better [12] | Run the previous version on the same 100 questions with a local model, then grade both. It may show no gain |
| G3 | Added a second check that catches [__%] of AI claims whose quote is real but whose meaning was changed, while rejecting [__%] of true ones. | Without a model, changed meaning such as an added "not" is caught 0% of the time. The model's check is unmeasured [U4] | Run the misstated claims through the check with a local model |
| G4 | Raised the share of answerable questions the tool answers from 72% to [__%] while it still declined [__%] of questions the contract does not cover. | 36 of 50 answered and 44 of 50 declined, at a 20,000-character budget [10] | Tune the prompt or model on dev contracts, then rerun on held-out ones |
| G5 | Cut p95 time to a full answer on a laptop from 67.7 to [__] seconds with no loss in [answer quality measure]. | Median 35.4 s, p95 67.7 s on an Apple M4 Pro | Find which model step takes the time, change it, and rerun. Needs G1 first, to show quality held |
| G6 | Tested the tool with [N] people on their own agreements and questions, and [what changed as a result]. | Nothing. All testing used public contracts | Real users and agreements they are allowed to share |
