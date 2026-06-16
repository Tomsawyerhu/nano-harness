"""Tool definitions and shared helpers for native tool calling."""

from __future__ import annotations

import base64
import json
import textwrap
from typing import Any, Protocol

from minisweagent import Environment


class Tool(Protocol):
    name: str
    description: str
    parameters: dict[str, Any]

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]: ...

    def validate(self, args: dict[str, Any]) -> str: ...

    def spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def response_api_spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class BaseTool:
    name: str
    description: str
    parameters: dict[str, Any]

    def spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def response_api_spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }

    def validate(self, args: dict[str, Any]) -> str:
        required = self.parameters.get("required", [])
        missing = [name for name in required if name not in args]
        if missing:
            return f"Missing required argument(s) for {self.name}: {', '.join(missing)}."
        return ""


def run_python_tool(env: Environment, payload: dict[str, Any], body: str) -> dict[str, Any]:
    """Run a small Python helper inside the target environment.

    The helper executes in the environment's current working directory. Arguments
    are base64-encoded JSON so file contents can safely contain quotes, newlines,
    or shell metacharacters.
    """

    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    script = f"""
import base64
import json
import sys
from pathlib import Path

args = json.loads(base64.b64decode({encoded!r}).decode("utf-8"))

def safe_path(value):
    root = Path.cwd().resolve()
    path = (root / value).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ValueError(f"Path escapes workspace: {{value}}")
    return path

{textwrap.indent(body.strip(), "")}
"""
    command = "python3 - <<'PY'\n" + script.strip() + "\nPY"
    return env.execute({"command": command})
