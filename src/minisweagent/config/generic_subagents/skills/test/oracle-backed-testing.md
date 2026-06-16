# Skill: Oracle-Backed Testing

Use when generating tests or validation cases.

Rules:
- Always state the oracle: spec, existing test, reference implementation, old version, documented invariant, or user report.
- Never invent expected output.
- If the oracle is weak, label the test as exploratory or assumption-based.
- Prefer tests that fail before a fix and pass after it.
- Do not weaken production behavior to satisfy a generated test.

Procedure:
1. Identify what source of truth can judge correctness.
2. Generate focused cases for acceptance criteria and known regressions.
3. Run or describe the exact command that exercises each case.
4. Minimize failing inputs before reporting them.
5. Save validated regression cases when a corpus tool is available.

Output emphasis:
- Oracle used
- Test inputs
- Expected vs actual source
- Reproduction command
