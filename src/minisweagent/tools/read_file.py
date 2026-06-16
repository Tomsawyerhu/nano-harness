"""Read-file tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool


class ReadFileTool(BaseTool):
    name = "read_file"
    description = "Read a UTF-8 text file from the workspace. Paths must stay inside the workspace."
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Workspace-relative file path to read",
            },
            "limit": {
                "type": "integer",
                "description": "Optional maximum number of lines to return",
            },
        },
        "required": ["path"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        body = r'''
try:
    target = safe_path(args["path"])
    limit = args.get("limit")
    if limit is not None:
        limit = int(limit)
        if limit < 0:
            raise ValueError("limit must be non-negative")
    text = target.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    truncated = limit is not None and limit < len(lines)
    shown = lines[:limit] if truncated else lines
    print(f"<read_file path={args['path']!r} lines={len(lines)} truncated={str(truncated).lower()}>")
    print("\n".join(shown))
    if truncated:
        print(f"... ({len(lines) - limit} more lines)")
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)
'''
        return run_python_tool(env, {"path": action.get("path"), "limit": action.get("limit")}, body)


TOOL = ReadFileTool()
