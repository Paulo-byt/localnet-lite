"""A `Substrate` wrapper that records every call (and optionally its decoded result).

Shared by trace_surface.py (against upstream's FakeSubstrate) and capture_localnet.py
(against the official localnet through the SDK's public `bt.RpcSubstrate`).
"""

from __future__ import annotations

import inspect
from collections import Counter
from dataclasses import asdict, is_dataclass
from typing import Any

READS = {"query", "storage_exists", "map_has_entries", "query_map", "query_batch"}
WRITES = {"compose", "submit", "sign_extrinsic", "estimate_fee", "estimate_weight"}


def call_target(call) -> str:
    module = getattr(call, "module", None)
    function = getattr(call, "function", None)
    if module is None:
        try:
            module, function, _ = call
        except (TypeError, ValueError):
            # scalecodec GenericCall (RPC backend): call_module / call_function
            mod = getattr(call, "call_module", None)
            fn = getattr(call, "call_function", None)
            if mod is not None and fn is not None:
                return f"{getattr(mod, 'name', mod)}.{getattr(fn, 'name', fn)}"
            value = getattr(call, "value", None)
            if isinstance(value, dict) and "call_module" in value:
                return f"{value['call_module']}.{value['call_function']}"
            return type(call).__name__
    return f"{module}.{function}"


def call_params(call) -> dict:
    params = getattr(call, "params", None)
    if params is None:
        try:
            _, _, params = call
        except (TypeError, ValueError):
            value = getattr(call, "value", None)
            if isinstance(value, dict):
                return {a["name"]: a["value"] for a in value.get("call_args", []) if "name" in a}
            params = {}
    return params if isinstance(params, dict) else {}


def target_of(method: str, args: tuple) -> str:
    if method in READS or method in {"runtime_call", "constant"}:
        return f"{args[0]}.{args[1]}" if len(args) >= 2 else ""
    if method in WRITES:
        return call_target(args[0]) if args else ""
    return ""


def jsonable(value: Any, depth: int = 0) -> Any:
    """Best-effort JSON form of a decoded chain value (for golden files)."""
    if depth > 8:
        return repr(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    if hasattr(value, "rao") and hasattr(value, "netuid"):  # bittensor Balance
        return {"__balance_rao__": int(value.rao), "netuid": int(value.netuid)}
    if is_dataclass(value) and not isinstance(value, type):
        return {k: jsonable(v, depth + 1) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): jsonable(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v, depth + 1) for v in value]
    if hasattr(value, "value"):  # scalecodec objects
        return jsonable(value.value, depth + 1)
    return repr(value)


class RecordingSubstrate:
    """Forwards every Substrate call to `inner`, logging (method, target, role).

    With `keep_results=True` it also keeps (method, target, params, result) samples,
    the raw material for golden files.
    """

    def __init__(self, inner, *, keep_results: bool = False, on_write=None) -> None:
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "role", "?")
        object.__setattr__(self, "recording", True)
        object.__setattr__(self, "log", Counter())
        object.__setattr__(self, "sequence", [])
        object.__setattr__(self, "samples", [])
        object.__setattr__(self, "_keep", keep_results)
        object.__setattr__(self, "_on_write", on_write)
        object.__setattr__(self, "_composed", {})  # composed-call bytes -> "Module.function"

    def __setattr__(self, name, value) -> None:
        if name in {"role", "recording"}:  # ours; everything else belongs to the inner
            object.__setattr__(self, name, value)
        else:
            setattr(self._inner, name, value)

    def _record(self, method: str, args: tuple, kwargs: dict) -> str:
        target = target_of(method, args)
        if method in WRITES and method != "compose" and args and hasattr(args[0], "data"):
            # The RPC backend's composed calls (CallBytes) carry only SCALE bytes; name them
            # by the compose() input that produced them.
            target = self._composed.get(bytes(args[0].data), target)
        if method in WRITES and self._on_write is not None:
            self._on_write(method, args, kwargs)
        if self.recording:
            self.log[(method, target, self.role)] += 1
            self.sequence.append((method, target, self.role))
        return target

    def _sample(self, method: str, target: str, args: tuple, result: Any) -> None:
        if self._keep and self.recording and (method in READS or method == "runtime_call"):
            self.samples.append(
                {
                    "method": method,
                    "target": target,
                    "params": jsonable(args[2] if len(args) > 2 else None),
                    "result": jsonable(result),
                }
            )

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr
        if inspect.isasyncgenfunction(attr):

            async def agen(*a, **k):
                self._record(name, a, k)
                async for item in attr(*a, **k):
                    yield item

            return agen
        if inspect.iscoroutinefunction(attr):

            async def coro(*a, **k):
                target = self._record(name, a, k)
                result = await attr(*a, **k)
                if name == "compose" and hasattr(result, "data"):
                    self._composed[bytes(result.data)] = target
                self._sample(name, target, a, result)
                return result

            return coro

        def plain(*a, **k):
            self._record(name, a, k)
            return attr(*a, **k)

        return plain
