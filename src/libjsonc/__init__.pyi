"""Ordered JSONC values and parsing.

Nodes retain object order and comments. Conversions to Python built-in types
return detached values without comments. The implementation is in the native
extension; this stub provides type hints and API documentation.
"""

from collections.abc import Iterator, Sequence
from decimal import Decimal
from typing import IO, Any, Literal, TypeAlias

# Recursive Python values without comments; large or precise floats use Decimal.
JsonValue: TypeAlias = (
    None
    | bool
    | int
    | float
    | Decimal
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
)
# Tuples become arrays; Jsonc values are copied with their comments.
JsonInput: TypeAlias = (
    None
    | bool
    | int
    | float
    | Decimal
    | str
    | "Jsonc"
    | list[Any]
    | tuple[Any, ...]
    | dict[str, Any]
)
# Whether comments belong before or after a value or object key.
Position: TypeAlias = Literal["before", "after"]

class ParseError(ValueError):
    """Parsing failed; the message includes the reason, line, byte column, and byte offset."""

class SerializationError(ValueError):
    """The underlying JSONC library could not serialize a node."""

class JsoncTypeError(TypeError):
    """The underlying JSONC library reported an incompatible node type."""

class JsoncKeyError(KeyError):
    """The underlying JSONC library reported a missing object key."""

class JsoncIndexError(IndexError):
    """The underlying JSONC library reported an out-of-range array index."""

