"""Glob tool."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool


class GlobTool(BaseTool):
    name = "glob"
    description = "Find workspace files matching a glob pattern."
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "description": "Glob pattern relative to the workspace, for example '**/*.py'",
            }
        },
        "required": ["pattern"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        body = r'''
import glob as glob_module
import os

try:
    root = Path.cwd().resolve()
    pattern = args["pattern"]
    results = []
    for match in glob_module.glob(pattern, root_dir=root, recursive=True):
        path = (root / match).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            continue
        results.append(match)
    results = sorted(dict.fromkeys(results))
    print(f"<glob pattern={pattern!r} matches={len(results)}>")
    if results:
        print("\n".join(results))
    else:
        print("(no matches)")
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)
'''
        return run_python_tool(env, {"pattern": action.get("pattern")}, body)


TOOL = GlobTool()
