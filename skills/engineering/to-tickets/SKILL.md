---
name: to-tickets
description: Break a spec, plan, or the current conversation into a set of tickets: vertical slices, each verifiable on its own and declaring the tickets that block it. Ticket location and shape follow this repo's issue tracker conventions.
disable-model-invocation: false
---

# To Tickets

Break a spec, plan, or conversation into a set of **tickets**: tracer-bullet vertical slices, each declaring the tickets that **block** it.

Ticket location, numbering, status values, and body shape follow the repo conventions: `docs/agents/issue-tracker.md` owns where tickets go and how they are named, `docs/agents/triage-labels.md` owns status values, and the ticket section of `docs/agents/按需-写文档.md` owns body discipline. This page covers only the splitting process and criteria; do not define a second template.

## Process

### 1. Gather context

Work from whatever is already in the conversation context. If the user passes a reference (a spec path, an issue number or URL) as an argument, fetch it and read its full body and comments.

### 2. Explore the codebase (optional)

If you have not already explored the codebase, do so to understand the current state of the code. Ticket titles and descriptions should use the project's domain glossary vocabulary (`GLOSSARY.md`), and respect ADRs in the area you're touching.

Look for opportunities to prefactor the code to make the implementation easier. "Make the change easy, then make the easy change."

### 3. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is demoable or verifiable on its own
- Each slice is sized to fit in a single context window
- Any prefactoring should be done first
- Do not split for concurrency or merge for concurrency. Tickets are implemented one at a time in a single session, so a blocking edge records only what must be done first, not what can run in parallel. Do not mark unrelated prerequisites as blockers; extra edges only make the order needlessly longer.

</vertical-slice-rules>

Give each ticket its **blocking edges**: the other tickets that must complete before it can start. A ticket with no blockers can start immediately.

**Wide refactors are the exception to vertical slicing.** A **wide refactor** is one mechanical change (rename a column, retype a shared symbol) whose **blast radius** fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green. Don't force it into a tracer bullet; sequence it as **expand-contract**. First expand: add the new form beside the old so nothing breaks. Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists. Finally contract: delete the old form once no caller remains, in a ticket blocked by every migrate batch. Work the batches sequentially in ticket order; each batch must pass on its own. Do not create an integration branch or defer green to a final integrate-and-verify ticket.

### 4. Quiz the user

Present the proposed breakdown as a numbered list. For each ticket, show:

- **Title**: short descriptive name
- **Blocked by**: which other tickets (if any) must complete first
- **What it delivers**: the end-to-end behaviour this ticket makes work

Ask the user:

- Does the granularity feel right? (too coarse / too fine)
- Are the blocking edges correct: does each ticket only depend on tickets that genuinely gate it?
- Should any tickets be merged or split further?

Iterate until the user approves the breakdown.

### 5. Publish the tickets

Write the approved tickets to the local issue tracker described in `docs/agents/issue-tracker.md`: one file per ticket under `docs/issues/<yyyy-MM-dd-HHmm-主题>/issues/NN-<slug>.md`, numbered from `01` in dependency order (blockers first). One ticket per file, never a single combined file. Set the `Status:` line to `ready-for-agent` (values in `docs/agents/triage-labels.md`) and follow the ticket template and body discipline in `docs/agents/按需-写文档.md`.

Do not write specific file paths or code snippets in the ticket body; they go stale faster than the judgement does. Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline it and note briefly that it came from a prototype. Trim to the decision-rich parts, not a working demo, just the important bits.

If this ticket hangs under a parent issue, start the body with the parent issue's title and number; omit that section when there is no parent issue.

Do NOT close or modify any parent issue.

### 6. Work the tickets

Work the tickets in numeric order, one at a time: finish the previous ticket and tick all its acceptance criteria before starting the next. A blocking edge is an ordering fact, not a parallel schedule. If you find the split was wrong partway through, edit the ticket itself; do not add comments to explain.
