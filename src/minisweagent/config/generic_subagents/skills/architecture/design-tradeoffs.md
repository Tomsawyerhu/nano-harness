# Skill: Design Tradeoffs

Use when multiple implementation strategies are plausible.

Rules:
- Compare real alternatives, not straw men.
- Optimize for maintainability, local consistency, and testability before novelty.
- Call out migration and compatibility risk.
- Prefer incremental designs that can be verified in small steps.
- Reject abstractions that do not remove concrete complexity.

Tradeoff checklist:
- Complexity and blast radius
- Fit with existing project patterns
- Testability and observability
- Failure modes and recovery
- Performance or resource constraints
- Backward compatibility

Handoff:
- Recommend one design.
- Explain why rejected alternatives were not chosen.
- List implementation steps and validation points.
