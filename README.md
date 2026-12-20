# aurorune-plugins

Aurorune Tide（ATide）的插件市场：插件源码、构建产物与市场索引。

ATide 从本仓库读取两样东西，都在 `main` 分支上：

| 用途 | 地址 |
|---|---|
| 市场索引 | `https://raw.githubusercontent.com/ChiaquanLin/aurorune-plugins/main/market.json` |
| 插件包 | GitHub Release 资产 `plugin-<id>-<version>.tar.gz` |

插件包只包含 `plugin.json` 与说明文件，**不含可执行文件**。ATide 解压后不运行其中任何内容：
远端命令仍由 ATide 引擎里的驱动按插件 id 生成，清单只能声明自己有哪些操作和文案。

## 目录

```text
market.json                 市场索引（由 tools/build_market.py 生成，不要手改）
plugins/<id>/plugin.json    插件清单
plugins/<id>/README.md      插件说明
tools/build_market.py       校验清单、打包、生成索引
.github/workflows/          校验与发布
```

## 插件清单

字段与校验规则以 ATide 的 `crates/engine/src/plugins.rs` 为准，本仓库的
`tools/build_market.py` 复刻同一套规则并在 CI 里执行：

- `schema_version` 必须是 `1`。
- `id` 为 1–64 个字符，只含小写字母、数字、`-`、`_`、`.`，且不含 `..`；目录名必须等于 `id`。
- `name`、`driver` 非空；操作 `id` 唯一。
- 内置插件 id（当前为 `docker`）不能被市场条目占用：内置插件由 ATide 自带，不经过市场。

## 构建与发布

本地只校验、不发布：

```sh
python tools/build_market.py --check
```

生成索引与插件包（输出到 `dist/`；`base_url` 决定索引里的下载地址）：

```sh
python tools/build_market.py --out dist \
  --base-url https://github.com/ChiaquanLin/aurorune-plugins/releases/download
```

打 `plugin-<id>-<version>` 标签推送后，`release` 工作流会重新校验、打包并建 Release。
`main` 分支上的 `validate` 工作流只校验，并把生成的 `market.json` 作为构建产物供比对。
`market.json` 也随 `release` 提交回 `main`，ATide 的默认索引地址固定指向它。

## 当前条目

| id | 版本 | 状态 |
|---|---|---|
| `agent-switch` | 0.1.0 | 只有清单与说明；具体操作待 ATide 的 Agent Switch 驱动验证 CLI 协议后再声明 |

## 版本与信任

- `version` 由插件作者维护，索引原样转述。ATide 不自动升级，用户在插件中心手动选择。
- 索引里的 `sha256` 是插件包字节的 SHA-256（小写十六进制）。ATide 下载后先校验再解压。
- 校验通过只说明「包与索引一致」。ATide 装完后插件仍是"未授权"，用户需要按清单内容再授权一次。

## 许可证

MIT OR Apache-2.0。
