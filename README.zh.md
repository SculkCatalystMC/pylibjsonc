# libjsonc

面向 Python 3.12+ 的有序 JSONC 绑定库。

`libjsonc` 可以解析包含行注释、块注释以及可选尾随逗号的 JSON。对象成员会
保留插入顺序，并且可以在写回 JSONC 前直接修改值和注释。

## 为什么选择 libjsonc？

`libjsonc` 的设计目标是提供完整的 JSON with comments 工作流：不仅解析数据，
还支持对注释的读取、编辑和序列化。JSON 库有很多，但许多库要么不接受注释，
要么仅在解析时忽略并丢弃注释。本库将注释视为一等公民，而不是可以丢弃的附属文本。

你可以读取、添加、替换、删除和合并值注释与对象键注释，并分别操作它们之前或之后的
注释。序列化默认保留注释，让配置修改不仅保留数据，也保留解释数据的说明。
本库保留的是注释内容及其关联位置，不保证逐字还原原始空白或注释分隔符。

[English](README.md)

## 安装

```bash
python -m pip install libjsonc
```

## 快速开始

```python
import libjsonc

text = """
{
    // 服务配置
    "host": "localhost",
    "port": 8080,
    "features": ["logging"]
}
"""

doc = libjsonc.loads(text)

# 子节点是活动句柄，对它的修改会同步到原文档。
doc["port"] = 9090
doc["features"].append("metrics")

# 添加或替换注释。
doc["port"].set_comment(["对外监听端口"], position="before")
doc.set_key_comment("host", ["绑定地址"], position="before")

print(doc.dumps(indent=2))
```

从文件读取并写回：

```python
with open("config.jsonc", encoding="utf-8") as source:
    doc = libjsonc.load(source)

with open("config.jsonc", "w", encoding="utf-8") as destination:
    doc.dump(destination, indent=2)
```

## 操作文档

`Jsonc` 的大部分用法与 Python 字典和列表相同：

```python
doc = libjsonc.create({"server": {"host": "localhost"}, "ports": [80, 443]})

host = doc["server"]["host"]   # 活动 Jsonc 节点
host.value = "127.0.0.1"

doc["server"]["tls"] = True
doc["ports"][-1] = 8443
del doc["ports"][0]

print(doc.keys())              # ["server", "ports"]
print(doc["ports"].to_list())  # [8443]
print(doc.to_dict())           # 独立的 Python 容器
```

需要注意：

- 对象会保留键的插入顺序。
- 数组索引支持负数。
- 读取子节点会得到活动的 `Jsonc` 节点。
- `.value`、`to_dict()` 和 `to_list()` 返回不含注释的独立 Python 值。
- 添加数组元素时使用 `append()`；赋值只替换已有索引。

## 解析与序列化

```python
doc = libjsonc.loads(
    '{"enabled": true,}',       # 尾随逗号需要显式启用。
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

`dump`/`dumps` 默认保留注释，但不保证完全保留原始空白和注释分隔符。
设置 `indent=-1` 可输出紧凑格式。

## 注释

值注释和对象键注释分开存储：

```python
node = doc["enabled"]
node.set_comment(["值说明"], position="after")
node.get_comment(position="after")

doc.set_key_comment("enabled", ["键说明"], position="before")
doc.get_key_comment("enabled", position="before")
```

`comments` 必须是字符串序列，不能直接传一个字符串。传入空序列可清除
注释。

## 常见合并操作

```python
doc.merge_patch(libjsonc.Jsonc({"debug": True, "old": None}))
doc.deep_merge(libjsonc.Jsonc({"ports": [9000]}), merge_list=True)
doc.merge_comments(other_doc)
```

- `merge_patch()` 实现 RFC 7396；对象中的 `null` 会删除对应键。
- `deep_merge()` 递归合并，并将 `null` 保留为普通值。
- `merge_comments()` 只复制注释，不改变值。

## 异常

绑定库提供 `ParseError`、`SerializationError`、`JsoncTypeError`、
`JsoncKeyError` 和 `JsoncIndexError`。解析错误包含行号、字节列号和
字节偏移量。

## 从源码构建

需要 Python 3.12+、支持 C++23 的编译器、CMake、Git 和网络连接。

```bash
python -m pip install .
```

构建时会下载上游
[libjsonc](https://github.com/SculkCatalystMC/libjsonc) C++ 库。Wheel 与
平台和架构绑定。完整类型 API 以及参数细节见 `libjsonc.__init__.pyi`。

## Wheel CI

GitHub Actions 构建并测试 CPython 3.12 `abi3` wheel，平台包括 Windows x64 和 ARM64、
macOS Intel 和 Apple Silicon，以及 Linux x86_64 和 aarch64
（manylinux 2.28、musllinux 1.2）。
macOS wheel 的最低系统版本为 13.4。构建结果通过工作流工件下载。

CI 还会构建并检查源码包（`.tar.gz`），从解压后的源码构建并测试全部 wheel，
发布时一起上传并附带来源证明。
源码安装仍需要上述工具链及网络连接。

发布时，更新 `pyproject.toml` 中的版本，并将 `CHANGELOG.md` 中未发布的内容
移至对应的 `## [版本号]` 章节，然后推送匹配的标签（例如 `v1.0.0`）。wheel 构建通过后，
`release.yml` 会用对应章节自动创建 GitHub Release；非预发布版本在检查完整
wheel 集合后还会上传 PyPI。需为 `release.yml` 工作流和 GitHub `pypi` 环境
配置 PyPI trusted publisher。CI 不运行 lint。

## 许可证

[Mozilla Public License 2.0](LICENSE)
