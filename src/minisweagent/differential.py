"""M7 · Differential test-agent support.

For ProgramBench (reverse-engineering: rebuild source whose ``./compile.sh`` produces an
``./executable`` behaviorally identical to a reference binary), the *live reference binary*
is present in the workspace during the run. This module turns that into a dense, in-loop
reward: the builder spawns a specialized differential test-subagent (reusing the M6
``SubagentRunner``) that runs the same input against reference vs candidate, diffs the
outputs, self-verifies determinism, minimizes, and returns validated failing cases.

Three structural guard rails (enforced by where code lives, not by prompt wording):

1. The reference binary is the ONLY oracle. The deterministic ``differential_run`` tool
   computes "expected" purely from the snapshotted reference and has no "expected output"
   parameter, so the test-agent can only triage diffs — never fabricate truth.
2. A curated set of orthogonal input-generation modalities (doc-driven seeds, byte
   mutation) with a cheap-default / gated-upgrade strategy — not unbounded tool choice.
3. Every case is self-verified for determinism in code (run the reference N times) before
   it can become a failing case.

This mirrors the established module pattern (``planning.py`` / ``subagent.py``):
an ``enable_differential_config`` helper and a system-prompt injection hook.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from minisweagent import Environment

# The reference binary lives at ``/workspace/executable`` and is clobbered the first time the
# builder runs ``compile.sh``. We snapshot it to this hidden path BEFORE the builder compiles.
# It is excluded from the submission tarball (see run/benchmarks/programbench.py) so it never
# leaks into the candidate — leaking the reference would be a disqualification.
REFERENCE_SNAPSHOT_PATH = "/workspace/.m7_reference/executable"
CANDIDATE_PATH = "/workspace/executable"


class DifferentialConfig(BaseModel):
    enabled: bool = False
    """Enable the M7 differential test-agent and expose the test_diff tool."""
    max_turns: int = 40
    """Maximum model turns for one differential test pass (test runs are tool-heavy)."""
    verify_runs: int = 3
    """Default number of reference self-verification runs (determinism guard)."""
    corpus_dir: str = ".m7_corpus"
    """Workspace-relative directory for the persistent regression corpus."""
    reference_path: str = REFERENCE_SNAPSHOT_PATH
    """Path to the snapshotted reference binary (the oracle)."""
    candidate_path: str = CANDIDATE_PATH
    """Path to the candidate binary produced by the builder's compile.sh."""
    inject_system_prompt: bool = True
    """Append differential-testing guidance to the parent (builder) system prompt."""
    tool_names: list[str] = Field(
        default_factory=lambda: [
            "bash",
            "read_file",
            "glob",
            "differential_run",
            "byte_mutate",
            "regression_corpus",
        ]
    )
    """Tools exposed to the test-subagent. Deliberately no write/edit: it reports, the builder fixes."""


DIFFERENTIAL_SYSTEM_PROMPT = (
    "You are a differential test subagent. Your single job is to find concrete behavioral "
    "differences between the builder's candidate executable and a reference binary, then return "
    "validated, minimized failing cases.\n\n"
    f"- The reference binary at `{REFERENCE_SNAPSHOT_PATH}` is the ONLY source of truth. "
    f"The candidate is at `{CANDIDATE_PATH}`.\n"
    "- You MUST NEVER write or guess expected outputs yourself. Expected output is whatever the "
    "reference produces. The `differential_run` tool computes this for you — it has no way to "
    "accept an expected value, by design.\n"
    "- You MUST NOT decompile, disassemble, strace, or ltrace the reference. Only run it with "
    "inputs and observe — this is allowed and encouraged.\n\n"
    "## Workflow\n"
    "1. Read `--help`, man pages, and bundled docs to enumerate flags, subcommands, and input "
    "modalities. Generate semantically meaningful seed inputs (this is the highest-value modality).\n"
    "2. Optionally amplify seeds with `byte_mutate` for robustness/edge cases.\n"
    "3. For each input, call `differential_run`. It runs the reference N times to confirm the "
    "behavior is deterministic, then runs the candidate, normalizes, and diffs.\n"
    "4. Triage each diff into exactly one of: (a) real bug, (b) nondeterministic noise, "
    "(c) out-of-scope difference (PID, temp paths, timestamps). For (a) keep it; for (b) discard; "
    "for (c) pass `normalize.mask_regexes` so the spurious field is masked and re-run.\n"
    "5. Persist confirmed real bugs with `regression_corpus add`, and before fuzzing each round "
    "first `regression_corpus list` and replay known cases to catch regressions.\n"
    "6. Return a concise list of validated, minimized failing cases (input + expected vs actual).\n\n"
    "## Tool strategy\n"
    "Default to doc-driven seeds + `byte_mutate`. Do not reach for more exotic generation unless "
    "you are stuck after several rounds. More tools is not better — pick the modality that fits "
    "the target (argv CLI, codec/format, interpreter, interactive).\n"
)


def parent_differential_prompt() -> str:
    return (
        "\n\n## Differential testing\n\n"
        "After each candidate build, use the `test_diff` tool to spawn a differential test-agent. "
        f"It runs your `{CANDIDATE_PATH}` against a hidden reference oracle, returns validated "
        "failing cases (input + expected-vs-actual), and maintains a regression corpus on disk. "
        "Treat its output as dense ground-truth reward: fix the reported diffs, rebuild, and "
        "re-run `test_diff` until it reports no differences."
    )


def enable_differential_config(config: dict) -> dict:
    """Mutate a run config so the differential test-agent is enabled and the test_diff tool is exposed."""
    agent_config = config.setdefault("agent", {})
    differential_config = agent_config.setdefault("differential", {})
    differential_config["enabled"] = True

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    if "test_diff" not in tool_names:
        tool_names.append("test_diff")
    model_config["tool_names"] = tool_names
    return config


def snapshot_reference_binary(
    env: Environment,
    *,
    source: str = CANDIDATE_PATH,
    dest: str = REFERENCE_SNAPSHOT_PATH,
) -> dict:
    """Copy the reference ``./executable`` to a hidden path BEFORE the builder first compiles.

    Idempotent: skips the copy if the snapshot already exists, so it is safe to call once per
    instance regardless of restarts. Echoes ``SNAPSHOT_OK`` / ``SNAPSHOT_MISSING`` for logging.
    """
    command = (
        f'if [ ! -e "{dest}" ] && [ -e "{source}" ]; then '
        f'mkdir -p "$(dirname "{dest}")" && cp -p "{source}" "{dest}" && chmod +x "{dest}"; fi; '
        f'if [ -e "{dest}" ]; then echo SNAPSHOT_OK; else echo SNAPSHOT_MISSING; fi'
    )
    return env.execute({"command": command})
