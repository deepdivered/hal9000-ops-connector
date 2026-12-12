---
name: "hal9000-server-handoff"
description: "Use in the New server admin tool Project when Ed says \"continue\", a chat is long, or work wraps up: read or write handoff.md (and seo-stack-handoff.md for the SEO stack)."
---

# hal9000 server handoff

Only for the New server admin tool Project. The Video editor project has its own handoff skill; do not use this one there.

## Starting (Ed says "continue")
1. Read `claude/handoff.md` from the project files first.
2. If the work is the SEO / YouTube stack, also read `claude/seo-stack-handoff.md`.
3. Reply in 3 lines or fewer: what is done, the top open items, and which one you will do next. Do not re-explain finished work.

## When to suggest a new chat
Only after the running job wraps up, and only if the chat is past about 30 messages, covered more than one big job, had parts summarized, or a connector/tool change needs a new chat. Ask once: "I suggest starting a new chat. Want to?" If Ed says no, do not ask again for about 15 messages.

## Writing the handoff (Ed says yes)
Save with project_write, replacing the old one:
- `claude/handoff.md` for general hal9000 work.
- `claude/seo-stack-handoff.md` for the SEO stack.

Use this format, short and dated:

```
# Handoff - <topic> (<date>)
Start the new chat with "continue" and read this first.

## Done
(what is running, where, URLs, container names, folders; no passwords or keys)

## Still open
(numbered, most important first)

## Rules learned
(things that cost time this chat: command length limit, browser quirks, OMV steps)

## Undo
(one runnable command per change, with backup file paths)
```

Keep older unfinished parts of the previous handoff under a "carried over" heading instead of dropping them. Never put secrets in the file; point to the credentials file path instead.

## Rules
- Undo commands live in this file and in the run_command undo field (the Undo button). Never print them in chat.
- Keep the chat reply to one line saying the handoff is saved.
- Before writing, check that temp files Claude made on the server are cleaned up; never delete undo or backup files.