"""Edit-file tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool


class EditFileTool(BaseTool):
    name = "edit_file"
    description = "Replace the first exact text match in a workspace file."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Workspace-relative file path to edit",
            },
            "old_text": {
                "type": "string",
                "description": "Exact text to replace",
            },
            "new_text": {
                "type": "string",
                "description": "Replacement text",
            },
        },
        "required": ["path", "old_text", "new_text"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        body = r'''
try:
    target = safe_path(args["path"])
    text = target.read_text(encoding="utf-8", errors="replace")
    old_text = args["old_text"]
    if old_text not in text:
        print(f"Error: text not found in {args['path']}")
        sys.exit(1)
    target.write_text(text.replace(old_text, args["new_text"], 1), encoding="utf-8")
    print(f"Edited {args['path']}")
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)
'''
        return run_python_tool(
            env,
            {
                "path": action.get("path"),
                "old_text": action.get("old_text"),
                "new_text": action.get("new_text"),
            },
            body,
        )


TOOL = EditFileTool()
