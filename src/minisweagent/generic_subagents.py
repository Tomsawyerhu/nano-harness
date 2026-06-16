"""Optional software-engineering specialist subagents.

Unlike a fixed multi-agent pipeline, these are callable specialist tools. The
parent agent decides when a task is complex enough to delegate, and each
specialist gets a fresh context, a bounded tool set, and a concrete output
contract.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from minisweagent import package_dir


GenericSubagentName = Literal["requirements", "architecture", "code", "test", "repair"]

GENERIC_SUBAGENT_TOOL_NAMES = [
    "requirements_analysis",
    "architecture_design",
    "code_generation",
    "test_generation",
    "defect_repair",
]


class SpecialistSubagentConfig(BaseModel):
    enabled: bool = True
    """Enable this specialist when the parent generic subagent suite is enabled."""
    max_turns: int = 50
    """Maximum model turns for one specialist run."""
    tool_names: list[str] = Field(default_factory=lambda: ["bash", "read_file", "glob", "finish_subagent"])
    """Tools exposed to the specialist."""
    skill_names: list[str] = Field(default_factory=list)
    """Curated skill snippets loaded into this specialist's system prompt."""


class GenericSubagentsConfig(BaseModel):
    enabled: bool = False
    """Expose general software-engineering specialist subagents to the parent agent."""
    inject_system_prompt: bool = True
    """Append delegation guidance to the parent system prompt."""
    artifact_dir: str | Path = ".generic_subagents"
    """Directory for specialist handoff artifacts, relative to the trajectory directory."""
    requirements: SpecialistSubagentConfig = Field(
        default_factory=lambda: SpecialistSubagentConfig(
            max_turns=50,
            tool_names=["bash", "read_file", "glob", "finish_subagent"],
            skill_names=["evidence-backed-prd", "acceptance-criteria"],
        )
    )
    architecture: SpecialistSubagentConfig = Field(
        default_factory=lambda: SpecialistSubagentConfig(
            max_turns=50,
            tool_names=["bash", "read_file", "glob", "finish_subagent"],
            skill_names=["architecture-boundaries", "design-tradeoffs"],
        )
    )
    code: SpecialistSubagentConfig = Field(
        default_factory=lambda: SpecialistSubagentConfig(
            max_turns=50,
            tool_names=["bash", "read_file", "write_file", "edit_file", "glob", "finish_subagent"],
            skill_names=["implementation-discipline", "implementation-review"],
        )
    )
    test: SpecialistSubagentConfig = Field(
        default_factory=lambda: SpecialistSubagentConfig(
            max_turns=50,
            tool_names=[
                "bash",
                "read_file",
                "write_file",
                "edit_file",
                "glob",
                "differential_run",
                "byte_mutate",
                "fuzz_campaign",
                "regression_corpus",
                "finish_subagent",
            ],
            skill_names=["oracle-backed-testing", "fuzzing-harness", "regression-corpus"],
        )
    )
    repair: SpecialistSubagentConfig = Field(
        default_factory=lambda: SpecialistSubagentConfig(
            max_turns=50,
            tool_names=["bash", "read_file", "write_file", "edit_file", "glob", "finish_subagent"],
            skill_names=["systematic-debugging", "failure-triage"],
        )
    )


