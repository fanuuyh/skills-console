# 贡献指南

谢谢愿意帮忙。这个项目很小，几条约定能让改动都好合并。

## 先开 Issue

- 修 bug、改行为、加新工具支持，先开 Issue 说清楚场景和期望，避免白写。
- 小改动（错别字、文案、明显的小修复）可以直接提 PR。

## 开发环境

- Python 3.8+，只用标准库。**不要引入运行时第三方依赖**，也不要在页面里加载外部 CDN、字体或统计脚本。
- 前端是单个 `index.html`，不引入构建步骤。
- 可选：`python -m pip install ruff` 做代码检查。

```sh
python -m unittest discover -s tests -v
python -m ruff check server.py tests
python server.py --port 17999 --no-browser
```

测试会把 `HOME`、`APPDATA` 等重定向到临时目录，不会碰你本机的真实技能。新增的扫描或开关逻辑请补一条不依赖真实环境、也不联网的测试。

## 改动要求

1. 保持 Python 3.8 兼容（不用 `match`、`str.removeprefix`、3.9+ 的泛型语法）。
2. 路径处理要跨平台：Windows 和 macOS/Linux 的 CI 都会跑，用 `pathlib`，不要写死分隔符或用户名。
3. 新工具的扫描或开关行为要写进 README 的表格，并说明生效时机、是否需要重启客户端。
4. 改注入逻辑时保留原有的安全边界：不跟随越界路径、不覆盖手工改过的技能、失败要回滚并给出原因。
5. 不要在仓库里放个人路径、密钥、真实技能数据或截图里的私人信息。示例数据请虚构。

## 提交与 PR

- 一个 PR 只做一件事，说明动机、行为变化和验证方式。
- 提交信息用简短祈使句，例如 `Fix pinyin search for traditional characters`。
- PR 模板里勾选自测项；CI 必须通过（测试、lint、启动冒烟、CodeQL）。
- 涉及界面改动的，附一张新截图。

## 版本与发布

- 版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)：新功能升次版本，修复升补丁版本，破坏性改行为升主版本。
- 维护者发布时更新 `CHANGELOG.md`、`server.py` 里的 `VERSION`，打 `vX.Y.Z` 标签并写 Release 说明。
