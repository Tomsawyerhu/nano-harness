"""Pure-Python byte mutator — an offline stand-in for radamsa (M7 L2).

radamsa cannot be installed at runtime under ``--network none``, so the MVP ships a tiny,
deterministic-seedable mutator using only the stdlib. It is a generation front-end ONLY: it
never judges output (the reference binary is the oracle). When a ``radamsa`` binary is baked
into the image it is preferred automatically (deferred L2 upgrade).
"""

from __future__ import annotations

from typing import Any

from minisweagent import Environment
from minisweagent.tools.base import BaseTool, run_python_tool

_BODY = r'''
import base64 as _b64
import hashlib
import random
import shutil
import subprocess

seed = _b64.b64decode(args.get("seed_b64") or "")
n = max(1, min(int(args.get("n") or 16), 1000))
strategies = args.get("strategies") or ["flip", "insert", "delete", "int_boundary", "tokens", "dup_chunk"]

rng_seed = args.get("rng_seed")
if rng_seed is None:
    # Deterministic default derived from the seed, so mutations are reproducible offline.
    rng_seed = int.from_bytes(hashlib.sha256(seed or b"\x00").digest()[:8], "big")
rng_seed = int(rng_seed)
rng = random.Random(rng_seed)

INTERESTING = [b"", b"\x00", b"\xff", b"%n", b"%s", b"-1", b"0", b"2147483647", b"-2147483648",
               b"4294967295", b"9223372036854775807", b"\n", b"\r\n", b"A" * 256, b"../", b"$(id)"]


def flip(data):
    if not data:
        return b"\xff"
    b = bytearray(data)
    i = rng.randrange(len(b))
    b[i] ^= 1 << rng.randrange(8)
    return bytes(b)


def insert(data):
    i = rng.randrange(len(data) + 1)
    return data[:i] + bytes([rng.randrange(256)]) + data[i:]


def delete(data):
    if not data:
        return data
    i = rng.randrange(len(data))
    return data[:i] + data[i + 1:]


def int_boundary(data):
    tok = rng.choice(INTERESTING)
    if not data:
        return tok
    i = rng.randrange(len(data))
    return data[:i] + tok + data[i:]


def tokens(data):
    return data + rng.choice(INTERESTING)


def dup_chunk(data):
    if not data:
        return data
    i = rng.randrange(len(data))
    j = rng.randrange(i, len(data))
    return data[:j] + data[i:j] + data[j:]


FUNCS = {"flip": flip, "insert": insert, "delete": delete,
         "int_boundary": int_boundary, "tokens": tokens, "dup_chunk": dup_chunk}
chosen = [FUNCS[s] for s in strategies if s in FUNCS] or [flip]

# Prefer a baked-in radamsa if present (deferred L2 upgrade); otherwise pure-Python.
radamsa = shutil.which("radamsa")
mutations = []
if radamsa:
    for k in range(n):
        try:
            out = subprocess.run([radamsa, "--seed", str(rng_seed + k)], input=seed,
                                 stdout=subprocess.PIPE, timeout=10).stdout
            mutations.append(_b64.b64encode(out).decode())
        except Exception:
            mutations.append(_b64.b64encode(rng.choice(chosen)(seed)).decode())
    engine = "radamsa"
else:
    for _ in range(n):
        data = seed
        for _ in range(rng.randint(1, 4)):
            data = rng.choice(chosen)(data)
        mutations.append(_b64.b64encode(data).decode())
    engine = "python"

import json as _json
print(_json.dumps({"engine": engine, "rng_seed": rng_seed, "count": len(mutations), "mutations_b64": mutations}))
'''


class ByteMutateTool(BaseTool):
    name = "byte_mutate"
    description = (
        "Generate byte-level mutations of a seed input (bit flips, inserts/deletes, integer "
        "boundaries, interesting tokens, chunk duplication). Deterministic for a given rng_seed. "
        "Generation only — feed the outputs to differential_run as files/stdin; the reference "
        "binary judges them."
    )
    parameters = {
        "type": "object",
        "properties": {
            "seed_b64": {"type": "string", "description": "Base64-encoded seed input to mutate."},
            "n": {"type": "integer", "description": "Number of mutations to produce (default 16, max 1000)."},
            "strategies": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Subset of: flip, insert, delete, int_boundary, tokens, dup_chunk.",
            },
            "rng_seed": {"type": "integer", "description": "RNG seed for reproducibility (default derived from seed)."},
        },
        "required": ["seed_b64"],
    }

    def execute(self, env: Environment, action: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "seed_b64": action.get("seed_b64") or "",
            "n": action.get("n") or 16,
            "strategies": action.get("strategies"),
            "rng_seed": action.get("rng_seed"),
        }
        return run_python_tool(env, payload, _BODY)


TOOL = ByteMutateTool()
