# Harvester profile names
New descriptive names are links to the original files, so old names and the handoff keep working.
New, real files: cards-read-by-layout.py (center-word / X-divided / half-split, two engines per region), se_pilot_layout.py (first Tesseract-only pilot).
Run any of them with: sudo sh hv-run.sh [-w] [-o OUTDIR] <name>.py args

- cards-read-two-engines  (file: cards2.py)  Finds each card, reads 4 rotations with RapidOCR + Tesseract, keeps reads where both agree
- cards-refind-missed-boxes  (file: cards_fix.py)  Re-locates cards on pages where too few or too many were found
- cards-pair-faces-with-backs  (file: cards_clean.py)  Pairs faces with backs, merges duplicate reads, fixes U/V slips
- cards-type-backs-by-colour  (file: cards_color.py)  Gives each back its card type from its colour
- cards-read-back-icons-and-cues  (file: cards_back.py)  Reads Lore-Master-style backs: icons and cue positions
- cards-merge-faces-and-back-cues  (file: merge_lm.py)  Combines faces, backs and icon cues into the final card record
- tables-find-ruled-and-text  (file: tables2.py)  First table finder, with the page-spill fix
- tables-find-with-profiles  (file: tables3.py)  Per-book profiles and cell scoring
- tables-find-final-numbered-and-marked  (file: tables4.py)  Current finder: numbered CSVs, marked tables, title and continuation repair
- tables-rerun-weak-books  (file: rerun_bad.py)  Re-runs only books that need it
- books-extract-pages-text-ocr  (file: pages.py)  Page text, with OCR where needed
- books-convert-epub-docx-xlsx  (file: convert_nonpdf.py)  Converts the non-PDF books
- books-find-monster-entries  (file: monsters.py)  Pulls monster stat blocks
- books-search-master-index  (file: hv_search.py)  Searches the combined index
- harvest-run-one-book  (file: harvest_job.py)  Job runner for one book
- keyed-entries  (file: keyed.py)  Pulls hexcrawl gazetteer entries (key line 0612 + description) into keyed/<Book> Keyed Entries.csv; called by tables4.py
