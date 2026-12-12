import gc
import io
import math
import traceback
import unittest
from decimal import Decimal, InvalidOperation, localcontext

import libjsonc


def edit_child(parent, path, edit):
    child = parent[path[0]]
    if len(path) == 1:
        edit(child)
    else:
        edit_child(child, path[1:], edit)


class BindingTests(unittest.TestCase):
    def test_module_dumps_matches_node_method(self):
        doc = libjsonc.Jsonc({"z": {"b": "text", "a": [1, 2]}, "a": 3})
        doc.set_comment(["root"])
        doc["z"].set_comment(["first */ line\nsecond"])
        doc.set_key_comment("z", ["key"])
        for node in (doc, doc["z"], doc["a"]):
            for options in (
                {},
                {"indent": -1},
                {"indent": 2, "ensure_ascii": True, "sort_keys": True},
                {"ignore_comments": True, "sanitize_block_comments": False},
                {"global_comments": False, "multi_line_comments_format": False},
            ):
                with self.subTest(node=node.type, options=options):
                    self.assertEqual(
                        libjsonc.dumps(node, **options), node.dumps(**options)
                    )
        self.assertEqual(libjsonc.dumps(data=doc), doc.dumps())
        self.assertEqual(doc["z"].get_comment(), ["first */ line", "second"])
        with self.assertRaises(libjsonc.SerializationError):
            libjsonc.dumps(doc, indent=-1, sanitize_block_comments=False)
        for invalid in ({}, None, "text"):
            with self.subTest(invalid=invalid), self.assertRaises(TypeError):
                libjsonc.dumps(invalid)

    def test_module_dump_matches_node_method(self):
        doc = libjsonc.Jsonc({"z": 1, "a": 2})
        doc.set_comment(["root"])
        options = {"indent": -1, "sort_keys": True, "global_comments": False}
        output = io.StringIO()
        expected = io.StringIO()
        self.assertIsNone(libjsonc.dump(data=doc, file=output, **options))
        doc.dump(expected, **options)
        self.assertEqual(output.getvalue(), expected.getvalue())
        self.assertFalse(output.closed)

    def test_deep_merge_values_comments_and_copies(self):
        target = libjsonc.Jsonc(
            {"nested": {"keep": 1, "replace": 2}, "list": [1, 1, 2], "null": 1}
        )
        source = libjsonc.Jsonc(
            {"nested": {"replace": 3, "new": 4}, "list": [2, 3, 3], "null": None}
        )
        edit_child(target, ["nested", "replace"], lambda n: n.set_comment(["old"]))
        edit_child(source, ["nested", "replace"], lambda n: n.set_comment(["new"]))
        target.set_key_comment("nested", ["target key"])
        source.set_key_comment("nested", ["source key"])
        child = target["nested"]
        iterator = iter(target)
        target.deep_merge(source, merge_list=True)
        self.assertEqual(
            target.value,
            {
                "nested": {"keep": 1, "replace": 3, "new": 4},
                "list": [1, 1, 2, 3],
                "null": None,
            },
        )
        self.assertEqual(target["nested"]["replace"].get_comment(), ["new"])
        self.assertEqual(target.get_key_comment("nested"), ["target key"])
        self.assertEqual(source["list"].value, [2, 3, 3])
        self.assertEqual(child.value, {"keep": 1, "replace": 3, "new": 4})
        self.assertEqual(next(iterator), "nested")
        target.deep_merge(libjsonc.Jsonc({"list": [9]}))
        self.assertEqual(target["list"].value, [9])

    def test_merge_patch_rfc7396_cases(self):
        cases = [
            ({"a": "b"}, {"a": "c"}, {"a": "c"}),
            ({"a": "b"}, {"b": "c"}, {"a": "b", "b": "c"}),
            ({"a": "b"}, {"a": None}, {}),
            ({"a": "b", "b": "c"}, {"a": None}, {"b": "c"}),
            ({"a": ["b"]}, {"a": "c"}, {"a": "c"}),
            ({"a": "c"}, {"a": ["b"]}, {"a": ["b"]}),
            ({"a": {"b": "c"}}, {"a": {"b": "d", "c": None}}, {"a": {"b": "d"}}),
            ({"a": [{"b": "c"}]}, {"a": [1]}, {"a": [1]}),
            (["a", "b"], ["c", "d"], ["c", "d"]),
            ({"a": "b"}, ["c"], ["c"]),
            ({"a": "foo"}, None, None),
            ({"a": "foo"}, "bar", "bar"),
            ({"e": None}, {"a": 1}, {"e": None, "a": 1}),
            ([1, 2], {"a": "b", "c": None}, {"a": "b"}),
            ({}, {"a": {"bb": {"ccc": None}}}, {"a": {"bb": {}}}),
        ]
        for value, patch, expected in cases:
            with self.subTest(value=value, patch=patch):
                target = libjsonc.Jsonc(value)
                target.merge_patch(libjsonc.Jsonc(patch))
                self.assertEqual(target.value, expected)
        with self.assertRaises(TypeError):
            libjsonc.Jsonc({}).merge_patch(libjsonc.Jsonc({}), merge_list=True)

    def test_merge_patch_handles_comments_and_order(self):
        doc = libjsonc.Jsonc(
            {"obj": {"remove": {"x": 1}, "keep": 2}, "list": [{"old": 1}], "end": 3}
        )
        obj = doc["obj"]
        removed = obj["remove"]
        descendant = removed["x"]
        keep = obj["keep"]
        array = doc["list"]
        element = array[0]
        obj.set_comment(["target object"])
        doc.set_key_comment("obj", ["target object key"])
        obj.set_key_comment("keep", ["target key"])
        obj.set_key_comment("remove", ["deleted key"])
        patch = libjsonc.Jsonc(
            {"obj": {"remove": None, "new": {"missing": None}}, "list": [4]}
        )
        patch["obj"].set_comment(["patch object"])
        patch.set_key_comment("obj", ["patch object key"])
        patch["obj"].set_key_comment("new", ["patch key"])
        patch["list"].set_comment(["replacement"])
        doc.merge_patch(patch)
        self.assertEqual(doc.keys(), ["obj", "list", "end"])
        self.assertEqual(obj.value, {"keep": 2, "new": {}})
        self.assertEqual(obj.get_comment(), ["target object"])
        self.assertEqual(doc.get_key_comment("obj"), ["target object key"])
        self.assertEqual(obj.get_key_comment("keep"), ["target key"])
        self.assertEqual(obj.get_key_comment("new"), [])
        self.assertEqual(doc["list"].get_comment(), ["replacement"])
        keep.value = 7
        self.assertEqual(obj["keep"].value, 7)
        obj["keep"] = 8
        self.assertEqual(keep.value, 7)
        removed["x"] = 9
        self.assertEqual(descendant.value, 1)
        self.assertEqual(removed.value, {"x": 9})
        element["old"] = 5
        self.assertEqual(array.value, [{"old": 5}])
        self.assertEqual(doc["list"].value, [4])
        obj["remove"] = 10
        self.assertEqual(obj.get_key_comment("remove"), [])

    def test_merge_overlapping_operands(self):
        for method in ("merge_patch", "deep_merge"):
            with self.subTest(method=method, overlap="descendant"):
                doc = libjsonc.Jsonc(
                    {"nested": {"nested": None, "value": 1}, "keep": 2}
                )
                source = doc["nested"]
                getattr(doc, method)(source)
                if method == "merge_patch":
                    self.assertEqual(doc.value, {"keep": 2, "value": 1})
                    source["value"] = 8
                    self.assertEqual(doc["value"].value, 1)
                else:
                    self.assertEqual(doc.value, {"nested": None, "keep": 2, "value": 1})
                    self.assertEqual(source.value, {"nested": None, "value": 1})
            with self.subTest(method=method, overlap="ancestor"):
                doc = libjsonc.Jsonc({"target": {"x": 1}, "value": 2})
                target = doc["target"]
                getattr(target, method)(doc)
                self.assertEqual(target.value, {"x": 1, "target": {"x": 1}, "value": 2})
            with self.subTest(method=method, overlap="self"):
                doc = libjsonc.Jsonc({"a": None, "nested": {"b": None, "c": 2}})
                getattr(doc, method)(doc)
                expected = (
                    {"nested": {"c": 2}}
                    if method == "merge_patch"
                    else {"a": None, "nested": {"b": None, "c": 2}}
                )
                self.assertEqual(doc.value, expected)

    def test_merge_patch_object_replaces_non_object_handles(self):
        doc = libjsonc.Jsonc({"array": [{"x": 1}]})
        array = doc["array"]
        element = array[0]
        doc.merge_patch(libjsonc.Jsonc({"array": {"new": 2}}))
        element["x"] = 3
        self.assertEqual(array.value, [{"x": 3}])
        self.assertEqual(doc.value, {"array": {"new": 2}})

        root = libjsonc.Jsonc([{"x": 1}])
        element = root[0]
        root.merge_patch(libjsonc.Jsonc({"new": 2}))
        element["x"] = 4
        self.assertEqual(element.value, {"x": 4})
        self.assertEqual(root.value, {"new": 2})

    def test_merge_independent_copies_and_depth(self):
        original = libjsonc.get_max_parse_depth()
        self.addCleanup(libjsonc.set_max_parse_depth, original)
        for method in ("merge_patch", "deep_merge"):
            with self.subTest(method=method):
                libjsonc.set_max_parse_depth(original)
                doc = libjsonc.Jsonc({"source": {"a": 1}, "target": {"b": 2}})
                destination = doc["target"]
                source = doc["source"]
                getattr(destination, method)(source)
                self.assertEqual(destination.value, {"b": 2, "a": 1})
                self.assertEqual(source.value, {"a": 1})
                target = libjsonc.Jsonc({"nested": {}})
                source = libjsonc.Jsonc({"extra": []})
                libjsonc.set_max_parse_depth(2)
                with self.assertRaisesRegex(ValueError, "maximum nesting depth"):
                    getattr(target["nested"], method)(source)
                self.assertEqual(target.value, {"nested": {}})

    def test_merge_comments_overwrite_and_array_matching(self):
        target = libjsonc.Jsonc({"item": 1, "array": [1, 2]})
        source = libjsonc.Jsonc({"item": 1, "array": [2, 3], "missing": 9})
        edit_child(target, ["item"], lambda n: n.set_comment(["old"]))
        target.set_key_comment("item", ["old key"])
        source.set_key_comment("item", ["new key"])
        edit_child(source, ["array", 0], lambda n: n.set_comment(["two"]))
        edit_child(source, ["array", 1], lambda n: n.set_comment(["three"]))
        source.set_comment(["root"])
        view = target["item"]
        iterator = iter(target)
        target.merge_comments(source)
        self.assertEqual(target.value, {"item": 1, "array": [1, 2]})
        self.assertEqual(view.get_comment(), [])
        self.assertEqual(target.get_key_comment("item"), ["new key"])
        self.assertEqual(target["array"][1].get_comment(), ["two"])
        self.assertEqual(target.get_comment(), ["root"])
        self.assertEqual(next(iterator), "item")
        target.merge_comments(target["array"])
        self.assertEqual(target.value, {"item": 1, "array": [1, 2]})

    def test_add_shallow_independent_objects(self):
        left = libjsonc.Jsonc({"same": {"old": 1}, "list": [1], "left": 1})
        right = libjsonc.Jsonc({"same": {"new": 2}, "list": [2], "right": 3})
        left.set_comment(["root left"])
        left.set_key_comment("same", ["old key"])
        right.set_key_comment("same", ["new key"])
        edit_child(right, ["same"], lambda n: n.set_comment(["new value"]))
        left.set_key_comment("list", ["remove key"])
        result = left + right
        self.assertEqual(result.keys(), ["same", "list", "left", "right"])
        self.assertEqual(
            result.value, {"same": {"new": 2}, "list": [2], "left": 1, "right": 3}
        )
        self.assertEqual(result.get_comment(), ["root left"])
        self.assertEqual(result.get_key_comment("same"), ["new key"])
        self.assertEqual(result["same"].get_comment(), ["new value"])
        self.assertEqual(result.get_key_comment("list"), [])
        edit_child(result, ["same"], lambda n: n.__setitem__("new", 4))
        self.assertEqual(right["same"].value, {"new": 2})
        self.assertEqual(left["same"].value, {"old": 1})
        for lhs, rhs in (
            (left, libjsonc.Jsonc([])),
            (libjsonc.Jsonc(1), right),
            (left, {}),
        ):
            with self.subTest(lhs=lhs, rhs=rhs), self.assertRaises(TypeError):
                _ = lhs + rhs

    def test_sort_keys_uses_recursive_copy(self):
        doc = libjsonc.Jsonc({"z": {"b": 2, "a": 1}, "a": [{"d": 4, "c": 3}, 0]})
        child = doc["z"]
        iterator = iter(doc)
        original = doc.dumps(indent=-1)
        options = {"indent": -1, "sort_keys": True}
        expected = '{"a":[{"c":3,"d":4},0],"z":{"a":1,"b":2}}'
        self.assertEqual(doc.dumps(**options), expected)
        output = io.StringIO()
        doc.dump(output, **options)
        self.assertEqual(output.getvalue(), expected)
        self.assertFalse(output.closed)
        self.assertEqual(doc.dumps(indent=-1), original)
        self.assertEqual(child.keys(), ["b", "a"])
        self.assertEqual(next(iterator), "z")
        self.assertEqual(child.dumps(**options), '{"a":1,"b":2}')
        self.assertEqual(doc["a"].dumps(**options), '[{"c":3,"d":4},0]')
        self.assertEqual(libjsonc.Jsonc(1).dumps(**options), "1")

    def test_sort_keys_preserves_comments_and_numbers(self):
        doc = libjsonc.Jsonc({"z": {"b": Decimal("1e400"), "a": 2**100}, "a": 0})
        doc.set_comment(["root before"], position="before")
        doc.set_comment(["root after"])
        for position in ("before", "after"):
            doc.set_key_comment("z", [f"key z {position}"], position=position)
            edit_child(
                doc,
                ["z"],
                lambda n: n.set_comment([f"value z {position}"], position=position),
            )
            edit_child(
                doc,
                ["z"],
                lambda n: n.set_key_comment(
                    "b", [f"key b {position}"], position=position
                ),
            )
            edit_child(
                doc,
                ["z", "b"],
                lambda n: n.set_comment([f"value b {position}"], position=position),
            )
        restored = libjsonc.loads(doc.dumps(sort_keys=True))
        self.assertEqual(restored.keys(), ["a", "z"])
        self.assertEqual(restored["z"].keys(), ["a", "b"])
        self.assertEqual(restored.value, doc.value)
        for position in ("before", "after"):
            self.assertEqual(
                restored.get_comment(position=position),
                doc.get_comment(position=position),
            )
            for node, key in ((restored, "z"), (restored["z"], "b")):
                self.assertEqual(
                    node.get_key_comment(key, position=position),
                    [f"key {key} {position}"],
                )
                self.assertEqual(
                    node[key].get_comment(position=position),
                    [f"value {key} {position}"],
                )
        self.assertNotIn("/*", doc.dumps(sort_keys=True, ignore_comments=True))
        no_global = doc.dumps(sort_keys=True, global_comments=False)
        self.assertNotIn("root before", no_global)
        self.assertNotIn("root after", no_global)
        self.assertIn("key b before", no_global)

    def test_parse_edit_and_comments(self):
        doc = libjsonc.loads('{"server": {"port": 8080, "host": "localhost"}}')
        doc["server"]["port"] = 8081
        self.assertEqual(doc.value["server"]["port"], 8081)
        server = doc["server"]
        port = server["port"]
        port.set_comment(["port before"], position="before")
        port.set_comment(["port after"], position="after")
        server.set_key_comment("port", ["key before"], position="before")
        server.set_key_comment("port", ["key after"], position="after")
        self.assertEqual(port.get_comment(position="before"), ["port before"])
        self.assertEqual(
            server.get_key_comment("port", position="after"), ["key after"]
        )
        port.value = 9090
        self.assertEqual(port.value, 9090)
        self.assertEqual(str(port), "9090")
        self.assertEqual(port.get_comment(), ["port after"])
        rendered = doc.dumps(indent=2)
        reparsed = libjsonc.loads(rendered)
        self.assertEqual(reparsed["server"]["port"].value, 9090)
        self.assertEqual(
            reparsed["server"]["port"].get_comment(position="before"), ["port before"]
        )
        self.assertEqual(reparsed["server"]["port"].get_comment(), ["port after"])
        self.assertEqual(reparsed["server"].get_key_comment("port"), ["key before"])
        self.assertEqual(
            reparsed["server"].get_key_comment("port", position="after"), ["key after"]
        )
        self.assertIn("port before", rendered)
        self.assertIn("port after", rendered)
        self.assertIn("key before", rendered)
        self.assertIn("key after", rendered)
        self.assertNotIn("port before", doc.dumps(ignore_comments=True))

    def test_comment_round_trip_does_not_change_strings(self):
        doc = libjsonc.Jsonc({"text": '/* not a comment */ " //', "other": 1})
        edit_child(doc, ["other"], lambda n: n.set_comment(["one  "]))
        doc.set_key_comment("other", ["two", "three"], position="after")
        for indent in (-1, 0, 2):
            with self.subTest(indent=indent):
                result = libjsonc.loads(doc.dumps(indent=indent))
                self.assertEqual(result["text"].value, '/* not a comment */ " //')
                self.assertEqual(result["other"].get_comment(), ["one  "])
                self.assertEqual(
                    result.get_key_comment("other", position="after"), ["two", "three"]
                )

    def test_comment_blank_lines_and_leading_whitespace(self):
        lines = ["", "  first", "", "\tsecond", ""]
        expected = ["  first", "", "\tsecond"]
        for key_comment in (False, True):
            for position in ("before", "after"):
                with self.subTest(key_comment=key_comment, position=position):
                    doc = libjsonc.Jsonc({"k": 1})
                    if key_comment:
                        doc.set_key_comment("k", lines, position=position)
                        get = lambda node: node.get_key_comment("k", position=position)
                    else:
                        doc["k"].set_comment(lines, position=position)
                        get = lambda node: node["k"].get_comment(position=position)
                    self.assertEqual(get(doc), expected)
                    for indent in (-1, 2):
                        rendered = doc.dumps(
                            indent=indent, multi_line_comments_format=True
                        )
                        self.assertIn("  first", rendered)
                        self.assertIn("\tsecond", rendered)
                        self.assertEqual(get(libjsonc.loads(rendered)), expected)
                    if key_comment:
                        doc.set_key_comment("k", ["", ""], position=position)
                    else:
                        doc["k"].set_comment(["", ""], position=position)
                    self.assertEqual(get(doc), [])

        doc = libjsonc.Jsonc({"k": 1})
        doc["k"].set_comment(["  first", "", "\tsecond"])
        rendered = doc.dumps(indent=2, multi_line_comments_format=False)
        self.assertIn("//   first", rendered)
        self.assertEqual(
            libjsonc.loads(rendered)["k"].get_comment(), ["first", "", "second"]
        )

    def test_multiline_comment_entries(self):
        for key_comment in (False, True):
            for position in ("before", "after"):
                with self.subTest(key_comment=key_comment, position=position):
                    doc = libjsonc.Jsonc({"k": 1})
                    if key_comment:
                        set_comments = lambda comments: doc.set_key_comment(
                            "k", comments, position=position
                        )
                        get_comments = lambda node: node.get_key_comment(
                            "k", position=position
                        )
                    else:
                        set_comments = lambda comments: doc["k"].set_comment(
                            comments, position=position
                        )
                        get_comments = lambda node: node["k"].get_comment(
                            position=position
                        )
                    set_comments(["\nfirst\r\n\r\n  second\rthird\n", "fourth\n"])
                    expected = ["first", "", "  second", "third", "", "fourth"]
                    self.assertEqual(get_comments(doc), expected)
                    for indent in (-1, 2):
                        rendered = doc.dumps(
                            indent=indent, multi_line_comments_format=True
                        )
                        self.assertEqual(
                            get_comments(libjsonc.loads(rendered)), expected
                        )
                    for invalid in ("bad\0line", 1):
                        with (
                            self.subTest(invalid=invalid),
                            self.assertRaises((TypeError, ValueError)),
                        ):
                            set_comments(["valid\nlines", invalid])
                        self.assertEqual(get_comments(doc), expected)
                    set_comments(["\r\n", "\n"])
                    self.assertEqual(get_comments(doc), [])

    def test_comment_terminators_serialization(self):
        for key_comment in (False, True):
            for position in ("before", "after"):
                with self.subTest(key_comment=key_comment, position=position):
                    doc = libjsonc.Jsonc({"k": 1})
                    if key_comment:
                        doc.set_key_comment(
                            "k", ["first */ text\n**// second"], position=position
                        )
                        get_comments = lambda node: node.get_key_comment(
                            "k", position=position
                        )
                    else:
                        doc["k"].set_comment(
                            ["first */ text\n**// second"], position=position
                        )
                        get_comments = lambda node: node["k"].get_comment(
                            position=position
                        )
                    original = ["first */ text", "**// second"]
                    self.assertEqual(get_comments(doc), original)
                    for sort_keys in (False, True):
                        rendered = doc.dumps(indent=-1, sort_keys=sort_keys)
                        self.assertEqual(libjsonc.loads(rendered).value, {"k": 1})
                        self.assertEqual(
                            get_comments(libjsonc.loads(rendered)),
                            ["first  text", " second"],
                        )
                        self.assertEqual(get_comments(doc), original)
                        file = io.StringIO()
                        doc.dump(
                            file,
                            indent=-1,
                            sort_keys=sort_keys,
                            sanitize_block_comments=True,
                        )
                        self.assertEqual(file.getvalue(), rendered)
                        with self.assertRaises(libjsonc.SerializationError):
                            doc.dumps(
                                indent=-1,
                                sort_keys=sort_keys,
                                sanitize_block_comments=False,
                            )
                        file = io.StringIO()
                        with self.assertRaises(libjsonc.SerializationError):
                            doc.dump(
                                file,
                                indent=-1,
                                sort_keys=sort_keys,
                                sanitize_block_comments=False,
                            )
                        self.assertEqual(file.getvalue(), "")
                        self.assertEqual(
                            libjsonc.loads(
                                doc.dumps(
                                    indent=-1,
                                    sort_keys=sort_keys,
                                    ignore_comments=True,
                                    sanitize_block_comments=False,
                                )
                            ).value,
                            {"k": 1},
                        )

        doc = libjsonc.Jsonc({"k": 1})
        doc["k"].set_comment(["first */ text", "second"])
        rendered = doc.dumps(
            indent=2, multi_line_comments_format=False, sanitize_block_comments=False
        )
        self.assertIn("// first */ text", rendered)
        self.assertEqual(
            libjsonc.loads(rendered)["k"].get_comment(), ["first */ text", "second"]
        )

    def test_inline_block_comment_keeps_serializer_padding(self):
        for text in ("one", "one ", "one  "):
            with self.subTest(text=text):
                doc = libjsonc.Jsonc([1])
                edit_child(doc, [0], lambda n: n.set_comment([text], position="before"))
                rendered = doc.dumps(indent=-1)
                self.assertEqual(rendered, f"[/* {text} */1]")
                self.assertEqual(
                    libjsonc.loads(rendered)[0].get_comment(position="before"), [text]
                )

    def test_comments_on_consecutive_values(self):
        for value, keys in (([1, 2], (0, 1)), ({"a": 1, "b": 2}, ("a", "b"))):
            doc = libjsonc.Jsonc(value)
            for index, key in enumerate(keys):
                edit_child(
                    doc,
                    [key],
                    lambda n: n.set_comment([f"before{index}"], position="before"),
                )
                edit_child(
                    doc,
                    [key],
                    lambda n: n.set_comment([f"after{index}"], position="after"),
                )
            for indent in (-1, 2):
                with self.subTest(value=value, indent=indent):
                    restored = libjsonc.loads(doc.dumps(indent=indent))
                    for index, key in enumerate(keys):
                        self.assertEqual(
                            restored[key].get_comment(position="before"),
                            [f"before{index}"],
                        )
                        self.assertEqual(restored[key].get_comment(), [f"after{index}"])

    def test_order_and_python_copies(self):
        doc = libjsonc.loads('{"z": 1, "a": [2, {"b": true}], "q": null}')
        self.assertEqual(doc.keys(), ["z", "a", "q"])
        self.assertEqual(list(doc), ["z", "a", "q"])
        copy = doc.value
        copy["a"][1]["b"] = False
        self.assertTrue(doc["a"][1]["b"].value)
        self.assertEqual([node.value for node in doc["a"]], [2, {"b": True}])
        doc["new"] = ["x", 4]
        self.assertEqual(doc.keys(), ["z", "a", "q", "new"])
        self.assertEqual(doc["new"][-1].value, 4)
        new = doc["new"]
        del new[-1]
        new.append(5)
        self.assertEqual(doc["new"].value, ["x", 5])

    def test_child_handles_track_document_and_survive_parent(self):
        doc = libjsonc.loads('{"x": [1, 2], "y": 3}')
        node = doc["x"]
        child = node[0]
        node.append(4)
        self.assertEqual(node.value, [1, 2, 4])
        self.assertEqual(child.value, 1)
        self.assertEqual(doc["x"].value, [1, 2, 4])
        node.append(5)
        self.assertEqual(doc["x"].value, [1, 2, 4, 5])
        root_child = doc["y"]
        del doc
        gc.collect()
        self.assertEqual(root_child.value, 3)
        root_child.value = 7
        self.assertEqual(root_child.value, 7)
        self.assertEqual(node.value, [1, 2, 4, 5])

    def test_handles_follow_reallocation_and_array_index_shifts(self):
        doc = libjsonc.Jsonc([{"id": 0}, {"id": 1}, {"id": 2}])
        first = doc[0]
        item = doc[1]
        alias = doc[1]
        nested = item["id"]
        last = doc[2]
        for value in range(100):
            doc.append({"extra": value})
        del doc[0]
        item["id"] = 10
        self.assertEqual(alias.value, {"id": 10})
        self.assertEqual(doc[0].value, {"id": 10})
        self.assertEqual(last.value, {"id": 2})
        self.assertEqual(first.value, {"id": 0})
        self.assertEqual(nested.value, 1)
        nested.value = 99
        self.assertEqual(doc[0].value, {"id": 10})
        first["id"] = 50
        self.assertEqual(doc[0].value, {"id": 10})

    def test_replaced_and_removed_subtrees_remain_shared(self):
        doc = libjsonc.Jsonc({"a": {"child": {"x": 1}}, "other": 2})
        old = doc["a"]
        alias = doc["a"]
        child = old["child"]
        child.set_comment(["kept"])
        doc["a"] = {"new": 9}
        child["x"] = 7
        self.assertEqual(old.value, {"child": {"x": 7}})
        self.assertEqual(alias.value, old.value)
        self.assertEqual(child.get_comment(), ["kept"])
        self.assertEqual(doc["a"].value, {"new": 9})
        del doc["other"]
        doc.clear()
        self.assertEqual(child.value, {"x": 7})
        self.assertEqual(doc.value, {})

    def test_object_growth_and_deletion_keep_handles_valid(self):
        doc = libjsonc.Jsonc({"first": {"x": 1}, "second": {"y": 2}})
        first = doc["first"]
        second = doc["second"]
        for i in range(100):
            doc[str(i)] = i
        del doc["first"]
        first["x"] = 10
        second["y"] = 20
        self.assertEqual(first.value, {"x": 10})
        self.assertEqual(doc["second"].value, {"y": 20})
        self.assertNotIn("first", doc.keys())

    def test_clear_and_parent_value_replacement_detach_descendants(self):
        doc = libjsonc.Jsonc({"a": [{"x": 1}, {"x": 2}], "b": {"y": 3}})
        array = doc["a"]
        element = array[1]
        sibling = doc["b"]
        doc.value = {"replacement": True}
        element["x"] = 5
        self.assertEqual(array.value, [{"x": 1}, {"x": 5}])
        self.assertEqual(sibling.value, {"y": 3})
        self.assertEqual(doc.value, {"replacement": True})
        array.clear()
        self.assertEqual(element.value, {"x": 5})
        element["x"] = 6
        self.assertEqual(array.value, [])

    def test_descendant_keeps_detached_ancestors_alive(self):
        doc = libjsonc.Jsonc({"a": {"b": {"c": 1}}})
        child = doc["a"]["b"]
        doc["a"] = None
        del doc
        gc.collect()
        child["c"] = 4
        self.assertEqual(child.value, {"c": 4})

    def test_none_assignment_and_append_detach_previous_nodes(self):
        doc = libjsonc.Jsonc({"a": [1]})
        old = doc["a"]
        doc["a"] = None
        self.assertIsNone(doc["a"].value)
        self.assertEqual(old.value, [1])
        old.append(None)
        old[0] = None
        self.assertEqual(old.value, [None, None])
        old.value = None
        self.assertIsNone(old.value)

    def test_merge_preserves_matching_handles_and_detaches_replaced(self):
        doc = libjsonc.Jsonc(
            {"obj": {"old": 1, "keep": 2}, "list": [1], "untouched": 3}
        )
        obj = doc["obj"]
        old = obj["old"]
        keep = obj["keep"]
        array = doc["list"]
        element = array[0]
        doc.deep_merge(
            libjsonc.Jsonc({"obj": {"old": 9}, "list": [2]}), merge_list=True
        )
        self.assertEqual(obj.value, {"old": 9, "keep": 2})
        self.assertEqual(old.value, 1)
        self.assertEqual(keep.value, 2)
        self.assertEqual(array.value, [1, 2])
        self.assertEqual(element.value, 1)
        doc.deep_merge(libjsonc.Jsonc({"list": [8]}))
        self.assertEqual(array.value, [1, 2])
        self.assertEqual(doc["list"].value, [8])

    def test_reentrant_conversion_can_detach_target(self):
        doc = libjsonc.Jsonc({"array": [0]})
        array = doc["array"]

        class MutatingDecimal(Decimal):
            def __str__(self):
                doc["array"] = [5]
                return super().__str__()

        array.append(MutatingDecimal("1"))
        self.assertEqual(array.value, [0, 1.0])
        self.assertEqual(doc["array"].value, [5])

    def test_array_iterator_tracks_current_contents(self):
        doc = libjsonc.Jsonc([1, 2])
        iterator = iter(doc)
        self.assertEqual(next(iterator).value, 1)
        doc.append(3)
        self.assertEqual(next(iterator).value, 2)
        self.assertEqual(next(iterator).value, 3)
        with self.assertRaises(StopIteration):
            next(iterator)
        doc.append(4)
        with self.assertRaises(StopIteration):
            next(iterator)

    def test_jsonc_copy_inputs_preserve_comments(self):
        source = libjsonc.Jsonc({"x": [1]})
        source.set_comment(["source"])
        edit_child(source, ["x", 0], lambda n: n.set_comment(["element"]))
        for copy in (libjsonc.Jsonc(source), libjsonc.create(source)):
            self.assertEqual(copy.get_comment(), ["source"])
            self.assertEqual(copy["x"][0].get_comment(), ["element"])
            copy["x"] = []
            self.assertEqual(source["x"].value, [1])
        target = libjsonc.Jsonc({"a": 0})
        edit_child(target, ["a"], lambda n: n.set_comment(["old"]))
        target["a"] = source
        self.assertEqual(target["a"].get_comment(), ["source"])
        self.assertEqual(target["a"]["x"][0].get_comment(), ["element"])
        array = libjsonc.Jsonc([])
        array.append(source)
        self.assertEqual(array[0].get_comment(), ["source"])
        target.value = source
        self.assertEqual(target.get_comment(), ["source"])
        self.assertEqual(target["x"][0].get_comment(), ["element"])

    def test_reentrant_conversion_rechecks_parent_type(self):
        parent = libjsonc.Jsonc([0])

        class MutatingDecimal(Decimal):
            def __str__(self):
                parent.value = {}
                return super().__str__()

        with self.assertRaises(TypeError):
            parent[0] = MutatingDecimal("1")
        self.assertEqual(parent.value, {})
        parent.value = []
        with self.assertRaises(TypeError):
            parent.append(MutatingDecimal("1"))
        self.assertEqual(parent.value, {})

    def test_numeric_values_and_unicode(self):
        large = 2**100
        doc = libjsonc.Jsonc(
            {"nul\0key": "a\0b", "big": large, "f": 1.25, "unicode": "中文"}
        )
        self.assertEqual(
            doc.value, {"nul\0key": "a\0b", "big": large, "f": 1.25, "unicode": "中文"}
        )
        self.assertEqual(libjsonc.loads(doc.dumps()).value, doc.value)
        precise = libjsonc.loads("0.123456789012345678901234567890")
        self.assertEqual(precise.value, Decimal("0.123456789012345678901234567890"))
        with self.assertRaises(ValueError):
            doc["bad"] = math.inf

    def test_errors_and_complete_parse(self):
        for text in ('{"x":', "true trailing", ""):
            with self.subTest(text=text), self.assertRaises(libjsonc.ParseError):
                libjsonc.loads(text)
        with self.assertRaises(libjsonc.ParseError):
            libjsonc.loads("[1,]")
        self.assertEqual(libjsonc.loads("[1,]", allow_trailing_comma=True).value, [1])
        doc = libjsonc.Jsonc({"x": [1]})
        with self.assertRaises(KeyError):
            _ = doc["absent"]
        self.assertNotIn("absent", doc.keys())
        with self.assertRaises(IndexError):
            _ = doc["x"][1]
        with self.assertRaises(TypeError):
            _ = doc["x"]["wrong"]
        with self.assertRaises(TypeError):
            doc[0] = 2
        for bad in ("\0",):
            with self.subTest(comment=bad), self.assertRaises(ValueError):
                doc.set_comment([bad])
        with self.assertRaises(ValueError):
            doc.get_comment(position="wrong")
        with self.assertRaises(KeyError):
            doc.get_key_comment("missing")

    def test_input_validation_and_file_io(self):
        cyclic = []
        cyclic.append(cyclic)
        with self.assertRaises(ValueError):
            libjsonc.Jsonc(cyclic)
        with self.assertRaises(TypeError):
            libjsonc.Jsonc({1: "not a string key"})
        source = io.StringIO('{"a": 1}')
        doc = libjsonc.load(source)
        output = io.StringIO()
        doc.dump(output, indent=-1)
        self.assertEqual(libjsonc.loads(output.getvalue()).value, {"a": 1})
        self.assertFalse(source.closed)
        text = "[0.12345678901234567890123456789,]"
        options = {"allow_trailing_comma": True, "float_keep_precision": True}
        self.assertEqual(
            libjsonc.load(io.StringIO(text), **options).value,
            libjsonc.loads(text, **options).value,
        )

    def test_depth_limit_applies_to_nested_edits(self):
        doc = libjsonc.Jsonc([[]])
        for _ in range(126):
            doc = libjsonc.Jsonc([doc])
        with self.assertRaises(ValueError):
            libjsonc.Jsonc([doc])
        self.assertEqual(doc.type, "array")

    def test_configurable_depth_limit(self):
        original = libjsonc.get_max_parse_depth()
        self.addCleanup(libjsonc.set_max_parse_depth, original)
        self.assertTrue(libjsonc.set_max_parse_depth(2))
        self.assertEqual(libjsonc.get_max_parse_depth(), 2)
        self.assertFalse(libjsonc.set_max_parse_depth(0))
        self.assertEqual(libjsonc.get_max_parse_depth(), 2)
        for invalid in (-1, 2**100):
            with self.subTest(depth=invalid), self.assertRaises(TypeError):
                libjsonc.set_max_parse_depth(invalid)
        self.assertEqual(libjsonc.get_max_parse_depth(), 2)
        self.assertEqual(libjsonc.loads("[[]]").to_list(), [[]])
        self.assertEqual(libjsonc.Jsonc([[]]).to_list(), [[]])
        with self.assertRaises(libjsonc.ParseError):
            libjsonc.loads("[[[]]]")
        with self.assertRaisesRegex(
            ValueError, r"maximum nesting depth.*depth 3, limit 2"
        ):
            libjsonc.Jsonc([[[]]])
        doc = libjsonc.Jsonc([[]])
        with self.assertRaisesRegex(ValueError, "maximum nesting depth"):
            doc[0].append([])
        self.assertTrue(libjsonc.set_max_parse_depth(3))
        self.assertEqual(libjsonc.loads("[[[]]]").to_list(), [[[]]])
        self.assertEqual(libjsonc.Jsonc([[[]]]).to_list(), [[[]]])

    def test_indirect_cycles_and_shared_containers(self):
        first = {}
        second = [first]
        first["next"] = second
        with self.assertRaisesRegex(
            ValueError, r"circular Python container: dict at nesting depth 2"
        ):
            libjsonc.Jsonc(first)
        with self.assertRaisesRegex(ValueError, "circular Python container"):
            libjsonc.Jsonc(second)
        shared = {"nested": [1]}
        doc = libjsonc.Jsonc([shared, shared])
        self.assertEqual(doc.to_list(), [{"nested": [1]}, {"nested": [1]}])
        doc[0]["nested"].append(2)
        self.assertEqual(doc[1]["nested"].to_list(), [1])

    def test_binding_error_messages_include_context(self):
        with self.assertRaisesRegex(TypeError, r"cannot convert Python set.*expected"):
            libjsonc.Jsonc({1, 2})
        with self.assertRaisesRegex(TypeError, r"object keys must be str, got int"):
            libjsonc.Jsonc({1: None})
        with self.assertRaisesRegex(
            ValueError, r"non-finite floats are not JSONC numbers"
        ):
            libjsonc.Jsonc(math.inf)
        with self.assertRaisesRegex(TypeError, r"to_dict: expected object, got array"):
            libjsonc.Jsonc([]).to_dict()
        with self.assertRaisesRegex(IndexError, r"index -3.*length 2"):
            _ = libjsonc.Jsonc([0, 1])[-3]
        with self.assertRaisesRegex(TypeError, r"array index.*got bool"):
            _ = libjsonc.Jsonc([0])[True]
        with self.assertRaisesRegex(
            ValueError, r"comment at index 1 must not contain NUL"
        ):
            libjsonc.Jsonc().set_comment(["first\nsecond", "bad\0comment"])
        with self.assertRaisesRegex(
            TypeError, r"comment at index 1 must be str, got int"
        ):
            libjsonc.Jsonc().set_comment(["first\nsecond", 1])
        with self.assertRaisesRegex(ValueError, r"invalid comment position.*wrong"):
            libjsonc.Jsonc().get_comment(position="wrong")

    def test_invalid_comment_position_is_escaped_in_error(self):
        position = 'wrong\n"\\\0'
        with self.assertRaises(ValueError) as error:
            libjsonc.Jsonc().get_comment(position=position)
        self.assertIn(repr(position), str(error.exception))

    def test_dict_and_list_conversions_are_detached_and_drop_comments(self):
        source = {"first": [1, {"value": "ok"}], "last": 2**100}
        doc = libjsonc.Jsonc.from_dict(source)
        edit_child(doc, ["first"], lambda n: n.set_comment(["retained only in JSONC"]))
        converted = doc.to_dict()
        self.assertEqual(list(converted), ["first", "last"])
        self.assertEqual(converted, source)
        converted["first"][1]["value"] = "changed"
        source["first"][0] = 9
        self.assertEqual(doc["first"].to_list(), [1, {"value": "ok"}])
        self.assertEqual(doc["first"].get_comment(), ["retained only in JSONC"])
        restored = libjsonc.Jsonc.from_dict(converted)
        self.assertEqual(restored["first"].get_comment(), [])
        array = libjsonc.Jsonc.from_list([{"a": 1.25}, None])
        self.assertEqual(array.to_list(), [{"a": 1.25}, None])
        self.assertIsInstance(array.to_list()[0]["a"], float)

    def test_comment_default_positions(self):
        doc = libjsonc.Jsonc({"key": 1})
        node = doc["key"]
        node.set_comment(["value after"])
        doc.set_key_comment("key", ["key before"])
        self.assertEqual(node.get_comment(), ["value after"])
        self.assertEqual(node.get_comment(position="before"), [])
        self.assertEqual(doc.get_key_comment("key"), ["key before"])
        self.assertEqual(doc.get_key_comment("key", position="after"), [])
        restored = libjsonc.loads(doc.dumps())
        self.assertEqual(restored["key"].get_comment(), ["value after"])
        self.assertEqual(restored.get_key_comment("key"), ["key before"])

    def test_create_and_decimal_input(self):
        self.assertIsInstance(libjsonc.create(), libjsonc.Jsonc)
        self.assertFalse(hasattr(libjsonc, "BasicJsonc"))
        self.assertEqual(repr(libjsonc.create(1)), "Jsonc(1)")
        self.assertIsNone(libjsonc.create().value)
        self.assertEqual(libjsonc.create("text").value, "text")
        for text in (
            "1",
            "-0",
            "1.25",
            "0.12345678901234567890123456789",
            "1E+400",
            "1E-400",
        ):
            with self.subTest(text=text):
                number = Decimal(text)
                doc = libjsonc.create({"value": [number]})
                self.assertEqual(Decimal(str(doc["value"][0].value)), number)
                restored = libjsonc.loads(doc.dumps())
                self.assertEqual(Decimal(str(restored["value"][0].value)), number)
                self.assertEqual(Decimal(str(libjsonc.Jsonc(number).value)), number)
        doc = libjsonc.create([None])
        doc[0] = Decimal("1E+400")
        self.assertEqual(doc[0].value, Decimal("1E+400"))
        doc[0] = Decimal("1E-400")
        doc.append(Decimal("0.123456789012345678901"))
        self.assertEqual(
            doc.to_list(), [Decimal("1E-400"), Decimal("0.123456789012345678901")]
        )
        for text in ("NaN", "sNaN", "Infinity", "-Infinity"):
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(ValueError, "non-finite"),
            ):
                libjsonc.create(Decimal(text))

    def test_python_floats_remain_floats(self):
        for number in (0.1, -0.0, 1.2345678901234567, 5e-324, 1.7976931348623157e308):
            with self.subTest(number=number):
                value = libjsonc.create(number).value
                self.assertIs(type(value), float)
                self.assertEqual(value, number)
                self.assertEqual(math.copysign(1, value), math.copysign(1, number))

    def test_automatic_float_or_decimal_conversion(self):
        cases = (
            ("0.1", float),
            ("1.25", float),
            ("1.7976931348623157e308", float),
            ("5e-324", float),
            ("0.12345678901234567890123456789", Decimal),
            ("1e400", Decimal),
            ("1e10000", Decimal),
            ("1e-400", Decimal),
            ("1.7976931348623159e308", Decimal),
        )
        for text, expected_type in cases:
            with self.subTest(text=text):
                doc = libjsonc.loads('{"value": [' + text + "]}")
                for value in (
                    doc["value"][0].value,
                    doc.value["value"][0],
                    doc.to_dict()["value"][0],
                    doc["value"].to_list()[0],
                ):
                    self.assertIs(type(value), expected_type)
                    self.assertEqual(Decimal(str(value)), Decimal(text))
                restored = libjsonc.loads(doc.dumps())
                self.assertEqual(
                    Decimal(str(restored["value"][0].value)), Decimal(text)
                )
        self.assertFalse(hasattr(libjsonc.Jsonc, "to_python"))

    def test_decimal_exponent_limit_does_not_silently_return_nan(self):
        doc = libjsonc.loads("1e1000000000000000000")
        for trap in (True, False):
            with self.subTest(trap=trap), localcontext() as context:
                context.traps[InvalidOperation] = trap
                with self.assertRaisesRegex(
                    OverflowError, "exponent exceeds Decimal limits"
                ):
                    _ = doc.value
                self.assertFalse(context.flags[InvalidOperation])
        self.assertEqual(doc.dumps(), "1e1000000000000000000")

    def test_container_conversion_rejects_wrong_types(self):
        with self.assertRaises(TypeError):
            libjsonc.Jsonc.from_dict([])
        with self.assertRaises(TypeError):
            libjsonc.Jsonc.from_list({})
        with self.assertRaises(TypeError):
            libjsonc.Jsonc([]).to_dict()
        with self.assertRaises(TypeError):
            libjsonc.Jsonc({}).to_list()
        with self.assertRaises(ValueError):
            cycle = {}
            cycle["self"] = cycle
            libjsonc.Jsonc.from_dict(cycle)

    def test_exceptions_and_compiled_public_api(self):
        self.assertFalse(hasattr(libjsonc, "parse"))
        self.assertEqual(libjsonc.Jsonc.__module__, "libjsonc._native")
        for error, base in (
            (libjsonc.ParseError, ValueError),
            (libjsonc.SerializationError, ValueError),
            (libjsonc.JsoncTypeError, TypeError),
            (libjsonc.JsoncKeyError, KeyError),
            (libjsonc.JsoncIndexError, IndexError),
        ):
            self.assertTrue(issubclass(error, base))
            self.assertEqual(error.__module__, "libjsonc")
        with self.assertRaisesRegex(libjsonc.ParseError, "trailing comma"):
            libjsonc.loads("[1,]")
        with self.assertRaises(libjsonc.ParseError) as caught:
            libjsonc.loads('{\n "a": [1,]\n}')
        self.assertIn("line 2, column 10 (byte offset 11)", str(caught.exception))
        self.assertIn("trailing comma", str(caught.exception))
        doc = libjsonc.Jsonc({"x": 1})
        child = doc["x"]
        doc["y"] = 2
        self.assertEqual(child.value, 1)

    def test_exception_traceback_uses_public_module(self):
        try:
            libjsonc.loads("[1,]")
        except libjsonc.ParseError as error:
            formatted = "".join(traceback.format_exception(error))
        else:
            self.fail("invalid JSONC did not raise ParseError")
        self.assertIn("libjsonc.ParseError:", formatted)
        self.assertNotIn("libjsonc._native.ParseError", formatted)

    def test_index_and_recursive_container_edge_cases(self):
        doc = libjsonc.Jsonc([0, (1, 2)])
        self.assertEqual(doc[1].to_list(), [1, 2])
        for index in (10**100, -(10**100)):
            with self.subTest(index=index), self.assertRaises(IndexError):
                _ = doc[index]
        with self.assertRaises(TypeError):
            _ = doc[True]
        shared = [1]
        self.assertEqual(
            libjsonc.Jsonc.from_list([shared, shared]).to_list(), [[1], [1]]
        )


if __name__ == "__main__":
    unittest.main()
