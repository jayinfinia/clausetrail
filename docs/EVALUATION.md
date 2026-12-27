# Evaluation

Clausetrail answers questions about contracts by retrieving passages, asking a model for claims with exact quotes, checking every quote against the source, and running a second support check before anything is shown. This page measures each stage that can be measured without a model on **real contracts**, and gives the harness for the stage that needs one.

Sections 1 to 5 come from `eval/cuad_eval.py` and are stored in `eval/results/`. Sections 0 and 6 come from `benchmarks/`. The model-free quality numbers in both are deterministic. Timings and model answers vary.

## Dataset

[CUAD v1](https://www.atticusprojectai.org/cuad) (Hendrycks, Burns, Chen and Ball, *CUAD: An Expert-Annotated NLP Dataset for Legal Contract Review*, NeurIPS 2021) has 510 commercial contracts from public SEC filings, annotated by lawyers for 41 clause categories such as governing law, change of control and non-compete. It is licensed CC BY 4.0. The contracts are not redistributed in this repository; the commands below download them.

| Split | Contracts | Used for |
|---|---|---|
| **test** (official CUAD test split) | 102 | Every number reported on this page |
| **dev** (the other 408) | 408 | Choosing retrieval settings. Test was run once per setting choice, after the choice was made on dev |

The median test contract is about 25,700 characters, longer than the 20,000-character context budget, so retrieval decides what the model can see.

```sh
git clone --depth 1 https://github.com/TheAtticusProject/cuad.git .local/cuad
unzip -o .local/cuad/data.zip -d .local/cuad/data
python -m eval.cuad_eval all --cuad .local/cuad/data                       # test split, about 1 minute
python -m eval.cuad_eval retrieval --cuad .local/cuad/data --split dev     # tuning split
```

## Summary (CUAD test split)

| Stage | What is measured | Result |
|---|---|---|
| Retrieval | Questions where the lawyer-annotated clause reaches the model, 20,000-character budget | **94.9%** hybrid, 92.9% keyword only, 90.2% previous version |
| Quote check | Fabricated or altered quotes accepted | **0 of 6,461** |
| Quote check | Genuine quotes (verbatim or re-wrapped) rejected | **0 of 4,862** |
| Redaction (rules only) | Injected SSNs, tax IDs, card and account numbers, birth dates caught | **100%** (1,326 values, 13 layouts) |
| Redaction (rules only) | Flags on 4.8 million characters of clean contract text | 9 flags, all real bank, routing or tax numbers on manual review |
| Default extractor | Fields it proposes on real contracts | Abstains on 99.7% of fields, by design |
| End-to-end answers (qwen2.5:7b, 40 questions) | Answerable questions answered with a citation on the annotated clause | **60%** (12 of 20) |
| End-to-end answers (qwen2.5:7b, 40 questions) | Questions with no such clause where the system correctly declined | **85%** (17 of 20) |

## 0. Current retriever (December 2026)

Section 1 below describes the previous retriever, now frozen in `benchmarks/frozen/`. This section measures the current one against it. Every system gets the same context budget. Results: `benchmarks/results/`. Definitions, commands and limits: [benchmarks/README.md](../benchmarks/README.md).

![Hit rate by context budget](img/hit_rate_by_budget.svg)

| Budget (characters) | Metric | Previous | Keyword only | Hybrid | Hybrid minus previous (95% interval) |
|---|---|---|---|---|---|
| 3,157 | Hit | 58.2% | 71.2% | **75.9%** | +17.7 (14.0 to 21.5) |
| 3,157 | Whole clause | 54.8% | 65.6% | **70.2%** | +15.4 (11.7 to 19.0) |
| 5,000 | Hit | 73.7% | 78.3% | **82.4%** | +8.7 (6.8 to 10.6) |
| 5,000 | Whole clause | 70.8% | 74.4% | **77.5%** | +6.7 (4.8 to 8.6) |
| 10,000 | Hit | 83.7% | 86.4% | **89.4%** | +5.7 (4.2 to 7.2) |
| 10,000 | Whole clause | 80.9% | 82.2% | **85.5%** | +4.7 (2.8 to 6.5) |
| 20,000 | Hit | 90.2% | 92.9% | **94.9%** | +4.7 (3.1 to 6.7) |
| 20,000 | Whole clause | 87.7% | 89.5% | **90.9%** | +3.2 (1.5 to 5.1) |

102 held-out contracts, 1,244 questions. Intervals resample whole contracts.

**What the earlier 58.2% to 90.2% meant.** The two configurations sent different amounts of text, a median of 3,157 and about 19,600 characters. Capped at 3,157 characters, the 90.2% configuration scores 58.2%, and the original three-passage one scores 48.5%. Most of that gain was unused budget being used.

**What changed.**

1. Passages are ranked as 600-character windows instead of 1,800, so a small budget holds more candidates.
2. A match brings the window after it, and touching windows are merged before sending. On dev, small windows alone raised hit rate but cut clauses in half. The whole-clause metric showed this.
3. Keyword and embedding rankings are combined by reciprocal rank fusion, 1/(5 + rank). The model is all-MiniLM-L6-v2 on the CPU.
4. Each document's index and vectors are cached by a hash of its text.

**What was tried and not shipped.**

- *Trained rerankers.* Logistic regression and boosted trees on twelve features, five folds by contract, dev only. Boosted trees were 0.5 to 0.8 points behind rank fusion on hit rate and 1.2 to 2.0 ahead on whole clauses, before window expansion. On clause types missing from training, their hit rate was 0.3 to 2.6 points below fusion. Not worth a trained component.
- *Abstaining from retrieval scores.* A model fitted on dev separates present from absent clauses with a test AUROC of 0.79 within a clause type, but document length alone gives 0.74. Keeping 94.3% of answerable questions would decline only 32.5% of the others. Abstention stays with the claim checks.
- *Half the context.* Hybrid at 10,000 characters is 0.9 points below the previous version at 20,000 on hits (-2.7 to 1.0) and 2.3 below on whole clauses (-4.2 to -0.3). This is not equal quality at half the cost.

**Still weak at 20,000 characters:** Volume Restriction (70.6%, no change), No-Solicit Of Customers (71.4%, only 7 questions), Warranty Duration (80.0%, no change), Exclusivity (81.8%), IP Ownership Assignment (82.6%).

**Speed and memory** (4-core cloud Xeon at 2.1 GHz, three trials of 4,182 questions):

| System | First question p95 | Repeat question p50 / p95 / p99 | Memory added |
|---|---|---|---|
| Previous | 23.0 ms | 3.7 / 24.2 / 42.6 ms | 5 MB |
| Keyword only | 15.8 ms | 0.4 / 1.7 / 2.5 ms | 56 MB |
| Hybrid, int8 | 25.8 ms | 3.7 / 8.7 / 14.4 ms | 214 MB |
| Hybrid, fp32 | 30.1 ms | 4.8 / 10.7 / 19.0 ms | 301 MB |

The previous version had no cache, so its two columns are alike. int8 and fp32 reach the same hit rate at 20,000 characters (94.9%). int8 embeds a median contract in 0.31 s against 0.58 s. This happens at import.

**Load** (evidence search over HTTP, 20 contracts, one server process, SQLite, client on the same machine):

| Clients | Previous | Keyword only | Hybrid |
|---|---|---|---|
| 1 | 45 req/s, p95 52 ms | 170 req/s, p95 10 ms | 123 req/s, p95 15 ms |
| 4 | 37 req/s, p95 170 ms | 120 req/s, p95 46 ms | 130 req/s, p95 53 ms |
| 16 | 27 req/s, p95 801 ms | 89 req/s, p95 222 ms | 101 req/s, p95 263 ms |

Part of this gain is not search: the question endpoint used to parse every accessible contract twice per request. No answer model runs in these tests.

**Searching a whole collection.** Everything above gives the retriever the right contract. People often ask across all of them: *"What does the contract with Antares Pharma say about governing law?"* Here the retriever gets every contract and one 20,000-character budget. 1,213 questions about 97 held-out contracts:

| Contracts searched | Before, hybrid | Keyword only | Hybrid | Hybrid minus before (95% interval) | Hybrid, first word of the name only (before) |
|---|---|---|---|---|---|
| 1 | 95.4% | 93.7% | 95.1% | -0.2 (-0.6 to 0) | 95.6% (95.9%) |
| 10 | 57.9% | 89.9% | **92.4%** | +34.5 (30.2 to 39.0) | 85.8% (62.7%) |
| 25 | 38.9% | 88.7% | **90.8%** | +51.9 (47.2 to 56.5) | 84.3% (48.7%) |
| 102 | 22.2% | 87.1% | **88.5%** | +66.4 (61.2 to 71.7) | 79.5% (30.4%) |
| 510 (194 questions) | 16.5% | 85.1% | **87.1%** | +70.6 (63.9 to 77.8) | not run |

- *What was wrong.* The budget was shared among all contracts with a matching word. With 102 contracts it was spread over 37 of them, and 2.6% of the text came from the right one.
- *What changed.* Company names are read from each contract's opening when it is indexed. If the question names one, that contract gets 85% of the budget. The rest stays with the others, so comparisons still work. A company found in more than half of the contracts, such as your own, is ignored.
- *A bug found on dev.* The first version counted "agreement" as a rare word, so some questions that named nobody focused on one contract. Fixed before the final held-out run. An earlier held-out run with that bug was started and discarded, and nothing was chosen from it.
- *Hybrid against keyword only.* Once the right contract is found, embeddings add little: +1.4 points at 102 contracts (interval -0.1 to 2.9), which could be no gain.
- *A small ranking fix cost a little.* Windows that share no word with the question used to earn keyword rank points from their position alone. The fix came from a unit test, not from a benchmark, and moved held-out results by at most 0.3 points, mostly down. It stays because the old points were an accident of ordering, and undoing it on held-out numbers would be tuning on them. The timing table below was measured before this fix.
- *What did not improve.* Questions that name nobody ("which contracts have a non-compete?"). Over 102 contracts, 26.6% of the contracts holding the clause had it in the evidence, before and after. See the next part.

| Contracts searched | Before, hybrid p50 / p95 | Now, hybrid p50 / p95 | Index memory before / now |
|---|---|---|---|
| 10 | 9.5 / 12.1 ms | 8.3 / 10.5 ms | 6 / 4 MB |
| 102 | 112 / 126 ms | 85 / 120 ms | 57 / 31 MB |
| 510 | 6,972 / 8,171 ms | 418 / 613 ms | 307 / 161 MB |

The cache held 256 contracts, so above that every question rebuilt every index. It now holds 1,000, and the same cliff waits there. Vectors take a further 170 MB at 510 contracts. The first question after a restart takes 4.7 s at 510. These are times inside the retriever: loading 510 contracts from the database for a request is not included.

**Checking each contract.** For questions that name nobody, one budget is the wrong tool. On dev, even one 600-character window per contract, best contracts first, reached only 29% within 20,000 characters. The "Check each agreement" mode gives every contract its own three closest passages for a person to read, and calls no model. 41 questions over the 102 held-out contracts:

| What is shown | Contracts with the clause where it is shown | Whole clause | Text for all 102 contracts | p95 |
|---|---|---|---|---|
| Normal search, one 20,000-character budget | 26.6% | 23.3% | 20,000 characters | 112 ms |
| 1 passage per contract, hybrid | 39.5% | 34.8% | 65,000 | 84 ms |
| **3 passages per contract, hybrid (shipped)** | **55.9%** | 51.7% | 172,000 | 89 ms |
| 5 passages per contract, hybrid | 62.3% | 58.0% | 274,000 | 99 ms |
| 3 passages per contract, keyword only | 51.4% | 48.0% | 175,000 | 55 ms |
| Start of each contract, as much text as the shipped mode | 24.3% | 23.0% | 170,000 | |

These rows do not share a budget, so the gain over normal search (+29.3 points, 26.0 to 32.7) is mostly the price of more text. The fair comparison is the last row, the same amount of text without ranking: +31.7 points (27.6 to 35.2). The order of the list is weak: its first half holds 69.4% of the contracts with the clause. Three passages were chosen on dev as a compromise between finding more and reading less.

**End to end with a local model** (qwen2.5:7b through Ollama, hybrid search, 20,000-character budget, 100 seeded questions from the held-out contracts, Apple M4 Pro, no errors; `benchmarks/results/answers_hybrid.json`):

| Outcome | Count | 95% interval |
|---|---|---|
| Clause present: gave an answer | 36 of 50 (72%) | 58.3 to 82.5 |
| Clause present: gave an answer citing the annotated clause | 26 of 50 (52%) | 38.5 to 65.2 |
| Clause absent: declined | 44 of 50 (88%) | 76.2 to 94.4 |

Declined includes replies that only show quotes (5 of the 44). The model drafted 151 claims and the checks dropped 98: 68 off question, 15 with a quote not found, 12 unsupported, 3 with a number missing from the evidence. Time per question was 35.4 s at the median, 67.7 s at p95.

This run does not show that hybrid search improves answers. The previous retriever was not run on these questions, and the older 40-question run used a different sample.

**Not measured:** answer correctness. The answers are waiting for a person to grade them, then `python -m benchmarks.answers grade --retriever hybrid` computes the result.

## 1. Retrieval (previous version)

**Question.** For each CUAD question with at least one annotated answer, the question is phrased as *"What does the contract say about governing law? Which state/country's law governs the interpretation of the contract?"* (category name plus CUAD's own description). The contract is split exactly like the app's text importer, one block per line. (Since the import hardening change the app also splits lines over 2,000 characters into sentence-aligned parts; the evaluation replica does not, and the figures here were not re-measured with that split. Retrieval already reads blocks in 1,800-character windows, so the effect is limited to window boundaries on very long lines.)

**Metric.** A question is a *hit* when at least one passage sent to the model overlaps a lawyer-annotated answer span. *All spans* requires every annotated span to be covered. Baselines get exactly the same number of characters Clausetrail used for that question.

| System | Hit rate | All spans | Span recall | Median context sent |
|---|---|---|---|---|
| **Clausetrail (current)** | **90.2%** | **79.0%** | **79.6%** | 19,638 chars, 34 passages |
| Clausetrail before tuning | 58.2% | 45.2% | 42.0% | 3,157 chars, 3 passages |
| Same budget, first passages of the document | 55.2% | 50.2% | 49.1% | same as current |
| Same budget, random passages | 50.4% | 39.0% | 39.2% | same as current |

**What changed, and why.** The first run showed two problems, and a live test with Claude later showed a third:

1. **Unused budget.** Retrieval capped every document at 3 passages so that one repetitive agreement could not crowd out the others in a large collection. With a single contract in scope that cap left 85% of the budget empty. The cap now spreads the passage limit over the documents that matched: still 3 per document for large collections, more when few documents are in scope.
2. **Front matter.** Titles, parties and dates sit at the top of a contract and rarely share words with the question. The opening 1,500 characters of each matched document are now reserved when few documents are in scope.

3. **Word forms and repeat parties.** "expires" did not match "expire", and a party with several agreements (an MTA, its amendment and a renewal) stopped counting as a name, so a question naming it was not narrowed to its documents. Retrieval now applies light, consistent suffix stripping to questions and passages, and a party name counts as distinctive when it appears in up to a quarter of the collection. Measured the same way (dev first): dev 90.0% to 90.5%, test 89.5% to 90.2%. The before-tuning baselines moved too, because stemming applies to every configuration.

Ablation on the same test questions, with settings chosen on dev first:

| Setting | Dev hit rate | Test hit rate |
|---|---|---|
| Before tuning (3 per document, no opening) | 58.9% | 58.2% |
| Spread cap, no reserved opening | 82.7% | 82.6% |
| Spread cap, 3,000-character opening | 89.0% | 85.8% |
| **Spread cap, 1,500-character opening (shipped)** | **90.5%** | **90.2%** |

Dev and test agree within a point, so the choice was not fitted to the test set.

**Where it is still weak.** Hit rate by CUAD category (test, worst first):

| Category | Questions | Current | Before | First passages | Random |
|---|---|---|---|---|---|
| No-Solicit Of Customers | 7 | 57.1 | 57.1 | 57.1 | 28.6 |
| Non-Disparagement | 7 | 57.1 | 57.1 | 14.3 | 28.6 |
| Revenue/Profit Sharing | 35 | 60.0 | 20.0 | 51.4 | 48.6 |
| Affiliate License-Licensor | 6 | 66.7 | 16.7 | 33.3 | 50.0 |
| Unlimited/All-You-Can-Eat-License | 3 | 66.7 | 33.3 | 66.7 | 66.7 |
| Competitive Restriction Exception | 16 | 68.8 | 31.2 | 50.0 | 18.8 |
| Volume Restriction | 17 | 70.6 | 17.6 | 58.8 | 47.1 |
| Joint Ip Ownership | 7 | 71.4 | 42.9 | 0.0 | 28.6 |
| Ip Ownership Assignment | 23 | 73.9 | 39.1 | 39.1 | 56.5 |
| Governing Law | 83 | 97.6 | 90.4 | 25.3 | 44.6 |
| Parties | 102 | 100.0 | 28.4 | 100.0 | 63.7 |
| Anti-Assignment | 72 | 100.0 | 90.3 | 31.9 | 54.2 |

The full table for all 41 categories is in `eval/results/retrieval.json`. The weak categories are the ones where the contract uses different words from the question ("shall not make any statement that disparages" vs "non-disparagement"; "royalty" vs "revenue sharing"). Lexical retrieval with a small synonym list cannot close that gap. Section 0 adds a local embedding model for this reason.

## 2. Quote check

Every claim a model makes must carry a quote that occurs in the cited passage. Each lawyer-annotated answer span (12+ characters) was offered to the check as if a model had cited it, then altered in the ways models typically misquote.

| Variant | Cases | Should | Accepted |
|---|---|---|---|
| Verbatim | 2,432 | accept | 100% |
| Re-wrapped line breaks | 2,430 | accept | 100% |
| One digit changed | 967 | reject | 0% |
| "not" inserted after shall/will/may/must | 1,236 | reject | 0% |
| One word dropped | 1,833 | reject | 0% |
| A real clause of the same category from a different contract | 2,425 | reject | 0% |

Two borrowed clauses were skipped because the identical boilerplate really does appear in the target contract, where accepting it would be correct.

**Typography tolerance (November 2026).** The matcher now also accepts quote and dash glyph differences, soft hyphens, zero-width characters, words hyphenated across a line break, and "..." elisions (cited as the full original span). Rerunning this stage gives identical numbers to the table above: all genuine and re-wrapped quotes accepted, and 0 of the 6,461 altered or borrowed quotes accepted. An ad-hoc run on the same spans (not part of `eval/cuad_eval.py`) accepted 714 of 714 spans with straight quotes converted to curly ones, which exact matching rejected, and 1,631 of 1,826 spans of 12+ words shortened to their first four and last four words around "..." (the rest elide more than 600 characters, the limit); every accepted elision was cited as the full original span.

**Limit.** This check is exact matching, so these results show that it is implemented correctly on long, messy real text, not that answers are right. A model can quote a real sentence and still misread it. That is what the separate support-check call is for, and it can only be measured with a model (section 5).

## 3. Redaction (standard policy, rules only)

**Recall on injected values.** Fictional SSNs, EINs, card numbers (Luhn-valid), bank account numbers and dates of birth were inserted into each of the 102 real contracts at a random sentence boundary, in 13 layouts: labeled, unlabeled, label on the previous line, no dashes, spaced card digits, long-form dates and phrases such as "born on March 4, 1985". A value counts as caught only if one redaction span covers all of it.

Result: **1,326 of 1,326 caught**, with no oversized spans. The first run caught 92.3%: the "born on ..." phrasing was missed in every case. The rule was extended and a regression test added (`tests/test_redaction.py`). Because the layouts were written by the same person as the rules, treat this as a regression suite rather than proof of real-world recall; the optional local Llama detector exists for layouts the rules do not anticipate.

**Flags on clean text.** On the unmodified contracts (4.8 million characters), the standard policy raised 9 flags: 7 bank account or ABA routing numbers in payment and escrow clauses, and 2 company EINs on signature blocks. All 9 are values the policy is meant to remove. Names, dates, dollar amounts and addresses were left intact.

## 4. Default extractor

Without a model, the importer only reads explicit `Label: value` lines. On the 102 test contracts it proposed 3 values out of 1,122 field slots (99.7% abstention), all effective dates, and marked all 3 *ambiguous* rather than guessing (two of the three evidence lines matched CUAD's annotation). That is the intended behavior: on real contracts the deterministic path stays silent instead of inventing values, and model-assisted tagging with quote grounding (`backend/tagging.py`) fills the fields as proposals for a reviewer.

## 5. End-to-end answers (local model)

The harness samples answerable and unanswerable CUAD test questions in equal numbers and runs the full pipeline: retrieval, structured synthesis, quote check, support check. First run: **qwen2.5:7b** (4.7 GB, 4-bit) through Ollama on an Apple Silicon MacBook Pro, 40 questions, seed 20261113, no errors.

| Metric | Result | 95% interval (Wilson) |
|---|---|---|
| Answerable questions answered (20) | 70% (14) | 48 to 85% |
| Answerable questions answered with a citation on the lawyer-annotated clause | 60% (12) | 39 to 78% |
| Questions with no such clause where the system declined (20) | 85% (17) | 64 to 95% |
| Citations that land on the annotated clause | 60% | |
| Median time per question | 37.5 s (laptop CPU/GPU) | |

**Reading it.**

- **Declining is the strong side.** On 17 of 20 questions where CUAD says the contract has no such clause, the system said so rather than inventing one. The 3 that answered need manual review: a supported claim about a related clause (for example a general termination right when asked about termination for convenience) is counted here as a failure.
- **Recall is the weak side.** 6 of 20 answerable questions ended as "insufficient evidence". Since retrieval reaches the annotated clause about 90% of the time (section 1), most of that loss happens after retrieval: the 7B model either did not propose a claim or its claim failed the quote or support check. That trade is deliberate (an abstention is safer than an unsupported answer), but it is the main thing to improve.
- **Citation precision is a lower bound.** CUAD annotates the most relevant span; a correct citation of a related clause elsewhere counts as a miss.
- **A harness artifact in this run.** CUAD's question descriptions capitalize clause names ("Non-Compete, Exclusivity"), and the app's unknown-party check read them as a company name and declined before retrieval. That affected 2 of these 40 questions (one answerable scored as a miss, one unanswerable scored as a correct abstention). The harness now lower-cases the descriptions, and the product check was fixed separately; the next run measures without it.
- **Small sample.** 40 questions gives wide intervals (shown above). A 200-question run takes about 4 hours on the same laptop (this run averaged about 75 seconds per question including model loading) and is the next measurement.

Next experiments, each measured the same way: a larger local model, splitting the support check from claim drafting across two different models so their errors are less correlated, and rerunning with hybrid retrieval (section 0).

```sh
ollama pull qwen2.5:7b
QA_MODEL=qwen2.5:7b python -m eval.cuad_eval live --cuad .local/cuad/data --limit 200
```

To reproduce or extend it, the harness reports:

- **Answered rate** on questions with an annotated answer, and the share answered with at least one citation on the annotated span.
- **Correct abstention rate** on questions CUAD marks as having no answer in the contract.
- **Citation precision** against the annotated spans (a lower bound, since a correct citation of a related clause elsewhere counts as a miss).
- Errors and median seconds per question.

The fictional-clause evaluator (`python -m scripts.evaluate_qa --live`) complements it with hand-written cases for consent, survival, renewal, conflicting dates and support-check probes that should be rejected.

## 6. Misstated claims, without a model (December 2026)

**Question.** If a model drafts a wrong claim, how often is it stopped before anything has to judge meaning? Three checks need no model: every quote must be in the source, every amount and date in the claim must be in the cited text, and names in the claim must be in the document. "Off question" is a verdict of the model's support check, so it is not one of them. The only deterministic question check is for a party that no selected agreement mentions.

**Method.** For each answered CUAD question, one annotated clause of 20 to 600 characters that was among the retrieved passages (keyword search, 20,000-character budget) becomes a true claim with a true quote. It is then corrupted in one known way and sent through the real `ask()` code. A stand-in plays the model: it drafts exactly that claim and approves everything it is asked. So a claim counts as stopped only when a deterministic check stopped it. "Before" is commit e6938db. The new rules were written against the 408 dev contracts and committed (85dc361) before the one run on the 102 held-out contracts below.

| Corruption, held-out contracts | Cases | Stopped before | Stopped now (95% interval) |
|---|---|---|---|
| Quote: one digit changed | 351 | 100% | 100% |
| Quote: "not" inserted | 493 | 100% | 100% |
| Quote: one word dropped | 774 | 100% | 100% |
| Quote: same kind of clause from another contract | 958 | 100% | 100% |
| Period, percentage or dollar amount changed | 149 | 61.7% | 89.9% (84 to 95.5) |
| Amount replaced by another one from the same contract | 114 | 48.2% | 85.1% (78.2 to 91.7) |
| Amount written only in words changed | 14 | 0% | 100% |
| Days, months or years swapped | 142 | 0% | 95.1% (89.9 to 99.3) |
| Dollar amount off by a factor of 1,000 | 7 | 0% | 100% |
| Year of a date changed | 30 | 93.3% | 96.7% (88.5 to 100) |
| Month of a date changed | 30 | 30% | 90% (78.9 to 100) |
| Invented fee added | 960 | 97.7% | 99.1% (97.8 to 100) |
| Party replaced by an invented company | 109 | 0% | 100% |
| State replaced by another state | 54 | 0% | 92.6% (85.5 to 98.1) |
| **"not" added to the claim** | 493 | 0% | 0% |
| **"not" removed from the claim** | 99 | 0% | 0% |
| **"shall" turned into "may"** | 385 | 0% | 0% |
| **Exception or condition dropped** | 173 | 0% | 0% |
| **Exclusive and non-exclusive swapped** | 92 | 0% | 0% |
| **Party roles swapped (licensor for licensee)** | 72 | 0% | 0% |
| **True claim that answers a different question** | 643 | 0% | 0% |

A question that names an invented party was declined before retrieval in 958 of 960 cases, before and now.

**What slips through.** The seven rows in bold are never stopped. The quote is real, every number and name in the claim is real, and only the meaning is wrong. These depend entirely on the model's support check, which this test does not measure. Of the amount errors that remain, some come from clauses that state both amounts, and some from values found in another passage, where the pipeline adds that passage as a citation.

**False alarms.** The same clauses, reworded without changing the facts:

| True claim | Cases | Stopped before | Stopped now (95% interval) |
|---|---|---|---|
| Clause as written | 960 | 0% | 0% |
| "thirty (30) days" as "30 days" | 115 | 0% | 0% |
| "30 days" as "thirty days" | 125 | 0% | 0% |
| "March 2, 2026" as 2026-03-02 | 30 | 0% | 0% |
| "$5,000,000" as "$5 million" or "$5000000" | 5 | 60% | 0% |
| "10%" as "10 percent" | 14 | 0% | 0% |
| "twelve months" as "1 year" | 74 | 73% | 0% |
| "shall" as "must", "shall not" as "may not" | 378 | 0% | 0% |
| Only the first half of the clause quoted | 720 | 0% | 0% |
| Second half claimed, first half quoted | 720 | 0% | 3.3% (1.8 to 5) |

The last row is the cost of the new rule. Those claims are true, but their own quote does not say so and states a different amount.

On 53 claims that qwen2.5:7b wrote in the 100-question run and that had passed every earlier check, the new checks stopped none (at most 6.8% at 95% confidence). 18 of the 53 contain an amount or a date. Those claims have not been graded.

**What changed.**

1. Amounts are compared together with what they count. The old check looked for the digits anywhere in the cited passage, so "30 months" passed on "30 days" and "$5,000" on "$5,000,000".
2. Amounts written in words are checked, and equal amounts in other forms are accepted ("one year" for "twelve months").
3. A full date in the source supports only itself. Before, "April 2, 2026" passed on "March 2, 2026".
4. If a claim swaps an amount in its own quote for a different one, it is dropped. Before, the pipeline searched the other passages for the number and cited whichever one had it.
5. A capitalized name that the cited document never mentions drops the claim.

**Limits.**

- The corruptions are made by rules, one at a time, on clause text. Real model errors are messier and their mix is unknown, so there is no overall catch rate here, and none should be computed from this table.
- The same author wrote the corruptions and the new rules. Held-out contracts guard against fitting to particular contracts, not against missing a kind of error.
- Some rows are small: 7 dollar cases, 14 amounts in words and 30 dates. Read 0% and 100% as "none seen" and "all seen" in that many cases.
- 284 of 1,244 answered questions had no annotated clause of suitable length in the retrieved passages and are left out.
- A negation rule was not added. Contracts say "may not without consent" and answers say "needs consent", and there is no labelled set of real paraphrases to measure what such a rule would wrongly drop.
- Names in all capitals, and parties named elsewhere in the same contract, are not caught by the name check.

```sh
python -m benchmarks.unsupported --cuad .local/cuad/data --split test   # under a minute on 4 cores
```

## Reproducibility notes

- Random choices use a fixed seed (`20261113`).
- `tests/test_eval_harness.py` runs every model-free stage on a tiny fictional contract in CUAD's format, so the harness is tested in CI without downloading the dataset.
- Contract text never leaves the machine. Results files contain metrics and, for redaction review, short context snippets from the public filings.
