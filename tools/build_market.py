#!/usr/bin/env python3
"""校验插件清单、打包插件包、生成市场索引。

用法：

    python tools/build_market.py --check
    python tools/build_market.py --out dist --base-url https://example/download

`--check` 只校验（CI 的 validate 工作流用）；带 `--out` 时同时写出：

    <out>/plugin-<id>-<version>.tar.gz   插件包，扁平结构（plugin.json 在根）
    <out>/market.json                    市场索引

打包是确定性的：条目按名字排序、时间戳与属主固定、gzip 头不写时间与文件名。
同样的输入总是得到同样的字节，`sha256` 才能跨机器复现。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
from pathlib import Path

SCHEMA_VERSION = 1
INDEX_FILE = "market.json"
PLUGINS_DIR = "plugins"
MANIFEST_FILE = "plugin.json"
# 与 crates/engine/src/plugins.rs 的 BUILTIN 保持一致；内置插件由 ATide 自带，不经过市场。
BUILTIN_IDS = ("docker",)
# 打进插件包的文件/目录；其余内容留在仓库里但不随包发布。
PACKAGED = ("plugin.json", "README.md", "docs")

ID_PATTERN = re.compile(r"^[a-z0-9._-]{1,64}$")


class Rejected(Exception):
    """一条清单不合法。消息直接给用户看。"""


def validate_id(value: str, what: str) -> str:
    if not isinstance(value, str):
        raise Rejected(f"{what} 不是字符串")
    if not ID_PATTERN.match(value):
        raise Rejected(f"{what} 只能包含小写字母、数字、`-`、`_`、`.`，长度 1–64：{value!r}")
    if ".." in value:
        raise Rejected(f"{what} 不能包含 `..`：{value}")
    return value


def load_manifest(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise Rejected(f"无法读取 {MANIFEST_FILE}：{e}") from e
    try:
        manifest = json.loads(text)
    except json.JSONDecodeError as e:
        raise Rejected(f"{MANIFEST_FILE} 不是合法 JSON：{e}") from e
    if not isinstance(manifest, dict):
        raise Rejected(f"{MANIFEST_FILE} 顶层必须是对象")

    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise Rejected(
            f"不支持的清单版本 {manifest.get('schema_version')!r}（只接受 {SCHEMA_VERSION}）"
        )
    validate_id(manifest.get("id", ""), "id")
    if not str(manifest.get("name", "")).strip():
        raise Rejected("插件缺少 `name`")
    if not str(manifest.get("driver", "")).strip():
        raise Rejected("插件缺少 `driver`")
    if not str(manifest.get("version", "")).strip():
        raise Rejected("插件缺少 `version`")
    if manifest.get("kind") not in ("command", "integration"):
        raise Rejected(f"未知的 `kind`：{manifest.get('kind')!r}")

    operations = manifest.get("operations", [])
    if not isinstance(operations, list):
        raise Rejected("`operations` 必须是数组")
    seen: set[str] = set()
    for op in operations:
        if not isinstance(op, dict):
            raise Rejected("`operations` 的每一项必须是对象")
        op_id = validate_id(op.get("id", ""), "操作 id")
        if op.get("kind") not in ("read", "mutate"):
            raise Rejected(f"操作 {op_id} 的 `kind` 必须是 read 或 mutate")
        if op_id in seen:
            raise Rejected(f"操作 id 重复：{op_id}")
        seen.add(op_id)
    return manifest


def collect(root: Path) -> list[dict]:
    """扫描 plugins/，返回通过校验的 (目录, 清单) 列表；任何一条坏掉都整体失败。"""
    plugins_dir = root / PLUGINS_DIR
    if not plugins_dir.is_dir():
        raise Rejected(f"缺少 {PLUGINS_DIR}/ 目录")

    found: list[dict] = []
    errors: list[str] = []
    for path in sorted(p for p in plugins_dir.iterdir() if p.is_dir()):
        name = path.name
        try:
            manifest = load_manifest(path / MANIFEST_FILE)
        except Rejected as e:
            errors.append(f"{name}: {e}")
            continue
        if manifest["id"] != name:
            errors.append(f"{name}: 目录名与清单 id 不一致：{manifest['id']}")
            continue
        if manifest["id"] in BUILTIN_IDS:
            errors.append(f"{name}: 与内置插件同 id，不能发布")
            continue
        found.append({"dir": path, "manifest": manifest})
    if errors:
        raise Rejected("清单校验失败：\n  " + "\n  ".join(errors))

    ids = [entry["manifest"]["id"] for entry in found]
    if len(set(ids)) != len(ids):
        raise Rejected(f"插件 id 重复：{ids}")
    return found


def package(entry: dict) -> bytes:
    """把一个插件目录打成确定性的 tar.gz，返回字节。"""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        names: list[str] = []
        for item in PACKAGED:
            path = entry["dir"] / item
            if path.is_dir():
                names.extend(
                    str(p.relative_to(entry["dir"])).replace("\\", "/")
                    for p in sorted(path.rglob("*"))
                    if p.is_file()
                )
            elif path.is_file():
                names.append(item)
        for name in sorted(names):
            source = entry["dir"] / name
            info = tarfile.TarInfo(name)
            info.size = source.stat().st_size
            info.mtime = 0
            info.mode = 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.type = tarfile.REGTYPE
            with source.open("rb") as handle:
                tar.addfile(info, handle)

    compressed = io.BytesIO()
    # mtime=0 且不写文件名：gzip 头不能带时间，否则字节不可复现。
    with gzip.GzipFile(fileobj=compressed, mode="wb", mtime=0) as gz:
        gz.write(raw.getvalue())
    return compressed.getvalue()


def build(root: Path, out: Path, base_url: str) -> dict:
    entries = collect(root)
    out.mkdir(parents=True, exist_ok=True)

    index: list[dict] = []
    for entry in entries:
        manifest = entry["manifest"]
        tag = f"plugin-{manifest['id']}-{manifest['version']}"
        archive_name = f"{tag}.tar.gz"
        data = package(entry)
        (out / archive_name).write_bytes(data)
        index.append(
            {
                "id": manifest["id"],
                "version": manifest["version"],
                "name": manifest["name"],
                "description": manifest.get("description", ""),
                "category": manifest.get("category", ""),
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                # GitHub Release 资产的地址：<base>/<tag>/<文件名>。
                "archive_url": f"{base_url.rstrip('/')}/{tag}/{archive_name}",
            }
        )

    document = {"schema_version": SCHEMA_VERSION, "plugins": index}
    (out / INDEX_FILE).write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return document


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    parser.add_argument("--check", action="store_true", help="只校验清单")
    parser.add_argument("--out", help="输出目录；给出时同时生成插件包与市场索引")
    parser.add_argument(
        "--base-url", default="", help="插件包的下载前缀，与文件名拼成 archive_url"
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        if args.out:
            if not args.base_url:
                parser.error("--out 需要同时给出 --base-url")
            document = build(root, Path(args.out), args.base_url)
            for plugin in document["plugins"]:
                print(
                    f"{plugin['id']} {plugin['version']} "
                    f"{plugin['size']} 字节 {plugin['sha256'][:12]}…"
                )
            return 0

        entries = collect(root)
        for entry in entries:
            manifest = entry["manifest"]
            print(f"ok  {manifest['id']} {manifest['version']}")
        return 0
    except Rejected as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
