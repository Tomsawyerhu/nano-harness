"""Write-file tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool


class WriteFileTool(BaseTool):
    name = "write_file"
    description = "Write UTF-8 text content to a workspace file, creating parent directories as needed."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Workspace-relative file path to write",
            },
            "content": {
                "type": "string",
                "description": "Complete file contents to write",
            },
        },
        "required": ["path", "content"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        body = r'''
try:
    target = safe_path(args["path"])
    content = args["content"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"Wrote {len(content.encode('utf-8'))} bytes to {args['path']}")
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)
'''
        return run_python_tool(env, {"path": action.get("path"), "content": action.get("content")}, body)


TOOL = WriteFileTool()
