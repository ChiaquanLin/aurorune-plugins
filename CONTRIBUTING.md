# 贡献插件

1. 在 `plugins/<id>/` 下放 `plugin.json` 与 `README.md`；目录名必须等于清单的 `id`。
2. 运行 `python tools/build_market.py --check`，通过后提交 PR。
3. 清单里的 `version` 变化后，由维护者打 `plugin-<id>-<version>` 标签发布。

清单只能声明 ATide 引擎驱动已实现的操作；未验证的 CLI 能力不要写进 `operations`。
