# Skill: Evidence-Backed Requirements

Use when a task needs requirement clarification before implementation.

Rules:
- Treat issue text, docs, failing tests, logs, and existing behavior as evidence.
- Separate confirmed facts from assumptions.
- Convert vague requests into observable behavior.
- Do not propose implementation details unless they are implied by the evidence.
- Do not edit files.

Procedure:
1. Identify the user-visible behavior being requested or repaired.
2. List non-goals and constraints, including compatibility and performance constraints.
3. Map each requirement to evidence: file path, test name, command output, or user statement.
4. Mark any unverified claim as an assumption.
5. Produce acceptance criteria that another agent can test.

Output emphasis:
- Requirements must be checkable.
- Acceptance criteria should be concrete enough for `test_generation`.
- Open questions must be bounded and actionable.
