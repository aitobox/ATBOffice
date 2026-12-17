# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Turn a command's parameter dataclass into JSON Schema, and back into an instance.

An MCP client discovers what a command takes by reading JSON Schema, and sends
back a plain JSON object. Writing both the schema and the parser by hand for
every command would be a second place for them to disagree, so a command
declares its parameters once, as a dataclass, and this module derives the
schema from it and validates incoming parameters against the same annotations.

Only the shapes commands actually use are supported — scalars, ``Path``,
``Literal``, ``Enum``, lists, dicts, optionals and nested dataclasses. An
annotation outside that set raises :class:`UnsupportedAnnotationError` when the
schema is built, so the gap shows up on the developer's machine rather than in
an agent's error message.
"""

from __future__ import annotations

import types
from dataclasses import MISSING, fields, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

#: JSON Schema for the scalar types a command parameter may be.
_SCALARS: dict[Any, dict[str, Any]] = {
    str: {"type": "string"},
    int: {"type": "integer"},
    float: {"type": "number"},
    bool: {"type": "boolean"},
    Path: {"type": "string", "format": "path"},
}


class UnsupportedAnnotationError(TypeError):
    """A parameter dataclass uses a type this module cannot describe."""


class InvalidParamsError(ValueError):
    """Incoming parameters do not match the command's parameter dataclass.

    Attributes:
        errors: One message per problem, so an agent can fix them all at once.
    """

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def _is_optional(annotation: Any) -> tuple[bool, Any]:
    """Split ``X | None`` into ``(True, X)``; anything else into ``(False, it)``."""
    origin = get_origin(annotation)
    if origin not in (Union, types.UnionType):
        return False, annotation
    args = [arg for arg in get_args(annotation) if arg is not type(None)]
    if len(args) == len(get_args(annotation)):
        return False, annotation
    if len(args) == 1:
        return True, args[0]
    return True, Union[tuple(args)]  # noqa: UP007 - rebuilding the narrowed union


def schema_for_annotation(annotation: Any) -> dict[str, Any]:
    """JSON Schema for one annotation.

    Raises:
        UnsupportedAnnotationError: The annotation is not one of the supported
            shapes.
    """
    optional, inner = _is_optional(annotation)
    if optional:
        return schema_for_annotation(inner)

    if annotation is Any:
        return {}
    if annotation in _SCALARS:
        return dict(_SCALARS[annotation])

    origin = get_origin(annotation)
    if origin is Literal:
        values = list(get_args(annotation))
        schema: dict[str, Any] = {"enum": values}
        if values and all(isinstance(value, str) for value in values):
            schema["type"] = "string"
        return schema
    if origin in (list, tuple, set, frozenset):
        args = get_args(annotation)
        item = args[0] if args and args[0] is not Ellipsis else Any
        return {"type": "array", "items": schema_for_annotation(item)}
    if origin is dict:
        args = get_args(annotation)
        value = args[1] if len(args) == 2 else Any
        value_schema = schema_for_annotation(value)
        out: dict[str, Any] = {"type": "object"}
        if value_schema:
            out["additionalProperties"] = value_schema
        return out
    if origin in (Union, types.UnionType):
        return {"anyOf": [schema_for_annotation(arg) for arg in get_args(annotation)]}

    if isinstance(annotation, type):
        if issubclass(annotation, Enum):
            return {"enum": [member.value for member in annotation]}
        if is_dataclass(annotation):
            return schema_for_dataclass(annotation)

    raise UnsupportedAnnotationError(f"Cannot describe {annotation!r} as JSON Schema")


def schema_for_dataclass(model: type) -> dict[str, Any]:
    """JSON Schema for a parameter dataclass.

    A field with no default is required; its docstring is not read, so a
    command's ``summary`` is where the prose lives.
    """
    if not is_dataclass(model):
        raise UnsupportedAnnotationError(f"{model!r} is not a dataclass")
    hints = get_type_hints(model)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for item in fields(model):
        annotation = hints.get(item.name, item.type)
        properties[item.name] = schema_for_annotation(annotation)
        if item.default is MISSING and item.default_factory is MISSING:
            required.append(item.name)
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def schema_for(model: type | None) -> dict[str, Any]:
    """JSON Schema for a command's parameters; a command with none takes ``{}``."""
    if model is None:
        return {"type": "object", "properties": {}, "additionalProperties": False}
    return schema_for_dataclass(model)


# -- validation ---------------------------------------------------------------


