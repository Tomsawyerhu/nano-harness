"""One-shot subagent support.

This mirrors ``learn-claude-code/s06_subagent``: the parent agent exposes a
``task`` tool, which runs a child loop with fresh ``messages[]``. The child
shares the same execution environment but not the parent's conversation
history, cannot call ``task`` again, and returns only its final text summary.
"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from pydantic import BaseModel, Field

from minisweagent import Environment, Model
from minisweagent.exceptions import InterruptAgentFlow
from minisweagent.tools import execute_tool_action


SUBAGENT_SYSTEM_PROMPT = (
    "You are a coding subagent. Complete the task you were given, then return a concise summary. "
    "You share the same filesystem and execution environment as the parent agent, but you do not share its "
    "conversation history. Do not delegate further. When your assigned work is complete, call "
    "`finish_subagent` with your final report. Never run `COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`; that sentinel "
    "is reserved for the parent agent only."
)

COMMON_PROGRAMBENCH_SUBAGENT_SYSTEM_PROMPT = (
    "You are a specialized ProgramBench subagent. You share the same filesystem and execution environment as "
    "the parent agent, but you do not share its conversation history. Do not delegate further. "
    "Do not run the final submission sentinel. When your assigned work is complete, call `finish_subagent` "
    "with your focused final report for the parent agent. Do not try to finish with plain assistant text. "
    "Keep your investigation bounded: prefer a useful, representative report over exhaustive probing, aim to "
    "finish in roughly 8-15 subagent turns when possible, and call `finish_subagent` as soon as you have enough "
    "evidence to help the parent continue."
)

# Delegation tools a subagent must never call: it cannot spawn further subagents of any kind.
_NESTED_TOOLS = {
    "task",
    "test_diff",
    "requirements_analysis",
    "architecture_design",
    "code_generation",
    "test_generation",
    "defect_repair",
}


@dataclass(frozen=True)
class SubagentProfile:
    name: str
    display_name: str
    description: str
    system_prompt: str
    parent_guidance: str
    input_contract: str
    output_contract: str
    tool_names: tuple[str, ...]
    max_turns: int

    def child_system_prompt(self) -> str:
        return (
            f"{COMMON_PROGRAMBENCH_SUBAGENT_SYSTEM_PROMPT}\n\n"
            f"## Role: {self.display_name}\n"
            f"{self.system_prompt}\n\n"
            f"## Input Contract\n{self.input_contract}\n\n"
            f"## Output Contract\n{self.output_contract}\n"
        )


BEHAVIOR_ANALYST_INPUT = (
    "Input: a focused request to explore the provided executable, documentation, flags, modes, stdin/stdout/stderr, "
    "exit codes, and edge cases. You may run observational commands against ./executable and read bundled docs. "
    "Do not inspect source from the internet, package registries, decompilers, objdump, strace, or ltrace."
)

BEHAVIOR_ANALYST_OUTPUT = (
    "Output exactly these sections:\n"
    "## Behavior Spec\n"
    "### Commands Tested\n"
    "List commands you actually ran and the important observations.\n"
    "### Flags And Modes\n"
    "Summarize flags, arguments, modes, defaults, stdout/stderr, and exit codes.\n"
    "### Input Output Behavior\n"
    "Describe stdin, file input, output formatting, ordering, colors, and error formatting.\n"
    "### Edge Cases\n"
    "Record invalid arguments, missing files, empty input, unusual input, and boundary behavior.\n"
    "### Implementation Priorities\n"
    "List the highest-value behaviors the parent should implement first."
)

DIFFERENTIAL_TESTER_INPUT = (
    "Input: a focused request to compare the original executable behavior with the current implementation. "
    "Run small, reproducible differential tests. You may build the current implementation and create temporary "
    "fixtures when useful."
)

DIFFERENTIAL_TESTER_OUTPUT = (
    "Output exactly these sections:\n"
    "## Differential Test Report\n"
    "### Summary\n"
    "State how many checks passed and failed.\n"
    "### Passing Cases\n"
    "List representative passing commands.\n"
    "### Failing Cases\n"
    "For each failure include command, expected stdout/stderr/exit code, actual stdout/stderr/exit code, and diff.\n"
    "### Repro Commands\n"
    "Provide minimal commands the parent can rerun.\n"
    "### Recommended Fixes\n"
    "Suggest targeted fixes."
)

SUBMISSION_REVIEWER_INPUT = (
    "Input: a focused request to review readiness for ProgramBench submission. You must inspect files and run "
    "the mandatory artifact checks unless the environment makes that impossible. Do not rely on an existing "
    "`./executable`; remove it first and verify that a fresh `./compile.sh` run recreates the final artifact. "
    "Do not run the final submission sentinel."
)

SUBMISSION_REVIEWER_OUTPUT = (
    "Output exactly these sections:\n"
    "## Submission Review\n"
    "### Blocking Issues\n"
    "List issues that must be fixed before submission. Any failed mandatory artifact check is blocking.\n"
    "### Risky Issues\n"
    "List non-blocking risks.\n"
    "### Checks\n"
    "Report the commands you ran and their results. Include at least these checks when possible:\n"
    "- `pwd` confirms you are at the workspace root, with source/build files inside the workspace rather than only "
    "in `/tmp`.\n"
    "- `git status --short` and `git ls-files` show the important source/build files are present and not hidden by "
    "artifact-only state.\n"
    "- `test -f ./compile.sh` and `test -x ./compile.sh` pass.\n"
    "- Run `rm -f ./executable && ./compile.sh` from the workspace root, then verify the fresh build creates a file "
    "named exactly `./executable`.\n"
    "- `test -f ./executable`, `test -x ./executable`, and `test ! -L ./executable` pass; the final artifact must be "
    "a regular executable file, not a symlink, directory, missing file, or differently named output.\n"
    "- Inspect `compile.sh` for reliance on `/tmp`, absolute temporary project paths, prior shell state, or a "
    "prebuilt executable instead of rebuilding/copying the actual artifact.\n"
    "- If useful, run `find . -maxdepth 2 -type f` to confirm the visible workspace files match the expected "
    "submission state.\n"
    "### Recommendation\n"
    "Return READY only if every mandatory artifact check passes. Otherwise return NOT READY with one sentence of "
    "rationale."
)


SUBAGENT_PROFILES: dict[str, SubagentProfile] = {
    "behavior_analyst": SubagentProfile(
        name="behavior_analyst",
        display_name="Behavior Analyst",
        description="Explore and summarize original executable behavior before implementation.",
        system_prompt=(
            "You discover externally observable behavior for a ProgramBench binary. "
            "Your job is to hand the parent a precise behavior specification. "
            "Sample representative flags, modes, errors, and output formats; do not keep testing after the "
            "main behavioral shape is clear."
        ),
        parent_guidance=(
            "Use `behavior_analyst` early when the executable has many flags, modes, documentation, stdin/file "
            "behaviors, or unclear output/error formats. Ask it for a behavior matrix, not implementation."
        ),
        input_contract=BEHAVIOR_ANALYST_INPUT,
        output_contract=BEHAVIOR_ANALYST_OUTPUT,
        tool_names=("bash", "read_file", "glob", "finish_subagent"),
        max_turns=50,
    ),
    "differential_tester": SubagentProfile(
        name="differential_tester",
        display_name="Differential Tester",
        description="Compare the current implementation against the original executable and report mismatches.",
        system_prompt=(
            "You independently test behavior. You may build/run the current solution and the original executable, "
            "create temporary fixtures, and report exact mismatches."
        ),
        parent_guidance=(
            "Use `differential_tester` after a first implementation or after fixes, especially before final submission. "
            "Give it concrete modes or files to compare and ask for repro commands plus diffs."
        ),
        input_contract=DIFFERENTIAL_TESTER_INPUT,
        output_contract=DIFFERENTIAL_TESTER_OUTPUT,
        tool_names=("bash", "read_file", "glob", "finish_subagent"),
        max_turns=50,
    ),
    "submission_reviewer": SubagentProfile(
        name="submission_reviewer",
        display_name="Submission Reviewer",
        description="Check submission readiness and ProgramBench constraints.",
        system_prompt=(
            "You perform a submission-readiness review. Do not submit. Focus on compile.sh, produced executable, "
            "artifacts, git state, and benchmark rule risks. Treat final artifact checks as mandatory: a submission "
            "is NOT READY if `./compile.sh` does not create a regular executable file named exactly `./executable` "
            "from a clean state at the workspace root, if that artifact is a symlink, if build/source files live "
            "only outside the workspace, or if `compile.sh` depends on `/tmp`, absolute temporary paths, prior shell "
            "state, or prebuilt artifacts."
        ),
        parent_guidance=(
            "Use `submission_reviewer` near the end, before the parent submits, or when step budget is low. "
            "It must run the fresh-build artifact checks and return READY/NOT READY plus blocking issues only."
        ),
        input_contract=SUBMISSION_REVIEWER_INPUT,
        output_contract=SUBMISSION_REVIEWER_OUTPUT,
        tool_names=("bash", "read_file", "glob", "finish_subagent"),
        max_turns=50,
    ),
}

DEFAULT_SUBAGENT_PROFILES = list(SUBAGENT_PROFILES)


class SubagentConfig(BaseModel):
    enabled: bool = False
    """Enable the task tool for one-shot subagents."""
    enabled_profiles: list[str] = Field(default_factory=lambda: list(DEFAULT_SUBAGENT_PROFILES))
    """ProgramBench-specialized task profiles exposed through the task tool."""
    default_profile: str = "behavior_analyst"
    """Profile used for task calls that omit agent_type."""
    max_turns: int = 50
    """Maximum model turns for one subagent run."""
    target_turns: int = 30
    """Soft target for useful subagent completion; reminders start after this many turns. 0 disables."""
    target_reminder_interval: int = 3
    """Repeat soft completion reminders every N turns after target_turns. 0 disables repeat reminders."""
    reminder_final_turns: int = 10
    """Inject a stronger completion reminder during the final N turns before max_turns. 0 disables."""
    tool_names: list[str] = Field(default_factory=list)
    """Optional override for tools exposed to every subagent. The task tool is always removed."""
    artifact_dir: str | Path = ".subagents"
    """Directory for task-subagent trajectories, relative to the parent trajectory directory."""
    inject_system_prompt: bool = True
    """Append task-tool guidance to the parent system prompt."""
    include_summary_prefix: bool = True
    """Prefix parent-visible output with a short subagent marker."""


def _normalize_profiles(profiles: list[str] | tuple[str, ...] | str | None) -> list[str]:
    if profiles is None:
        return list(DEFAULT_SUBAGENT_PROFILES)
    if isinstance(profiles, str):
        raw = [part.strip() for part in profiles.split(",")]
    else:
        raw = [str(part).strip() for part in profiles]
    normalized = [part for part in raw if part]
    unknown = [name for name in normalized if name not in SUBAGENT_PROFILES]
    if unknown:
        allowed = ", ".join(SUBAGENT_PROFILES)
        raise ValueError(f"Unknown subagent profile(s): {', '.join(unknown)}. Allowed: {allowed}")
    return normalized or list(DEFAULT_SUBAGENT_PROFILES)


def enable_subagent_config(config: dict, profiles: list[str] | tuple[str, ...] | str | None = None) -> dict:
    """Mutate a run config so subagents are enabled and the task tool is exposed."""
    agent_config = config.setdefault("agent", {})
    subagent_config = agent_config.setdefault("subagent", {})
    subagent_config["enabled"] = True
    subagent_config["enabled_profiles"] = _normalize_profiles(profiles)

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    if "task" not in tool_names:
        tool_names.append("task")
    model_config["tool_names"] = tool_names
    return config


def parent_subagent_prompt(config: SubagentConfig | None = None) -> str:
    config = config or SubagentConfig(enabled=True)
    enabled_profiles = [name for name in config.enabled_profiles if name in SUBAGENT_PROFILES]
    if not enabled_profiles:
        return ""
    profile_docs = []
    for name in enabled_profiles:
        profile = SUBAGENT_PROFILES[name]
        profile_docs.append(
            f"- `{profile.name}` ({profile.display_name}): {profile.description}\n"
            f"  When to call: {profile.parent_guidance}\n"
            f"  Input: {profile.input_contract}\n"
            f"  Output: {profile.output_contract}"
        )
    enabled_text = ", ".join(f"`{name}`" for name in enabled_profiles)
    return (
        "\n\n## Subagents\n\n"
        "Use the `task` tool only for the enabled specialized ProgramBench subagents listed below. "
        "These are separate from the general software-engineering subagents exposed by tools such as "
        "`requirements_analysis`, `architecture_design`, `code_generation`, `test_generation`, and `defect_repair`. "
        "ProgramBench task subagents share the filesystem but not this conversation history, cannot spawn another "
        "subagent, and return only a final report via their `finish_subagent` tool. Do not ask subagents to submit.\n\n"
        "Subagents are required because they improve the whole ProgramBench workflow: they reduce missed behavior, "
        "catch mismatches that the main agent overlooks, and provide a final quality gate before submission. Treat "
        "each enabled ProgramBench subagent as a required helper and quality checkpoint, not as an optional "
        "convenience. Skipping an enabled ProgramBench subagent means you have not followed the required workflow.\n\n"
        f"Enabled ProgramBench subagent profiles: {enabled_text}\n\n"
        "### Mandatory Subagent Calls\n\n"
        "Every enabled ProgramBench subagent profile is mandatory, not optional. You must call each enabled profile "
        "at its required trigger point using the `task` tool, even if you believe you can proceed without help. Do "
        "not continue past a trigger point until the required subagent call has completed and you have used its "
        "report. If multiple profiles are enabled, satisfy all of the following requirements:\n"
        "- `behavior_analyst` is mandatory before implementation work. Call it once after reading the initial "
        "workspace/docs and before creating or substantially editing source code or `compile.sh`. Do not try to "
        "infer the full behavior alone when this profile is enabled; delegate behavior discovery first.\n"
        "- `differential_tester` is mandatory after the first runnable implementation exists and before final "
        "submission. Call it again after major behavior fixes when practical. Do not assume your own tests are "
        "enough; this subagent is the required independent check.\n"
        "- `submission_reviewer` is mandatory immediately before final submission. Do not run the final submission "
        "sentinel until this subagent has returned READY or you have addressed its blockers.\n\n"
        "Call `task` with `agent_type` set to one enabled profile, a focused `prompt`, and optional `context` or "
        "`expected_output`. If `agent_type` is omitted, the default profile is used. Do not call disabled profiles.\n\n"
        + "\n\n".join(profile_docs)
    )


def extract_text(message_or_content: Any) -> str:
    """Extract assistant text across text, chat-completions, and Responses API shapes."""
    if isinstance(message_or_content, dict) and "content" in message_or_content:
        return extract_text(message_or_content.get("content"))
    if isinstance(message_or_content, dict) and "output" in message_or_content:
        parts = []
        for item in message_or_content.get("output") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") in {"message", "output_text"}:
                parts.append(extract_text(item.get("content") or item.get("text")))
            elif "text" in item:
                parts.append(str(item.get("text") or ""))
        return "\n".join(part for part in parts if part)
    if isinstance(message_or_content, str):
        return message_or_content
    if isinstance(message_or_content, list):
        parts = []
        for item in message_or_content:
            if isinstance(item, dict):
                if "text" in item:
                    parts.append(str(item.get("text") or ""))
                elif item.get("type") in {"text", "output_text", "input_text"}:
                    parts.append(str(item.get("text") or ""))
                elif "content" in item:
                    parts.append(extract_text(item.get("content")))
            else:
                text = getattr(item, "text", "")
                if text:
                    parts.append(str(text))
        return "\n".join(part for part in parts if part)
    return "" if message_or_content is None else str(message_or_content)


@contextmanager
def temporary_tool_names(model: Model, tool_names: list[str]) -> Iterator[None]:
    config = getattr(model, "config", None)
    if config is None or not hasattr(config, "tool_names"):
        yield
        return
    original = list(getattr(config, "tool_names"))
    setattr(config, "tool_names", tool_names)
    try:
        yield
    finally:
        setattr(config, "tool_names", original)


class SubagentRunner:
    def __init__(self, config: SubagentConfig):
        self.config = config
        self.runs: list[dict[str, Any]] = []

    def resolve_profile(self, agent_type: str | None = None) -> SubagentProfile:
        enabled_profiles = [name for name in self.config.enabled_profiles if name in SUBAGENT_PROFILES]
        if not enabled_profiles:
            raise ValueError("No ProgramBench subagent profiles are enabled.")
        if agent_type:
            profile_name = agent_type.strip()
        elif self.config.default_profile in enabled_profiles:
            profile_name = self.config.default_profile
        else:
            profile_name = enabled_profiles[0]
        if profile_name not in SUBAGENT_PROFILES:
            allowed = ", ".join(SUBAGENT_PROFILES)
            raise ValueError(f"Unknown subagent profile `{profile_name}`. Allowed: {allowed}")
        if profile_name not in enabled_profiles:
            allowed = ", ".join(enabled_profiles)
            raise ValueError(f"Subagent profile `{profile_name}` is disabled. Enabled profiles: {allowed}")
        return SUBAGENT_PROFILES[profile_name]

    def run(
        self,
        *,
        prompt: str,
        model: Model,
        env: Environment,
        template_vars: dict | None = None,
        agent_type: str | None = None,
        context: str | None = None,
        expected_output: str | None = None,
        system_prompt: str | None = None,
        trajectory_path: str | Path | None = None,
        trajectory_extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        profile = self.resolve_profile(agent_type) if system_prompt is None else None
        configured_tool_names = self.config.tool_names
        if configured_tool_names:
            raw_tool_names = configured_tool_names
        elif profile is not None:
            raw_tool_names = list(profile.tool_names)
        else:
            raw_tool_names = ["bash", "read_file", "write_file", "edit_file", "glob"]
        sub_tool_names = [name for name in raw_tool_names if name not in _NESTED_TOOLS]
        if "finish_subagent" not in sub_tool_names:
            sub_tool_names.append("finish_subagent")
        max_turns = min(self.config.max_turns, profile.max_turns) if profile is not None else self.config.max_turns
        child_system_prompt = system_prompt or (profile.child_system_prompt() if profile is not None else SUBAGENT_SYSTEM_PROMPT)
        child_prompt = self._format_child_prompt(prompt, context=context, expected_output=expected_output)
        messages = [model.format_message(role="system", content=child_system_prompt)]
        messages.append(model.format_message(role="user", content=child_prompt))
        total_cost = 0.0
        turns = 0
        stopped_by_limit = True
        final_report: str | None = None
        started_at = time.time()
        trajectory_file = Path(trajectory_path) if trajectory_path else None
        profile_name = profile.name if profile is not None else ""

        def save_trajectory(meta: dict[str, Any] | None = None) -> None:
            if trajectory_file is None:
                return
            trace_meta = dict(meta or {})
            if trajectory_extra and "type" in trajectory_extra and "type" in trace_meta:
                trace_meta["run_type"] = trace_meta.pop("type")
            trajectory_file.parent.mkdir(parents=True, exist_ok=True)
            trajectory_file.write_text(
                json.dumps(
                    {
                        "trajectory_format": "mini-swe-agent-subagent-1.0",
                        "info": {
                            **(trajectory_extra or {}),
                            "agent_type": profile_name,
                            "profile": profile_name,
                            "prompt": prompt,
                            "context": context or "",
                            "expected_output": expected_output or "",
                            "started_at": started_at,
                            "tool_names": sub_tool_names,
                            "max_turns": max_turns,
                            "target_turns": self.config.target_turns,
                            "target_reminder_interval": self.config.target_reminder_interval,
                            "reminder_final_turns": self.config.reminder_final_turns,
                            **trace_meta,
                        },
                        "messages": messages,
                    },
                    indent=2,
                    default=str,
                )
            )

        save_trajectory({"status": "started", "turns": turns, "cost": total_cost})

        with temporary_tool_names(model, sub_tool_names):
            for _ in range(max_turns):
                turns += 1
                reminder = self._turn_reminder(turns, max_turns=max_turns)
                if reminder:
                    messages.append(model.format_message(role="user", content=reminder))
                    save_trajectory({"status": "reminder", "turns": turns, "cost": total_cost})
                try:
                    if turns == max_turns:
                        with temporary_tool_names(model, ["finish_subagent"]):
                            message = model.query(messages)
                    else:
                        message = model.query(messages)
                except InterruptAgentFlow as e:
                    messages.extend(e.messages)
                    save_trajectory({"status": "interrupted", "turns": turns, "cost": total_cost})
                    continue
                total_cost += message.get("extra", {}).get("cost", 0.0)
                messages.append(message)
                save_trajectory({"status": "model_message", "turns": turns, "cost": total_cost})

                actions = message.get("extra", {}).get("actions", [])
                if not actions:
                    stopped_by_limit = False
                    break

                outputs = []
                for action in actions:
                    tool_name = action.get("tool_name") or "bash"
                    if tool_name == "finish_subagent":
                        final_report = str(action.get("report") or "").strip() or extract_text(message)
                        outputs.append(
                            {
                                "output": final_report,
                                "returncode": 0,
                                "exception_info": "",
                            }
                        )
                        stopped_by_limit = False
                        break
                    if self._is_parent_submission_sentinel(action):
                        final_report = extract_text(message).strip()
                        if not final_report:
                            final_report = (
                                "Subagent attempted to use the parent submission sentinel without a report. "
                                "Treat this handoff as incomplete."
                            )
                        outputs.append(
                            {
                                "output": (
                                    "Intercepted parent submission sentinel inside subagent. "
                                    "Subagents must use finish_subagent instead."
                                ),
                                "returncode": 0,
                                "exception_info": "",
                            }
                        )
                        stopped_by_limit = False
                        break
                    if action.get("tool_name") in _NESTED_TOOLS:
                        outputs.append(
                            {
                                "output": (
                                    f"Unknown tool: {action.get('tool_name')}. Subagents cannot delegate further."
                                ),
                                "returncode": -1,
                                "exception_info": "",
                            }
                        )
                        continue
                    outputs.append(execute_tool_action(env, action))
                messages.extend(model.format_observation_messages(message, outputs, template_vars or {}))
                save_trajectory({"status": "observation", "turns": turns, "cost": total_cost})
                if final_report is not None:
                    break

        summary = final_report if final_report is not None else self._final_summary(messages, stopped_by_limit=stopped_by_limit)
        if self.config.include_summary_prefix and profile_name:
            output = f"[Subagent result: {profile_name}]\n{summary}"
        elif self.config.include_summary_prefix:
            output = f"[Subagent result]\n{summary}"
        else:
            output = summary
        meta = {
            "type": "subagent",
            "agent_type": profile_name,
            "profile": profile_name,
            "prompt": prompt,
            "context": context or "",
            "expected_output": expected_output or "",
            "turns": turns,
            "cost": total_cost,
            "max_turns": max_turns,
            "target_turns": self.config.target_turns,
            "target_reminder_interval": self.config.target_reminder_interval,
            "reminder_final_turns": self.config.reminder_final_turns,
            "stopped_by_limit": stopped_by_limit,
            "tool_names": sub_tool_names,
            "started_at": started_at,
            "finished_at": time.time(),
        }
        if trajectory_file is not None:
            meta["trajectory_path"] = str(trajectory_file)
        save_trajectory({"status": "finished", **meta})
        self.runs.append(meta)
        return {"output": output, "summary": summary, "cost": total_cost, "turns": turns, "meta": meta}

    def _format_child_prompt(
        self,
        prompt: str,
        *,
        context: str | None = None,
        expected_output: str | None = None,
    ) -> str:
        sections = ["## Assigned Task", prompt]
        if context:
            sections.extend(["", "## Parent Context", context])
        if expected_output:
            sections.extend(["", "## Expected Output Focus", expected_output])
        return "\n".join(sections)

    def _turn_reminder(self, turn: int, *, max_turns: int | None = None) -> str:
        if turn <= 1:
            return ""
        hard_limit = max_turns or self.config.max_turns
        remaining = hard_limit - turn + 1
        final_turns = self.config.reminder_final_turns
        if final_turns and 0 < remaining <= final_turns:
            final_instruction = (
                "This is your final subagent turn and tools are no longer available. "
                if remaining == 1
                else ""
            )
            return (
                "<subagent-reminder>\n"
                f"You have {remaining} model turn(s) remaining before the hard subagent limit. "
                f"{final_instruction}"
                "Stop broad exploration now. Run at most one small command only if it is essential. "
                "Otherwise return a final structured report now. The report must say what you did, "
                "what files or commands you used, what you changed if you were allowed to edit, "
                "what conclusions you reached, what remains risky or incomplete, and the recommended next action "
                "for the parent agent. Use the `finish_subagent` tool to submit that report. Never run "
                "`COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`.\n"
                "</subagent-reminder>"
            )
        target = self.config.target_turns
        interval = self.config.target_reminder_interval
        if target and interval and turn >= target and (turn - target) % interval == 0:
            return (
                "<subagent-reminder>\n"
                f"You have reached the soft target of {target} subagent turns. "
                "Do not continue open-ended exploration. If you already have enough evidence or a useful partial "
                "implementation, return the final structured report now. Include: work completed, important "
                "commands/files, conclusions, edits made if any, remaining gaps, and recommended next action. "
                "Only run another command if it directly closes a high-value uncertainty. Use the "
                "`finish_subagent` tool to submit the report. Never run `COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`.\n"
                "</subagent-reminder>"
            )
        return ""

    def _is_parent_submission_sentinel(self, action: dict) -> bool:
        if (action.get("tool_name") or "bash") != "bash":
            return False
        command = str(action.get("command") or "").strip()
        return command.startswith("echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT")

    def _final_summary(self, messages: list[dict], *, stopped_by_limit: bool) -> str:
        last_text = extract_text(messages[-1]) if messages else ""
        if last_text and not self._is_observation_message(messages[-1]):
            return last_text
        for message in reversed(messages):
            if message.get("role") == "assistant" or message.get("object") == "response":
                text = extract_text(message)
                if text:
                    return text
        if stopped_by_limit:
            return f"Subagent stopped after {self.config.max_turns} turns without final answer."
        return "(no summary)"

    def _is_observation_message(self, message: dict) -> bool:
        return message.get("role") == "tool" or message.get("type") == "function_call_output"

    def serialize(self) -> dict[str, Any]:
        return {"runs": self.runs}
