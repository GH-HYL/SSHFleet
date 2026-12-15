---
name: handoff
description: Compact the current conversation into a handoff document for another agent to pick up.
argument-hint: "What will the next session be used for?"
disable-model-invocation: true
---

Write a handoff document summarising the current conversation so a fresh agent can continue the work. Save to the temporary directory of the user's OS (`$TMPDIR`, else `/tmp`; `%TEMP%` on Windows) - not the current workspace.

Start the document with the date and time you wrote it.

State why the work exists before the current state: what triggered it, what the user is trying to achieve, and the decisions already made. The next agent needs the origin, not just the snapshot.

Add a short "how to read this" note near the top: this is a handoff, not a substitute for thinking. It saves the next agent from re-discovering the work - it does not mean every line is already verified, and every claim was true when written but may have moved on since: check any state (branches, PRs, issues) before acting on it. Read it, don't blindly trust it.

Include a "suggested skills" section in the document, naming which skills the next agent should call the Skill tool for.

Do not duplicate content already captured in other artifacts (specs, plans, ADRs, issues, commits, diffs). Reference them by path or URL instead.

Redact any sensitive information, such as API keys, passwords, or personally identifiable information.

If the user passed arguments, treat them as a description of what the next session will focus on and tailor the doc accordingly.
