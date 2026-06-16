# Skill: Regression Corpus Discipline

Use when failures should survive context compaction or multiple repair rounds.

Rules:
- Store only confirmed, reproducible cases.
- Include inputs, normalization decisions, oracle source, and observed mismatch.
- Deduplicate by behavior or input hash where possible.
- Replay existing corpus cases before broad new fuzzing.
- Mark resolved cases only after verification on the current candidate.

Suggested loop:
1. List existing cases.
2. Replay open cases.
3. Add newly minimized confirmed cases.
4. Report which cases remain open or resolved.
