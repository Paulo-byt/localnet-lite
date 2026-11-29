"""lnl-state wire format: one JSON object per line over 127.0.0.1 TCP (Spike 3's protocol).

    -> {"id": 1, "op": "query", "args": {...}}
    <- {"id": 1, "ok": true, "result": ...}        or   {"id": 1, "ok": false, "error": "..."}

Bytes travel as {"__bytes__": "<hex>"}; tuples become lists. Nothing here imports bittensor.
"""

from __future__ import annotations

import json
from typing import Any

MAX_LINE = 16 * 1024 * 1024  # generous: a metagraph for 256 uids is well under 1 MB


def _default(obj: Any) -> Any:
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return {"__bytes__": bytes(obj).hex()}
    if isinstance(obj, (set, frozenset)):
        return sorted(obj)
    raise TypeError(f"not JSON-serialisable: {type(obj).__name__}")


def _hook(d: dict) -> Any:
    if len(d) == 1 and "__bytes__" in d:
        return bytes.fromhex(d["__bytes__"])
    return d


def encode(obj: Any) -> bytes:
    return json.dumps(obj, default=_default, separators=(",", ":")).encode() + b"\n"


def decode(line: bytes) -> Any:
    return json.loads(line, object_hook=_hook)
