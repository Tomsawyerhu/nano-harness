"""TodoWrite planning tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class TodoWriteTool(BaseTool):
    name = "todo_write"
    description = (
        "Create and update a short task list for the current coding session. "
        "Use this for planning multi-step tasks and tracking progress."
    )
    parameters = {
        "type": "object",
        "properties": {
            "todos": {
                "type": "array",
                "description": "The full current todo list, replacing any previous list.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "description": "Stable short identifier for this todo.",
                        },
                        "content": {
                            "type": "string",
                            "description": "Concrete task to track.",
                        },
                        "status": {
                            "type": "string",
                            "enum": ["pending", "in_progress", "completed"],
                        },
                    },
                    "required": ["content", "status"],
                },
            }
        },
        "required": ["todos"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": "todo_write is handled by the agent planner.",
            "returncode": 0,
            "exception_info": "",
        }


TOOL = TodoWriteTool()
