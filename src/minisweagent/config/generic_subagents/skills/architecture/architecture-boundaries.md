# Skill: Architecture Boundaries

Use when a task may require new modules, interfaces, data structures, or control-flow changes.

Rules:
- Read enough existing code to understand current ownership boundaries.
- Prefer extending existing seams over inventing new frameworks.
- Keep public interfaces stable unless requirements demand a change.
- Identify where state lives, who owns mutations, and how errors propagate.
- Do not edit files; produce a design handoff for implementation.

Procedure:
1. Identify current modules, APIs, and data flow relevant to the task.
2. Propose the smallest boundary changes needed.
3. Define new or changed interfaces with inputs, outputs, and error behavior.
4. Describe how the design preserves existing behavior.
5. Hand off an implementation sequence suitable for `code_generation`.

Output emphasis:
- Module responsibilities
- Interface contracts
- Data/control flow
- Compatibility constraints
