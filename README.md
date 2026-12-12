# libjsonc

Ordered, comment-preserving JSONC bindings for Python 3.12+.

`libjsonc` parses JSON with line comments, block comments, and optional
trailing commas. It keeps object insertion order and lets you edit values and
comments before writing JSONC again.

## Why libjsonc?

`libjsonc` is designed to support the full JSON-with-comments workflow:
parse, inspect, edit, and serialize both values and comments. Many JSON
libraries reject comments or accept them only to discard them during parsing.
Here, comments are first-class citizens rather than disposable input.

You can read, add, replace, remove, and merge comments attached to values and
object keys, independently before or after each. Serialization preserves
comments by default, so configuration edits can retain the explanations that
make a document useful. This preserves comment content and associations, not
the original whitespace or comment delimiters.

[中文文档](README.zh.md)

## Install

```bash
python -m pip install libjsonc
```

## Quick start

```python
import libjsonc

text = """
{
    // Service settings
    "host": "localhost",
    "port": 8080,
    "features": ["logging"]
}
"""

doc = libjsonc.loads(text)

# Child nodes are live handles: edits update the document.
doc["port"] = 9090
doc["features"].append("metrics")

# Add or replace comments.
doc["port"].set_comment(["Public listening port"], position="before")
doc.set_key_comment("host", ["Bind address"], position="before")

print(doc.dumps(indent=2))
```

Parse a file and write it back:

```python
with open("config.jsonc", encoding="utf-8") as source:
    doc = libjsonc.load(source)

with open("config.jsonc", "w", encoding="utf-8") as destination:
    doc.dump(destination, indent=2)
```

## Working with documents

`Jsonc` values behave mostly like Python dictionaries and lists:

```python
doc = libjsonc.create({"server": {"host": "localhost"}, "ports": [80, 443]})

host = doc["server"]["host"]   # Jsonc live node
host.value = "127.0.0.1"

doc["server"]["tls"] = True
doc["ports"][-1] = 8443
del doc["ports"][0]

print(doc.keys())              # ["server", "ports"]
print(doc["ports"].to_list())  # [8443]
print(doc.to_dict())           # Detached Python containers
```

Important details:

- Objects preserve key insertion order.
- Array indices support negative values.
- Accessing a child returns a live `Jsonc` node.
- `.value`, `to_dict()`, and `to_list()` return detached Python values without
  comments.
- Use `append()` to add array elements; assignment only replaces existing
  indices.

## Parsing and serialization

```python
doc = libjsonc.loads(
    '{"enabled": true,}',       # Trailing comma is opt-in.
    allow_trailing_comma=True,
)

text = libjsonc.dumps(
    doc,
    indent=2,
    ensure_ascii=False,
    sort_keys=False,
    ignore_comments=False,
)
```

`dump`/`dumps` keep comments by default. Original whitespace and comment
delimiters are not guaranteed to round-trip exactly. Set `indent=-1` for
compact output.

## Comments

Value comments and object-key comments are stored separately:

```python
node = doc["enabled"]
node.set_comment(["Value note"], position="after")
node.get_comment(position="after")

doc.set_key_comment("enabled", ["Key note"], position="before")
doc.get_key_comment("enabled", position="before")
```

`comments` must be a sequence of strings, not a single string. Use an empty
sequence to remove comments.

## Common merge operations

```python
doc.merge_patch(libjsonc.Jsonc({"debug": True, "old": None}))
doc.deep_merge(libjsonc.Jsonc({"ports": [9000]}), merge_list=True)
doc.merge_comments(other_doc)
```

- `merge_patch()` implements RFC 7396; `null` members delete object keys.
- `deep_merge()` recursively merges and retains `null` values.
- `merge_comments()` copies comments without changing values.

## Errors

The binding exposes `ParseError`, `SerializationError`, `JsoncTypeError`,
`JsoncKeyError`, and `JsoncIndexError`. Parse errors include a line, byte
column, and byte offset.

## Build from source

Python 3.12+, a C++23 compiler, CMake, Git, and network access are required.

```bash
python -m pip install .
```

The build downloads the upstream
[libjsonc](https://github.com/SculkCatalystMC/libjsonc) C++ library. Wheels are
platform/architecture-specific. See `libjsonc.__init__.pyi` for the complete
typed API and detailed parameter behavior.

## Wheel CI

GitHub Actions builds and tests CPython 3.12 `abi3` wheels for Windows x64 and ARM64,
macOS Intel and Apple Silicon, and Linux x86_64 and aarch64 (manylinux 2.28 and
musllinux 1.2). macOS wheels target macOS 13.4 or newer. Wheels are available
as workflow artifacts.

CI also builds and checks a source distribution (`.tar.gz`), then builds and
tests all wheels from its extracted contents. Releases publish
it alongside all wheels with attestations. Installing from source requires the
toolchain and network access described above.

To release, update the version in `pyproject.toml` and move the unreleased
changes in `CHANGELOG.md` to a matching `## [version]` section, then push a
matching tag such as `v1.0.0`. After the wheel builds pass, `release.yml` creates
a GitHub Release using that section. Non-prereleases are also published to PyPI
after checking the complete wheel set. Configure a PyPI trusted publisher for the
`release.yml` workflow and GitHub `pypi` environment. CI does not run lint.

## License

[Mozilla Public License 2.0](LICENSE)
