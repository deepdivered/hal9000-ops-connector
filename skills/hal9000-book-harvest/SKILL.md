---
name: "hal9000-book-harvest"
description: "Use for harvesting books or PDFs on hal9000 (harvest_start, harvest_search) and reading card decks with OCR. Covers confidence flags, checking uncertain reads with Ed, and keeping sources local."
---

# Book harvest and card reading on hal9000

Harvesting is NOT importing. Nothing goes into the engine until Ed says "go".

## Where things live
- Harvester (live copy): `/portainer/Files/AppData/Config/hal9000-ops/tools/harvest` (connector tools: harvest_start, harvest_status, harvest_search, harvest_stop).
- Engine folder: `/portainer/Files/AppData/Config/mythic-atd-solo`. Harvest index and outputs live under its `extras/harvest` and `processed` folders.
- Scratch and one-off scripts: `/portainer/Files/AppData/Config/hal9000-ops/tmp/<job name>/`. Reusable tools: `.../hal9000-ops/tools/<tool name>/`. Older copies: `.../hal9000-ops/backups/`. Always full paths.
- Source books and PDFs stay local. Never put them in git or anywhere public.

## Running a harvest
1. Check harvest_status first. Do not start or test while another harvest job is running unless Ed says so.
2. Start with harvest_start, poll with harvest_status, look results up with harvest_search. Stop with harvest_stop only if asked or if something is clearly wrong.
3. Long jobs: run in the background and check back. Tool calls time out at about 230 seconds.
4. Report plainly what finished, what failed and what was skipped. Never claim success you did not see.

## Reading roll tables (reader cascade, Ed's decision 2026-12-11)
Ed wants every reader that helps tried automatically, and only tables that still fail handed to Claude.
1. Text reader first.
2. If the validator fails the table, the existing cell reader (no router).
3. If it still fails, Docling, only on tables that failed 1 and 2. Built 2026-12-12 and live in the harvester folder: `docling_pass.py` makes `<book>/docling4.json` (all tries, full rows, page pictures of failures in `<book>/review/`); `tables4.py` applies that cache on every run through `docling_apply.py`.
4. Any table that passes is saved with profile `docling`, status `ok-inferred` and flag `check:docling` (old rows kept in `rows_before_docling`).
5. Tables that fail every reader get flag `review:claude` and a `review_image`. They are Claude's queue: read only those, and only when Ed asks.
- Docling now runs AUTOMATICALLY after harvest_start (since 2026-12-12): harvest_job.py ends at state "tables done, Docling step next", then the detached `hv_after.py` runs docling_pass.py in the harvest-ocr-docling image (server CPU, about 2.5 s per table), re-runs tables4.py on those books, rebuilds the master index (unless noindex) and sets the final status with `docling_applied` and `left_for_claude_review`. The flag `nodocling` skips it; harvest_stop stops it. harvest_status shows the extra states (reading hard tables with Docling, applying Docling reads).
- Manual run (books already harvested, or tests): `python docling_pass.py <harvest base> <books root> --books-file <slug=pdf-rel lines>` where docling exists (laptop ~/ocr-env, or the harvest-ocr-docling image), TIMEBOX=170 for chunks (rerun resumes), then tables4.py as usual. Books harvested before 2026-12-12 have not had the Docling pass unless handoff.md says so.
- The validator only checks roll numbers. docling_apply.py adds text guards: not a contents list, not mostly empty rows, no row text starting with a roll range like 1-4 (label read into the text), and words must agree with the first draft (mean overlap >= 0.5). In the 66-book test the validator alone passed 156 of 255 Docling reads; the guards cut about 61 (the 4 checked by hand were all wrong reads), leaving about 94 applied and about 161 for Claude. A hand check of 10 accepted reads found 7 good, 1 bad (now caught by the roll-range check) and 2 doubtful (very few rows for a wide die). Spot-check a few applied tables before trusting a new book.
- The page-joining router (TABLES_ROUTER) stays OFF and out of the cascade: the text reader already joins pages, the router gained nothing (1,998 vs 1,998 passing of 2,191 tables) and sometimes pulled stray text from the next column.
- Dropped readers stay dropped (PP-StructureV3, MinerU, PaddleOCR-VL, Qwen3-VL): no better than the ones kept.
- Heavy tests run on the laptop, not the server. Test on the 66 gold books before using on new harvests. WSL on the laptop kills background jobs when the ssh session ends, so run laptop jobs as resumable foreground chunks of about 170 seconds.
- ASK AT THE END (Ed's decision 2026-12-12): the server cannot message Claude by itself, so after every harvest_start, set a send_later check-in. When harvest_status shows state done with left_for_claude_review above 0, ask Ed ONE short question: "N tables failed every reader. Want me to read them now?" On yes, read only the review:claude tables from their page pictures in <book>/review/, save the reads as lasting results, and report in a few lines which were read and which stay uncertain (show uncertain ones with the show-on-hal-browser skill). Do not read them without his yes. Skip the question when the count is 0.
- Undo for the Docling step is in claude/handoff.md.

## Reading card decks (OCR)
1. Read each card with several OCR profiles combined (the `cards-read-profiles.py` approach), not one profile.
2. Save results as a resolved list per deck (for example `resolved.json`) with a note listing which words are medium or low confidence.
3. For two-word cards (top and bottom), record crop position and say plainly if the upside-down word has not been checked.
4. Do not decide uncertain cards silently. Show the uncertain card images to Ed using the show-on-hal-browser skill and ask him to confirm. Update the resolved list with his answers.
5. Never reroll or change established facts without Ed's say-so.

## Reporting
Short. Say what is done, what is uncertain and what you need from Ed, batched in one message.