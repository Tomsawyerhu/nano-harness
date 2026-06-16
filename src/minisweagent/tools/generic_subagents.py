"""Dispatch tools for optional software-engineering specialist subagents."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool


class SpecialistDispatchTool(BaseTool):
    name: str
    description: str
    required_failure_report: bool = False

    parameters = {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Detailed task for the specialist subagent.",
            },
            "description": {
                "type": "string",
                "description": "Short task description. Used as the prompt if prompt is omitted.",
            },
            "context": {
                "type": "string",
                "description": "Optional focused context, evidence, logs, constraints, or handoff notes.",
            },
            "target_files": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional files the specialist should prioritize.",
            },
            "failure_report": {
                "type": "string",
                "description": "Failure log, failing command, or reproduction notes for repair/test specialists.",
            },
        },
    }

    def validate(self, args: dict[str, Any]) -> str:
        if not str(args.get("prompt") or args.get("description") or args.get("failure_report") or "").strip():
            return f"Missing useful input for {self.name}: provide `prompt`, `description`, or `failure_report`."
        if self.required_failure_report and not str(args.get("failure_report") or args.get("context") or "").strip():
            return f"{self.name} requires `failure_report` or concrete failure context."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        return {
            "output": f"{self.name} is handled by the agent's specialist subagent runner.",
            "returncode": 0,
            "exception_info": "",
        }


class RequirementsAnalysisTool(SpecialistDispatchTool):
    name = "requirements_analysis"
    description = (
        "Spawn a requirements-analysis subagent. Use for ambiguous or multi-part software tasks. "
        "It reads focused evidence and returns confirmed requirements, constraints, acceptance criteria, "
        "and open assumptions. It should not edit files."
    )


class CodeGenerationTool(SpecialistDispatchTool):
    name = "code_generation"
    description = (
        "Spawn a code-generation subagent. Use for scoped implementation work after the goal is clear. "
        "It may edit files with its bounded tool set and returns a structured implementation handoff."
    )


class ArchitectureDesignTool(SpecialistDispatchTool):
    name = "architecture_design"
    description = (
        "Spawn an architecture-design subagent. Use before implementation when a task spans modules, "
        "changes interfaces, introduces abstractions, or has multiple plausible technical designs. "
        "It reads focused evidence and returns module boundaries, data/control flow, alternatives, "
        "risks, and an implementation plan. It should not edit files."
    )


class TestGenerationTool(SpecialistDispatchTool):
    name = "test_generation"
    description = (
        "Spawn a test-generation subagent. Use when trustworthy validation, regression tests, fuzzing, "
        "or differential testing would reduce risk. It must state the oracle used and avoid inventing expected behavior."
    )


class DefectRepairTool(SpecialistDispatchTool):
    name = "defect_repair"
    description = (
        "Spawn a defect-repair subagent for a concrete failing command, failing test, or failure report. "
        "It diagnoses root cause, makes the smallest targeted fix, and reports verification."
    )
    required_failure_report = True


REQUIREMENTS_ANALYSIS_TOOL = RequirementsAnalysisTool()
ARCHITECTURE_DESIGN_TOOL = ArchitectureDesignTool()
CODE_GENERATION_TOOL = CodeGenerationTool()
TEST_GENERATION_TOOL = TestGenerationTool()
DEFECT_REPAIR_TOOL = DefectRepairTool()

TOOLS = {
    REQUIREMENTS_ANALYSIS_TOOL.name: REQUIREMENTS_ANALYSIS_TOOL,
    ARCHITECTURE_DESIGN_TOOL.name: ARCHITECTURE_DESIGN_TOOL,
    CODE_GENERATION_TOOL.name: CODE_GENERATION_TOOL,
    TEST_GENERATION_TOOL.name: TEST_GENERATION_TOOL,
    DEFECT_REPAIR_TOOL.name: DEFECT_REPAIR_TOOL,
}
