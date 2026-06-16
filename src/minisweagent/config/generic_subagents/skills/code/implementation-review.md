# Skill: Implementation Review Against Requirements

Use when checking an implementation plan or patch against requirements.

Review questions:
- Does the patch satisfy every stated acceptance criterion?
- Does it preserve behavior outside the requested scope?
- Are error paths, edge cases, and defaults handled?
- Is there a simpler local pattern already used in the codebase?
- Is any test change masking a real behavior mismatch?

When editing:
- Fix concrete gaps only.
- Avoid style-only churn.
- Keep validation commands focused.

Handoff:
- Mention each requirement that is satisfied.
- Mention each requirement that remains unverified.
- Call out assumptions separately from confirmed facts.
