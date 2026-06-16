"""One-shot subagent task tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


SUBAGENT_TYPES = ["behavior_analyst", "differential_tester", "submission_reviewer"]


class TaskTool(BaseTool):
    name = "task"
    description = (
        "Launch an enabled specialized ProgramBench subagent with fresh context. "
        "Use behavior_analyst for executable behavior discovery, differential_tester for original-vs-current "
        "comparison, and submission_reviewer for final readiness checks. "
        "These ProgramBench subagents are separate from general software-engineering specialist tools such as "
        "requirements_analysis, architecture_design, code_generation, test_generation, and defect_repair. "
        "Subagents cannot call task again and return only their final report."
    )
    parameters = {
        "type": "object",
        "properties": {
            "agent_type": {
                "type": "string",
                "enum": SUBAGENT_TYPES,
                "description": (
                    "Specialized ProgramBench subagent profile to run: behavior_analyst before implementation, "
                    "differential_tester after implementation/fixes, or submission_reviewer before final submit."
                ),
            },
            "prompt": {
                "type": "string",
                "description": "Detailed instructions for the subagent.",
            },
            "description": {
                "type": "string",
                "description": "Short description of the subtask. Used as the prompt if prompt is omitted.",
            },
            "context": {
                "type": "string",
                "description": "Optional concise parent context: relevant files, known facts, commands, or constraints.",
            },
            "expected_output": {
                "type": "string",
                "description": "Optional output focus or checklist the subagent must cover.",
            },
        },
    }

    def validate(self, args: dict[str, Any]) -> str:
        if not str(args.get("prompt") or args.get("description") or "").strip():
            return "Missing required argument for task: provide `prompt` or `description`."
        agent_type = str(args.get("agent_type") or "").strip()
        if agent_type and agent_type not in SUBAGENT_TYPES:
            return f"Unknown task agent_type `{agent_type}`. Allowed: {', '.join(SUBAGENT_TYPES)}."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": "task is handled by the agent subagent runner.",
            "returncode": 0,
            "exception_info": "",
        }


TOOL = TaskTool()
