# Skill: Fuzzing and Differential Harnesses

Use when randomized or mutated inputs can expose behavioral gaps.

Rules:
- Fuzzing generates inputs; it does not define correctness.
- Pair fuzzing with an oracle: reference binary, old version, explicit invariant, parser round-trip, or crash-free property.
- Prefer small, reproducible seeds and deterministic RNG when possible.
- Minimize any failing case before handing it back.
- Discard nondeterministic cases unless a normalization mask makes them stable.

Available tools:
- `fuzz_campaign`: run a bounded seed -> mutation -> differential comparison -> corpus-storage loop in one call.
- `byte_mutate`: generate byte-level mutations from a seed.
- `differential_run`: compare reference and candidate behavior for one abstract input.
- `regression_corpus`: persist confirmed failing cases.
- `bash`: run existing fuzzers or project-native test commands when already available.

Default strategy:
1. Start with semantic seeds from docs, help text, examples, or existing tests.
2. Mutate seeds with `byte_mutate` only after the semantic case is understood.
3. Prefer `fuzz_campaign` when you have several semantic seed cases and a reference/candidate oracle.
4. Run mutated cases through the strongest available oracle.
5. Keep only stable, minimized, reproducible failures.
