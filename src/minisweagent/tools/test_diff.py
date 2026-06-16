"""Dispatch tool for the M7 differential test-agent.

Like ``task``, this tool's ``execute`` is a no-op: real dispatch happens in
``DefaultAgent._execute_test_diff``, which spawns a differential test-subagent.
"""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class TestDiffTool(BaseTool):
    name = "test_diff"
    description = (
        "Spawn a differential test-agent that runs your candidate executable against the hidden "
        "reference oracle, returns validated minimized failing cases (input + expected-vs-actual), "
        "and maintains a regression corpus. Use it after each build; fix the reported diffs and "
        "re-run until no differences remain. The test-agent shares the filesystem but not this "
        "conversation history and cannot spawn further agents."
    )
    parameters = {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "What to focus the differential test pass on (e.g. specific flags/subcommands).",
            },
            "description": {
                "type": "string",
                "description": "Short description of the test focus. Used as the prompt if prompt is omitted.",
            },
        },
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": "test_diff is handled by the agent's differential test-agent runner.",
            "returncode": 0,
            "exception_info": "",
        }


TOOL = TestDiffTool()
