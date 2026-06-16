# Skill: Systematic Debugging

Use when repairing a concrete failing command, test, or runtime error.

Rules:
- Reproduce or inspect concrete evidence before changing code.
- Form a small number of hypotheses and test the most likely one first.
- Fix root cause, not just the symptom.
- Do not delete, skip, or weaken tests without explicit instruction.
- Verify the original failure after the fix.

Procedure:
1. Capture the exact failure command, output, and environment.
2. Identify the smallest relevant code path.
3. State the root-cause hypothesis.
4. Inspect or run one targeted check to confirm it.
5. Apply the smallest fix.
6. Re-run the failing command and one nearby regression check when affordable.

Output emphasis:
- Evidence inspected
- Root cause
- Fix
- Verification
