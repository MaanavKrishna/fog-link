"""Build contract dataclasses from parsed JSON, checking field presence and literal values.

The reverse of `contract.to_json`: a JSON key `from` fills the field `from_`. Unknown keys are ignored by default so
the data files can carry extra columns; request bodies are decoded with `strict=True`, which rejects them. Pure
standard library, so it runs anywhere the engine runs.
"""

from __future__ import annotations

import dataclasses
import types
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints


class DecodeError(ValueError):
    """The JSON does not match the contract shape. The message names the path."""


def from_json[T](cls: type[T], data: Any, path: str = "$", *, strict: bool = False) -> T:
    return _decode(cls, data, path, strict)  # type: ignore[no-any-return]


def _decode(tp: Any, data: Any, path: str, strict: bool = False) -> Any:
    origin = get_origin(tp)
    if origin in (Union, types.UnionType):
        options = get_args(tp)
        if data is None and type(None) in options:
            return None
        errors = []
        for option in options:
            if option is type(None):
                continue
            try:
                return _decode(option, data, path, strict)
            except DecodeError as e:
                errors.append(str(e))
        raise DecodeError(errors[0] if len(errors) == 1 else f"{path}: no matching type ({'; '.join(errors)})")
    if origin is Literal:
        if data not in get_args(tp):
            raise DecodeError(f"{path}: {repr(data)[:40]} is not one of {list(get_args(tp))}")
        return data
    if origin is list:
        if not isinstance(data, list):
            raise DecodeError(f"{path}: expected a list")
        (item,) = get_args(tp)
        return [_decode(item, v, f"{path}[{i}]", strict) for i, v in enumerate(data)]
    if origin is dict:
        if not isinstance(data, dict):
            raise DecodeError(f"{path}: expected an object")
        _, value = get_args(tp)
        return {k: _decode(value, v, f"{path}.{k}", strict) for k, v in data.items()}
    if dataclasses.is_dataclass(tp):
        return _decode_dataclass(tp, data, path, strict)
    if tp is float:
        if isinstance(data, bool) or not isinstance(data, int | float):
            raise DecodeError(f"{path}: expected a number")
        return float(data)
    if tp is int:
        if isinstance(data, bool) or not isinstance(data, int):
            raise DecodeError(f"{path}: expected an integer")
        return data
    if tp in (str, bool):
        if not isinstance(data, tp):
            raise DecodeError(f"{path}: expected {tp.__name__}")
        return data
    if tp is Any:
        return data
    raise DecodeError(f"{path}: unsupported type {tp!r}")


def _decode_dataclass(cls: Any, data: Any, path: str, strict: bool) -> Any:
    if not isinstance(data, dict):
        raise DecodeError(f"{path}: expected an object")
    hints = get_type_hints(cls)
    if strict:
        known = {f.name.rstrip("_") for f in dataclasses.fields(cls)}
        unknown = sorted(str(k) for k in data if k not in known)
        if unknown:
            raise DecodeError(f"{path}: unknown field {unknown[0][:40]!r}")
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):
        key = f.name.rstrip("_")
        has_default = f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING
        if key not in data:
            if not has_default:
                raise DecodeError(f"{path}.{key}: missing")
            continue
        kwargs[f.name] = _decode(hints[f.name], data[key], f"{path}.{key}", strict)
    return cls(**kwargs)
