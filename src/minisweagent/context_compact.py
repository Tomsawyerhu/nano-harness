"""Context compaction helpers for long-running agents.

This mirrors the four-layer pipeline from ``learn-claude-code/s08_context_compact``:
large latest tool outputs are persisted first, then the middle of long histories
is snipped, old tool results are micro-compacted, and finally an LLM summary is
used when the prompt is still too large.
"""

from __future__ import annotations

import base64
import copy
import json
import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, Field

SUMMARY_PROMPT = (
    "Summarize this coding-agent conversation so work can continue.\n"
    "Use this exact structure when the information is available:\n"
    "1. Current goal\n"
    "2. Stable instructions and exact final-submission commands or sentinel strings\n"
    "3. Current workspace state\n"
    "4. Files read or changed\n"
    "5. Build/test commands already run and their results\n"
    "6. Known failures, mismatches, and constraints\n"
    "7. Next exact actions\n"
    "8. Things not to repeat unless new evidence appears\n"
    "Do not paraphrase exact commands, flags, file paths, or sentinel strings that are needed to finish the task.\n"
    "\n"
    "ProgramBench-specific hard constraints:\n"
    "- If this is a ProgramBench/reverse-engineering task, source code, generated source, build metadata, and helper "
    "scripts required for the submitted build must live under the workspace/repository root, normally `/workspace`.\n"
    "- `compile.sh` must be `/workspace/compile.sh`; it must be executable and build `/workspace/executable` from "
    "files in the workspace root tree.\n"
    "- Do not summarize `/tmp/...` or another temporary project directory as the current workspace state. Temporary "
    "directories may be test sandboxes only; they are not submitted.\n"
    "- If any source/build files currently live in `/tmp` or another temporary/absolute project directory, the next "
    "exact action must be to migrate those files into `/workspace` and make `/workspace/compile.sh` build them.\n"
    "- Preserve any evidence that `compile.sh` depends on `/tmp`, absolute paths, shell state, or a prebuilt "
    "`./executable` as a known failure to fix before submission.\n"
    "Be compact but concrete.\n\n"
)
FOCUS_PROMPT = "Pay special attention to preserving details about: {focus}\n\n"

MICRO_COMPACT_PLACEHOLDER = "[Earlier tool result compacted. Re-run if needed.]"
MANUAL_COMPACT_OBSERVATION = "[Compacted. Conversation history has been summarized.]"


class ContextCompactConfig(BaseModel):
    enabled: bool = False
    """Enable the s08-style context compaction pipeline."""
    context_limit: int = 350_000
    """Estimated context-size threshold that triggers LLM history summarization."""
    max_messages: int = 100
    """Target number of messages after middle-message snipping runs."""
    snip_trigger_messages: int | None = None
    """Number of messages that triggers snipping; defaults to a hysteresis above max_messages."""
    keep_head: int = 20
    """Number of leading messages to keep during snipping."""
    keep_recent_tool_results: int = 5
    """Number of recent tool results left intact by micro-compaction."""
    micro_compact_threshold: int = 2_000
    """Minimum tool-result length replaced by micro-compaction once it is no longer recent."""
    preserve_tool_results_for: list[str] = Field(default_factory=lambda: ["read_file", "task", "load_skill"])
    """Tool names whose outputs should not be replaced by micro-compaction."""
    persist_threshold: int = 10_000
    """Persist individual tool outputs larger than this many characters."""
    tool_result_budget: int = 200_000
    """Maximum total size for the latest batch of tool results."""
    transcript_dir: str | Path = ".transcripts"
    """Directory for JSONL transcripts; relative paths are resolved per agent run."""
    compact_records_dir: str | Path = ".context_compact"
    """Directory for per-compaction input/output records; relative paths are resolved per agent run."""
    tool_results_dir: str | Path = ".task_outputs/tool-results"
    """Directory for persisted tool outputs; relative paths are resolved per agent run."""
    summary_max_tokens: int = 12_000
    """Maximum tokens for the summary LLM call."""
    summary_input_budget: int = 120_000
    """Maximum characters of normalized conversation included in each summary prompt."""
    auto_keep_recent_messages: int = 20
    """Number of recent raw messages kept after an automatic LLM summary."""
    min_steps_between_auto_compact: int = 20
    """Minimum model calls between automatic LLM summaries. 0 disables the cooldown."""
    max_auto_compacts: int = 5
    """Maximum automatic LLM summaries per agent run. 0 disables the cap."""
    reactive_retries: int = 1
    """Number of prompt-too-long reactive compaction retries per agent query."""


