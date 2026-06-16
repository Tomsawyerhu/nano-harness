"""Context-compaction trigger tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.context_compact import MANUAL_COMPACT_OBSERVATION
from minisweagent.tools.base import BaseTool


class CompactTool(BaseTool):
    name = "compact"
    description = "Summarize earlier conversation history to free context space."
    parameters = {
        "type": "object",
        "properties": {
            "focus": {
                "type": "string",
                "description": "Optional hint about what the summary should preserve.",
            }
        },
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": MANUAL_COMPACT_OBSERVATION,
            "returncode": 0,
            "exception_info": "",
        }


TOOL = CompactTool()
