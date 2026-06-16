"""Basic agent class. See https://mini-swe-agent.com/latest/advanced/control_flow/ for visual explanation
or https://minimal-agent.com for a tutorial on the basic building principles.
"""

import json
import logging
import time
import traceback
from pathlib import Path

from jinja2 import StrictUndefined, Template
from pydantic import BaseModel

from minisweagent import Environment, Model, __version__
from minisweagent.context_compact import (
    MANUAL_COMPACT_OBSERVATION,
    ContextCompactConfig,
    ContextCompactor,
    is_context_window_error,
)
from minisweagent.differential import (
    DIFFERENTIAL_SYSTEM_PROMPT,
    DifferentialConfig,
    parent_differential_prompt,
)
from minisweagent.exceptions import InterruptAgentFlow, LimitsExceeded, TimeExceeded
from minisweagent.planning import PLANNING_REMINDER, PLANNING_SYSTEM_PROMPT, PlanningConfig, TodoManager
from minisweagent.skills import SkillLoader, SkillsConfig, skills_system_prompt
from minisweagent.subagent import SubagentConfig, SubagentRunner, parent_subagent_prompt
from minisweagent.generic_subagents import (
    GenericSubagentsConfig,
    parent_generic_subagents_prompt,
    specialist_artifact_root,
    specialist_prompt_from_action,
    specialist_system_prompt,
    write_specialist_artifact,
)
from minisweagent.tools import execute_tool_action
from minisweagent.utils.serialize import recursive_merge


class AgentConfig(BaseModel):
    """Check the config files in minisweagent/config for example settings."""

    system_template: str
    """Template for the system message (the first message)."""
    instance_template: str
    """Template for the first user message specifying the task (the second message overall)."""
    step_limit: int = 0
    """Maximum number of steps the agent can take."""
    cost_limit: float = 3.0
    """Stop agent after exceeding (!) this cost."""
    wall_time_limit_seconds: int = 0
    """Stop agent after this many seconds of wall-clock time. 0 means no limit."""
    output_path: Path | None = None
    """Save the trajectory to this path."""
    context_compact: ContextCompactConfig = ContextCompactConfig()
    """s08-style context compaction settings."""
    planning: PlanningConfig = PlanningConfig()
    """TodoWrite-style planning settings."""
    subagent: SubagentConfig = SubagentConfig()
    """One-shot subagent settings."""
    differential: DifferentialConfig = DifferentialConfig()
    """M7 differential test-agent settings."""
    generic_subagents: GenericSubagentsConfig = GenericSubagentsConfig()
    """Optional general software-engineering specialist subagents."""
    skills: SkillsConfig = SkillsConfig()
    """On-demand skill loading settings."""