@dataclass
class ObservationRef:
    message_index: int
    block_index: int | None
    field: str


def _strip_extra_fields(value: Any) -> Any:
    """Return the message shape used for model context accounting.

    Runtime messages carry local trajectory metadata in ``extra`` (raw provider
    responses, parsed actions, costs, timestamps, reasoning metadata). Model
    adapters strip those fields before API calls, so context compaction should
    not count or summarize them.
    """
    if isinstance(value, dict):
        return {key: _strip_extra_fields(item) for key, item in value.items() if key != "extra"}
    if isinstance(value, list):
        return [_strip_extra_fields(item) for item in value]
    return value


def messages_for_context_accounting(messages: list[dict]) -> list[dict]:
    """Normalize messages to the API-visible shape used by compaction heuristics."""
    return [_strip_extra_fields(message) for message in messages]


def estimate_size(messages: list[dict]) -> int:
    return len(json.dumps(messages_for_context_accounting(messages), ensure_ascii=False, default=str))


def _jsonable_usage(usage: Any) -> dict[str, Any] | None:
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        usage = usage.model_dump()
    elif not isinstance(usage, dict):
        usage = {
            key: getattr(usage, key)
            for key in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "prompt_tokens_details",
                "completion_tokens_details",
            )
            if hasattr(usage, key)
        }
    if not isinstance(usage, dict):
        return None
    jsonable = json.loads(json.dumps(usage, default=str))
    return jsonable if jsonable else None


def _summary_usage(summary_result: dict[str, Any]) -> dict[str, Any] | None:
    response = summary_result.get("response")
    usage = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    return _jsonable_usage(usage)


def _summary_meta(summary_result: dict[str, Any], *, kind: str, transcript_path: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "type": kind,
        "transcript_path": str(transcript_path),
        "summary_cost": summary_result.get("cost", 0.0),
        "timestamp": time.time(),
    }
    usage = _summary_usage(summary_result)
    if usage is not None:
        meta["summary_usage"] = usage
    return meta


