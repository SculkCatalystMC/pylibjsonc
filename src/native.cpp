// SPDX-License-Identifier: MPL-2.0
#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/vector.h>
#include <sculk/jsonc/jsonc.hpp>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <format>
#include <map>
#include <memory>
#include <new>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace nb = nanobind;
using namespace nb::literals;
using Json       = sculk::jsonc::ordered_jsonc;
namespace detail = sculk::jsonc::detail;

namespace {

std::string python_type_name(nb::handle value) { return nb::cast<std::string>(nb::type_name(value.type())); }

std::string python_string_repr(std::string_view value) {
    return nb::cast<std::string>(nb::module_::import_("builtins").attr("repr")(nb::cast(value)));
}

nb::builtin_exception expected_json_type(const char* operation, const char* expected, const Json& value) {
    return nb::type_error(std::format("{}: expected {}, got {}", operation, expected, value.type_name()).c_str());
}

class ActiveContainer {
public:
    ActiveContainer(std::vector<nb::object>& active, nb::handle value, std::size_t depth) : active_(active) {
        if (std::ranges::any_of(active_, [value](const nb::object& item) { return item.is(value); })) {
            throw nb::value_error(
                std::format("circular Python container: {} at nesting depth {} is already being converted", python_type_name(value), depth).c_str()
            );
        }
        active_.push_back(nb::borrow<nb::object>(value));
    }
    ~ActiveContainer() { active_.pop_back(); }

private:
    std::vector<nb::object>& active_;
};

using Key = std::variant<std::string, std::size_t>;

struct Tree {
    std::size_t version = 0;
};

struct Node : std::enable_shared_from_this<Node> {
    std::shared_ptr<Tree>              tree;
    std::shared_ptr<Node>              parent;
    Key                                key;
    std::unique_ptr<Json>              owned;
    std::map<Key, std::weak_ptr<Node>> children;
    mutable Json*                      cached         = nullptr;
    mutable std::size_t                cached_version = 0;

    explicit Node(Json value) : tree(std::make_shared<Tree>()), owned(std::make_unique<Json>(std::move(value))) {}
    Node(std::shared_ptr<Node> owner, Key index) : tree(owner->tree), parent(std::move(owner)), key(std::move(index)) {}
    ~Node() {
        if (parent) {
            auto it = parent->children.find(key);
            if (it != parent->children.end() && it->second.expired()) { parent->children.erase(it); }
        }
    }

    Json& get() const {
        if (!parent) { return *owned; }
        if (cached == nullptr || cached_version != tree->version) {
            Json& container = parent->get();
            if (const auto* name = std::get_if<std::string>(&key)) {
                cached = &container.at(*name);
            } else {
                cached = &container.at(std::get<std::size_t>(key));
            }
            cached_version = tree->version;
        }
        return *cached;
    }

    std::size_t depth() const { return parent ? parent->depth() + 1 : 0; }

    std::shared_ptr<Node> child(Key index) {
        auto it = children.find(index);
        if (it != children.end()) {
            if (auto existing = it->second.lock()) { return existing; }
            children.erase(it);
        }
        auto result = std::make_shared<Node>(shared_from_this(), std::move(index));
        children.emplace(result->key, result);
        return result;
    }

    using Detached = std::vector<std::pair<std::shared_ptr<Node>, std::unique_ptr<Json>>>;

    void prepare_child(const Key& index, Detached& detached) {
        auto it = children.find(index);
        if (it != children.end()) {
            if (auto node = it->second.lock()) { detached.emplace_back(node, std::make_unique<Json>(node->get())); }
        }
    }

    void prepare_children(Detached& detached) {
        for (auto& [index, weak] : children) {
            (void)index;
            if (auto node = weak.lock()) { detached.emplace_back(node, std::make_unique<Json>(node->get())); }
        }
    }

    static void detach_one(const std::shared_ptr<Node>& node, std::unique_ptr<Json> value) {
        node->parent->children.erase(node->key);
        node->owned = std::move(value);
        node->parent.reset();
        node->cached = nullptr;
    }

    static void detach(Detached& detached) {
        for (auto& [node, value] : detached) { detach_one(node, std::move(value)); }
    }

