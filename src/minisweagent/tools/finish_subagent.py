"""Completion tool for subagent handoffs."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class FinishSubagentTool(BaseTool):
    name = "finish_subagent"
    description = (
        "Finish the current subagent run and return a structured report to the parent agent. "
        "Use this instead of any task/submission sentinel when the subagent's assigned work is complete."
    )
    parameters = {
        "type": "object",
        "properties": {
            "report": {
                "type": "string",
                "description": "Final handoff report for the parent agent.",
            },
        },
        "required": ["report"],
    }

    def validate(self, args: dict[str, Any]) -> str:
        if not str(args.get("report") or "").strip():
            return "Missing required argument for finish_subagent: report."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": str(action.get("report") or ""),
            "returncode": 0,
            "exception_info": "",
        }


TOOL = FinishSubagentTool()
