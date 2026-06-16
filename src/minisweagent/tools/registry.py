"""Tool registry and dispatcher."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.bash import TOOL as BASH_TOOL
from minisweagent.tools.byte_mutate import TOOL as BYTE_MUTATE_TOOL
from minisweagent.tools.compact import TOOL as COMPACT_TOOL
from minisweagent.tools.differential_run import TOOL as DIFFERENTIAL_RUN_TOOL
from minisweagent.tools.edit_file import TOOL as EDIT_FILE_TOOL
from minisweagent.tools.finish_subagent import TOOL as FINISH_SUBAGENT_TOOL
from minisweagent.tools.fuzz_campaign import TOOL as FUZZ_CAMPAIGN_TOOL
from minisweagent.tools.glob import TOOL as GLOB_TOOL
from minisweagent.tools.load_skill import TOOL as LOAD_SKILL_TOOL
from minisweagent.tools.read_file import TOOL as READ_FILE_TOOL
from minisweagent.tools.regression_corpus import TOOL as REGRESSION_CORPUS_TOOL
from minisweagent.tools.generic_subagents import TOOLS as GENERIC_SUBAGENT_TOOLS
from minisweagent.tools.task import TOOL as TASK_TOOL
from minisweagent.tools.test_diff import TOOL as TEST_DIFF_TOOL
from minisweagent.tools.todo_write import TOOL as TODO_WRITE_TOOL
from minisweagent.tools.write_file import TOOL as WRITE_FILE_TOOL

TOOLS = {
    BASH_TOOL.name: BASH_TOOL,
    READ_FILE_TOOL.name: READ_FILE_TOOL,
    WRITE_FILE_TOOL.name: WRITE_FILE_TOOL,
    EDIT_FILE_TOOL.name: EDIT_FILE_TOOL,
    GLOB_TOOL.name: GLOB_TOOL,
    COMPACT_TOOL.name: COMPACT_TOOL,
    TODO_WRITE_TOOL.name: TODO_WRITE_TOOL,
    TASK_TOOL.name: TASK_TOOL,
    DIFFERENTIAL_RUN_TOOL.name: DIFFERENTIAL_RUN_TOOL,
    BYTE_MUTATE_TOOL.name: BYTE_MUTATE_TOOL,
    FUZZ_CAMPAIGN_TOOL.name: FUZZ_CAMPAIGN_TOOL,
    REGRESSION_CORPUS_TOOL.name: REGRESSION_CORPUS_TOOL,
    TEST_DIFF_TOOL.name: TEST_DIFF_TOOL,
    FINISH_SUBAGENT_TOOL.name: FINISH_SUBAGENT_TOOL,
    LOAD_SKILL_TOOL.name: LOAD_SKILL_TOOL,
    **GENERIC_SUBAGENT_TOOLS,
}

DEFAULT_TOOL_NAMES = ["bash"]
EXTENDED_TOOL_NAMES = ["bash", "read_file", "write_file", "edit_file", "glob"]


def resolve_tool_names(tool_names: list[str] | tuple[str, ...] | None = None) -> list[str]:
    names = []
    for name in tool_names or DEFAULT_TOOL_NAMES:
        if name == "extended":
            names.extend(EXTENDED_TOOL_NAMES)
        else:
            names.append(name)
    names = list(dict.fromkeys(names))
    unknown = [name for name in names if name not in TOOLS]
    if unknown:
        raise ValueError(f"Unknown tool(s): {', '.join(unknown)}")
    return names


def get_tool(name: str):
    return TOOLS[name]


def get_tool_specs(tool_names: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    return [TOOLS[name].spec() for name in resolve_tool_names(tool_names)]


def get_response_api_tool_specs(tool_names: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    return [TOOLS[name].response_api_spec() for name in resolve_tool_names(tool_names)]


def validate_tool_args(tool_name: str, args: dict[str, Any], tool_names: list[str] | tuple[str, ...] | None = None) -> str:
    allowed = resolve_tool_names(tool_names)
    if tool_name not in allowed:
        return f"Unknown tool '{tool_name}'."
    return TOOLS[tool_name].validate(args)


def execute_tool_action(env: Environment, action: dict[str, Any]) -> dict[str, Any]:
    tool_name = action.get("tool_name") or "bash"
    if tool_name not in TOOLS:
        return {
            "output": "",
            "returncode": -1,
            "exception_info": f"Unknown tool '{tool_name}'",
        }
    return TOOLS[tool_name].execute(env, action)
