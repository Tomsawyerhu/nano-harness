"""Deterministic differential-testing harness tool (the M7 "底座").

Runs one abstract input ``{argv, stdin, files, env}`` against BOTH the snapshotted reference
binary and the builder's candidate, normalizes, and diffs. The reference is the only oracle:
this tool has NO "expected output" parameter — expected behavior is whatever the reference
produces. Determinism is verified IN CODE (the reference is run ``verify_runs`` times); a case
whose reference output is unstable is reported as ``nondeterministic`` and never emitted as a
failing case. All logic runs as pure Python inside the environment via ``run_python_tool``
(python3 + stdlib only — works offline under ``--network none``).
"""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool

_DEFAULT_REFERENCE = "/workspace/.m7_reference/executable"
_DEFAULT_CANDIDATE = "/workspace/executable"

_BODY = r'''
import hashlib
import json as _json
import os
import re
import subprocess

REFERENCE = args["reference_path"]
CANDIDATE = args["candidate_path"]
argv = [str(a) for a in (args.get("argv") or [])]
stdin = args.get("stdin")
files = args.get("files") or []
extra_env = args.get("env") or {}
timeout_s = max(1, int(args.get("timeout_s") or 10))
verify_runs = max(1, int(args.get("verify_runs") or 3))
minimize = bool(args.get("minimize", True))
normalize = args.get("normalize") or {}
ignore_stderr = bool(normalize.get("ignore_stderr"))
ignore_returncode = bool(normalize.get("ignore_returncode"))
sort_lines = bool(normalize.get("sort_lines"))

try:
    masks = [re.compile(p) for p in (normalize.get("mask_regexes") or [])]
except re.error as e:
    print(f"Error: invalid mask_regexes: {e}")
    sys.exit(1)

import base64 as _b64
import tempfile


def _scratch_path(root, rel):
    target = (Path(root) / rel).resolve()
    if not str(target).startswith(str(Path(root).resolve())):
        raise ValueError(f"file path escapes scratch dir: {rel}")
    return target


def _norm(text):
    for rx in masks:
        text = rx.sub("<MASK>", text)
    if sort_lines:
        text = "\n".join(sorted(text.splitlines()))
    return text


def run_one(binary, cur_argv, cur_stdin):
    if not os.path.exists(binary):
        return {"exec_error": f"binary not found: {binary}"}
    scratch = tempfile.mkdtemp(prefix="m7_")
    input_names = set()
    try:
        for f in files:
            rel = f.get("path")
            if not rel:
                continue
            target = _scratch_path(scratch, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_b64.b64decode(f.get("content_b64") or ""))
            input_names.add(str(target.resolve()))
        run_env = dict(os.environ)
        run_env.update({str(k): str(v) for k, v in extra_env.items()})
        try:
            proc = subprocess.run(
                [binary, *cur_argv],
                input=cur_stdin,
                cwd=scratch,
                env=run_env,
                timeout=timeout_s,
                text=True,
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except subprocess.TimeoutExpired:
            return {"timeout": True, "stdout": "", "stderr": "", "returncode": None, "artifacts": {}}
        except OSError as e:
            return {"exec_error": f"could not execute {binary}: {e}"}
        artifacts = {}
        for p in sorted(Path(scratch).rglob("*")):
            if p.is_file() and str(p.resolve()) not in input_names:
                artifacts[str(p.relative_to(scratch))] = hashlib.sha256(p.read_bytes()).hexdigest()
        return {
            "timeout": False,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "returncode": proc.returncode,
            "artifacts": artifacts,
        }
    finally:
        import shutil

        shutil.rmtree(scratch, ignore_errors=True)


def fingerprint(result):
    if result.get("exec_error"):
        return {"exec_error": result["exec_error"]}
    return {
        "timeout": result.get("timeout", False),
        "stdout": _norm(result.get("stdout", "")),
        "stderr": "" if ignore_stderr else _norm(result.get("stderr", "")),
        "returncode": None if ignore_returncode else result.get("returncode"),
        "artifacts": result.get("artifacts", {}),
    }


def differs(cur_argv, cur_stdin):
    ref = fingerprint(run_one(REFERENCE, cur_argv, cur_stdin))
    cand = fingerprint(run_one(CANDIDATE, cur_argv, cur_stdin))
    return ref != cand


# --- 1. Reference must exist ---------------------------------------------------
if not os.path.exists(REFERENCE):
    print(_json.dumps({
        "verdict": "reference_error",
        "error": f"reference snapshot not found at {REFERENCE}. "
                 "Was the run started with --differential so the harness snapshotted ./executable?",
    }, indent=2))
    sys.exit(0)
if not os.path.exists(CANDIDATE):
    print(_json.dumps({
        "verdict": "reference_error",
        "error": f"candidate not found at {CANDIDATE}. Build it with ./compile.sh first.",
    }, indent=2))
    sys.exit(0)

# --- 2. Self-verify reference determinism (guard 3) ----------------------------
ref_runs = [run_one(REFERENCE, argv, stdin) for _ in range(verify_runs)]
ref_error = next((r["exec_error"] for r in ref_runs if r.get("exec_error")), None)
if ref_error:
    print(_json.dumps({"verdict": "reference_error", "error": ref_error}, indent=2))
    sys.exit(0)
ref_fps = [fingerprint(r) for r in ref_runs]
stable = all(fp == ref_fps[0] for fp in ref_fps)
if not stable:
    print(_json.dumps({
        "verdict": "nondeterministic",
        "argv": argv,
        "stdin_present": stdin is not None,
        "verify_runs": verify_runs,
        "stable": False,
        "note": "Reference output is not stable across runs; not a usable case. "
                "Add a mask via normalize.mask_regexes (e.g. for PID/timestamp) or discard.",
    }, indent=2))
    sys.exit(0)

ref_fp = ref_fps[0]
cand_result = run_one(CANDIDATE, argv, stdin)
cand_fp = fingerprint(cand_result)

# --- 3. Diff -------------------------------------------------------------------
if ref_fp == cand_fp:
    print(_json.dumps({
        "verdict": "match",
        "argv": argv,
        "stdin_present": stdin is not None,
        "verify_runs": verify_runs,
        "stable": True,
    }, indent=2))
    sys.exit(0)

# --- 4. Minimize (light delta-debug on argv) -----------------------------------
min_argv = argv
if minimize and argv:
    budget = 40
    changed = True
    while changed and budget > 0:
        changed = False
        for i in range(len(min_argv)):
            if budget <= 0:
                break
            budget -= 1
            candidate_argv = min_argv[:i] + min_argv[i + 1:]
            if differs(candidate_argv, stdin):
                min_argv = candidate_argv
                changed = True
                break

import difflib

ref_lines = ref_fp["stdout"].splitlines(keepends=True)
cand_lines = cand_fp["stdout"].splitlines(keepends=True)
stdout_diff = "".join(difflib.unified_diff(ref_lines, cand_lines, "reference", "candidate", n=2))
MAX = 6000
if len(stdout_diff) > MAX:
    stdout_diff = stdout_diff[:MAX] + f"\n... ({len(stdout_diff) - MAX} chars elided)"

result = {
    "verdict": "diff",
    "argv": argv,
    "minimized_argv": min_argv,
    "stdin_present": stdin is not None,
    "verify_runs": verify_runs,
    "stable": True,
    "diff": {
        "stdout_unified": stdout_diff,
        "returncode": {"reference": ref_fp["returncode"], "candidate": cand_fp["returncode"]},
        "timeout": {"reference": ref_fp["timeout"], "candidate": cand_fp["timeout"]},
        "stderr_differs": (ref_fp["stderr"] != cand_fp["stderr"]),
        "artifacts": {"reference": ref_fp["artifacts"], "candidate": cand_fp["artifacts"]},
    },
}
print(_json.dumps(result, indent=2))
sys.exit(0)
'''


