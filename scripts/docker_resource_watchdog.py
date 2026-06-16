#!/usr/bin/env python3
"""Kill Docker containers that exceed memory or writable-layer limits.

This is intentionally Docker-CLI based so it can run from the same user/session
as ProgramBench without needing daemon changes.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


UNITS = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
    "tb": 1000**4,
    "tib": 1024**4,
}


def parse_size(value: str) -> int:
    text = value.strip()
    if not text:
        return 0
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)?", text)
    if not match:
        raise ValueError(f"cannot parse size: {value!r}")
    number = float(match.group(1))
    unit = (match.group(2) or "b").lower()
    if unit not in UNITS:
        raise ValueError(f"unknown size unit: {value!r}")
    return int(number * UNITS[unit])


def parse_mem_usage(value: str) -> int:
    # Docker emits strings like "796KiB / 4GiB".
    return parse_size(value.split("/", 1)[0].strip())


def run(cmd: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def docker_stats() -> dict[str, tuple[str, int]]:
    proc = run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    stats: dict[str, tuple[str, int]] = {}
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        cid = item.get("Container") or item.get("ID")
        name = item.get("Name") or cid
        if not cid:
            continue
        stats[cid[:12]] = (name, parse_mem_usage(item.get("MemUsage", "0B")))
    return stats


def docker_ps_ids() -> list[str]:
    proc = run(["docker", "ps", "-q"])
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def inspect_size_rw(container_id: str) -> tuple[str, int | None, str | None]:
    proc = run(
        [
            "docker",
            "inspect",
            "--size",
            "--format",
            "{{.Name}}\t{{.SizeRw}}",
            container_id,
        ],
        timeout=120,
    )
    if proc.returncode != 0:
        return container_id[:12], None, proc.stderr.strip() or proc.stdout.strip()
    name, _, raw_size = proc.stdout.strip().partition("\t")
    name = name.lstrip("/") or container_id[:12]
    try:
        return name, int(raw_size or "0"), None
    except ValueError:
        return name, None, f"unexpected inspect SizeRw value: {raw_size!r}"


def kill_container(container_id: str, reason: str, *, dry_run: bool) -> str:
    if dry_run:
        return f"DRY-RUN would kill {container_id[:12]}: {reason}"
    proc = run(["docker", "kill", container_id], timeout=60)
    if proc.returncode == 0:
        return f"KILLED {container_id[:12]}: {reason}"
    return f"FAILED to kill {container_id[:12]}: {reason}; docker error={proc.stderr.strip() or proc.stdout.strip()}"


def log_line(path: Path, message: str) -> None:
    timestamp = datetime.now().isoformat(timespec="seconds")
    line = f"{timestamp} {message}"
    print(line, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def should_watch(name: str, pattern: re.Pattern[str] | None) -> bool:
    return pattern is None or bool(pattern.search(name))


def check_once(args: argparse.Namespace, name_pattern: re.Pattern[str] | None) -> list[str]:
    events: list[str] = []
    stats = docker_stats()
    ids = docker_ps_ids()

    for cid in ids:
        short = cid[:12]
        stat_name, mem_bytes = stats.get(short, (short, 0))
        disk_name, size_rw, inspect_error = inspect_size_rw(cid)
        name = disk_name if disk_name != short else stat_name
        if not should_watch(name, name_pattern):
            continue

        if mem_bytes > args.mem_bytes:
            events.append(
                kill_container(
                    cid,
                    f"name={name} memory={mem_bytes}B > limit={args.mem_bytes}B",
                    dry_run=args.dry_run,
                )
            )
            continue

        if inspect_error is not None:
            if args.kill_on_inspect_error:
                events.append(
                    kill_container(
                        cid,
                        f"name={name} docker inspect --size failed: {inspect_error[:500]}",
                        dry_run=args.dry_run,
                    )
                )
            else:
                events.append(f"WARN {short} name={name}: docker inspect --size failed: {inspect_error[:500]}")
            continue

        if size_rw is not None and size_rw > args.disk_bytes:
            events.append(
                kill_container(
                    cid,
                    f"name={name} writable_layer={size_rw}B > limit={args.disk_bytes}B",
                    dry_run=args.dry_run,
                )
            )

    return events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mem", default="50GiB", help="Kill when memory usage exceeds this value.")
    parser.add_argument("--disk", default="100GiB", help="Kill when writable layer SizeRw exceeds this value.")
    parser.add_argument("--interval", type=float, default=15.0, help="Polling interval in seconds.")
    parser.add_argument("--log", default="runs/docker_resource_watchdog.log", help="Log file path.")
    parser.add_argument("--name-regex", default="", help="Only watch container names matching this regex.")
    parser.add_argument("--heartbeat-interval", type=int, default=20, help="Log every N successful checks; 0 disables.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--no-kill-on-inspect-error",
        dest="kill_on_inspect_error",
        action="store_false",
        help="Only warn when docker inspect --size fails.",
    )
    parser.set_defaults(kill_on_inspect_error=True)
    args = parser.parse_args()
    args.mem_bytes = parse_size(args.mem)
    args.disk_bytes = parse_size(args.disk)

    log_path = Path(args.log)
    name_pattern = re.compile(args.name_regex) if args.name_regex else None
    log_line(
        log_path,
        "START "
        f"mem_limit={args.mem_bytes}B disk_limit={args.disk_bytes}B "
        f"interval={args.interval}s dry_run={args.dry_run} "
        f"name_regex={args.name_regex or '<all>'} kill_on_inspect_error={args.kill_on_inspect_error}",
    )

    checks = 0
    while True:
        try:
            events = check_once(args, name_pattern)
            for event in events:
                log_line(log_path, event)
            checks += 1
            if args.heartbeat_interval and checks % args.heartbeat_interval == 0:
                log_line(log_path, f"HEARTBEAT checks={checks}")
        except Exception as exc:  # keep the watchdog alive through transient Docker failures
            log_line(log_path, f"ERROR {type(exc).__name__}: {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