class Jsonc:
    """An ordered JSONC value or a live handle to a child.

    Indexing returns a live handle; edits update the document. Handles remain
    valid after container mutations. Removed or replaced nodes and their
    descendants remain usable as a shared detached subtree.
    """

    def __init__(self, value: JsonInput = None) -> None:
        """Create an independent value.

        Args:
            value: Initial value; defaults to None (JSONC null). Accepts None,
                bool, int, finite float or Decimal, str, dict, list, and tuple.
                Containers are recursively copied, dict keys must be strings,
                and tuples become arrays. Jsonc inputs are copied with comments.

        Raises:
            TypeError: An unsupported value or non-string dictionary key.
            ValueError: A circular container, non-finite number, or nesting
                exceeding the library's maximum depth.
        """
        ...

    @staticmethod
    def from_dict(value: dict[str, Any]) -> Jsonc:
        """Create an independent object, preserving comments on Jsonc inputs.

        Args:
            value: Dictionary to recursively copy. Keys must be strings;
                nested values follow the same rules as the constructor.

        Returns:
            A new object node, with keys in the input dictionary's order.

        Raises:
            TypeError: The input is not a dict, a key is not a string, or a
                nested value is unsupported.
            ValueError: A circular container, non-finite number, or excessive
                nesting in the input.
        """
        ...

    @staticmethod
    def from_list(value: list[Any]) -> Jsonc:
        """Create an independent array, preserving comments on Jsonc inputs.

        Args:
            value: List to recursively copy. Nested values follow the same
                rules as the constructor.

        Returns:
            A new array node.

        Raises:
            TypeError: The input is not a list or a nested value is unsupported.
            ValueError: A circular container, non-finite number, or excessive
                nesting in the input.
        """
        ...

    @property
    def type(
        self,
    ) -> Literal["object", "array", "null", "boolean", "string", "integer", "float"]:
        """The JSONC type name: object, array, null, boolean, string, integer, or float."""
        ...

    @property
    def value(self) -> JsonValue:
        """The node as a Python value; containers are detached recursive copies.

        Comments are not included. Assignment from Python retains this node's
        own comments. Assignment from Jsonc copies the source and its comments.
        Assignment accepts the constructor's inputs. The node stays live;
        previously obtained children become detached.

        Floating-point numbers become float when their shortest decimal float
        representation has the same value as the stored number; otherwise they
        become Decimal. This includes overflow, underflow, and loss of decimal
        digits. The library's stored number text may differ from the input.

        Returns:
            The converted scalar, list, or insertion-ordered dict.

        Raises:
            ValueError: An integer conversion exceeds Python's digit limit.
            OverflowError: A number exceeds Decimal's exponent limits.
        """
        ...

    @value.setter
    def value(self, value: JsonInput) -> None: ...
    def to_dict(self) -> dict[str, JsonValue]:
        """Convert an object to a detached recursive dictionary without comments.

        Returns:
            A dict in object-key order. Mutating it or nested containers does
            not modify the document. Numeric conversion follows value.

        Raises:
            TypeError: This node is not an object. Conversion errors from
                value can also propagate.
        """
        ...

    def to_list(self) -> list[JsonValue]:
        """Convert an array to a detached recursive list without comments.

        Returns:
            A list whose mutations, including nested mutations, do not modify
            the document. Numeric conversion follows value.

        Raises:
            TypeError: This node is not an array. Conversion errors from
                value can also propagate.
        """
        ...

    def merge_patch(self, patch: Jsonc) -> None:
        """Apply an RFC 7396 merge patch in place.

        Object patches recursively merge members; null members delete keys.
        An object patch treats a non-object target as an empty object.
        Non-object patches, including arrays and null, replace the target.

        Recursively merged objects retain their own and existing key comments;
        deleted keys lose their comments, and patch key comments are not copied.
        Replaced values carry patch comments. The target is merged on a copy
        first; overlapping source and target are supported. Handles to
        recursively merged objects remain attached. Handles to deleted or
        replaced values become detached.

        Raises:
            ValueError: The resulting target exceeds the current nesting limit.
        """
        ...

    def deep_merge(self, other: Jsonc, *, merge_list: bool = False) -> None:
        """Recursively overlay another JSONC node in place.

        Objects merge recursively and null remains a value. Arrays are replaced
        unless merge_list is true, in which case values not already present are
        appended in source order; existing duplicates remain. Other type
        combinations replace the target with the source.

        Recursively merged objects retain their own and existing key comments;
        source key comments are not copied. Replaced values and appended array
        elements carry source comments. The target is merged on a copy first;
        overlapping source and target are supported. Handles to recursively
        merged objects and appended-to arrays remain attached; handles to
        replaced values become detached.

        Raises:
            ValueError: The resulting target exceeds the current nesting limit.
        """
        ...

    def merge_comments(self, other: Jsonc) -> None:
        """Copy comments from another node without changing values.

        Top-level before/after comments are replaced, even by empty lists.
        For objects, matching keys have value comments copied recursively;
        source key comments are copied where present. Missing target keys are
        ignored. For arrays, each source element copies its own comments to
        the first equal target element; nested comments are not recursively
        merged. Values remain unchanged; live handles observe comment changes.
        """
        ...

    def __add__(self, other: Jsonc) -> Jsonc:
        """Return a new object with a shallow, right-hand-wins merge.

        Both nodes must be objects. Right-hand values replace whole left-hand
        values, including objects and arrays; new keys are appended in order.
        Root comments come from the left. For each overwritten or new key,
        key and value comments come from the right, including empty comments;
        other keys keep their left-hand comments. Neither input is modified.

        Raises:
            TypeError: Either node is not an object, or other is not Jsonc.
        """
        ...

    def __getitem__(self, key: str | int) -> Jsonc:
        """Get a live child handle without creating a missing key.

        Args:
            key: String key for an object, or integer index for an array.
                Negative indices are supported; bool indices are rejected.

        Returns:
            A handle to the child. Editing it updates the document. If the
            child is later deleted or replaced, it remains usable detached.

        Raises:
            KeyError: The object key does not exist.
            IndexError: The array index is out of range.
            TypeError: The node or key has an incompatible type.
        """
        ...

    def __setitem__(self, key: str | int, value: JsonInput) -> None:
        """Set an object member or replace an existing array element.

        Args:
            key: String object key or integer array index; negative indices
                are supported. New object keys are appended in insertion order.
            value: Value to recursively copy, as for the constructor.

        Replacing with a Python value preserves the existing node's own
        comments; a Jsonc replacement keeps its own comments. Array indices
        must refer to existing elements; use append to add an element. Existing
        handles to the replaced value remain usable as a detached subtree.

        Raises:
            TypeError: The node, key, or input value has an incompatible type.
            IndexError: The array index is out of range.
            ValueError: The input contains a circular container, non-finite
                float, or excessive nesting.
        """
        ...

    def __delitem__(self, key: str | int) -> None:
        """Delete an object member or array element.

        Live children are backed up during deletion. If the underlying erase
        fails, the container is cleared, its child handles remain detached,
        and the exception propagates.

        Args:
            key: String object key or integer array index; negative array
                indices are supported.

        Raises:
            KeyError: The object key does not exist.
            IndexError: The array index is out of range.
            TypeError: The node or key has an incompatible type.
        """
        ...

    def __len__(self) -> int:
        """Return the number of object members or array elements.

        Raises:
            TypeError: This node is not an object or array.
        """
        ...

    def __iter__(self) -> Iterator[str | Jsonc]:
        """Iterate over a snapshot of object keys or live array elements.

        Returns:
            An iterator of strings for an object, or live handles for an array.
            Array iteration advances through the current array as it changes.

        Raises:
            TypeError: This node is not an object or array.
        """
        ...

    def __str__(self) -> str:
        """Return the Python value's string representation, not JSONC.

        Comments are omitted. Use dumps to serialize JSONC with comments.
        Numeric conversion errors from value can propagate.
        """
        ...

    def __repr__(self) -> str:
        """Return a Jsonc(...) debugging representation without comments.

        Numeric conversion errors from value can propagate.
        """
        ...

    def keys(self) -> list[str]:
        """Return a detached list of object keys in insertion order.

        Raises:
            TypeError: This node is not an object.
        """
        ...

    def append(self, value: JsonInput) -> None:
        """Append a recursively copied value to an array.

        Args:
            value: Python value to append, following the constructor's rules.

        Raises:
            TypeError: This node is not an array or the value is unsupported.
            ValueError: The input contains a circular container, non-finite
                float, or excessive nesting.
        """
        ...

    def clear(self) -> None:
        """Remove all object members or array elements.

        Raises:
            TypeError: This node is not an object or array.
        """
        ...

    def get_comment(self, *, position: Position = "after") -> list[str]:
        """Get comments attached to this value.

        Args:
            position: Select comments ``"before"`` or ``"after"`` the value.
                Defaults to ``"after"``.

        Returns:
            A detached list of comment text, or an empty list if there are no
            comments at that position. Modifying the list does not change the node.

        Raises:
            ValueError: position is neither ``"before"`` nor ``"after"``.
        """
        ...

    def set_comment(
        self, comments: Sequence[str], *, position: Position = "after"
    ) -> None:
        """Replace all comments attached to this value at the chosen position.

        Args:
            comments: Sequence of comment text strings; an empty sequence
                clears the comments. A single string is not accepted. Each
                item may be empty, begin with whitespace, or contain newlines.
                LF, CRLF and CR split an item into lines. NUL is rejected.
                Empty entries at the edges are discarded; interior empty
                entries remain. Leading whitespace is serialized, but the
                parser may strip it depending on the emitted comment format.
            position: ``"before"`` or ``"after"`` the value; defaults to
                ``"after"``.

        Raises:
            TypeError: comments is a string or contains a non-string item.
            ValueError: An item or position is invalid.
        """
        ...

    def get_key_comment(self, key: str, *, position: Position = "before") -> list[str]:
        """Get comments attached to an object key, separately from its value.

        Args:
            key: Existing object key.
            position: ``"before"`` or ``"after"`` the key; defaults to
                ``"before"``.

        Returns:
            A detached list of comment text, empty when no comments are present.

        Raises:
            TypeError: This node is not an object.
            KeyError: The key does not exist.
            ValueError: position is invalid.
        """
        ...

    def set_key_comment(
        self, key: str, comments: Sequence[str], *, position: Position = "before"
    ) -> None:
        """Replace comments attached to an object key, not its value.

        Args:
            key: Existing object key.
            comments: Comment strings to store; an empty sequence clears
                them. The restrictions are the same as for set_comment.
            position: ``"before"`` or ``"after"`` the key; defaults to
                ``"before"``.

        Raises:
            TypeError: This node is not an object or comments is invalid.
            KeyError: The key does not exist.
            ValueError: A comment text or position is invalid.
        """
        ...

    def dumps(
        self,
        *,
        indent: int = 4,
        ensure_ascii: bool = False,
        ignore_comments: bool = False,
        multi_line_comments_format: bool = True,
        global_comments: bool = True,
        sort_keys: bool = False,
        sanitize_block_comments: bool = True,
    ) -> str:
        """Serialize this node to a JSONC string.

        Args:
            indent: Spaces per indentation level, default 4. A nonnegative
                value enables line breaks; a negative value uses compact output.
            ensure_ascii: Escape non-ASCII characters when True; default False.
            ignore_comments: Omit all comments when True; default False.
            multi_line_comments_format: Format multiple comments as a multiline
                block when True; default True.
            global_comments: Include this node's own before/after comments
                when True; default True. Does not control descendant comments.
            sort_keys: Sort object keys recursively using a temporary copy,
                preserving comments and array order; default False. The
                original value remains unchanged.
            sanitize_block_comments: Remove ``*/`` from block comment output
                when True (default); when False, raise SerializationError.
                This does not change stored comments; line comments retain it.

        Returns:
            JSONC text. Block comment sanitization can remove content; original
            whitespace and comment delimiters are not guaranteed to be preserved.

        Raises:
            SerializationError: The underlying library cannot serialize the node.
        """
        ...

    def dump(
        self,
        file: IO[str],
        *,
        indent: int = 4,
        ensure_ascii: bool = False,
        ignore_comments: bool = False,
        multi_line_comments_format: bool = True,
        global_comments: bool = True,
        sort_keys: bool = False,
        sanitize_block_comments: bool = True,
    ) -> None:
        """Serialize this node and write it to a text file object.

        Args:
            file: Text file object whose write method receives the JSONC text.
            indent: Spaces per level, or a negative value for compact output.
            ensure_ascii: Escape non-ASCII characters when True.
            ignore_comments: Omit all comments when True.
            multi_line_comments_format: Format multiple comments as a
                multiline block when True.
            global_comments: Include this node's own before/after comments
                when True.
            sort_keys: Sort object keys recursively in a temporary copy,
                preserving comments and array order; default False.
            sanitize_block_comments: Remove block comment terminators when True;
                otherwise raise SerializationError if one cannot be serialized.

        Options and defaults match dumps. The file is not closed, and no
        newline is added automatically. Serialization and write errors propagate.
        """
        ...

