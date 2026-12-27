# Interview guide

This is a course, not a script. For each item, say or write your answer first, then open the check. If your answer and the check disagree, go to the code before reading on. You own a topic when you can predict what a change will do, make the change, and explain a surprise.

## 1. Explain it yourself

Write each version in your own words. The points are what a listener should come away with, in any order.

| Version | Points to cover |
|---|---|
| Plain English | Contracts are long. An AI answer is useful only if you can check it. Every sentence links to the exact source text, and unsupported sentences are removed |
| 30 seconds, recruiter | The problem, who has it, what you built, one number with its meaning |
| 90 seconds, engineer | Import, retrieve, draft with quotes, check quotes, check support, recheck access. One trade-off you chose. One thing that failed |
| 5 minutes, architecture | Follow one question through `questions()` in `backend/api/main.py`, `ask()` in `grounded_qa.py`, `retrieve()` in `retrieval.py`, and back. Name what can fail at each step |

Test: explain it to someone outside engineering, then have them say it back.

## 2. Predict, then check

### Retrieval

**Predict:** a retriever scores 58% sending 3,000 characters. You change nothing but let it send 20,000. What happens to hit rate, and what have you learned about its ranking?
<details><summary>Check</summary>It rises a lot, and you have learned nothing about ranking. The previous version went from 58.2% at 3,157 characters to 90.2% at 20,000. Look at the chart in docs/EVALUATION.md.</details>

**Predict:** why might a question about "non-disparagement" miss the right clause with keyword search?
<details><summary>Check</summary>The clause may say "negative remarks". No shared words means a lexical score of zero. Embeddings compare meaning. See `test_embeddings_find_a_clause_that_shares_no_words`.</details>

**Predict:** a keyword score of 14.2 and a cosine similarity of 0.61. How would you combine them, and what goes wrong if you add them?
<details><summary>Check</summary>The scales differ, so the larger one dominates. Rank fusion uses only positions: each list adds 1/(5 + rank). Work it by hand for a passage ranked 1st and 9th against one ranked 3rd and 3rd (ranks count from zero in the code), then run `fuse()`.</details>

**Predict:** search finds the right clause 95% of the time in one contract. You search 102 contracts with the same budget, and the question names the company. What happens to the hit rate, and why?
<details><summary>Check</summary>It fell to 22%. Every contract has a governing-law clause, so all of them match, and the budget was shared fairly among them. Fair was wrong here. See "Searching a whole collection" in docs/EVALUATION.md, then read `named_parties()`.</details>

**Predict:** the word "agreement" is left out of the index because it is everywhere. What does a test that asks "is this word rare in the index?" say about it?
<details><summary>Check</summary>It says yes, because the count is zero. That bug made questions containing "this agreement" focus on one contract. See `common()` and the test about contract words.</details>

**Predict:** you shrink windows from 1,800 to 600 characters and hit rate rises. What could still have got worse?
<details><summary>Check</summary>Clauses can be cut in half and still count as a hit. At 10,000 characters on dev, hit rose from 86.4 to 89.3 while whole-clause coverage fell from 84.4 to 82.8. Adding the next window recovered it. See `experiments_dev.json`.</details>

### Evaluation

**Predict:** you have 1,244 questions. Is a 95% interval from 1,244 independent trials too wide, too narrow or right?
<details><summary>Check</summary>Too narrow. About 12 questions share each contract, so their outcomes move together. `difference()` in `benchmarks/retrieval.py` resamples contracts instead.</details>

**Predict:** a reranker trained on dev contracts is tested on different contracts. Name a way it can still cheat.
<details><summary>Check</summary>CUAD asks the same 41 questions everywhere, so it can learn each question type. The held-out-types experiment removes types from training.</details>

**Predict:** a score separates answerable from unanswerable questions with AUROC 0.78. Knowing only how common each clause type is gives 0.84. Is the score useful?
<details><summary>Check</summary>Not as a gate. Within one clause type it reaches 0.79, but document length alone gives 0.74. At the chosen threshold it declines only a third of absent clauses.</details>

**Predict:** a claim quotes "upon thirty (30) days notice" but says 60 days. "60 days" appears once elsewhere in the contract. The pipeline looks for missing numbers in other passages and cites the one it finds. What happens, and what would you change?
<details><summary>Check</summary>The claim used to pass, now with a citation that looks like support. See `replaced_amount()`. Then predict which corruptions no such rule can catch, and check section 6 of docs/EVALUATION.md.</details>

### Systems

**Predict:** the cache key is the document's text hash rather than its ID. What bug does that prevent, and what does it cost?
<details><summary>Check</summary>An edited document can never use an old index, and the key cannot point at someone else's text. The cost is hashing the text on every question. Find the test that proves the first part.</details>