    void erased_index(std::size_t erased) {
        for (auto it = children.begin(); it != children.end();) {
            const auto* index = std::get_if<std::size_t>(&it->first);
            if (!index || *index <= erased) {
                ++it;
                continue;
            }
            const auto new_index = *index - 1;
            auto       entry     = children.extract(it++);
            entry.key()          = new_index;
            if (auto node = entry.mapped().lock()) { node->key = new_index; }
            children.insert(std::move(entry));
        }
    }

    void changed() const { ++tree->version; }

    void erase(const Key& index) {
        Detached backups;
        prepare_children(backups);
        changed();
        Json& container = get();
        try {
            if (const auto* name = std::get_if<std::string>(&index)) {
                container.erase(*name);
            } else {
                container.erase(std::get<std::size_t>(index));
            }
        } catch (...) {
            detach(backups);
            container.clear();
            throw;
        }
        for (auto& [node, value] : backups) {
            if (node->key == index) { detach_one(node, std::move(value)); }
        }
        if (const auto* position = std::get_if<std::size_t>(&index)) { erased_index(*position); }
    }
};

struct Handle {
    std::shared_ptr<Node> node;
    explicit Handle(Json value) : node(std::make_shared<Node>(std::move(value))) {}
    explicit Handle(std::shared_ptr<Node> value) : node(std::move(value)) {}
    [[nodiscard]] Json& get() const { return node->get(); }
};

// Python callbacks and overlapping merge operands must not invalidate a read.
Json snapshot(const Handle& handle) { return handle.get(); }

struct ArrayIterator {
    Handle      array;
    std::size_t index     = 0;
    bool        exhausted = false;
};

void check_depth(const Json& value, std::size_t depth) {
    const auto                                       limit = sculk::jsonc::get_max_parse_depth();
    std::vector<std::pair<const Json*, std::size_t>> pending{
        {&value, depth}
    };
    while (!pending.empty()) {
        const auto [node, level] = pending.back();
        pending.pop_back();
        if (level > limit || (level == limit && node->is_structured())) {
            throw nb::value_error(std::format("maximum nesting depth exceeded: limit {}", limit).c_str());
        }
        if (node->is_object()) {
            for (const auto& [key, child] : node->items()) {
                (void)key;
                pending.emplace_back(&child, level + 1);
            }
        } else if (node->is_array()) {
            for (const auto& child : *node) { pending.emplace_back(&child, level + 1); }
        }
    }
}

Json from_python(nb::handle value, std::vector<nb::object>& active, std::size_t depth) {
    const auto limit = sculk::jsonc::get_max_parse_depth();
    if (depth > limit) {
        throw nb::value_error(std::format("maximum nesting depth exceeded while converting Python value: depth {}, limit {}", depth, limit).c_str());
    }
    if (nb::isinstance<Handle>(value)) {
        const auto& source = nb::cast<const Handle&>(value).get();
        check_depth(source, depth);
        return source;
    }
    if (value.is_none()) { return {nullptr}; }
    if (nb::isinstance<nb::bool_>(value)) { return {nb::cast<bool>(value)}; }
    if (nb::isinstance<nb::int_>(value)) {
        const auto text   = nb::cast<std::string>(nb::str(value));
        auto       result = Json::from_any_int(text);
        if (!result) { throw nb::value_error("cannot convert Python integer to a JSONC integer"); }
        return std::move(*result);
    }
    if (nb::isinstance<nb::float_>(value)) {
        const auto number = nb::cast<double>(value);
        if (!std::isfinite(number)) {
            throw nb::value_error(std::format("cannot convert Python float {}: non-finite floats are not JSONC numbers", number).c_str());
        }
        const auto text   = nb::cast<std::string>(nb::str(nb::cast(number)));
        auto       result = Json::from_any_float(text, true);
        if (!result) { throw nb::value_error(std::format("cannot convert Python float to a JSONC number: {}", python_string_repr(text)).c_str()); }
        return std::move(*result);
    }
    if (nb::isinstance<nb::str>(value)) { return {nb::cast<std::string>(value)}; }
    if (nb::isinstance<nb::dict>(value)) {
        if (depth >= limit) {
            throw nb::value_error(
                std::format("maximum nesting depth exceeded while converting Python dict: depth {}, limit {}", depth + 1, limit).c_str()
            );
        }
        ActiveContainer guard(active, value, depth);
        Json            result = Json::object();
        for (auto [key, item] : nb::borrow<nb::dict>(value)) {
            if (!nb::isinstance<nb::str>(key)) {
                throw nb::type_error(std::format("cannot convert Python dict: object keys must be str, got {}", python_type_name(key)).c_str());
            }
            result[nb::cast<std::string>(key)] = from_python(item, active, depth + 1);
        }
        return result;
    }
    if (nb::isinstance<nb::list>(value) || nb::isinstance<nb::tuple>(value)) {
        if (depth >= limit) {
            throw nb::value_error(
                std::format(
                    "maximum nesting depth exceeded while converting Python {}: depth {}, limit {}",
                    python_type_name(value),
                    depth + 1,
                    limit
                )
                    .c_str()
            );
        }
        ActiveContainer guard(active, value, depth);
        Json            result = Json::array();
        for (nb::handle item : nb::borrow<nb::iterable>(value)) { result.push_back(from_python(item, active, depth + 1)); }
        return result;
    }
    if (nb::isinstance(value, nb::module_::import_("decimal").attr("Decimal"))) {
        if (!nb::cast<bool>(value.attr("is_finite")())) {
            throw nb::value_error("cannot convert Python Decimal: non-finite values are not JSONC numbers");
        }
        auto text = nb::cast<std::string>(nb::str(value));
        if (text.find_first_of(".eE") == std::string::npos) { text += ".0"; }
        auto number = detail::basic_high_precision_float::from_text(text);
        if (!number) { throw nb::value_error(std::format("cannot convert Python Decimal to a JSONC number: {}", python_string_repr(text)).c_str()); }
        return {*number};
    }
    throw nb::type_error(
        std::format(
            "cannot convert Python {} to JSONC: expected None, bool, int, float, Decimal, str, dict, list, tuple, or Jsonc",
            python_type_name(value)
        )
            .c_str()
    );
}

Json from_python(nb::handle value, std::size_t depth = 0) {
    std::vector<nb::object> active;
    return from_python(value, active, depth);
}

nb::object to_python(const Json& value) {
    if (value.is_null()) { return nb::none(); }
    if (value.is_boolean()) { return nb::cast(value.get<bool>()); }
    if (value.is_number_integer()) { return nb::module_::import_("builtins").attr("int")(nb::cast(value.get_any_int_string())); }
    if (value.is_number_float()) {
        const auto text   = value.get_any_float_string();
        nb::object number = nb::module_::import_("builtins").attr("float")(nb::cast(text));
        if (std::isfinite(nb::cast<double>(number)) && detail::same_decimal_value(text, nb::cast<std::string>(nb::str(number)))) { return number; }
        nb::module_ decimal = nb::module_::import_("decimal");
        nb::list    traps;
        traps.append(decimal.attr("InvalidOperation"));
        nb::object context = decimal.attr("Context")("traps"_a = traps);
        try {
            return decimal.attr("Decimal")(nb::cast(text), "context"_a = context);
        } catch (const nb::python_error& error) {
            if (!error.matches(decimal.attr("InvalidOperation"))) { throw; }
            throw std::overflow_error(
                std::format("cannot convert JSONC number to Decimal: exponent exceeds Decimal limits: {}", python_string_repr(text))
            );
        }
    }
    if (value.is_string()) { return nb::cast(value.get<std::string>()); }
    if (value.is_array()) {
        nb::list result;
        for (const auto& item : value) { result.append(to_python(item)); }
        return result;
    }
    if (value.is_object()) {
        nb::dict result;
        for (const auto& [key, item] : value.items()) { result[nb::cast(key)] = to_python(item); }
        return result;
    }
    throw std::logic_error(std::format("cannot convert JSONC value to Python: unsupported JSONC type id {}", static_cast<std::size_t>(value.type())));
}

std::size_t array_index(const Json& value, nb::handle key) {
    if (!nb::isinstance<nb::int_>(key) || nb::isinstance<nb::bool_>(key)) {
        throw nb::type_error(std::format("array index must be int (not bool), got {}", python_type_name(key)).c_str());
    }
    std::int64_t index;
    try {
        index = nb::cast<std::int64_t>(key);
    } catch (const nb::cast_error&) {
        throw nb::index_error(std::format("array index exceeds supported integer range for array of length {}", value.size()).c_str());
    }
    const auto size = value.size();
    if (index < 0) {
        const auto distance = static_cast<std::uint64_t>(-(index + 1)) + 1;
        if (distance > size) { throw nb::index_error(std::format("array index {} out of range for array of length {}", index, size).c_str()); }
        return size - static_cast<std::size_t>(distance);
    }
    const auto positive = static_cast<std::uint64_t>(index);
    if (positive >= size) { throw nb::index_error(std::format("array index {} out of range for array of length {}", index, size).c_str()); }
    return static_cast<std::size_t>(positive);
}

std::string object_key(nb::handle key) {
    if (!nb::isinstance<nb::str>(key)) { throw nb::type_error(std::format("object key must be str, got {}", python_type_name(key)).c_str()); }
    return nb::cast<std::string>(key);
}

bool before_position(std::string_view position) {
    if (position == "before") { return true; }
    if (position == "after") { return false; }
    throw nb::value_error(std::format("invalid comment position {}: expected 'before' or 'after'", python_string_repr(position)).c_str());
}

std::vector<std::string> checked_comments(nb::handle input) {
    if (nb::isinstance<nb::str>(input)) { throw nb::type_error("comments must be a sequence of strings, not a string"); }
    std::vector<std::string> result;
    std::size_t              index = 0;
    for (nb::handle item : nb::borrow<nb::iterable>(input)) {
        if (!nb::isinstance<nb::str>(item)) {
            throw nb::type_error(std::format("comment at index {} must be str, got {}", index, python_type_name(item)).c_str());
        }
        auto        text   = nb::cast<std::string>(item);
        const char* reason = nullptr;
        if (text.find('\0') != std::string::npos) { reason = "must not contain NUL"; }
        if (reason) { throw nb::value_error(std::format("comment at index {} {}", index, reason).c_str()); }
        std::string_view remaining(text);
        for (;;) {
            const auto pos = remaining.find_first_of("\r\n");
            result.emplace_back(remaining.substr(0, pos));
            if (pos == std::string_view::npos) { break; }
            const std::size_t separator_size = remaining[pos] == '\r' && pos + 1 < remaining.size() && remaining[pos + 1] == '\n' ? 2 : 1;
            remaining.remove_prefix(pos + separator_size);
        }
        ++index;
    }
    return result;
}

std::string dumps(
    const Json& value,
    int         indent,
    bool        ensure_ascii,
    bool        ignore_comments,
    bool        multi_line,
    bool        global_comments,
    bool        sort_keys,
    bool        sanitize_block_comments
) {
    if (sort_keys) {
        const sculk::jsonc::jsonc sorted(value);
        return sorted.dump(indent, ensure_ascii, ignore_comments, multi_line, global_comments, sanitize_block_comments);
    }
    return value.dump(indent, ensure_ascii, ignore_comments, multi_line, global_comments, sanitize_block_comments);
}

void prepare_merge(Node& node, const Json& patch, bool merge_list, Node::Detached& detached) {
    const Json& target = node.get();
    if (target.is_object() && patch.is_object()) {
        for (auto& [index, weak] : node.children) {
            const auto* name = std::get_if<std::string>(&index);
            if (!name || !patch.contains(*name)) { continue; }
            if (auto child = weak.lock()) {
                const Json& old_value = child->get();
                const Json& new_value = patch.at(*name);
                if (old_value.is_object() && new_value.is_object()) {
                    prepare_merge(*child, new_value, merge_list, detached);
                } else if (!(merge_list && old_value.is_array() && new_value.is_array())) {
                    detached.emplace_back(child, std::make_unique<Json>(old_value));
                }
            }
        }
    } else if (!(merge_list && target.is_array() && patch.is_array())) {
        node.prepare_children(detached);
    }
}

enum class MergeMode { patch, deep };

void merge(Handle& self, const Handle& other, MergeMode mode, bool merge_list = false) {
    const Json& source = other.get();
    Json        result = snapshot(self);
    if (mode == MergeMode::patch) {
        result.merge_patch(source);
    } else {
        result.deep_merge(source, merge_list);
    }
    check_depth(result, self.node->depth());
    Node::Detached detached;
    prepare_merge(*self.node, source, merge_list, detached);
    Node::detach(detached);
    self.node->changed();
    self.get() = std::move(result);
}

} // namespace