class DifferentialRunTool(BaseTool):
    name = "differential_run"
    description = (
        "Run one input against BOTH the reference binary and the candidate, then diff the results. "
        "The reference is the only source of truth (there is no 'expected output' parameter). "
        "Self-verifies reference determinism before reporting a diff. Returns a JSON verdict: "
        "match | diff | nondeterministic | reference_error."
    )
    parameters = {
        "type": "object",
        "properties": {
            "argv": {"type": "array", "items": {"type": "string"}, "description": "Arguments passed to the executable."},
            "stdin": {"type": "string", "description": "Optional stdin to feed both binaries."},
            "files": {
                "type": "array",
                "description": "Input files to materialize in a scratch dir before running (binary-safe).",
                "items": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path inside the scratch dir."},
                        "content_b64": {"type": "string", "description": "Base64-encoded file contents."},
                    },
                    "required": ["path", "content_b64"],
                },
            },
            "env": {"type": "object", "description": "Extra environment variables for both runs."},
            "timeout_s": {"type": "integer", "description": "Per-process timeout in seconds (default 10)."},
            "verify_runs": {
                "type": "integer",
                "description": "How many times to run the reference to confirm determinism (default 3).",
            },
            "minimize": {"type": "boolean", "description": "Delta-debug the argv on a diff (default true)."},
            "normalize": {
                "type": "object",
                "description": "Masking decisions to suppress out-of-scope differences (you decide masks; you never set expected values).",
                "properties": {
                    "mask_regexes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Regexes whose matches become <MASK> in stdout/stderr (e.g. PIDs, timestamps, paths).",
                    },
                    "ignore_stderr": {"type": "boolean"},
                    "ignore_returncode": {"type": "boolean"},
                    "sort_lines": {"type": "boolean"},
                },
            },
            "reference_path": {"type": "string", "description": "Override reference binary path."},
            "candidate_path": {"type": "string", "description": "Override candidate binary path."},
        },
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "argv": action.get("argv") or [],
            "stdin": action.get("stdin"),
            "files": action.get("files") or [],
            "env": action.get("env") or {},
            "timeout_s": action.get("timeout_s") or 10,
            "verify_runs": action.get("verify_runs") or 3,
            "minimize": action.get("minimize", True),
            "normalize": action.get("normalize") or {},
            "reference_path": action.get("reference_path") or _DEFAULT_REFERENCE,
            "candidate_path": action.get("candidate_path") or _DEFAULT_CANDIDATE,
        }
        return run_python_tool(env, payload, _BODY)


TOOL = DifferentialRunTool()
