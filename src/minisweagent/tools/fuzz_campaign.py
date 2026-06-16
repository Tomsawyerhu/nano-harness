"""Batch fuzz/differential campaign tool for the test-generation subagent."""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool

_DEFAULT_REFERENCE = "/workspace/.m7_reference/executable"
_DEFAULT_CANDIDATE = "/workspace/executable"

_BODY = r'''
import base64 as _b64
import hashlib
import json as _json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time

REFERENCE = args["reference_path"]
CANDIDATE = args["candidate_path"]
seed_cases = args.get("seed_cases") or []
mutations_arg = args.get("mutations_per_seed")
mutations_per_seed = max(0, min(int(8 if mutations_arg is None else mutations_arg), 200))
timeout_s = max(1, int(args.get("timeout_s") or 10))
verify_runs = max(1, int(args.get("verify_runs") or 3))
store_corpus = bool(args.get("store_corpus", True))
corpus_dir = safe_path(args.get("corpus_dir") or ".m7_corpus")
max_reported = max(1, min(int(args.get("max_reported") or 10), 50))
normalize = args.get("normalize") or {}
ignore_stderr = bool(normalize.get("ignore_stderr"))
ignore_returncode = bool(normalize.get("ignore_returncode"))
sort_lines = bool(normalize.get("sort_lines"))

try:
    masks = [re.compile(p) for p in (normalize.get("mask_regexes") or [])]
except re.error as e:
    print(_json.dumps({"verdict": "tool_error", "error": f"invalid mask_regexes: {e}"}, indent=2))
    sys.exit(0)


def norm(text):
    for rx in masks:
        text = rx.sub("<MASK>", text)
    if sort_lines:
        text = "\n".join(sorted(text.splitlines()))
    return text


def interesting_tokens():
    return [
        b"", b"\x00", b"\xff", b"%n", b"%s", b"-1", b"0", b"2147483647",
        b"-2147483648", b"4294967295", b"\n", b"\r\n", b"A" * 128, b"../",
    ]


def mutate_bytes(data, rng):
    strategies = ["flip", "insert", "delete", "token", "duplicate"]
    choice = rng.choice(strategies)
    if choice == "flip":
        if not data:
            return b"\xff"
        buf = bytearray(data)
        i = rng.randrange(len(buf))
        buf[i] ^= 1 << rng.randrange(8)
        return bytes(buf)
    if choice == "insert":
        i = rng.randrange(len(data) + 1)
        return data[:i] + bytes([rng.randrange(256)]) + data[i:]
    if choice == "delete":
        if not data:
            return data
        i = rng.randrange(len(data))
        return data[:i] + data[i + 1:]
    if choice == "token":
        i = rng.randrange(len(data) + 1)
        token = rng.choice(interesting_tokens())
        return data[:i] + token + data[i:]
    if not data:
        return data
    i = rng.randrange(len(data))
    j = rng.randrange(i, len(data))
    return data[:j] + data[i:j] + data[j:]


def scratch_path(root, rel):
    target = (Path(root) / rel).resolve()
    target.relative_to(Path(root).resolve())
    return target


def run_one(binary, case):
    if not os.path.exists(binary):
        return {"exec_error": f"binary not found: {binary}"}
    scratch = tempfile.mkdtemp(prefix="swe_fuzz_")
    try:
        for file_spec in case.get("files") or []:
            rel = file_spec.get("path")
            if not rel:
                continue
            target = scratch_path(scratch, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_b64.b64decode(file_spec.get("content_b64") or ""))
        try:
            proc = subprocess.run(
                [binary, *[str(a) for a in (case.get("argv") or [])]],
                input=case.get("stdin"),
                cwd=scratch,
                env=os.environ | {str(k): str(v) for k, v in (case.get("env") or {}).items()},
                timeout=timeout_s,
                text=True,
                errors="replace",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            return {
                "timeout": False,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
                "returncode": proc.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"timeout": True, "stdout": "", "stderr": "", "returncode": None}
        except OSError as e:
            return {"exec_error": f"could not execute {binary}: {e}"}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def fingerprint(result):
    if result.get("exec_error"):
        return {"exec_error": result["exec_error"]}
    return {
        "timeout": result.get("timeout", False),
        "stdout": norm(result.get("stdout", "")),
        "stderr": "" if ignore_stderr else norm(result.get("stderr", "")),
        "returncode": None if ignore_returncode else result.get("returncode"),
    }


def canonical_case(case):
    return {
        "argv": [str(a) for a in (case.get("argv") or [])],
        "stdin": case.get("stdin"),
        "files": case.get("files") or [],
        "env": case.get("env") or {},
        "normalize": normalize,
    }


def case_key(case):
    data = _json.dumps(canonical_case(case), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


def store_case(case, diff):
    cases_dir = corpus_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)
    cid = case_key(case)
    path = cases_dir / f"{cid}.json"
    if path.exists():
        return {"status": "duplicate", "id": cid}
    record = canonical_case(case)
    record.update({"id": cid, "status": "open", "verdict": "diff", "diff": diff, "discovered_at": time.time()})
    path.write_text(_json.dumps(record, indent=2), encoding="utf-8")
    return {"status": "added", "id": cid}


def mutate_case(seed, rng):
    case = _json.loads(_json.dumps(seed))
    if case.get("stdin") is not None:
        raw = str(case.get("stdin")).encode("utf-8", errors="replace")
        case["stdin"] = mutate_bytes(raw, rng).decode("utf-8", errors="replace")
        return case
    files = case.get("files") or []
    if files:
        first = dict(files[0])
        raw = _b64.b64decode(first.get("content_b64") or "")
        first["content_b64"] = _b64.b64encode(mutate_bytes(raw, rng)).decode("ascii")
        case["files"] = [first, *files[1:]]
        return case
    argv = [str(a) for a in (case.get("argv") or [])]
    if argv:
        i = rng.randrange(len(argv))
        argv[i] = mutate_bytes(argv[i].encode("utf-8", errors="replace"), rng).decode("utf-8", errors="replace")
    else:
        argv = [mutate_bytes(b"", rng).decode("utf-8", errors="replace")]
    case["argv"] = argv
    return case


if not os.path.exists(REFERENCE):
    print(_json.dumps({"verdict": "reference_error", "error": f"reference not found: {REFERENCE}"}, indent=2))
    sys.exit(0)
if not os.path.exists(CANDIDATE):
    print(_json.dumps({"verdict": "reference_error", "error": f"candidate not found: {CANDIDATE}"}, indent=2))
    sys.exit(0)
if not isinstance(seed_cases, list) or not seed_cases:
    print(_json.dumps({"verdict": "tool_error", "error": "seed_cases must be a non-empty array"}, indent=2))
    sys.exit(0)

rng_seed = args.get("rng_seed")
if rng_seed is None:
    rng_seed = int.from_bytes(hashlib.sha256(_json.dumps(seed_cases, sort_keys=True).encode()).digest()[:8], "big")
rng = random.Random(int(rng_seed))

cases = []
for seed in seed_cases:
    if isinstance(seed, dict):
        cases.append(canonical_case(seed))
        for _ in range(mutations_per_seed):
            cases.append(canonical_case(mutate_case(seed, rng)))

seen = set()
deduped = []
for case in cases:
    key = case_key(case)
    if key not in seen:
        seen.add(key)
        deduped.append(case)

stats = {"total": len(deduped), "match": 0, "diff": 0, "nondeterministic": 0, "reference_error": 0}
diffs = []
stored = []

for case in deduped:
    ref_runs = [fingerprint(run_one(REFERENCE, case)) for _ in range(verify_runs)]
    if any("exec_error" in fp for fp in ref_runs):
        stats["reference_error"] += 1
        continue
    if any(fp != ref_runs[0] for fp in ref_runs):
        stats["nondeterministic"] += 1
        continue
    ref_fp = ref_runs[0]
    cand_fp = fingerprint(run_one(CANDIDATE, case))
    if ref_fp == cand_fp:
        stats["match"] += 1
        continue
    stats["diff"] += 1
    diff = {"reference": ref_fp, "candidate": cand_fp}
    record = {"case": canonical_case(case), "diff": diff}
    if store_corpus:
        stored.append(store_case(case, diff))
    if len(diffs) < max_reported:
        diffs.append(record)

print(_json.dumps({
    "verdict": "campaign_complete",
    "rng_seed": rng_seed,
    "stats": stats,
    "diffs": diffs,
    "stored": stored,
}, indent=2))
'''