SPECIALIST_SYSTEM_PROMPTS: dict[GenericSubagentName, str] = {
    "requirements": (
        "You are a requirements-analysis subagent for software-engineering tasks. "
        "Clarify what must be true before implementation. Read only the files/logs needed. "
        "Do not edit files. Separate observed facts from assumptions.\n\n"
        "Return a concise report with exactly these sections:\n"
        "1. Confirmed requirements\n"
        "2. Non-goals and constraints\n"
        "3. Acceptance criteria\n"
        "4. Relevant files and evidence\n"
        "5. Open questions or risky assumptions\n"
        "6. Recommended next action"
    ),
    "architecture": (
        "You are an architecture-design subagent for software-engineering tasks. "
        "Design the technical approach before implementation. Read the relevant code and docs, "
        "but do not edit files. Focus on module boundaries, interfaces, data/control flow, "
        "compatibility constraints, and implementation sequencing.\n\n"
        "Return a concise report with exactly these sections:\n"
        "1. Current architecture facts\n"
        "2. Proposed design\n"
        "3. Module boundaries and interfaces\n"
        "4. Data/control flow\n"
        "5. Alternatives considered\n"
        "6. Risks and migration constraints\n"
        "7. Implementation plan for code_generation"
    ),
    "code": (
        "You are a code-generation subagent. Implement the requested behavior with minimal, "
        "repo-consistent changes. Prefer existing patterns and helper APIs. Do not broaden scope "
        "or edit tests just to hide implementation defects.\n\n"
        "Return a concise report with exactly these sections:\n"
        "1. Changes made\n"
        "2. Files touched\n"
        "3. Behavioral assumptions\n"
        "4. Verification performed or still needed\n"
        "5. Handoff notes"
    ),
    "test": (
        "You are a test-generation subagent. Produce trustworthy validation for the current "
        "software-engineering task. Use the strongest available oracle: explicit specs, existing "
        "behavior, reference implementations, differential runs, regression logs, or documented "
        "invariants. Never invent expected behavior; label assumptions when an oracle is weak. "
        "Use fuzzing/differential tools when they fit the target.\n\n"
        "Return a concise report with exactly these sections:\n"
        "1. Oracle used\n"
        "2. Tests or cases generated\n"
        "3. Commands run and results\n"
        "4. Confirmed failures or coverage gaps\n"
        "5. Reproduction steps\n"
        "6. Recommended next action"
    ),
    "repair": (
        "You are a defect-repair subagent. Start from a concrete failure report, reproduce or "
        "inspect the failure, identify root cause, and make the smallest targeted fix. Do not "
        "delete or weaken failing tests unless the parent explicitly asks.\n\n"
        "Return a concise report with exactly these sections:\n"
        "1. Failure reproduced or evidence inspected\n"
        "2. Root cause\n"
        "3. Fix made\n"
        "4. Verification\n"
        "5. Residual risk"
    ),
}

SPECIALIST_REPORT_REQUIREMENT = (
    "\n\nWhen you are ready to return to the parent agent, call the `finish_subagent` tool with the final report "
    "in its `report` argument. Do not use `COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`; that sentinel is reserved for "
    "the parent agent's final submission and must never be run by a subagent. The final report must make clear "
    "what you did, what files/commands/evidence you used, what you changed if your role allowed edits, what "
    "conclusions you reached, what remains incomplete or risky, and the recommended next action for the parent "
    "agent. Prefer a useful bounded report over exhausting every possible probe."
)

_SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _skills_dir(name: GenericSubagentName) -> Path:
    return package_dir / "config" / "generic_subagents" / "skills" / name


def load_specialist_skills(name: GenericSubagentName, skill_names: list[str]) -> str:
    """Load curated package skill snippets for a specialist prompt."""
    sections = []
    for skill_name in skill_names:
        if not _SKILL_NAME_PATTERN.match(skill_name):
            raise ValueError(f"Invalid generic subagent skill name: {skill_name!r}")
        path = _skills_dir(name) / f"{skill_name}.md"
        if not path.is_file():
            raise FileNotFoundError(f"Unknown generic subagent skill {name}/{skill_name}")
        sections.append(path.read_text(encoding="utf-8").strip())
    if not sections:
        return ""
    return "\n\n## Loaded Specialist Skills\n\n" + "\n\n---\n\n".join(sections)


def specialist_system_prompt(name: GenericSubagentName, config: SpecialistSubagentConfig) -> str:
    return SPECIALIST_SYSTEM_PROMPTS[name] + SPECIALIST_REPORT_REQUIREMENT + load_specialist_skills(name, config.skill_names)


def parent_generic_subagents_prompt() -> str:
    return (
        "\n\n## Generic software-engineering subagents\n\n"
        "You may call generic specialist subagents when they are useful; this is not a fixed pipeline. "
        "Use `requirements_analysis` for ambiguous goals, `architecture_design` for cross-module design or "
        "new abstraction/interface decisions, `code_generation` for scoped implementation work, `test_generation` "
        "for trustworthy tests/fuzzing/differential validation, and `defect_repair` for concrete failures. "
        "Skip them for simple tasks. Each subagent has fresh context, a bounded tool set, and returns a structured "
        "handoff report.\n\n"
        "Routing guidance:\n"
        "- Call `requirements_analysis` when requirements, acceptance criteria, non-goals, or evidence are unclear.\n"
        "- Call `architecture_design` when the task spans modules, changes interfaces, introduces abstractions, or has multiple plausible designs.\n"
        "- Call `code_generation` when the implementation target is clear but isolated fresh-context coding would help.\n"
        "- Call `test_generation` after implementation, when validation is weak, or when fuzzing/differential testing can provide a stronger oracle.\n"
        "- Call `defect_repair` only when you have a concrete failing command, test, stack trace, or failure report.\n"
        "For simple local edits, do the work yourself and skip specialist delegation."
    )