def dumps(
    data: Jsonc,
    *,
    indent: int = 4,
    ensure_ascii: bool = False,
    ignore_comments: bool = False,
    multi_line_comments_format: bool = True,
    global_comments: bool = True,
    sort_keys: bool = False,
    sanitize_block_comments: bool = True,
) -> str:
    """Serialize a Jsonc node, equivalent to ``data.dumps(...)``.

    Options, defaults and serialization errors match Jsonc.dumps.
    The node and its stored comments are not modified.
    Raises TypeError if data is not a Jsonc node.
    """
    ...

def dump(
    data: Jsonc,
    file: IO[str],
    *,
    indent: int = 4,
    ensure_ascii: bool = False,
    ignore_comments: bool = False,
    multi_line_comments_format: bool = True,
    global_comments: bool = True,
    sort_keys: bool = False,
    sanitize_block_comments: bool = True,
) -> None:
    """Write a Jsonc node, equivalent to ``data.dump(file, ...)``.

    Options and defaults match Jsonc.dump. The file is not closed.
    Serialization and write errors propagate; data must be a Jsonc node.
    """
    ...

def get_max_parse_depth() -> int:
    """Return the current shared maximum number of nested containers.

    The limit applies to parsing and to Python-to-JSONC conversions, including
    nested edits. Its initial value is 128 unless configured at build time.
    """
    ...

