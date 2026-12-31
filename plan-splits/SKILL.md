---
name: plan-splits
description: Decides before coding whether a feature should be split into several small PRs, splits it recursively, and reviews the split tree with the user on a local web page where they comment on each item. Use in plan mode whenever planning a feature, refactor or migration that could exceed one small PR, when work in progress outgrows its plan, or when the user asks to split up, break down, visualize or comment on planned work.
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" *)
---

# Plan splits

Split work while it is still a plan, when moving a boundary costs one line of text. Make the decision yourself; the user reviews it along with the plan.

## 1. Decide

After exploring the code and before writing the plan, ask of the whole feature:

- Does it do more than one thing, so that its title needs an "and"?
- Could part of it merge first and be useful, or safe, alone?
- Would it exceed about 500 changed lines (additions plus deletions, tests included)? Estimates run low, and 1000 is the hard limit per PR.

All no: it is one PR. Say so in one line of the plan and stop here.

## 2. Split recursively

Any yes: cut it into pieces, then ask the same questions of each piece, and of each piece of those. Go as deep as each part needs; depth may be uneven.

A piece is finished when every answer is no. It then becomes one PR, which must:

- be the smallest composable edit that adds some value or feature
- build and pass tests with only the PRs it needs merged
- carry its own tests and docs

Stop before a piece makes no sense to a reviewer alone, such as a helper nobody calls.

Cut along behavior, not by file type or layer. Useful seams: refactor before the change it enables; schema before the code using it; one endpoint, screen or case at a time. Base estimates on the files you read, not on the feature's description.

Keep PRs independent where possible. Add a dependency only when one cannot work without the other, because each one makes a reviewer wait.

## 3. Write the splits into the plan

Add this section to the plan file (outside plan mode, any markdown file the user agrees to). It is the only source of truth; the page reads it live.

```markdown
## PR splits
- 1 | Filtering in the API
  - 1.1 | refactor: extract client query builder | ~180 | needs - | One place that builds client queries, no behavior change
  - 1.2 | Filters
    - 1.2.1 | feat: filter clients by age | ~240 | needs 1.1 | `?min_age=` and `?max_age=` on GET /clients
    - 1.2.2 | feat: filter clients by region | ~150 | needs 1.1 | `?region=` with validation
- 2 | fix: handle empty client names | ~35 | needs - | Lookup stops failing on blank names
```

- The ID sets the nesting. Items with children are groups and have only a title; items without children are PRs.
- PR columns: title (as in the `commit` skill), estimated lines, needs, what it delivers.
- A PR has one base. If it needs two PRs, stack those on each other.

Organize the plan's implementation steps by PR ID.

## 4. Review it with the user

Always do this, even when the user asked for no questions: the page is how they see the splits, not a question. All of it is fine in plan mode: the script never writes to the plan or the repo, only to the temp directory.

1. **Check** the splits. Fix every `FIX:` line, and split again anything marked large unless it truly is one thing.

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" <plan-file> --check
   ```

2. **Open the review** with the Bash tool's `run_in_background: true`. It opens the page in the browser and exits when the user sends feedback, which wakes you with that feedback as its output.

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" <plan-file>
   ```

   Tell the user the page is open and that they can comment on any item or approve there, then end your turn. Do not call ExitPlanMode yet, poll, or sleep. If they answer in the terminal instead, that counts just the same. If the command ends without feedback, for example on a timeout, run it again.

3. **Handle each `COMMENT`.** These are the user's own words about the plan. Edit the plan file, including the implementation steps the change affects, and check it again. The page updates itself. Then answer every comment on the page, saying what you changed or why you did not:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" <plan-file> --reply <n> '<answer>'
   ```

4. **Repeat from 2** until the output says `APPROVED`. If comments arrive together with the approval and change the splits, open the review again.

5. **On `APPROVED`**, present the plan with ExitPlanMode. Approving the splits does not approve starting the work; that happens there.

## 5. Build it that way

Once the plan is approved, open the review in the background again, so comments still reach you while you build, and do so after each round of feedback. Work through the PRs in the merge order `--check` prints. For each one:

1. Re-ask the questions from step 1, now that you know more. If it has outgrown its estimate, split it again, update the section and check it.
2. Create its branch from its base, build only that piece, test it, and commit with the `commit` skill.
3. Notice work that belongs to another PR? Leave it for that one, or add a new split.

If a split changes what the user approved, beyond dividing a piece further, check with them first.

When the branches are ready, stop the review with `--stop`. The `split-prs` skill verifies and opens the PRs.

## With the other skills

- **Before step 1**, read prior decisions with the `agentlog` skill (`decisions --project <repo root>` and a search for the feature's topic). Splits must respect them.
- **On `APPROVED`**, record the approved splits with `agentlog decide --title "Splits: <feature>" --tags pr-splits`, including any change the user asked for in `--why`.
- **Inside an `autoloop` run** this skill still owns splitting: run steps 1–5 on every feature in the loop's backlog, and always write the plan to `.loop/plans/<slug>.md` and run `--check`, even for a single PR. Only the interactive parts change, because the user is away: never open the review page or wait for it. The autoloop skill's PIPELINE.md routes them through its inbox.