NB_MODULE(_native, m) {
    nb::module_ builtins = nb::module_::import_("builtins");

    nb::exception<sculk::jsonc::parse_error>(m, "ParseError", builtins.attr("ValueError")).attr("__module__")                 = "libjsonc";
    nb::exception<sculk::jsonc::serialization_error>(m, "SerializationError", builtins.attr("ValueError")).attr("__module__") = "libjsonc";
    nb::exception<sculk::jsonc::type_error>(m, "JsoncTypeError", builtins.attr("TypeError")).attr("__module__")               = "libjsonc";
    nb::exception<sculk::jsonc::key_error>(m, "JsoncKeyError", builtins.attr("KeyError")).attr("__module__")                  = "libjsonc";
    nb::exception<sculk::jsonc::out_of_range>(m, "JsoncIndexError", builtins.attr("IndexError")).attr("__module__")           = "libjsonc";

    nb::class_<ArrayIterator>(m, "_ArrayIterator")
        .def(
            "__iter__",
            [](ArrayIterator& self) -> ArrayIterator& { return self; },
            nb::rv_policy::reference_internal
        )
        .def("__next__", [](ArrayIterator& self) {
            if (self.exhausted) { throw nb::stop_iteration(); }
            Json& array = self.array.get();
            if (!array.is_array()) { throw expected_json_type("iteration", "array", array); }
            if (self.index >= array.size()) {
                self.exhausted = true;
                throw nb::stop_iteration();
            }
            return Handle(self.array.node->child(self.index++));
        });

    nb::class_<Handle>(m, "Jsonc")
        .def(
            "__init__",
            [](Handle* self, nb::handle value) { new (self) Handle(from_python(value)); },
            "value"_a = nb::none()
        )
        .def_static(
            "from_dict",
            [](nb::handle value) {
                if (!nb::isinstance<nb::dict>(value)) {
                    throw nb::type_error(std::format("from_dict: expected dict, got {}", python_type_name(value)).c_str());
                }
                return Handle(from_python(value));
            }
        )
        .def_static(
            "from_list",
            [](nb::handle value) {
                if (!nb::isinstance<nb::list>(value)) {
                    throw nb::type_error(std::format("from_list: expected list, got {}", python_type_name(value)).c_str());
                }
                return Handle(from_python(value));
            }
        )
        .def_prop_ro(
            "type",
            [](const Handle& handle) {
                const Json& value = handle.get();
                if (value.is_object()) { return "object"; }
                if (value.is_array()) { return "array"; }
                if (value.is_null()) { return "null"; }
                if (value.is_boolean()) { return "boolean"; }
                if (value.is_string()) { return "string"; }
                if (value.is_number_integer()) { return "integer"; }
                if (value.is_number_float()) { return "float"; }
                throw std::logic_error("unsupported JSONC type");
            }
        )
        .def_prop_rw(
            "value",
            [](const Handle& self) { return to_python(snapshot(self)); },
            [](Handle& self, nb::handle value) {
                Json replacement = from_python(value, self.node->depth());
                check_depth(replacement, self.node->depth());
                if (!nb::isinstance<Handle>(value)) {
                    replacement.set_before_comments(self.get().get_before_comments());
                    replacement.set_after_comments(self.get().get_after_comments());
                }
                Node::Detached detached;
                self.node->prepare_children(detached);
                Node::detach(detached);
                self.node->changed();
                self.get() = std::move(replacement);
            },
            nb::for_setter("value"_a.none())
        )
        .def(
            "to_dict",
            [](const Handle& handle) {
                Json value = snapshot(handle);
                if (!value.is_object()) { throw expected_json_type("to_dict", "object", value); }
                return to_python(value);
            }
        )
        .def(
            "to_list",
            [](const Handle& handle) {
                Json value = snapshot(handle);
                if (!value.is_array()) { throw expected_json_type("to_list", "array", value); }
                return to_python(value);
            }
        )
        .def(
            "__getitem__",
            [](const Handle& self, nb::handle key) -> Handle {
                if (self.get().is_object()) {
                    auto name = object_key(key);
                    if (!self.get().contains(name)) { throw nb::key_error(name.c_str()); }
                    return Handle(self.node->child(std::move(name)));
                }
                if (self.get().is_array()) { return Handle(self.node->child(array_index(self.get(), key))); }
                throw expected_json_type("indexing", "object or array", self.get());
            }
        )
        .def(
            "__setitem__",
            [](Handle& self, nb::handle key, nb::handle value) {
                if (self.get().is_object()) {
                    auto name        = object_key(key);
                    auto replacement = from_python(value, self.node->depth() + 1);
                    if (!self.get().is_object()) { throw expected_json_type("indexing", "object", self.get()); }
                    check_depth(replacement, self.node->depth() + 1);
                    if (!nb::isinstance<Handle>(value) && self.get().contains(name)) {
                        replacement.set_before_comments(self.get().at(name).get_before_comments());
                        replacement.set_after_comments(self.get().at(name).get_after_comments());
                    }
                    Node::Detached detached;
                    self.node->prepare_child(name, detached);
                    Node::detach(detached);
                    self.node->changed();
                    self.get()[name] = std::move(replacement);
                } else if (self.get().is_array()) {
                    auto replacement = from_python(value, self.node->depth() + 1);
                    if (!self.get().is_array()) { throw expected_json_type("indexing", "array", self.get()); }
                    check_depth(replacement, self.node->depth() + 1);
                    const auto index = array_index(self.get(), key);
                    if (!nb::isinstance<Handle>(value)) {
                        replacement.set_before_comments(self.get().at(index).get_before_comments());
                        replacement.set_after_comments(self.get().at(index).get_after_comments());
                    }
                    Node::Detached detached;
                    self.node->prepare_child(index, detached);
                    Node::detach(detached);
                    self.node->changed();
                    self.get().at(index) = std::move(replacement);
                } else {
                    throw expected_json_type("indexing", "object or array", self.get());
                }
            },
            nb::arg(),
            nb::arg().none()
        )
        .def(
            "__delitem__",
            [](Handle& self, nb::handle key) {
                if (self.get().is_object()) {
                    auto name = object_key(key);
                    if (!self.get().contains(name)) { throw nb::key_error(name.c_str()); }
                    self.node->erase(name);
                } else if (self.get().is_array()) {
                    const auto index = array_index(self.get(), key);
                    self.node->erase(index);
                } else {
                    throw expected_json_type("indexing", "object or array", self.get());
                }
            }
        )
        .def(
            "__len__",
            [](const Handle& handle) {
                const Json& self = handle.get();
                if (!self.is_structured()) { throw expected_json_type("len", "object or array", self); }
                return self.size();
            }
        )
        .def(
            "__iter__",
            [](const Handle& handle) -> nb::object {
                const Json& self = handle.get();
                if (self.is_object()) {
                    std::vector<std::string> keys;
                    keys.reserve(self.size());
                    for (const auto& [key, value] : self.items()) {
                        (void)value;
                        keys.push_back(key);
                    }
                    nb::list items;
                    for (const auto& key : keys) { items.append(nb::cast(key)); }
                    return nb::module_::import_("builtins").attr("iter")(items);
                } else if (self.is_array()) {
                    return nb::cast(ArrayIterator{handle});
                } else {
                    throw expected_json_type("iteration", "object or array", self);
                }
            }
        )
        .def("__str__", [](const Handle& self) { return nb::cast<std::string>(nb::str(to_python(snapshot(self)))); })
        .def(
            "__repr__",
            [](const Handle& self) {
                return "Jsonc(" + nb::cast<std::string>(nb::module_::import_("builtins").attr("repr")(to_python(snapshot(self)))) + ")";
            }
        )
        .def(
            "keys",
            [](const Handle& handle) {
                const Json& self = handle.get();
                if (!self.is_object()) { throw expected_json_type("keys", "object", self); }
                std::vector<std::string> keys;
                keys.reserve(self.size());
                for (const auto& [key, value] : self.items()) {
                    (void)value;
                    keys.push_back(key);
                }
                return keys;
            }
        )
        .def(
            "append",
            [](Handle& self, nb::handle value) {
                if (!self.get().is_array()) { throw expected_json_type("append", "array", self.get()); }
                auto replacement = from_python(value, self.node->depth() + 1);
                if (!self.get().is_array()) { throw expected_json_type("append", "array", self.get()); }
                check_depth(replacement, self.node->depth() + 1);
                self.node->changed();
                self.get().push_back(std::move(replacement));
            },
            "value"_a.none()
        )
        .def(
            "clear",
            [](Handle& self) {
                if (!self.get().is_structured()) { throw expected_json_type("clear", "object or array", self.get()); }
                Node::Detached detached;
                self.node->prepare_children(detached);
                Node::detach(detached);
                self.node->changed();
                self.get().clear();
            }
        )
        .def(
            "merge_patch",
            [](Handle& self, const Handle& patch) { merge(self, patch, MergeMode::patch); },
            "patch"_a
        )
        .def(
            "deep_merge",
            [](Handle& self, const Handle& other, bool merge_list) { merge(self, other, MergeMode::deep, merge_list); },
            "other"_a,
            nb::kw_only(),
            "merge_list"_a = false
        )
        .def(
            "merge_comments",
            [](Handle& self, const Handle& other) {
                if (self.node == other.node) { return; }
                Json source = snapshot(other);
                self.get().merge_comments(source);
            },
            "other"_a
        )
        .def(
            "__add__",
            [](const Handle& lhs, const Handle& rhs) {
                const Json& left  = lhs.get();
                const Json& right = rhs.get();
                if (!left.is_object()) { throw expected_json_type("add", "object", left); }
                if (!right.is_object()) { throw expected_json_type("add", "object", right); }
                Json result = left;
                for (const auto& [key, value] : right.items()) {
                    result[key] = value;
                    result.clear_key_before_comments(key);
                    result.clear_key_after_comments(key);
                    if (right.has_key_before_comments(key)) { result.set_key_before_comments(key, right.get_key_before_comments(key)); }
                    if (right.has_key_after_comments(key)) { result.set_key_after_comments(key, right.get_key_after_comments(key)); }
                }
                return Handle(std::move(result));
            },
            nb::is_operator()
        )
        .def(
            "get_comment",
            [](const Handle& handle, std::string_view position) {
                const Json& self = handle.get();
                return before_position(position) ? self.get_before_comments() : self.get_after_comments();
            },
            nb::kw_only(),
            "position"_a = "after"
        )
        .def(
            "set_comment",
            [](Handle& handle, nb::handle input, std::string_view position) {
                auto  comments = checked_comments(input);
                Json& self     = handle.get();
                if (before_position(position)) {
                    self.set_before_comments(comments);
                } else {
                    self.set_after_comments(comments);
                }
            },
            "comments"_a,
            nb::kw_only(),
            "position"_a = "after"
        )
        .def(
            "get_key_comment",
            [](const Handle& handle, std::string_view key, std::string_view position) {
                const Json& self = handle.get();
                if (!self.is_object()) { throw expected_json_type("get_key_comment", "object", self); }
                if (!self.contains(key)) { throw nb::key_error(std::string(key).c_str()); }
                if (before_position(position)) {
                    return self.has_key_before_comments(key) ? self.get_key_before_comments(key) : std::vector<std::string>{};
                }
                return self.has_key_after_comments(key) ? self.get_key_after_comments(key) : std::vector<std::string>{};
            },
            "key"_a,
            nb::kw_only(),
            "position"_a = "before"
        )
        .def(
            "set_key_comment",
            [](Handle& handle, std::string_view key, nb::handle input, std::string_view position) {
                std::string name(key);
                auto        comments = checked_comments(input);
                key                  = name;
                Json& self           = handle.get();
                if (!self.is_object()) { throw expected_json_type("set_key_comment", "object", self); }
                if (!self.contains(key)) { throw nb::key_error(std::string(key).c_str()); }
                if (before_position(position)) {
                    self.set_key_before_comments(key, comments);
                } else {
                    self.set_key_after_comments(key, comments);
                }
            },
            "key"_a,
            "comments"_a,
            nb::kw_only(),
            "position"_a = "before"
        )
        .def(
            "dumps",
            [](const Handle& self,
               int           indent,
               bool          ensure_ascii,
               bool          ignore_comments,
               bool          multi_line,
               bool          global_comments,
               bool          sort_keys,
               bool          sanitize_block_comments) {
                return dumps(self.get(), indent, ensure_ascii, ignore_comments, multi_line, global_comments, sort_keys, sanitize_block_comments);
            },
            nb::kw_only(),
            "indent"_a                     = 4,
            "ensure_ascii"_a               = false,
            "ignore_comments"_a            = false,
            "multi_line_comments_format"_a = true,
            "global_comments"_a            = true,
            "sort_keys"_a                  = false,
            "sanitize_block_comments"_a    = true
        )
        .def(
            "dump",
            [](const Handle& self,
               nb::handle    file,
               int           indent,
               bool          ensure_ascii,
               bool          ignore_comments,
               bool          multi_line,
               bool          global_comments,
               bool          sort_keys,
               bool          sanitize_block_comments) {
                nb::borrow<nb::object>(file).attr("write")(
                    dumps(self.get(), indent, ensure_ascii, ignore_comments, multi_line, global_comments, sort_keys, sanitize_block_comments)
                );
            },
            "file"_a,
            nb::kw_only(),
            "indent"_a                     = 4,
            "ensure_ascii"_a               = false,
            "ignore_comments"_a            = false,
            "multi_line_comments_format"_a = true,
            "global_comments"_a            = true,
            "sort_keys"_a                  = false,
            "sanitize_block_comments"_a    = true
        );

    m.def("create", [](nb::handle value) { return Handle(from_python(value)); }, "value"_a = nb::none());
    m.def(
        "dumps",
        [](const Handle& data,
           int           indent,
           bool          ensure_ascii,
           bool          ignore_comments,
           bool          multi_line,
           bool          global_comments,
           bool          sort_keys,
           bool          sanitize_block_comments) {
            return dumps(data.get(), indent, ensure_ascii, ignore_comments, multi_line, global_comments, sort_keys, sanitize_block_comments);
        },
        "data"_a,
        nb::kw_only(),
        "indent"_a                     = 4,
        "ensure_ascii"_a               = false,
        "ignore_comments"_a            = false,
        "multi_line_comments_format"_a = true,
        "global_comments"_a            = true,
        "sort_keys"_a                  = false,
        "sanitize_block_comments"_a    = true
    );
    m.def(
        "dump",
        [](const Handle& data,
           nb::handle    file,
           int           indent,
           bool          ensure_ascii,
           bool          ignore_comments,
           bool          multi_line,
           bool          global_comments,
           bool          sort_keys,
           bool          sanitize_block_comments) {
            nb::borrow<nb::object>(file).attr("write")(
                dumps(data.get(), indent, ensure_ascii, ignore_comments, multi_line, global_comments, sort_keys, sanitize_block_comments)
            );
        },
        "data"_a,
        "file"_a,
        nb::kw_only(),
        "indent"_a                     = 4,
        "ensure_ascii"_a               = false,
        "ignore_comments"_a            = false,
        "multi_line_comments_format"_a = true,
        "global_comments"_a            = true,
        "sort_keys"_a                  = false,
        "sanitize_block_comments"_a    = true
    );
    m.def("get_max_parse_depth", &sculk::jsonc::get_max_parse_depth);
    m.def("set_max_parse_depth", &sculk::jsonc::set_max_parse_depth, "depth"_a);
    m.def(
        "loads",
        [](std::string_view text, bool trailing, bool precision) { return Handle(Json::parse_full(text, trailing, false, precision)); },
        "text"_a,
        nb::kw_only(),
        "allow_trailing_comma"_a = false,
        "float_keep_precision"_a = true
    );
    m.def(
        "load",
        [](nb::handle file, bool trailing, bool precision) {
            return Handle(Json::parse_full(nb::cast<std::string>(nb::borrow<nb::object>(file).attr("read")()), trailing, false, precision));
        },
        "file"_a,
        nb::kw_only(),
        "allow_trailing_comma"_a = false,
        "float_keep_precision"_a = true
    );
}
