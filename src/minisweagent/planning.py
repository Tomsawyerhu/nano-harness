"""Planning helpers for coding agents.

This follows the TodoWrite pattern from ``learn-claude-code/s05_todo_write``:
the model owns a small structured task list, updates it with a tool, and gets a
gentle reminder after several model turns without an update.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel


PLANNING_SYSTEM_PROMPT = (
    "\n\n## Planning\n\n"
    "For multi-step tasks, use the `todo_write` tool to create and maintain a short task list. "
    "Mark exactly one task as `in_progress` before working on it, update completed tasks as you go, "
    "and revise the list when new information changes the plan. "
    "Use todos to track real progress, not as a substitute for executing commands.\n\n"
    "For ProgramBench-style reimplementation tasks, the todo list must include a final "
    "`fresh build verification` item before submission. Do not mark that item completed unless you have verified that:\n"
    "- all source files, generated source, build metadata, and helper scripts needed by `compile.sh` live inside the "
    "workspace/repository tree. The submission is copied only from the workspace, so anything kept in `/tmp` or another "
    "temporary/absolute path will be missing during evaluation;\n"
    "- `./compile.sh` exists at the workspace root, is executable, and can run from a fresh shell in the workspace root. "
    "It must not depend on `/tmp`, absolute project paths, current shell state, or a prebuilt `./executable`;\n"
    "- a fresh rebuild works after removing the generated executable, for example `rm -f ./executable && ./compile.sh && test -x ./executable`;\n"
    "- source/config files required for the rebuild are visible in `git status` and committed before final submission."
)

PLANNING_REMINDER = (
    "<reminder>\n"
    "Update your todo list only if it clarifies real progress. Prioritize concrete verification over bookkeeping: "
    "before submitting, ensure every source/build file is inside the workspace/repository tree and `compile.sh` lives at "
    "workspace root without depending on `/tmp` or absolute temporary paths. If implementation exists, run a fresh build check such as "
    "`rm -f ./executable && ./compile.sh && test -x ./executable` before marking the final task completed.\n"
    "</reminder>"
)


class PlanningConfig(BaseModel):
    enabled: bool = False
    """Enable TodoWrite-style planning."""
    reminder_interval: int = 10
    """Inject a reminder after this many model turns without a todo update. 0 disables reminders."""
    max_todos: int = 20
    """Maximum number of todos accepted by todo_write."""
    require_single_in_progress: bool = True
    """Require at most one todo to be marked in_progress."""
    inject_system_prompt: bool = True
    """Append planning guidance to the initial system prompt."""


def enable_planning_config(config: dict) -> dict:
    """Mutate a run config so planning is enabled and the todo_write tool is exposed."""
    agent_config = config.setdefault("agent", {})
    planning_config = agent_config.setdefault("planning", {})
    planning_config["enabled"] = True

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    if "todo_write" not in tool_names:
        tool_names.append("todo_write")
    model_config["tool_names"] = tool_names
    return config


class TodoManager:
    """Validated in-memory todo state for one agent run."""

    def __init__(self, config: PlanningConfig):
        self.config = config
        self.items: list[dict[str, str]] = []
        self.updated_at: float | None = None

    def update(self, todos: list[Any]) -> str:
        if not isinstance(todos, list):
            raise ValueError("`todos` must be a list.")
        if len(todos) > self.config.max_todos:
            raise ValueError(f"Max {self.config.max_todos} todos allowed.")

        validated: list[dict[str, str]] = []
        in_progress_count = 0
        for index, item in enumerate(todos):
            if not isinstance(item, dict):
                raise ValueError(f"todos[{index}] must be an object.")
            content = str(item.get("content", "")).strip()
            status = str(item.get("status", "pending")).strip().lower()
            item_id = str(item.get("id", index + 1)).strip() or str(index + 1)
            if not content:
                raise ValueError(f"todos[{index}] missing non-empty `content`.")
            if status not in {"pending", "in_progress", "completed"}:
                raise ValueError(f"todos[{index}] has invalid status '{status}'.")
            if status == "in_progress":
                in_progress_count += 1
            validated.append({"id": item_id, "content": content, "status": status})

        if self.config.require_single_in_progress and in_progress_count > 1:
            raise ValueError("Only one todo can be in_progress at a time.")

        self.items = validated
        self.updated_at = time.time()
        return self.render()

    def render(self) -> str:
        if not self.items:
            return "No todos."
        lines = ["## Current Tasks"]
        for item in self.items:
            marker = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}[item["status"]]
            lines.append(f"{marker} #{item['id']}: {item['content']}")
        completed = sum(1 for item in self.items if item["status"] == "completed")
        lines.append(f"\n({completed}/{len(self.items)} completed)")
        return "\n".join(lines)

    def serialize(self) -> dict[str, Any]:
        return {
            "items": self.items,
            "updated_at": self.updated_at,
        }
