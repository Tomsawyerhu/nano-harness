"""Persistent regression corpus for the differential test-agent (M7).

Validated failing cases are written to disk under ``/workspace/.m7_corpus`` so they survive the
builder's context compaction and can be replayed each round (catching "fixed A, broke B"
regressions and avoiding re-fuzzing from scratch). This is the first cross-step persistent
store in the project; it follows the disk-record discipline already used by context_compact
(resolve under workspace, sanitized filenames, JSONL index). The directory is excluded from the
submission tarball so it never leaks into the candidate.
"""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool

_BODY = r'''
import hashlib
import json as _json
import time

action = (args.get("action") or "").strip().lower()
corpus_dir = safe_path(args.get("corpus_dir") or ".m7_corpus")
cases_dir = corpus_dir / "cases"
index_path = corpus_dir / "index.jsonl"


def case_key(case):
    canonical = _json.dumps(
        {"argv": case.get("argv"), "stdin": case.get("stdin"),
         "files": case.get("files"), "normalize": case.get("normalize")},
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def summary_of(case):
    return f"argv={case.get('argv')} verdict={case.get('verdict')}"


if action == "add":
    case = args.get("case") or {}
    if not isinstance(case, dict):
        print("Error: `case` must be an object."); sys.exit(1)
    cases_dir.mkdir(parents=True, exist_ok=True)
    cid = case_key(case)
    path = cases_dir / f"{cid}.json"
    if path.exists():
        print(_json.dumps({"status": "duplicate", "id": cid})); sys.exit(0)
    record = dict(case)
    record.update({"id": cid, "status": "open", "discovered_at": time.time()})
    path.write_text(_json.dumps(record, indent=2), encoding="utf-8")
    with index_path.open("a", encoding="utf-8") as fh:
        fh.write(_json.dumps({"id": cid, "summary": summary_of(case)}) + "\n")
    print(_json.dumps({"status": "added", "id": cid}))

elif action == "list":
    if not cases_dir.exists():
        print(_json.dumps({"cases": []})); sys.exit(0)
    cases = []
    for p in sorted(cases_dir.glob("*.json")):
        try:
            rec = _json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        cases.append({"id": rec.get("id"), "status": rec.get("status"),
                      "verdict": rec.get("verdict"), "summary": summary_of(rec)})
    print(_json.dumps({"count": len(cases), "cases": cases}, indent=2))

elif action == "get":
    cid = args.get("id")
    path = cases_dir / f"{cid}.json"
    if not path.exists():
        print(f"Error: no case with id {cid!r}."); sys.exit(1)
    print(path.read_text(encoding="utf-8"))

elif action == "mark_resolved":
    cid = args.get("id")
    path = cases_dir / f"{cid}.json"
    if not path.exists():
        print(f"Error: no case with id {cid!r}."); sys.exit(1)
    rec = _json.loads(path.read_text(encoding="utf-8"))
    rec["status"] = "resolved"
    rec["resolved_at"] = time.time()
    path.write_text(_json.dumps(rec, indent=2), encoding="utf-8")
    print(_json.dumps({"status": "resolved", "id": cid}))

else:
    print(f"Error: unknown action {action!r}. Use add | list | get | mark_resolved.")
    sys.exit(1)
'''


class RegressionCorpusTool(BaseTool):
    name = "regression_corpus"
    description = (
        "Persist and replay validated differential-test failing cases. "
        "Actions: add (store a validated case; deduped by input hash), list (summaries for replay), "
        "get (full case by id), mark_resolved (after the builder fixes it). Stored on disk so it "
        "survives context compaction."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "get", "mark_resolved"]},
            "case": {
                "type": "object",
                "description": "For add: validated case {argv, stdin, files, normalize, reference_fingerprint, verdict}.",
            },
            "id": {"type": "string", "description": "Case id for get / mark_resolved."},
            "corpus_dir": {"type": "string", "description": "Workspace-relative corpus directory (default .m7_corpus)."},
        },
        "required": ["action"],
    }

    def validate(self, args: dict[str, Any]) -> str:
        action = (args.get("action") or "").strip().lower()
        if action not in {"add", "list", "get", "mark_resolved"}:
            return "regression_corpus requires action in: add, list, get, mark_resolved."
        if action == "add" and not isinstance(args.get("case"), dict):
            return "regression_corpus add requires a `case` object."
        if action in {"get", "mark_resolved"} and not args.get("id"):
            return f"regression_corpus {action} requires an `id`."
        return ""

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "action": action.get("action"),
            "case": action.get("case"),
            "id": action.get("id"),
            "corpus_dir": action.get("corpus_dir"),
        }
        return run_python_tool(env, payload, _BODY)


TOOL = RegressionCorpusTool()