class DefaultAgent:
    def __init__(self, model: Model, env: Environment, *, config_class: type = AgentConfig, **kwargs):
        """See the `AgentConfig` class for permitted keyword arguments."""
        self.config = config_class(**kwargs)
        self.messages: list[dict] = []
        self.model = model
        self.env = env
        self.extra_template_vars = {}
        self.logger = logging.getLogger("agent")
        self.cost = 0.0
        self.n_calls = 0
        self._start_time = time.time()
        compact_base_dir = self.config.output_path.parent if self.config.output_path else Path.cwd()
        self._artifact_base_dir = compact_base_dir
        self.context_compactor = ContextCompactor(self.config.context_compact, base_dir=compact_base_dir, env=self.env)
        self._reactive_compact_retries = 0
        self.todo_manager = TodoManager(self.config.planning)
        self._rounds_since_todo_update = 0
        self.subagent_runner = SubagentRunner(self.config.subagent)
        self.subagent_api_calls = 0
        # M7: the differential test-agent reuses the subagent loop with a triage system prompt
        # and a curated toolset. It shares the builder's model (bounded by max_turns); its calls
        # are tracked separately so M7's budget impact is cleanly attributable.
        self.test_agent_runner = SubagentRunner(
            SubagentConfig(
                enabled=self.config.differential.enabled,
                max_turns=self.config.differential.max_turns,
                tool_names=self.config.differential.tool_names,
                include_summary_prefix=True,
            )
        )
        self.test_agent_api_calls = 0
        self.specialist_runners = {
            "requirements": SubagentRunner(self._specialist_subagent_config("requirements")),
            "architecture": SubagentRunner(self._specialist_subagent_config("architecture")),
            "code": SubagentRunner(self._specialist_subagent_config("code")),
            "test": SubagentRunner(self._specialist_subagent_config("test")),
            "repair": SubagentRunner(self._specialist_subagent_config("repair")),
        }
        self.specialist_api_calls = {name: 0 for name in self.specialist_runners}
        self.skill_loader = SkillLoader(self.config.skills.skills_dirs)

    def _specialist_subagent_config(self, name: str) -> SubagentConfig:
        config = getattr(self.config.generic_subagents, name)
        return SubagentConfig(
            enabled=self.config.generic_subagents.enabled and config.enabled,
            max_turns=config.max_turns,
            tool_names=config.tool_names,
            include_summary_prefix=True,
        )

    def get_template_vars(self, **kwargs) -> dict:
        return recursive_merge(
            self.config.model_dump(),
            self.env.get_template_vars(),
            self.model.get_template_vars(),
            {
                "n_model_calls": self.n_calls,
                "model_cost": self.cost,
                "elapsed_seconds": int(time.time() - self._start_time),
            },
            self.extra_template_vars,
            kwargs,
        )

    def _render_template(self, template: str) -> str:
        return Template(template, undefined=StrictUndefined).render(**self.get_template_vars())

    def _render_system_template(self) -> str:
        content = self._render_template(self.config.system_template)
        if self.config.planning.enabled and self.config.planning.inject_system_prompt:
            content += PLANNING_SYSTEM_PROMPT
        if self.config.subagent.enabled and self.config.subagent.inject_system_prompt:
            content += parent_subagent_prompt(self.config.subagent)
        if self.config.differential.enabled and self.config.differential.inject_system_prompt:
            content += parent_differential_prompt()
        if self.config.generic_subagents.enabled and self.config.generic_subagents.inject_system_prompt:
            content += parent_generic_subagents_prompt()
        if self.config.skills.enabled and self.config.skills.inject_system_prompt:
            content += skills_system_prompt(self.skill_loader)
        return content

    def add_messages(self, *messages: dict) -> list[dict]:
        self.logger.debug(messages)  # set log level to debug to see
        self.messages.extend(messages)
        return list(messages)

    def _record_context_compact_cost(self, meta: dict) -> None:
        if "summary_cost" in meta:
            self.cost += meta.get("summary_cost") or 0.0
        for value in meta.values():
            if isinstance(value, dict):
                self._record_context_compact_cost(value)

    def handle_uncaught_exception(self, e: Exception) -> list[dict]:
        return self.add_messages(
            self.model.format_message(
                role="exit",
                content=str(e),
                extra={
                    "exit_status": type(e).__name__,
                    "submission": "",
                    "exception_str": str(e),
                    "traceback": traceback.format_exc(),
                },
            )
        )

    def run(self, task: str = "", **kwargs) -> dict:
        """Run step() until agent is finished. Returns dictionary with exit_status, submission keys."""
        self.extra_template_vars |= {"task": task, **kwargs}
        self.messages = []
        self.add_messages(
            self.model.format_message(role="system", content=self._render_system_template()),
            self.model.format_message(role="user", content=self._render_template(self.config.instance_template)),
        )
        while True:
            try:
                self.step()
            except InterruptAgentFlow as e:
                self.add_messages(*e.messages)
            except Exception as e:
                self.handle_uncaught_exception(e)
                raise
            finally:
                self.save(self.config.output_path)
            if self.messages[-1].get("role") == "exit":
                break
        return self.messages[-1].get("extra", {})

    def step(self) -> list[dict]:
        """Query the LM, execute actions."""
        return self.execute_actions(self.query())

    def query(self) -> dict:
        """Query the model and return model messages. Override to add hooks."""
        if 0 < self.config.step_limit <= self.n_calls or 0 < self.config.cost_limit <= self.cost:
            raise LimitsExceeded(
                {
                    "role": "exit",
                    "content": "LimitsExceeded",
                    "extra": {"exit_status": "LimitsExceeded", "submission": ""},
                }
            )
        if 0 < self.config.wall_time_limit_seconds <= int(time.time() - self._start_time):
            raise TimeExceeded(
                {
                    "role": "exit",
                    "content": "TimeExceeded",
                    "extra": {"exit_status": "TimeExceeded", "submission": ""},
                }
            )
        self._inject_planning_reminder_if_needed()
        self.messages, compact_meta = self.context_compactor.preprocess(
            self.messages,
            self.model,
            current_step=self.n_calls,
        )
        if compact_meta:
            self._record_context_compact_cost(compact_meta)
            self.save(self.config.output_path, {"info": {"context_compact": compact_meta}})

        self.n_calls += 1
        while True:
            try:
                message = self.model.query(self.messages)
                self._reactive_compact_retries = 0
                break
            except Exception as e:
                if (
                    self.config.context_compact.enabled
                    and is_context_window_error(e)
                    and self._reactive_compact_retries < self.config.context_compact.reactive_retries
                ):
                    self.messages, compact_meta = self.context_compactor.reactive_compact(self.messages, self.model)
                    self._record_context_compact_cost(compact_meta)
                    self._reactive_compact_retries += 1
                    self.save(self.config.output_path, {"info": {"context_compact": {"reactive_compact": compact_meta}}})
                    continue
                raise
        self.cost += message.get("extra", {}).get("cost", 0.0)
        self.add_messages(message)
        return message

    def execute_actions(self, message: dict) -> list[dict]:
        """Execute actions in message, add observation messages, return them."""
        outputs = []
        actions = message.get("extra", {}).get("actions", [])
        used_todo_write = False
        for action in actions:
            if action.get("tool_name") == "compact":
                compacted_prefix, compact_meta = self.context_compactor.manual_compact(
                    self.messages[:-1],
                    self.model,
                    focus=action.get("focus"),
                )
                self._record_context_compact_cost(compact_meta)
                self.messages = [*compacted_prefix, message]
                outputs.append(
                    {
                        "output": MANUAL_COMPACT_OBSERVATION,
                        "returncode": 0,
                        "exception_info": "",
                        "extra": {"context_compact": compact_meta},
                    }
                )
                break
            if action.get("tool_name") == "todo_write":
                outputs.append(self._execute_todo_write(action))
                used_todo_write = True
                continue
            if action.get("tool_name") == "task":
                outputs.append(self._execute_task(action))
                continue
            if action.get("tool_name") == "test_diff":
                outputs.append(self._execute_test_diff(action))
                continue
            if action.get("tool_name") == "load_skill":
                outputs.append(self._execute_load_skill(action))
                continue
            if action.get("tool_name") in {
                "requirements_analysis",
                "architecture_design",
                "code_generation",
                "test_generation",
                "defect_repair",
            }:
                outputs.append(self._execute_specialist_subagent(action))
                continue
            outputs.append(execute_tool_action(self.env, action))
        if actions and self.config.planning.enabled:
            self._rounds_since_todo_update = 0 if used_todo_write else self._rounds_since_todo_update + 1
        return self.add_messages(*self.model.format_observation_messages(message, outputs, self.get_template_vars()))

    def _execute_todo_write(self, action: dict) -> dict:
        try:
            output = self.todo_manager.update(action.get("todos", []))
            return {
                "output": output,
                "returncode": 0,
                "exception_info": "",
                "extra": {
                    "planning": {
                        "type": "todo_write",
                        "todos": self.todo_manager.items,
                        "updated_at": self.todo_manager.updated_at,
                    }
                },
            }
        except Exception as e:
            return {
                "output": f"Error: {e}",
                "returncode": 1,
                "exception_info": "",
                "extra": {"planning": {"type": "todo_write_error", "error": str(e)}},
            }

    def _execute_task(self, action: dict) -> dict:
        agent_type = str(action.get("agent_type") or "").strip() or None
        prompt = str(action.get("prompt") or action.get("description") or "").strip()
        if not prompt:
            return {
                "output": "Error: task requires `prompt` or `description`.",
                "returncode": 1,
                "exception_info": "",
                "extra": {"subagent": {"type": "task_error", "error": "missing prompt"}},
            }
        profile_label = agent_type or self.config.subagent.default_profile
        artifact_root = self._artifact_base_dir / self.config.subagent.artifact_dir
        trajectory_path = artifact_root / (
            f"{int(time.time() * 1000)}_{len(list(artifact_root.glob('*.traj.json'))):03d}_{profile_label}.traj.json"
        )
        try:
            result = self.subagent_runner.run(
                prompt=prompt,
                model=self.model,
                env=self.env,
                template_vars=self.get_template_vars(),
                agent_type=agent_type,
                context=str(action.get("context") or "").strip() or None,
                expected_output=str(action.get("expected_output") or "").strip() or None,
                trajectory_path=trajectory_path,
                trajectory_extra={
                    "type": "programbench_subagent",
                    "tool_name": "task",
                },
            )
        except Exception as e:
            exception_info = traceback.format_exc()
            error = f"{type(e).__name__}: {e}"
            return {
                "output": f"Error: {error}",
                "returncode": 1,
                "exception_info": exception_info,
                "extra": {
                    "subagent": {
                        "type": "task_error",
                        "agent_type": agent_type or "",
                        "error": error,
                        "traceback": exception_info,
                    }
                },
            }
        self.cost += result["cost"]
        self.subagent_api_calls += result["turns"]
        return {
            "output": result["output"],
            "returncode": 0,
            "exception_info": "",
            "extra": {"subagent": result["meta"]},
        }

    def _execute_test_diff(self, action: dict) -> dict:
        prompt = str(action.get("prompt") or action.get("description") or "").strip()
        if not prompt:
            prompt = "Run a full differential test pass against the current build."
        result = self.test_agent_runner.run(
            prompt=prompt,
            model=self.model,
            env=self.env,
            template_vars=self.get_template_vars(),
            system_prompt=DIFFERENTIAL_SYSTEM_PROMPT,
        )
        self.cost += result["cost"]
        self.test_agent_api_calls += result["turns"]
        return {
            "output": result["output"],
            "returncode": 0,
            "exception_info": "",
            "extra": {"differential": result["meta"]},
        }

    def _execute_load_skill(self, action: dict) -> dict:
        name = str(action.get("name") or "").strip()
        if not name:
            return {
                "output": "Error: load_skill requires `name`.",
                "returncode": 1,
                "exception_info": "",
                "extra": {"skills": {"type": "load_skill_error", "error": "missing name"}},
            }
        output = self.skill_loader.get_content(name)
        return {
            "output": output,
            "returncode": 0 if not output.startswith("Error:") else 1,
            "exception_info": "",
            "extra": {"skills": {"type": "load_skill", "name": name}},
        }

    def _execute_specialist_subagent(self, action: dict) -> dict:
        tool_name = action.get("tool_name")
        name_by_tool = {
            "requirements_analysis": "requirements",
            "architecture_design": "architecture",
            "code_generation": "code",
            "test_generation": "test",
            "defect_repair": "repair",
        }
        specialist_name = name_by_tool[tool_name]
        runner = self.specialist_runners[specialist_name]
        if not runner.config.enabled:
            return {
                "output": f"Error: {tool_name} is not enabled.",
                "returncode": 1,
                "exception_info": "",
                "extra": {"generic_subagent": {"type": "disabled", "tool_name": tool_name}},
            }
        prompt = specialist_prompt_from_action(action, default=f"Handle the {specialist_name} specialist task.")
        artifact_root = specialist_artifact_root(
            base_dir=self._artifact_base_dir,
            artifact_dir=self.config.generic_subagents.artifact_dir,
            specialist=specialist_name,
        )
        trajectory_path = artifact_root / f"{int(time.time() * 1000)}_{len(list(artifact_root.glob('*.traj.json'))):04d}.traj.json"
        result = runner.run(
            prompt=prompt,
            model=self.model,
            env=self.env,
            template_vars=self.get_template_vars(),
            system_prompt=specialist_system_prompt(specialist_name, getattr(self.config.generic_subagents, specialist_name)),
            trajectory_path=trajectory_path,
            trajectory_extra={
                "type": "generic_subagent",
                "specialist": specialist_name,
                "tool_name": tool_name,
            },
        )
        self.cost += result["cost"]
        self.specialist_api_calls[specialist_name] += result["turns"]
        meta = {"specialist": specialist_name, "tool_name": tool_name, **result["meta"]}
        artifact_paths = write_specialist_artifact(
            base_dir=self._artifact_base_dir,
            artifact_dir=self.config.generic_subagents.artifact_dir,
            specialist=specialist_name,
            prompt=prompt,
            output=result["output"],
            meta=meta,
        )
        artifact_paths["trajectory"] = str(trajectory_path)
        meta["artifact_paths"] = artifact_paths
        return {
            "output": result["output"],
            "returncode": 0,
            "exception_info": "",
            "extra": {"generic_subagent": meta},
        }

    def _inject_planning_reminder_if_needed(self) -> None:
        if not self.config.planning.enabled or not self.config.planning.reminder_interval:
            return
        if self._rounds_since_todo_update < self.config.planning.reminder_interval:
            return
        self.add_messages(
            self.model.format_message(
                role="user",
                content=PLANNING_REMINDER,
                extra={
                    "planning": {
                        "type": "reminder",
                        "rounds_since_todo_update": self._rounds_since_todo_update,
                    }
                },
            )
        )
        self._rounds_since_todo_update = 0

    def serialize(self, *extra_dicts) -> dict:
        """Serialize agent state to a json-compatible nested dictionary for saving."""
        last_message = self.messages[-1] if self.messages else {}
        last_extra = last_message.get("extra", {})
        agent_data = {
            "info": {
                "model_stats": {
                    "instance_cost": self.cost,
                    "api_calls": self.n_calls,
                    "subagent_api_calls": self.subagent_api_calls,
                    "test_agent_api_calls": self.test_agent_api_calls,
                    "specialist_api_calls": self.specialist_api_calls,
                },
                "config": {
                    "agent": self.config.model_dump(mode="json"),
                    "agent_type": f"{self.__class__.__module__}.{self.__class__.__name__}",
                },
                "mini_version": __version__,
                "exit_status": last_extra.get("exit_status", ""),
                "submission": last_extra.get("submission", ""),
                "planning": self.todo_manager.serialize(),
                "subagent": self.subagent_runner.serialize(),
                "differential": self.test_agent_runner.serialize(),
                "generic_subagents": {name: runner.serialize() for name, runner in self.specialist_runners.items()},
                "skills": self.skill_loader.serialize(),
            },
            "messages": self.messages,
            "trajectory_format": "mini-swe-agent-1.1",
        }
        return recursive_merge(agent_data, self.model.serialize(), self.env.serialize(), *extra_dicts)

    def save(self, path: Path | None, *extra_dicts) -> dict:
        """Save the trajectory of the agent to a file if path is given. Returns full serialized data.
        You can pass additional dictionaries with extra data to be (recursively) merged into the output data.
        """
        data = self.serialize(*extra_dicts)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2))
        return data