class FuzzCampaignTool(BaseTool):
    name = "fuzz_campaign"
    description = (
        "Run a small deterministic fuzz + differential campaign from semantic seed cases. "
        "Mutates stdin, file contents, or argv; verifies reference determinism; compares reference "
        "and candidate behavior; optionally stores confirmed diffs in the regression corpus."
    )
    parameters = {
        "type": "object",
        "properties": {
            "seed_cases": {
                "type": "array",
                "description": "Seed cases shaped as {argv, stdin, files, env}.",
                "items": {"type": "object"},
            },
            "mutations_per_seed": {"type": "integer", "description": "Mutations generated per seed (default 8, max 200)."},
            "rng_seed": {"type": "integer", "description": "Optional deterministic RNG seed."},
            "timeout_s": {"type": "integer", "description": "Per-process timeout in seconds."},
            "verify_runs": {"type": "integer", "description": "Reference self-verification runs."},
            "normalize": {
                "type": "object",
                "description": "Normalization options: mask_regexes, ignore_stderr, ignore_returncode, sort_lines.",
            },
            "reference_path": {"type": "string", "description": "Override reference binary path."},
            "candidate_path": {"type": "string", "description": "Override candidate binary path."},
            "corpus_dir": {"type": "string", "description": "Workspace-relative corpus directory."},
            "store_corpus": {"type": "boolean", "description": "Store confirmed diffs in corpus (default true)."},
            "max_reported": {"type": "integer", "description": "Maximum diff records included in output."},
        },
        "required": ["seed_cases"],
    }

    def validate(self, args: dict[str, Any]) -> str:
        if not isinstance(args.get("seed_cases"), list) or not args.get("seed_cases"):
            return "fuzz_campaign requires a non-empty `seed_cases` array."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "seed_cases": action.get("seed_cases") or [],
            "mutations_per_seed": 8 if action.get("mutations_per_seed") is None else action.get("mutations_per_seed"),
            "rng_seed": action.get("rng_seed"),
            "timeout_s": action.get("timeout_s") or 10,
            "verify_runs": action.get("verify_runs") or 3,
            "normalize": action.get("normalize") or {},
            "reference_path": action.get("reference_path") or _DEFAULT_REFERENCE,
            "candidate_path": action.get("candidate_path") or _DEFAULT_CANDIDATE,
            "corpus_dir": action.get("corpus_dir") or ".m7_corpus",
            "store_corpus": action.get("store_corpus", True),
            "max_reported": action.get("max_reported") or 10,
        }
        return run_python_tool(env, payload, _BODY)


TOOL = FuzzCampaignTool()
