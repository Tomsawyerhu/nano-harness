"""Bash tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class BashTool(BaseTool):
    name = "bash"
    description = "Execute a bash command"
    parameters = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The bash command to execute",
            }
        },
        "required": ["command"],
    }

    def validate(self, args: dict[str, Any]) -> str:
        if "command" not in args:
            return "Missing 'command' argument in bash tool call."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return env.execute({"command": action.get("command", "")})


TOOL = BashTool()
