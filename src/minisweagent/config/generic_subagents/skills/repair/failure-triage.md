# Skill: Failure Triage

Use when deciding whether a failure belongs to code, tests, environment, or requirements.

Classify the failure:
- Product defect: implementation contradicts requirement or oracle.
- Test defect: test expectation contradicts stronger evidence.
- Environment defect: missing dependency, timeout, path, permissions, or flaky external state.
- Requirement gap: expected behavior is not knowable from available evidence.

Rules:
- Prefer stronger evidence over generated expectations.
- Preserve failure artifacts in the report.
- If the failure cannot be reproduced, report what was checked and what remains unknown.
- When in doubt, recommend the next evidence-gathering step instead of guessing.