def set_max_parse_depth(depth: int) -> bool:
    """Set the shared maximum number of nested containers.

    Args:
        depth: Positive limit for nested arrays and objects. An excessively
            large limit can exhaust the stack.

    Returns:
        True if the limit was changed; False if depth is zero, in which case
        the previous limit remains in effect.

    Parsing snapshots the limit at the start; Python-to-JSONC conversion
    currently reads it during recursion. Changing the limit does not modify
    existing documents.
    """
    ...

def create(value: JsonInput = None) -> Jsonc:
    """Create an independent JSONC document, equivalent to ``Jsonc(value)``.

    Args:
        value: Initial Python value; defaults to None. Accepted types and
            validation rules are the same as for the Jsonc constructor.

    Returns:
        An independent value. Jsonc input retains its comments.
    """
    ...

def loads(
    text: str, *, allow_trailing_comma: bool = False, float_keep_precision: bool = True
) -> Jsonc:
    """Parse a complete JSONC string into an ordered, comment-preserving document.

    Args:
        text: Complete JSONC text; trailing values are not accepted.
        allow_trailing_comma: Allow trailing commas in arrays and objects when
            True; defaults to False.
        float_keep_precision: When True, preserve floating-point text when
            conversion and formatting would change its decimal value. Defaults
            to True; original number spelling is not necessarily preserved.

    Returns:
        The root node of a new document.

    Raises:
        ParseError: Invalid input, including excessive nesting. The message
            includes the reason, line, byte column, and byte offset.
    """
    ...

def load(
    file: IO[str],
    *,
    allow_trailing_comma: bool = False,
    float_keep_precision: bool = True,
) -> Jsonc:
    """Read and parse a complete JSONC document from a text file object.

    Args:
        file: Text file object whose read method returns the complete input.
        allow_trailing_comma: Allow trailing commas in arrays and objects.
        float_keep_precision: Preserve float text when conversion and formatting
            would change its decimal value; see loads for details.

    Returns:
        The root node of a new ordered, comment-preserving document.

    Raises:
        ParseError: The text is invalid or exceeds the nesting limit.
        Other exceptions from the file's read method propagate to the caller.

    The file is not closed. Parsing options and defaults match loads.
    """
    ...