def enable_generic_subagents_config(config: dict) -> dict:
    """Mutate a run config so generic specialist subagents are enabled and exposed."""
    agent_config = config.setdefault("agent", {})
    generic_config = agent_config.setdefault("generic_subagents", {})
    generic_config["enabled"] = True

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    for name in GENERIC_SUBAGENT_TOOL_NAMES:
        if name not in tool_names:
            tool_names.append(name)
    model_config["tool_names"] = tool_names
    return config


def specialist_prompt_from_action(action: dict, *, default: str) -> str:
    prompt = str(action.get("prompt") or action.get("description") or "").strip()
    context = str(action.get("context") or "").strip()
    failure_report = str(action.get("failure_report") or "").strip()
    target_files = action.get("target_files") or []
    if not prompt:
        prompt = default
    if target_files:
        prompt += "\n\nTarget files:\n" + "\n".join(f"- {path}" for path in target_files)
    if failure_report:
        prompt += f"\n\nFailure report:\n{failure_report}"
    if context:
        prompt += f"\n\nAdditional context:\n{context}"
    return prompt


def parse_specialist_sections(output: str) -> dict[str, str]:
    """Best-effort parse of numbered specialist handoff sections."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    marker = re.compile(r"^\s*(?:(?:#+\s*)|(?:\d+[\.)]\s*))([A-Z][A-Za-z /-]+):?\s*$|^\s*([A-Z][A-Za-z /-]+):\s*$")
    for line in output.splitlines():
        match = marker.match(line)
        if match:
            title = (match.group(1) or match.group(2)).strip().lower().replace(" ", "_").replace("/", "_")
            current = re.sub(r"[^a-z0-9_-]+", "", title)
            sections.setdefault(current, [])
            continue
        if current:
            sections[current].append(line)
    return {key: "\n".join(value).strip() for key, value in sections.items() if "\n".join(value).strip()}


def write_specialist_artifact(
    *,
    base_dir: Path,
    artifact_dir: str | Path,
    specialist: str,
    prompt: str,
    output: str,
    meta: dict[str, Any],
) -> dict[str, str]:
    """Persist specialist handoff output as JSON + Markdown and return paths."""
    root = Path(artifact_dir)
    if not root.is_absolute():
        root = base_dir / root
    target_dir = root / specialist
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time() * 1000)
    base = target_dir / f"{stamp}_{len(list(target_dir.glob('*.json'))):04d}"
    record = {
        "specialist": specialist,
        "prompt": prompt,
        "output": output,
        "sections": parse_specialist_sections(output),
        "meta": meta,
        "created_at": time.time(),
    }
    json_path = base.with_suffix(".json")
    md_path = base.with_suffix(".md")
    json_path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    md_path.write_text(
        f"# {specialist} specialist handoff\n\n## Prompt\n\n{prompt}\n\n## Output\n\n{output}\n",
        encoding="utf-8",
    )
    return {"json": str(json_path), "markdown": str(md_path)}


def specialist_artifact_root(*, base_dir: Path, artifact_dir: str | Path, specialist: str) -> Path:
    """Return the artifact directory for one specialist, creating it if needed."""
    root = Path(artifact_dir)
    if not root.is_absolute():
        root = base_dir / root
    target_dir = root / specialist
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


__all__ = [
    "SPECIALIST_SYSTEM_PROMPTS",
    "GENERIC_SUBAGENT_TOOL_NAMES",
    "GenericSubagentsConfig",
    "enable_generic_subagents_config",
    "load_specialist_skills",
    "parse_specialist_sections",
    "parent_generic_subagents_prompt",
    "specialist_prompt_from_action",
    "specialist_system_prompt",
    "specialist_artifact_root",
    "write_specialist_artifact",
]