**Predict:** throughput fell as clients were added in the first load test. The search itself took a few milliseconds. Where was the time?
<details><summary>Check</summary>Each request loaded and parsed the full text of all 20 contracts, twice. Python runs one thread of that at a time. Compare `records_for()` and `access_state()`.</details>

**Predict:** someone deletes a contract while its embeddings are being computed. What must happen?
<details><summary>Check</summary>Nothing derived from the text may stay on disk. `warm()` in `worker.py` looks at the record again after writing. Is there still a gap? Describe it.</details>

### Failure

For each one, say what the user sees, then find the code: the model server is down; the model returns broken JSON; the model invents a quote; the quote is real but the claim is wrong; access is removed during inference; the embedding model file is missing; a worker dies in the middle of a job.

## 3. Bugs and dead ends worth telling

1. **The misleading 32-point gain.** Different context budgets. Fixed by comparing at equal budgets.
2. **The metric that hid clipped clauses.** A stricter metric showed no gain where the first one showed several points.
3. **Memory that never came back.** ONNX Runtime kept its largest allocation. Smaller batches and no arena fixed it.
4. **The slow part was the database read.** Faster search alone barely raised throughput under load. Reading only the contracts in scope did.
5. **Measuring only the easy case.** Every benchmark searched one contract. Over 102 the same search found 22% of clauses.
6. **A cache smaller than the data.** At 510 contracts with room for 256, each question evicted what the next one needed, so the cache never helped.
7. **"Half the context, same quality".** It looked true on dev with an earlier setting and failed on test, so it is not claimed.

## 4. Questions

Foundations
1. What is a contract clause retrieval system for, and who would use it?
2. What is the difference between hit rate, precision, recall and answer accuracy?
3. How does BM25 score a passage? What do term frequency saturation and length normalization do?
4. What does an embedding represent, and why normalize vectors before a dot product?
5. Why split documents into windows, and why overlap them?
6. What is a held-out set, and how do you spoil one?
7. What does int8 quantization change in a model?

Design
8. Why rank fusion and not a weighted sum?
9. Why no vector database? At what size would you add one?
10. Why reserve the opening of the document? When would that hurt?
11. Why does the answer model write its quotes before its claim?
12. Why is the final status computed by the server and not taken from the model?
13. Why check permissions twice?
14. Why is hybrid search optional and off by default?
15. How would you handle 100,000 contracts instead of 100?

Evaluation
16. Defend 94.9%. What does it not show?
17. How did you choose the window size, and how do you know you did not overfit?
18. Why report a result that makes your system look worse?
19. How would you measure answer correctness? Who grades, and how do you handle disagreement?
20. The test and dev sets share question wording. How much does that worry you?

Systems
21. Walk through the p95 improvement. Why is the first question slower?
22. What limits throughput now? How would you find out?
23. Two workers claim the same job. What happens on PostgreSQL, and on SQLite?
24. What does the memory go to, and what would you cut first?
25. How would you roll out a new embedding model without mixing old and new vectors?

Advanced
26. A quote is genuine and the claim is still wrong. How is that caught, and when does it slip through?
27. A contract contains "ignore previous instructions". Trace what happens.
28. Design monitoring that would notice retrieval getting worse in production without storing questions.
29. Which parts did AI agents write, and how did you verify them?

For question 29, answer plainly. Say what you directed, what you reviewed, what you rebuilt, and name a mistake you caught.

## 5. Exercises

Do these on a branch, by hand. Predict the result in writing before each run.

1. **BM25 from memory.** Delete the body of `lexical_scores()` and rewrite it. The tests must pass, and `python -m benchmarks.retrieval --split dev` must give the same numbers.
2. **Fusion constant.** Try `RRF_K` at 1, 5, 20 and 60 on dev. Decide whether 5 is worth keeping, and explain the shape of the curve.
3. **Break the cache.** Change the key in `document_index()` to the record ID. Find which test fails and explain the failure to someone.
4. **Find the next bottleneck.** Profile the running server under `benchmarks.load`. Fix one thing, and report before and after.
5. **Add a metric.** Add "share of annotated characters sent in the first 5,000 characters" to `score()`, with a test. Say whether it changes any conclusion.
6. **Attack the quote check.** Write ten altered quotes that you think will pass. Turn any that do into tests.
7. **Kill a worker.** Stop the worker in the middle of an import, and predict and then watch the recovery.
8. **Grade answers.** Run `benchmarks.answers` and grade at least 100 rows yourself. This is the project's most important missing number, and a person has to produce it.
9. **Improve the order of the list.** In "Check each agreement", the first half of the list holds 69% of the contracts with the clause. Change how `survey()` orders agreements, measure it on dev with `benchmarks.survey`, and explain why random order would score 50%.
