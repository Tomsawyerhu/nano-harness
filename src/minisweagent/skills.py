"""On-demand skill loading.

This follows the learn-claude-code skill-loading pattern:
scan ``skills/*/SKILL.md`` at startup, inject only the skill catalog into the
system prompt, and expose ``load_skill`` so the full skill body is loaded only
when the model asks for it.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class SkillsConfig(BaseModel):
    enabled: bool = False
    """Enable on-demand skill loading."""
    skills_dirs: list[str | Path] = Field(default_factory=lambda: ["skills"])
    """Directories to scan for SKILL.md files."""
    inject_system_prompt: bool = True
    """Inject the skill catalog into the system prompt."""


class SkillLoader:
    """Scan skills/<name>/SKILL.md files and load full bodies on demand."""

    def __init__(self, skills_dirs: list[str | Path]):
        self.skills_dirs = [Path(path) for path in skills_dirs]
        self.skills: dict[str, dict] = {}
        self._load_all()

    def _load_all(self) -> None:
        for skills_dir in self.skills_dirs:
            if not skills_dir.exists():
                continue
            for manifest in sorted(skills_dir.rglob("SKILL.md")):
                text = manifest.read_text(encoding="utf-8", errors="replace")
                meta, body = self._parse_frontmatter(text)
                name = str(meta.get("name") or manifest.parent.name)
                self.skills[name] = {"meta": meta, "body": body, "path": str(manifest)}

    def _parse_frontmatter(self, text: str) -> tuple[dict, str]:
        """Parse YAML frontmatter between --- delimiters."""
        match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
        if not match:
            return {}, text
        try:
            meta = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            meta = {}
        return meta, match.group(2).strip()

    def get_descriptions(self) -> str:
        """Return the cheap catalog injected into the system prompt."""
        if not self.skills:
            return "(no skills available)"
        lines = []
        for name, skill in self.skills.items():
            desc = skill["meta"].get("description", "No description")
            tags = skill["meta"].get("tags", "")
            line = f"  - {name}: {desc}"
            if tags:
                line += f" [{tags}]"
            lines.append(line)
        return "\n".join(lines)

    def get_content(self, name: str) -> str:
        """Return the full skill body as a tool result."""
        skill = self.skills.get(name)
        if not skill:
            return f"Error: Unknown skill '{name}'. Available: {', '.join(self.skills.keys())}"
        return f"<skill name=\"{name}\">\n{skill['body']}\n</skill>"

    def serialize(self) -> dict:
        return {
            "skills": [
                {
                    "name": name,
                    "description": skill["meta"].get("description", "No description"),
                    "path": skill["path"],
                }
                for name, skill in self.skills.items()
            ]
        }


def skills_system_prompt(loader: SkillLoader) -> str:
    return (
        "\n\n"
        "## Skills\n\n"
        "Use `load_skill` to access specialized knowledge before tackling unfamiliar topics.\n\n"
        "For ProgramBench and terminal-benchmark tasks, skill loading is a required workflow checkpoint, not an "
        "optional convenience:\n"
        "- Before implementation work, load either `terminal-bench` or `minimal-implementation-strategy` when one "
        "of those skills is available. Do this after initial workspace inspection and before creating or "
        "substantially editing source code or `compile.sh`.\n"
        "- If the build, `compile.sh`, executable generation, toolchain, or clean rebuild is failing or unclear, "
        "load `build-system-diagnostics` before continuing the fix.\n"
        "- If tests, smoke checks, eval, or long logs fail and the next action is not obvious, load "
        "`test-failure-triage` before more edits.\n"
        "- If CLI behavior mostly works but edge cases are uncertain, load `cli-differential-fuzzing` before final "
        "behavior validation.\n"
        "- Before final submission, use the strongest available final review checkpoint. If a ProgramBench "
        "`submission_reviewer` subagent is enabled, call that subagent. Otherwise, load `submission-review` when "
        "that skill is available.\n\n"
        "Skills available:\n"
        f"{loader.get_descriptions()}"
    )


def enable_skills_config(config: dict) -> dict:
    """Mutate a run config so skills are enabled and load_skill is exposed."""
    agent_config = config.setdefault("agent", {})
    skills_config = agent_config.setdefault("skills", {})
    skills_config["enabled"] = True

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    if "load_skill" not in tool_names:
        tool_names.append("load_skill")
    model_config["tool_names"] = tool_names
    return config
