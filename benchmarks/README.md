# Benchmarks

Every number in README.md, CLAIMS.md and RESUME_BULLETS.md comes from a file in `results/`. Each file records the exact command, git commit, machine, Python and package versions.

## Rerun

```sh
pip install -r requirements-dev.txt -r requirements-bench.txt
git clone --depth 1 https://github.com/TheAtticusProject/cuad.git .local/cuad && unzip -o .local/cuad/data.zip -d .local/cuad/data
python scripts/fetch_embedding_model.py
git worktree add .local/baseline 334ee4f
C="--cuad .local/cuad/data"; M="--models .local/models/all-MiniLM-L6-v2"
for s in dev test; do for v in int8 fp32; do python -m eval.passages $C $M --split $s --variant $v; done; done   # caches vectors, about 20 minutes on 4 cores
```

| Result | Command | What it measures |
|---|---|---|
| `experiments_dev.json` | `python -m benchmarks.experiments $C` | Window size, window expansion and trained rerankers, dev contracts only |
| `retrieval_dev.json` | `python -m benchmarks.retrieval $C --split dev` | Retrieval at four budgets, contracts used for choosing settings |
| `retrieval_test.json` | `python -m benchmarks.retrieval $C --split test` | The same on the 102 held-out contracts |
| `retrieval_test_fp32.json` | add `--variant fp32` | The same with the unquantized embedding model |
| `latency.json` | `python -m benchmarks.latency $C $M --trials 3` | One question at a time, each system alone in its own process |
| `collection_dev.json` | `python -m benchmarks.collection $C $M --split dev --sample 1 --sizes 1 10 25 102 408 --name collection_dev` | One question over many contracts, naming a party. Used for choosing settings |
| `collection_test.json`, `collection_test_short.json` | `python -m benchmarks.collection $C $M --split test --name collection_test`, then with `--short` and `--name collection_test_short` | The same on held-out contracts, with the full name or its first word only |
| `collection_test_510.json` | `python -m benchmarks.collection $C $M --split test --extra dev --sample 2 --sizes 510 --name collection_test_510` | Held-out questions, with the dev contracts added as contracts to search |
| `survey_dev.json`, `survey_test.json` | `python -m benchmarks.survey $C $M --split dev` or `test` | Questions that name nobody, over 102 contracts, with the closest passages of each. Systems do not share a budget, and the total text is reported |
| `collection_latency.json` | `python -m benchmarks.collection_latency $C $M --questions 41` | Time per question and index memory at 10, 102 and 510 contracts |
| `load.json` | `python -m benchmarks.load $C $M --baseline .local/baseline` | The running HTTP app at 1, 4 and 16 clients |
| `unsupported_dev.json`, `unsupported_test.json` | `python -m benchmarks.unsupported $C --split dev` or `test` | How often corrupted claims, and true ones, are stopped by the checks that need no model |
| `unsupported_model_claims.json` | add `--model-claims answers_hybrid.jsonl` (the log that `benchmarks.answers` writes) | Whether the newer checks stop claims a real model wrote |
| `abstention.json` | `python -m benchmarks.abstention $C` | Whether retrieval scores reveal that a clause is absent |
| `answers_*.json`, `answer_correctness_*.json` | `python -m benchmarks.answers run`, then `grade` | End-to-end answers with a local model, graded by a person. The run is done, **grading is not**. The home folder in the recorded command was shortened to `~` |

`eval/results/` holds the earlier stages (quote check, redaction, extraction and the original retrieval run), produced by `eval/cuad_eval.py`.

## Regression check

CI runs `python -m benchmarks.regression $C $M` on every push, in about a minute. It is an alarm, not a result to quote.

- **Sample:** 565 answerable questions on 40 contracts drawn once, with a fixed seed, from the dev split. The test split is never read.
- **Quality:** hit and whole-clause rates of keyword and hybrid search at 3,157 and 20,000 characters. Any drop of more than 1 point from `results/regression_baseline.json` fails.
- **Speed:** p95 on repeat questions at 20,000 characters, as a share of the frozen retriever timed in the same process. The limits are 0.15 for keyword and 0.4 for hybrid search, two to three times what was measured, so it catches a lost cache but not a 20% slowdown.
- **Does it work?** Five deliberate breakages were tried and all five failed the check: no window expansion, no reserved opening, embeddings silently off, no stemming, and a broken index cache. Expansion and stemming were caught by the whole-clause rate only.
- **After an intended change:** run the full benchmarks first, then add `--update` and commit the new baseline with the change that explains it.

## Definitions

- **Context budget**: the maximum number of contract characters a system may send to the model for one question. Hit rates are comparable only at the same budget.
- **Hit**: at least one sent passage overlaps a lawyer-annotated span by at least one character. This is the generous metric.
- **Whole clause**: at least one annotated span is completely inside the sent text. This is the stricter metric, and it is the one that caught small windows clipping clauses.
- **All spans**: every annotated span is touched.
- **Character precision**: share of the sent characters that lie inside an annotated span. It is low by construction, because the budget is far larger than a clause.
- **MRR, hit@k, precision@k, recall@k**: computed on the ranking of 600-character windows alone, before the reserved opening and the budget are applied.
- **Interval**: 95%, from resampling whole contracts 2,000 times, because questions about one contract are not independent.

## Limits

- CUAD asks the same 41 questions of every contract, in dev and in test. The test contracts are held out, but the question wording is not. The product's synonym list and window settings may be better suited to these 41 questions than to free-form ones.
- The original author had already looked at test results while developing the frozen version. The new settings were chosen on dev and committed (ed0744f) before the test split was measured.
- 7 of the 102 test contracts share more than 20% of their 8-word runs with a dev contract. Results without them are in `retrieval_test.json` and differ by at most about half a point.
- Timings come from one shared 4-core cloud machine. The load generator runs on the same machine as the server, so real throughput may differ.
- The collection benchmark names a party exactly as a lawyer annotated it, without the legal suffix. Misspelled names, nicknames and people are not tested. 5 of the 102 test contracts have no company-like party and are left out.
- The retriever reads company names with a pattern built around legal suffixes, and the benchmark picks its names with a similar one, so the two favor each other. A party without such a suffix is found less often.
- Nothing here measures whether an answer is correct, until the end-to-end answers are graded.