def _preview_text(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    marker = f"\n...[truncated {len(text) - limit} chars]...\n"
    keep = max(0, limit - len(marker))
    head = keep // 2
    tail = keep - head
    return text[:head] + marker + text[-tail:]


def _message_role(message: dict) -> str:
    return str(message.get("role") or message.get("type") or message.get("object") or "message")


def _message_outline(index: int, message: dict, *, preview_limit: int) -> dict[str, Any]:
    outline: dict[str, Any] = {"index": index, "role": _message_role(message)}
    for key in ("tool_call_id", "call_id", "id", "name"):
        if message.get(key):
            outline[key] = message[key]

    content = _content_as_text(message.get("content"))
    if not content and message.get("output") is not None:
        content = _content_as_text(message.get("output"))
    if content:
        outline["content_preview"] = _preview_text(content, preview_limit)

    tool_calls = []
    for call_id, tool_name in _iter_tool_request_items(message):
        item: dict[str, Any] = {"name": tool_name}
        if call_id:
            item["id"] = call_id
        tool_calls.append(item)
    if tool_calls:
        outline["tool_calls"] = tool_calls

    return outline


def _message_outlines(messages: list[dict], *, start_index: int, preview_limit: int) -> list[dict[str, Any]]:
    return [
        _message_outline(index, message, preview_limit=preview_limit)
        for index, message in enumerate(messages, start=start_index)
    ]


def _summary_conversation(messages: list[dict], *, budget: int) -> str:
    normalized = messages_for_context_accounting(messages)
    full = json.dumps(normalized, ensure_ascii=False, default=str)
    if len(full) <= budget:
        return full

    prefix_count = len(_context_prefix(normalized))
    prefix = normalized[:prefix_count]
    body = normalized[prefix_count:]

    def build_payload(tail_count: int, preview_limit: int, *, raw_tail: bool, raw_prefix: bool) -> str:
        tail_start = max(len(body) - tail_count, 0)
        while tail_start > 0 and _is_observation_message(body[tail_start]):
            tail_start -= 1
        middle = body[:tail_start]
        tail = body[tail_start:]
        payload: dict[str, Any] = {
            "summary_input_note": (
                "The full normalized conversation exceeded the summary input budget. "
                "Initial task messages and recent messages are preserved, while the middle is represented "
                "as message outlines with content previews. Local trajectory metadata fields named `extra` "
                "were removed before building this summary input."
            ),
            "total_messages": len(normalized),
            "preserved_initial_messages": prefix
            if raw_prefix
            else _message_outlines(prefix, start_index=0, preview_limit=preview_limit),
            "middle_message_outline": _message_outlines(
                middle,
                start_index=prefix_count,
                preview_limit=preview_limit,
            ),
            "preserved_recent_messages": tail
            if raw_tail
            else _message_outlines(
                tail,
                start_index=prefix_count + tail_start,
                preview_limit=preview_limit,
            ),
        }
        return json.dumps(payload, ensure_ascii=False, default=str)

    for tail_count in (60, 40, 20, 10):
        for preview_limit in (1200, 600, 300):
            for raw_tail in (True, False):
                text = build_payload(tail_count, preview_limit, raw_tail=raw_tail, raw_prefix=True)
                if len(text) <= budget:
                    return text

    for tail_count in (20, 10, 5):
        for preview_limit in (300, 160, 80):
            text = build_payload(tail_count, preview_limit, raw_tail=False, raw_prefix=False)
            if len(text) <= budget:
                return text

    fallback = build_payload(5, 80, raw_tail=False, raw_prefix=False)
    return _preview_text(fallback, budget)


def is_context_window_error(error: Exception) -> bool:
    text = str(error).lower()
    return any(
        marker in text
        for marker in (
            "prompt_too_long",
            "too many tokens",
            "context window",
            "context length",
            "maximum context",
            "contextwindowexceeded",
        )
    )


def enable_context_compact_config(config: dict) -> dict:
    """Mutate a run config so compaction is enabled and the compact tool is exposed."""
    agent_config = config.setdefault("agent", {})
    compact_config = agent_config.setdefault("context_compact", {})
    compact_config["enabled"] = True

    model_config = config.setdefault("model", {})
    tool_names = list(model_config.get("tool_names") or ["bash"])
    if "compact" not in tool_names:
        tool_names.append("compact")
    model_config["tool_names"] = tool_names
    return config


def _is_response_api_format(messages: list[dict]) -> bool:
    return any(
        msg.get("type") in {"message", "function_call_output"} or msg.get("object") == "response"
        for msg in messages
    )


def _make_user_message(messages: list[dict], content: str, *, extra: dict[str, Any] | None = None) -> dict:
    msg: dict
    if _is_response_api_format(messages):
        msg = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": content}]}
    else:
        msg = {"role": "user", "content": content}
    if extra:
        msg["extra"] = extra
    return msg


def _is_system_message(message: dict) -> bool:
    return message.get("role") == "system"


def _system_prefix(messages: list[dict]) -> list[dict]:
    if messages and _is_system_message(messages[0]):
        return [copy.deepcopy(messages[0])]
    return []


def _context_prefix(messages: list[dict]) -> list[dict]:
    """Keep stable task instructions that should survive history compaction."""
    prefix: list[dict] = []
    index = 0
    if messages and _is_system_message(messages[0]):
        prefix.append(copy.deepcopy(messages[0]))
        index = 1
    if index < len(messages):
        message = messages[index]
        if message.get("role") == "user" and not _is_observation_message(message):
            prefix.append(copy.deepcopy(message))
    return prefix


def _drop_context_prefix(messages: list[dict]) -> list[dict]:
    index = 0
    if messages and _is_system_message(messages[0]):
        index = 1
    if index < len(messages):
        message = messages[index]
        if message.get("role") == "user" and not _is_observation_message(message):
            index += 1
    return messages[index:]


def _drop_prefixed_system(messages: list[dict]) -> list[dict]:
    if messages and _is_system_message(messages[0]):
        return messages[1:]
    return messages


def _message_has_tool_request(message: dict) -> bool:
    if message.get("tool_calls"):
        return True
    if message.get("extra", {}).get("actions"):
        return True
    if message.get("object") == "response":
        return any(isinstance(item, dict) and item.get("type") == "function_call" for item in message.get("output", []))
    return False


def _content_as_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if "text" in item:
                texts.append(str(item["text"]))
            elif item.get("type") == "tool_result":
                texts.append(str(item.get("content", "")))
        return "\n".join(texts)
    return "" if content is None else str(content)


def _is_text_observation(message: dict) -> bool:
    extra = message.get("extra", {})
    if message.get("role") != "user":
        return False
    if any(key in extra for key in ("returncode", "raw_output", "exception_info")):
        return True
    return "<returncode>" in _content_as_text(message.get("content"))


def _is_observation_message(message: dict) -> bool:
    return (
        message.get("role") == "tool"
        or message.get("type") == "function_call_output"
        or _is_text_observation(message)
    )


def _collect_observation_refs(messages: list[dict]) -> list[ObservationRef]:
    refs: list[ObservationRef] = []
    for message_index, message in enumerate(messages):
        if message.get("role") == "tool":
            refs.append(ObservationRef(message_index, None, "content"))
        elif message.get("type") == "function_call_output":
            refs.append(ObservationRef(message_index, None, "output"))
        elif _is_text_observation(message):
            refs.append(ObservationRef(message_index, None, "content"))

        content = message.get("content")
        if isinstance(content, list):
            for block_index, block in enumerate(content):
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    refs.append(ObservationRef(message_index, block_index, "content"))
    return refs


def _get_ref_text(messages: list[dict], ref: ObservationRef) -> str:
    message = messages[ref.message_index]
    if ref.block_index is None:
        return _content_as_text(message.get(ref.field))
    block = message.get("content", [])[ref.block_index]
    return _content_as_text(block.get(ref.field))


def _set_ref_text(messages: list[dict], ref: ObservationRef, text: str) -> None:
    message = messages[ref.message_index]
    if ref.block_index is None:
        message[ref.field] = text
        if isinstance(message.get("extra"), dict) and "raw_output" in message["extra"]:
            message["extra"]["raw_output"] = text
        return
    block = message.get("content", [])[ref.block_index]
    block[ref.field] = text


def _get_ref_id(messages: list[dict], ref: ObservationRef) -> str:
    message = messages[ref.message_index]
    if ref.block_index is None:
        return str(
            message.get("tool_call_id")
            or message.get("call_id")
            or message.get("extra", {}).get("tool_call_id")
            or f"message_{ref.message_index}"
        )
    block = message.get("content", [])[ref.block_index]
    return str(block.get("tool_use_id") or f"message_{ref.message_index}_block_{ref.block_index}")


def _iter_tool_request_items(message: dict):
    for tool_call in message.get("tool_calls") or []:
        if not isinstance(tool_call, dict):
            continue
        function = tool_call.get("function") or {}
        yield tool_call.get("id"), function.get("name")

    for action in message.get("extra", {}).get("actions") or []:
        if not isinstance(action, dict):
            continue
        yield action.get("tool_call_id"), action.get("tool_name") or "bash"

    if message.get("object") == "response":
        for item in message.get("output") or []:
            if isinstance(item, dict) and item.get("type") == "function_call":
                yield item.get("call_id") or item.get("id"), item.get("name")

    if message.get("type") == "function_call":
        yield message.get("call_id") or message.get("id"), message.get("name")


def _tool_name_by_call_id(messages: list[dict]) -> dict[str, str]:
    mapping = {}
    for message in messages:
        for call_id, tool_name in _iter_tool_request_items(message):
            if call_id and tool_name:
                mapping[str(call_id)] = str(tool_name)
    return mapping


def _get_ref_tool_name(messages: list[dict], ref: ObservationRef, tool_names_by_call_id: dict[str, str]) -> str | None:
    message = messages[ref.message_index]
    if isinstance(message.get("extra"), dict) and message["extra"].get("tool_name"):
        return str(message["extra"]["tool_name"])

    call_id = _get_ref_id(messages, ref)
    if call_id in tool_names_by_call_id:
        return tool_names_by_call_id[call_id]

    text = _get_ref_text(messages, ref).lstrip()
    if text.startswith("<read_file ") or "\n<read_file " in text:
        return "read_file"
    return None


def _message_preserved_tool_names(
    messages: list[dict],
    index: int,
    tool_names_by_call_id: dict[str, str],
) -> set[str]:
    """Return preserved tool names represented by a request or observation message."""
    message = messages[index]
    names = {
        str(tool_name)
        for _, tool_name in _iter_tool_request_items(message)
        if tool_name
    }
    for ref in _collect_observation_refs(messages):
        if ref.message_index != index:
            continue
        tool_name = _get_ref_tool_name(messages, ref, tool_names_by_call_id)
        if tool_name:
            names.add(tool_name)
    return names


def _protected_tool_message_indexes(messages: list[dict], preserved_tool_names: set[str]) -> set[int]:
    """Find request/observation messages for tools that snip compaction must keep."""
    if not preserved_tool_names:
        return set()
    tool_names_by_call_id = _tool_name_by_call_id(messages)
    protected: set[int] = set()
    for index in range(len(messages)):
        if _message_preserved_tool_names(messages, index, tool_names_by_call_id) & preserved_tool_names:
            protected.add(index)
    return protected


def _trailing_observation_refs(messages: list[dict]) -> list[ObservationRef]:
    start = len(messages)
    while start > 0 and _is_observation_message(messages[start - 1]):
        start -= 1
    if start == len(messages):
        return []
    return [
        ref
        for ref in _collect_observation_refs(messages)
        if start <= ref.message_index < len(messages)
    ]


def _tail_with_tool_boundaries(messages: list[dict], keep_count: int) -> list[dict]:
    if len(messages) <= keep_count:
        return messages[:]
    start = len(messages) - keep_count
    while start > 0 and _is_observation_message(messages[start]):
        start -= 1
    return messages[start:]


def _sanitize_filename(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return value or "unknown"


class ContextCompactor:
    def __init__(self, config: ContextCompactConfig, *, base_dir: Path | None = None, env: Any | None = None):
        self.config = config
        self.base_dir = base_dir or Path.cwd()
        self.env = env
        self.auto_compact_count = 0
        self.last_auto_compact_step: int | None = None

    def preprocess(
        self, messages: list[dict], model: Any, *, current_step: int | None = None
    ) -> tuple[list[dict], dict[str, Any]]:
        if not self.config.enabled:
            return messages, {}

        original_messages = copy.deepcopy(messages)
        messages = self.tool_result_budget(messages)
        messages = self.snip_compact(messages)
        messages = self.micro_compact(messages)
        preprocess_meta: dict[str, Any] = {}
        if self._messages_changed(original_messages, messages):
            preprocess_meta = {
                "type": "preprocess",
                "timestamp": time.time(),
                "steps": ["tool_result_budget", "snip_compact", "micro_compact"],
                "input_messages": len(original_messages),
                "output_messages": len(messages),
            }
            record_path = self.write_compact_record("preprocess", original_messages, messages, preprocess_meta)
            preprocess_meta["compact_record_path"] = str(record_path)
            self.write_compact_record_meta(record_path, preprocess_meta)

        estimated_size = estimate_size(messages)
        if estimated_size > self.config.context_limit and self._can_auto_compact(current_step):
            messages, meta = self.compact_history(messages, model, kind="auto", label="[Compacted]")
            self.auto_compact_count += 1
            self.last_auto_compact_step = current_step
            meta["auto_compact_count"] = self.auto_compact_count
            if current_step is not None:
                meta["step"] = current_step
            if meta.get("compact_record_path"):
                self.write_compact_record_meta(Path(meta["compact_record_path"]), meta)
            compact_meta = {"auto_compact": meta}
            if preprocess_meta:
                compact_meta["preprocess_compact"] = preprocess_meta
            return messages, compact_meta
        if estimated_size > self.config.context_limit:
            skip_meta = self._auto_compact_skip_meta(current_step, estimated_size)
            if preprocess_meta:
                return messages, {"preprocess_compact": preprocess_meta, "auto_compact_skipped": skip_meta}
            return messages, {"auto_compact_skipped": skip_meta}
        if preprocess_meta:
            return messages, {"preprocess_compact": preprocess_meta}
        return messages, {}

    def _can_auto_compact(self, current_step: int | None) -> bool:
        if self.config.max_auto_compacts and self.auto_compact_count >= self.config.max_auto_compacts:
            return False
        if (
            self.config.min_steps_between_auto_compact
            and current_step is not None
            and self.last_auto_compact_step is not None
            and current_step - self.last_auto_compact_step < self.config.min_steps_between_auto_compact
        ):
            return False
        return True

    def _auto_compact_skip_meta(self, current_step: int | None, estimated_size: int) -> dict[str, Any]:
        reason = "cooldown"
        if self.config.max_auto_compacts and self.auto_compact_count >= self.config.max_auto_compacts:
            reason = "max_auto_compacts"
        return {
            "type": "auto_skipped",
            "reason": reason,
            "timestamp": time.time(),
            "step": current_step,
            "auto_compact_count": self.auto_compact_count,
            "last_auto_compact_step": self.last_auto_compact_step,
            "estimated_size": estimated_size,
            "context_limit": self.config.context_limit,
        }

    def manual_compact(
        self, messages: list[dict], model: Any, *, focus: str | None = None
    ) -> tuple[list[dict], dict[str, Any]]:
        return self.compact_history(messages, model, kind="manual", label="[Compacted]", focus=focus)

    def reactive_compact(self, messages: list[dict], model: Any) -> tuple[list[dict], dict[str, Any]]:
        input_messages = copy.deepcopy(messages)
        transcript_path = self.write_transcript(messages)
        summary_result = self.summarize_history(messages, model)
        summary = summary_result["summary"]
        meta = _summary_meta(summary_result, kind="reactive", transcript_path=transcript_path)
        summary_message = _make_user_message(
            messages,
            f"[Reactive compact]\n\n{summary}",
            extra={"context_compact": meta},
        )
        tail = _tail_with_tool_boundaries(_drop_context_prefix(messages), 5)
        output_messages = [*_context_prefix(messages), summary_message, *tail]
        record_path = self.write_compact_record("reactive", input_messages, output_messages, meta, summary=summary)
        meta["compact_record_path"] = str(record_path)
        summary_message.setdefault("extra", {}).setdefault("context_compact", {})["compact_record_path"] = str(record_path)
        self.write_compact_record_meta(record_path, meta)
        return output_messages, meta

    def snip_compact(self, messages: list[dict]) -> list[dict]:
        trigger_messages = self.config.snip_trigger_messages
        if trigger_messages is None:
            trigger_messages = max(self.config.max_messages + 20, int(self.config.max_messages * 1.5))
        if len(messages) <= trigger_messages:
            return messages

        keep_head = self.config.keep_head
        keep_tail = self.config.max_messages - keep_head
        head = messages[:keep_head]
        while head and _message_has_tool_request(head[-1]):
            head = head[:-1]

        tail_start = max(len(messages) - keep_tail, 0)
        while tail_start > 0 and _is_observation_message(messages[tail_start]):
            tail_start -= 1
        tail = messages[tail_start:]

        snipped = len(messages) - len(head) - len(tail)
        if snipped <= 0:
            return messages
        protected_tool_names = set(self.config.preserve_tool_results_for or [])
        protected_indexes = _protected_tool_message_indexes(messages, protected_tool_names)
        head_indexes = set(range(len(head)))
        tail_indexes = set(range(tail_start, len(messages)))
        protected_middle_indexes = sorted(protected_indexes - head_indexes - tail_indexes)
        placeholder = _make_user_message(
            messages,
            f"[snipped {snipped} messages]",
            extra={"context_compact": {"type": "snip", "snipped_messages": snipped, "timestamp": time.time()}},
        )
        protected_middle = [copy.deepcopy(messages[index]) for index in protected_middle_indexes]
        return [*head, placeholder, *protected_middle, *tail]

    def micro_compact(self, messages: list[dict]) -> list[dict]:
        refs = _collect_observation_refs(messages)
        if len(refs) <= self.config.keep_recent_tool_results:
            return messages
        preserved_tool_names = set(self.config.preserve_tool_results_for or [])
        tool_names_by_call_id = _tool_name_by_call_id(messages)
        for ref in refs[: -self.config.keep_recent_tool_results]:
            if _get_ref_tool_name(messages, ref, tool_names_by_call_id) in preserved_tool_names:
                continue
            if len(_get_ref_text(messages, ref)) > self.config.micro_compact_threshold:
                _set_ref_text(messages, ref, MICRO_COMPACT_PLACEHOLDER)
        return messages

    def tool_result_budget(self, messages: list[dict]) -> list[dict]:
        if not messages:
            return messages
        refs = _trailing_observation_refs(messages)

        last = messages[-1]
        if not refs and last.get("role") == "user" and isinstance(last.get("content"), list):
            refs = [
                ref
                for ref in _collect_observation_refs([last])
                if ref.message_index == 0
            ]
            if refs:
                # The refs were collected against a single-message list; remap them.
                refs = [ObservationRef(len(messages) - 1, ref.block_index, ref.field) for ref in refs]

        total = sum(len(_get_ref_text(messages, ref)) for ref in refs)
        if total <= self.config.tool_result_budget:
            return messages

        ranked_refs = sorted(refs, key=lambda ref: len(_get_ref_text(messages, ref)), reverse=True)
        for ref in ranked_refs:
            if total <= self.config.tool_result_budget:
                break
            content = _get_ref_text(messages, ref)
            if len(content) <= self.config.persist_threshold:
                continue
            replacement = self.persist_large_output(_get_ref_id(messages, ref), content)
            _set_ref_text(messages, ref, replacement)
            total = sum(len(_get_ref_text(messages, item)) for item in refs)
        return messages

    def persist_large_output(self, tool_use_id: str, output: str) -> str:
        if len(output) <= self.config.persist_threshold:
            return output
        if not self._is_local_env():
            return self.persist_large_output_in_environment(tool_use_id, output)
        output_dir = self._resolve_dir(self.config.tool_results_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / f"{_sanitize_filename(tool_use_id)}.txt"
        if path.exists() and path.read_text(encoding="utf-8", errors="replace") != output:
            path = output_dir / f"{_sanitize_filename(tool_use_id)}_{int(time.time() * 1000)}.txt"
        if not path.exists():
            path.write_text(output, encoding="utf-8")
        return f"<persisted-output>\nFull output: {path}\nPreview:\n{output[:2000]}\n</persisted-output>"

    def persist_large_output_in_environment(self, tool_use_id: str, output: str) -> str:
        env_path = self._environment_output_path(tool_use_id)
        write_result = self._write_environment_file(env_path, output)
        if write_result.get("returncode") != 0:
            fallback = self._write_environment_file_with_heredoc(env_path, output)
            if fallback.get("returncode") != 0:
                error = fallback.get("output") or fallback.get("exception_info") or write_result.get("output", "")
                return (
                    "<persisted-output failed>\n"
                    f"Could not write full output inside the execution environment at: {env_path}\n"
                    f"Error: {error[:1000]}\n"
                    f"Preview:\n{output[:2000]}\n"
                    "</persisted-output failed>"
                )
        return f"<persisted-output>\nFull output: {env_path}\nPreview:\n{output[:2000]}\n</persisted-output>"

    def _is_local_env(self) -> bool:
        if self.env is None:
            return True
        env_type = f"{self.env.__class__.__module__}.{self.env.__class__.__name__}"
        return env_type == "minisweagent.environments.local.LocalEnvironment"

    def _environment_output_path(self, tool_use_id: str) -> str:
        output_dir = PurePosixPath(str(self.config.tool_results_dir))
        if not output_dir.is_absolute():
            cwd = str(getattr(getattr(self.env, "config", None), "cwd", "") or "/")
            output_dir = PurePosixPath(cwd) / output_dir
        return str(output_dir / f"{_sanitize_filename(tool_use_id)}.txt")

    def _write_environment_file(self, path: str, content: str) -> dict[str, Any]:
        if getattr(self.env, "container_id", None) and getattr(getattr(self.env, "config", None), "executable", None):
            return self._copy_file_into_container(path, content)
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        script = "\n".join(
            [
                "import base64",
                "from pathlib import Path",
                f"path = Path({json.dumps(path)})",
                "path.parent.mkdir(parents=True, exist_ok=True)",
                f"path.write_text(base64.b64decode({json.dumps(encoded)}).decode('utf-8'), encoding='utf-8')",
            ]
        )
        command = "python3 - <<'PY'\n" + script + "\nPY"
        return self.env.execute({"command": command})

    def _copy_file_into_container(self, path: str, content: str) -> dict[str, Any]:
        mkdir_result = self.env.execute({"command": f"mkdir -p {shlex.quote(str(PurePosixPath(path).parent))}"})
        if mkdir_result.get("returncode") != 0:
            return mkdir_result

        temp_dir = self._resolve_dir(self.config.tool_results_dir)
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = temp_dir / f".{_sanitize_filename(path)}.{int(time.time() * 1000)}.tmp"
        temp_path.write_text(content, encoding="utf-8")
        try:
            result = subprocess.run(
                [
                    getattr(self.env.config, "executable"),
                    "cp",
                    str(temp_path),
                    f"{getattr(self.env, 'container_id')}:{path}",
                ],
                capture_output=True,
                text=True,
                timeout=getattr(self.env.config, "timeout", 30),
                encoding="utf-8",
                errors="replace",
            )
            return {"output": result.stdout + result.stderr, "returncode": result.returncode, "exception_info": ""}
        except Exception as e:
            raw_output = getattr(e, "output", None)
            raw_output = (
                raw_output.decode("utf-8", errors="replace") if isinstance(raw_output, bytes) else (raw_output or "")
            )
            return {
                "output": raw_output,
                "returncode": -1,
                "exception_info": f"An error occurred while copying persisted output into the container: {e}",
            }
        finally:
            temp_path.unlink(missing_ok=True)

    def _write_environment_file_with_heredoc(self, path: str, content: str) -> dict[str, Any]:
        marker = f"MSWEA_TOOL_OUTPUT_{int(time.time() * 1000)}"
        while marker in content:
            marker += "_X"
        quoted_path = shlex.quote(path)
        quoted_dir = shlex.quote(str(PurePosixPath(path).parent))
        command = f"mkdir -p {quoted_dir} && cat > {quoted_path} <<'{marker}'\n{content}\n{marker}"
        return self.env.execute({"command": command})

    def compact_history(
        self,
        messages: list[dict],
        model: Any,
        *,
        kind: str,
        label: str,
        focus: str | None = None,
    ) -> tuple[list[dict], dict[str, Any]]:
        input_messages = copy.deepcopy(messages)
        transcript_path = self.write_transcript(messages)
        summary_result = self.summarize_history(messages, model, focus=focus)
        summary = summary_result["summary"]
        meta = _summary_meta(summary_result, kind=kind, transcript_path=transcript_path)
        if focus:
            meta["focus"] = focus
        summary_message = _make_user_message(
            messages,
            f"{label}\n\n{summary}",
            extra={"context_compact": meta},
        )
        output_messages = self._summary_output_messages(messages, summary_message, kind=kind)
        record_path = self.write_compact_record(kind, input_messages, output_messages, meta, summary=summary)
        meta["compact_record_path"] = str(record_path)
        summary_message.setdefault("extra", {}).setdefault("context_compact", {})["compact_record_path"] = str(record_path)
        self.write_compact_record_meta(record_path, meta)
        return output_messages, meta

    def _summary_output_messages(self, messages: list[dict], summary_message: dict, *, kind: str) -> list[dict]:
        if kind != "auto" or self.config.auto_keep_recent_messages <= 0:
            return [*_context_prefix(messages), summary_message]
        tail = _tail_with_tool_boundaries(
            _drop_context_prefix(messages),
            self.config.auto_keep_recent_messages,
        )
        return [*_context_prefix(messages), summary_message, *tail]

    def write_compact_record(
        self,
        kind: str,
        input_messages: list[dict],
        output_messages: list[dict],
        meta: dict[str, Any],
        *,
        summary: str | None = None,
    ) -> Path:
        record_dir = self._next_compact_record_dir(kind)
        self.write_messages_jsonl(record_dir / "input.jsonl", input_messages)
        self.write_messages_jsonl(record_dir / "output.jsonl", output_messages)
        self.write_compact_record_meta(record_dir, meta)
        if summary is not None:
            (record_dir / "summary.txt").write_text(summary, encoding="utf-8")
        return record_dir

    def write_compact_record_meta(self, record_dir: Path, meta: dict[str, Any]) -> None:
        (record_dir / "meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")

    def write_messages_jsonl(self, path: Path, messages: list[dict]) -> None:
        with path.open("w", encoding="utf-8") as file:
            for message in messages:
                file.write(json.dumps(message, default=str) + "\n")

    def _next_compact_record_dir(self, kind: str) -> Path:
        records_dir = self._resolve_dir(self.config.compact_records_dir)
        records_dir.mkdir(parents=True, exist_ok=True)
        base = records_dir / f"{int(time.time() * 1000)}_{_sanitize_filename(kind)}"
        path = base
        counter = 1
        while path.exists():
            path = records_dir / f"{base.name}_{counter}"
            counter += 1
        path.mkdir()
        return path

    def write_transcript(self, messages: list[dict]) -> Path:
        transcript_dir = self._resolve_dir(self.config.transcript_dir)
        transcript_dir.mkdir(parents=True, exist_ok=True)
        path = transcript_dir / f"transcript_{int(time.time())}.jsonl"
        counter = 1
        while path.exists():
            path = transcript_dir / f"transcript_{int(time.time())}_{counter}.jsonl"
            counter += 1
        self.write_messages_jsonl(path, messages)
        return path

    def summarize_history(self, messages: list[dict], model: Any, *, focus: str | None = None) -> dict[str, Any]:
        summarize = getattr(model, "summarize", None)
        if summarize is None:
            raise RuntimeError(
                "Context compaction requires the active model to implement summarize(prompt, max_tokens=...)."
            )
        conversation = _summary_conversation(messages, budget=self.config.summary_input_budget)
        focus_prompt = FOCUS_PROMPT.format(focus=focus) if focus else ""
        result = summarize(SUMMARY_PROMPT + focus_prompt + conversation, max_tokens=self.config.summary_max_tokens)
        if isinstance(result, dict):
            summary = str(result.get("summary", "")).strip() or "(empty summary)"
            return {**result, "summary": summary}
        return {"summary": str(result).strip() or "(empty summary)", "cost": 0.0}

    def _resolve_dir(self, path: str | Path) -> Path:
        path = Path(path)
        if path.is_absolute():
            return path
        return self.base_dir / path

    def _messages_changed(self, before: list[dict], after: list[dict]) -> bool:
        return json.dumps(before, default=str, sort_keys=True) != json.dumps(after, default=str, sort_keys=True)
