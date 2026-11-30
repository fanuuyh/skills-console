# 变更记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [1.0.0] - 2026-12-01

首个公开版本。

### 新增

- 汇总 OpenBot、Codex、DSH、WorkBuddy、千问的本机技能，同名技能合并显示，可按来源分别开关注入。
- 递归识别 `SKILL.md` 与 DSH 支持的独立 Markdown 技能；文件夹导入按组显示，可批量安装给 agent。
- 关键词、拼音全拼、拼音首字母搜索；1–2 个用途分类自动标注，可手动改判并持久保存。
- 分类、关键词、注入状态组合筛选；对当前筛选结果一键开启或关闭，分批提交，逐条报告失败原因。
- 四种注入实现：文件改名、WorkBuddy `skillOverrides`、千问 `enabled` 字段、OpenBot 原生安装校验。
- 新建技能骨架；移除时移到项目 `.trash/`，可手动找回。
- `--port`、`--no-browser`、`--version` 与 `SKILLS_CONSOLE_*` 环境变量。
- 写接口统一校验 `Host`、`Origin` 和 JSON Content-Type。

[1.0.0]: https://github.com/fanuuyh/skills-console/releases/tag/v1.0.0
