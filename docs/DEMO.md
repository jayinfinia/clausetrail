# Demo

Every screen here is what the running app rendered on 2026-12-24 from the fictional agreements in `demo/fixtures/`.

**[Walkthrough video](demo/walkthrough.mp4)** (80 seconds, no sound, captions in the picture)

## What it does not show

- **No written AI answer.** No model was connected, so wording questions list source passages. For a small agreement that is every passage in document order, not a ranked shortlist. Results with a real model are in [EVALUATION.md](EVALUATION.md).
- **No accuracy claim.** The fictional files use simple `Label: value` lines. On real contracts the default extractor leaves 99.7% of fields empty.
- **No scans or redaction.** All 18 files are plain text, and redaction was off.

## Screens

| Check a value against its source | Open a citation |
|---|---|
| ![Proposed expiration date beside line 6 of the file](img/demo/review.png) | ![The transfer clause highlighted in its source passage](img/demo/source.png) |

| Ask a date question | Overview |
|---|---|
| ![Two agreements expiring within 90 days, taken from the approved register](img/demo/register-answer.png) | ![Overview with deadlines from approved agreements](img/demo/overview.png) |

In the screenshots, four agreements were approved through the app's API beforehand, so the register has something to report.

## Transcript

1. Clausetrail reads agreements and ties each value it reads to its source passage. Everything here is fictional.
2. Import 18 example agreements. Each one is split into passages by a background worker.
3. Import finished (wait cut). Values read from a file are only proposals until a reviewer checks them.
4. Each proposed value points to its source. "Show" jumps to the exact line for the expiration date.
5. The reviewer confirms the agreement is executed and approves. Only now do its dates count.
6. Back in the queue, one agreement has a date that can be read two ways.
7. This file says "03/04/27". That could be March or April, so the field stays empty instead of guessing.
8. Date questions use the approved register, not a model. (Four more agreements were approved off camera.)
9. Now a question about wording, asked of one agreement.
10. No AI model is connected in this recording, so the app lists source passages and writes no answer.
11. A citation opens the passage in its source file: sharing needs the provider's prior written consent.
12. Ask about a party that is in none of the agreements, and it says so.
13. Access is enforced by the server. Alex can open the restricted Grove agreement.
14. Sam is a viewer without access to that collection. The same search finds nothing.
15. Every import, approval and edit is logged with who made it and when.

## Record it again

Needs Node 22, ffmpeg and the Python packages from the README.

```sh
npm install --no-save playwright && npx playwright install chromium
PYTHON=.venv/bin/python node scripts/record_demo.cjs    # add --screenshots or --video for one of them
```

The script starts its own copy of the app with an empty temporary database and every model setting blank, so it does not touch your data or send anything. It stops with an error if a step does not produce the expected screen. The video adds a pointer and a caption bar, and removes two waits: the import, and the approval of four more agreements. The captions say so.

Dates are real. The "next 90 days" answer depends on the day you record, and most of the fictional agreements expire during 2027.