def _coerce_value(annotation: Any, value: Any, where: str, errors: list[str]) -> Any:
    """Check ``value`` against ``annotation``, converting the few safe cases."""
    optional, inner = _is_optional(annotation)
    if optional:
        if value is None:
            return None
        return _coerce_value(inner, value, where, errors)

    if annotation is Any:
        return value

    if annotation is Path:
        if isinstance(value, Path):
            return value
        if isinstance(value, str):
            return Path(value)
        errors.append(f"{where}: expected a path string, got {type(value).__name__}")
        return value
    if annotation is bool:
        if isinstance(value, bool):
            return value
        errors.append(f"{where}: expected a boolean, got {type(value).__name__}")
        return value
    if annotation is int:
        # JSON has one number type, so 3.0 is an acceptable integer; 3.5 is not.
        if isinstance(value, bool):
            errors.append(f"{where}: expected an integer, got a boolean")
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        errors.append(f"{where}: expected an integer, got {type(value).__name__}")
        return value
    if annotation is float:
        if isinstance(value, bool):
            errors.append(f"{where}: expected a number, got a boolean")
            return value
        if isinstance(value, int | float):
            return float(value)
        errors.append(f"{where}: expected a number, got {type(value).__name__}")
        return value
    if annotation is str:
        if isinstance(value, str):
            return value
        errors.append(f"{where}: expected a string, got {type(value).__name__}")
        return value

    origin = get_origin(annotation)
    if origin is Literal:
        allowed = get_args(annotation)
        if value in allowed:
            return value
        errors.append(f"{where}: expected one of {list(allowed)}, got {value!r}")
        return value
    if origin in (list, tuple, set, frozenset):
        if not isinstance(value, list | tuple):
            errors.append(f"{where}: expected an array, got {type(value).__name__}")
            return value
        args = get_args(annotation)
        item = args[0] if args and args[0] is not Ellipsis else Any
        coerced = [
            _coerce_value(item, element, f"{where}[{index}]", errors)
            for index, element in enumerate(value)
        ]
        if origin is tuple:
            return tuple(coerced)
        if origin is set:
            return set(coerced)
        if origin is frozenset:
            return frozenset(coerced)
        return coerced
    if origin is dict:
        if not isinstance(value, dict):
            errors.append(f"{where}: expected an object, got {type(value).__name__}")
            return value
        args = get_args(annotation)
        value_type = args[1] if len(args) == 2 else Any
        return {
            key: _coerce_value(value_type, item, f"{where}.{key}", errors)
            for key, item in value.items()
        }
    if origin in (Union, types.UnionType):
        for arg in get_args(annotation):
            attempt: list[str] = []
            coerced = _coerce_value(arg, value, where, attempt)
            if not attempt:
                return coerced
        errors.append(f"{where}: {value!r} matches none of {list(get_args(annotation))}")
        return value

    if isinstance(annotation, type):
        if issubclass(annotation, Enum):
            try:
                return annotation(value)
            except ValueError:
                allowed_values = [member.value for member in annotation]
                errors.append(f"{where}: expected one of {allowed_values}, got {value!r}")
                return value
        if is_dataclass(annotation):
            if isinstance(value, annotation):
                return value
            if not isinstance(value, dict):
                errors.append(f"{where}: expected an object, got {type(value).__name__}")
                return value
            # ``target.values`` rather than ``targetvalues``.
            return _build(annotation, value, f"{where}.", errors)

    errors.append(f"{where}: cannot validate against {annotation!r}")
    return value


def _build(model: type, params: dict[str, Any], where: str, errors: list[str]) -> Any:
    """Build ``model`` from ``params``, appending any problems to ``errors``."""
    hints = get_type_hints(model)
    known = {item.name: item for item in fields(model)}

    for key in params:
        if key not in known:
            errors.append(f"{where}{key}: unknown parameter")

    kwargs: dict[str, Any] = {}
    for name, item in known.items():
        if name in params:
            kwargs[name] = _coerce_value(
                hints.get(name, item.type), params[name], f"{where}{name}", errors
            )
        elif item.default is MISSING and item.default_factory is MISSING:
            errors.append(f"{where}{name}: required parameter is missing")

    if errors:
        return None
    try:
        return model(**kwargs)
    except TypeError as err:  # a default_factory or __post_init__ rejected the values
        errors.append(f"{where.rstrip('.') or 'params'}: {err}")
        return None


def coerce_params(model: type | None, params: dict[str, Any] | None) -> Any:
    """Build ``model`` from a plain JSON object.

    Returns None when the command takes no parameters.

    Raises:
        InvalidParamsError: A parameter is missing, unknown or the wrong type.
    """
    data = params or {}
    if model is None:
        if data:
            raise InvalidParamsError([f"unknown parameter: {name}" for name in sorted(data)])
        return None
    if not isinstance(data, dict):
        raise InvalidParamsError([f"params: expected an object, got {type(data).__name__}"])
    errors: list[str] = []
    built = _build(model, data, "", errors)
    if errors:
        raise InvalidParamsError(errors)
    return built
