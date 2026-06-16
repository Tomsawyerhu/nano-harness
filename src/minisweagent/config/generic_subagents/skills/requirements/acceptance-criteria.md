# Skill: Acceptance Criteria

Use when turning requirements into validation targets.

Rules:
- Prefer black-box, user-observable criteria.
- Include edge cases and failure modes when evidence supports them.
- Avoid implementation-coupled criteria unless the task is explicitly internal.
- Avoid "should work" phrasing; use inputs, actions, and expected outcomes.

Checklist:
- Happy path behavior
- Boundary and invalid inputs
- Backward compatibility
- Error messages or failure status when relevant
- Persistence, file output, or side effects when relevant
- Required tests or smoke commands

Handoff format:
- `Given`: starting state or input
- `When`: user action or command
- `Then`: observable result
