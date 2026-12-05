---
name: session-share
description: Use when the user asks to share, log, or hand off session work into the project docs or session record.
---

# Session Share

## Overview
Session work evaporates when the chat ends. Log decisions, evidence, and file paths into the project so the next session resumes without re-asking.

## When to Use
- User says "공유", "정리해줘", "인수인계", "기록해줘" about session work
- A verification milestone completes (benchmarks, conversions, deployments)
- Do NOT use for code itself (code lives in its own files)

## Quick Reference
| Target | Path |
|---|---|
| Session log | `docs/sessions/YYYY-MM-DD-<topic>.md` |
| Design/spec | `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md` |
| Handoff update | `docs/Smart_Trash_Bin_Project_Handoff_*.md` (edit date-stamped section) |

## Implementation
1. Create `docs/sessions/` if missing.
2. Append a dated entry: task, decision, evidence (numbers with commands), files touched, next step.
3. Keep entries append-only; never rewrite past entries.
4. Tell the user the file path in one line.

## Common Mistakes
- Logging opinions without evidence (always include the command output or metric)
- Dumping full chat transcript (summarize: decision + number + path)
- Forgetting next step (every entry ends with it)
