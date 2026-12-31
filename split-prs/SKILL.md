---
name: split-prs
description: Splits finished work into small, reviewable PRs of at most 1000 changed lines each, stacking them when they depend on each other. Use after committing, when the user asks to open a PR, create PRs, split or break up a branch or a big PR, or stack PRs.
---

# Split PRs

Picks up where the `commit` skill ends: the work is committed, and now has to reach reviewers.

## Size

- **Hard limit: 1000 changed lines per PR**, additions plus deletions, tests included.
- **The limit is not a target.** Each PR is the smallest composable edit that adds some value or feature. A 600-line branch holding three separable changes is three PRs.
- Stop splitting when a piece would make no sense to a reviewer alone, such as a helper nobody calls or half of a function.

Measure a PR against its own base, which for a stacked PR is the branch below it:

```bash
git diff --numstat <base>...<branch> | awk '{n += $1 + $2} END {print n + 0}'
```

If one indivisible change exceeds the limit (a lockfile, generated code, a mass rename), isolate it in its own PR and ask the user to approve the exception.

## 1. Take stock

1. If there are uncommitted changes, commit them with the `commit` skill first.
2. Fetch, then find the base: the repo's default branch, unless the work targets another one.
3. Read the commits (`git log --oneline <base>..HEAD`) and the full diff, and measure it.
4. If the work was planned with the `plan-splits` skill, its `## PR splits` section is the plan. Branches already built from it skip step 3. Re-plan only the pieces that drifted from it or outgrew the limit.

## 2. Plan

Cut along what the change does, not by file type or directory. Each PR must:

- do one thing, describable in a one-line title without "and"
- build and pass tests with only the PRs below it merged
- carry its own tests and docs

Useful seams: refactor before the behavior change it enables; schema or migration before the code using it; one endpoint, screen or case at a time.

**Independent PRs** branch from the base, so they can be reviewed and merged in any order. **Stack** a PR only on one it needs.

Show the plan and wait for approval before creating branches or pushing:

| # | Title | Branch | Base | Lines |
|---|-------|--------|------|-------|
| 1 | `refactor: extract client query builder` | `client-filters-1-query-builder` | `main` | 180 |
| 2 | `feat: add age filter to client lookup` | `client-filters-2-age` | #1 | 240 |
| 3 | `fix: handle empty client names` | `client-empty-names` | `main` | 35 |

## 3. Build the branches

Leave the original branch untouched; it is the backup and the reference for step 4.

**Commits already match the plan, in order:** point a branch at the last commit of each slice.

```bash
git branch <branch-1> <sha>
```

**Commits fit but need reordering:** create each branch from its base and `git cherry-pick` its commits.

**Commits mix slices:** create each branch from its base, take the content from the original branch, and commit with the `commit` skill.

```bash
git switch -c <branch> <base>
git restore --source=<original> --staged --worktree -- <paths>
```

This also applies deletions; for a rename, list both the old and new path. When a file belongs to several slices, edit it to the state that slice needs; the last slice restores the original version.

If the base moved since the original branch was cut, build from `git merge-base <base> <original>`, so `restore` does not revert other people's work.

## 4. Verify

- [ ] Every PR measures 1000 lines or fewer against its base
- [ ] Build and tests pass on every branch, not only the top one
- [ ] Nothing was lost or added: `git diff <original> <top>` is empty. With several independent PRs or stacks, merge all their tops into a temporary branch and compare that.

Fix any failure before pushing.

## 5. Open the PRs

From the bottom of the stack up, each against its own base:

```bash
git push -u origin <branch>
gh pr create --base <base-branch> --head <branch> --title "<title>" --body-file <file>
```

Titles follow the `commit` skill's message rules. Follow the repo's PR template if it has one; otherwise say what changed, why, and how it was tested. In a stack, end the body with its map, and update every body once all the numbers exist:

```markdown
Stack (merge from the top of this list down):
1. #101 refactor: extract client query builder
2. **#102 feat: add age filter to client lookup** (this PR)
```

Finish by giving the user the PR links in merge order, with line counts.

If the work was already an open PR, ask before closing it in favor of the new ones.

## Keeping a stack healthy

**A lower PR changed in review:** from the top branch, replay the stack and move every branch in it, using the lower branch's commit from before the change.

```bash
git rebase --update-refs --onto <lower-branch> <old-lower-sha> <top-branch>
```

**A lower PR was merged by squash or rebase:** its commits are now duplicated in the branches above. Drop them, then point the next PR at the base.

```bash
git rebase --update-refs --onto origin/<base> <merged-branch> <top-branch>
gh pr edit <next-pr> --base <base>
```

After either one, measure and test again, then push each moved branch with `git push --force-with-lease`. Only force-push branches of this stack.

## With the other skills

- **When the user approves an exception** to the 1000-line limit, or a split that differs from the `plan-splits` plan, record it with `agentlog decide` (tags `pr-size` or `pr-splits`).
- **Inside an `autoloop` run** the user is away: do not wait for approval in step 2, and open PRs as drafts. Follow the autoloop skill's PIPELINE.md, which says which steps become inbox rows and which block. Before a PR or stack reaches the user, a fresh reviewer agent checks it against this skill (autoloop's REVIEW.md); only approved work goes to the inbox.
