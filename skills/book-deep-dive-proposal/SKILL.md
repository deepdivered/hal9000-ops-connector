---
name: "book-deep-dive-proposal"
description: "Use when Ed asks for a deep dive on a book or system for the solo RPG engine. Produces a proposal doc in the Project with a fixed structure so proposals can be compared and merged later."
---

# Book deep dive to proposal doc (Mythic-atd-solo)

Each dive ends in ONE proposal doc saved to the Project as `claude/<book-short-name>-proposal.md`. Nothing is built or imported from it until Ed says "go".

## Design rules to respect
- The engine does all crunching (dice, table rolls, chained lookups, arithmetic, faction turns, clocks, upkeep, saves). Claude only interprets and narrates. Design by what the engine can compute, not by what Claude could do by hand.
- Never limit a feature to save Claude effort or tokens. The only size that matters is what the engine RETURNS, so keep digests short.
- Add content as data (roll_table, generate), not new tools.
- GM-only fields stay hidden. World state is saved as lasting results only, not a log of rolls.
- Setting is a Western with spirits: re-theme fantasy and sci-fi flavor.
- Everything surfaces to Ed only as what the PC could see or hear.

## Doc structure (use these headings, in this order)
1. **What the book is and what is new** compared with the earlier proposals (read the existing proposals first, so you only propose what they lack).
2. **Data tables**: each table with name, dice size, rows or row count, source page, and a Western re-theme note. Mark overlap with tables already in other proposals.
3. **Generate recipes**: step-by-step chains of table rolls that produce a result (what is rolled, in what order, what is returned).
4. **State fields**: what the engine must save (fields, types, which are GM-only).
5. **Surfaces to Ed**: what the PC can see or hear from each feature.
6. **Overlaps and conflicts** with other proposals, and which version to keep.
7. **Open questions** for Ed, batched.

## Process
1. Read the relevant earlier proposals and the project rules with Projects project_read before reading the new book.
2. Use harvest_search on the harvested book rather than rereading whole files.
3. Write the doc with project_write; it replaces the whole file, so read first if it exists.
4. Reply short: where the doc is, three or four headline findings, open questions. Do not start building.