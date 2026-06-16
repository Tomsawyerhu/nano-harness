"""On-demand skill loading tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class LoadSkillTool(BaseTool):
    name = "load_skill"
    description = "Load specialized knowledge by skill name."
    parameters = {
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "Skill name to load.",
            }
        },
        "required": ["name"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": "load_skill is handled by the agent skill loader.",
            "returncode": 0,
            "exception_info": "",
        }


TOOL = LoadSkillTool()
