---
name: commit
description: guide on how to git commit. use every time the user asks to commit changes or write a commit message.
---

## Commit length

The changes to be commited should be as few as possible, making commits atomic, modular and easily reviewable.

## Commit message

The commit message must be a one liner but still be descriptive about the changes made. If suitable add git conventional commits:

Good commit message: `feat: added age filter to client lookup`

Bad commit message: `changes`

## With the other skills

- Keep each commit inside one planned PR (`plan-splits`), so `split-prs` can build branches from whole commits instead of splitting files.
- Inside an `autoloop` run, commit only on the PR's `loop/*` branch, and only after the verification commands in `.loop/LOOP.md` pass.

## Co-authoring

NEVER add yourself (Claude) as a co-author at the end of a commit message.
