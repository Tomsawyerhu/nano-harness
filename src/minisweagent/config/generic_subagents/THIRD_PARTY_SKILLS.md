# Curated Third-Party Skill Sources

The skills in this directory are short mini-swe-agent adapters. They do not
vendor third-party `SKILL.md` files verbatim. They summarize methods that map
cleanly to the four optional software-engineering subagents.

Reviewed sources:

- Trail of Bits `skills`
  - URL: https://github.com/trailofbits/skills
  - License noted by upstream: CC-BY-SA-4.0
  - Used for: testing/fuzzing/harness/corpus discipline ideas.
  - Adapter files: `test/fuzzing-harness.md`, `test/oracle-backed-testing.md`,
    `test/regression-corpus.md`

- Microsoft `skills`
  - URL: https://github.com/microsoft/skills
  - License noted by upstream: MIT
  - Used for: skill structure, acceptance criteria, and role-specific agent
    persona organization, including planner/architecture-oriented handoff shape.
  - Adapter files: `requirements/acceptance-criteria.md`,
    `requirements/evidence-backed-prd.md`,
    `architecture/architecture-boundaries.md`, `architecture/design-tradeoffs.md`

- playmoreai/golbin `agent-skills`
  - URL: https://github.com/golbin/agent-skills
  - Upstream repository lists PRD and implementation-review skills.
  - Used for: evidence-backed PRD, implementation review shape, and design handoff discipline.
  - Adapter files: `requirements/evidence-backed-prd.md`,
    `architecture/design-tradeoffs.md`, `code/implementation-review.md`

- Systematic debugging skill family
  - Examples found in public skill registries and GitHub repositories include
    root-cause analysis and systematic debugging workflows.
  - Used for: reproduce-first debugging, hypothesis testing, and root-cause
    repair discipline.
  - Adapter files: `repair/systematic-debugging.md`, `repair/failure-triage.md`

Review notes:

- Keep adapters short. Long skills increase prompt noise and make invocation
  less reliable.
- Prefer source-specific tool behavior in tools, not prose.
- Do not import skills that require unavailable external CLIs by default.
- Any future verbatim vendoring must include the original license and source.
