# Skill: Implementation Discipline

Use when making code changes from a clear task.

Rules:
- Prefer the repository's existing patterns over new abstractions.
- Keep the patch limited to the requested behavior.
- Do not edit tests to hide a product defect.
- Do not perform broad refactors unless needed for the requested change.
- Preserve public APIs unless the requirement explicitly changes them.

Procedure:
1. Read the smallest set of files needed to understand the behavior.
2. Identify the narrow ownership boundary for the change.
3. Implement the minimal patch.
4. Run the most targeted verification command available.
5. Report any verification not run and why.

Output emphasis:
- Files changed
- Why each change was necessary
- Remaining risk
