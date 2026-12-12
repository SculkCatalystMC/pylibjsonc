"""Ordered JSONC values with editable comments."""

from ._native import (
    Jsonc,
    JsoncIndexError,
    JsoncKeyError,
    JsoncTypeError,
    ParseError,
    SerializationError,
    create,
    dump,
    dumps,
    get_max_parse_depth,
    load,
    loads,
    set_max_parse_depth,
)

__all__ = [
    "Jsonc",
    "JsoncIndexError",
    "JsoncKeyError",
    "JsoncTypeError",
    "ParseError",
    "SerializationError",
    "create",
    "dump",
    "dumps",
    "get_max_parse_depth",
    "load",
    "loads",
    "set_max_parse_depth",
]
