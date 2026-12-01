# Skills Console

本机 AI 技能管理台：把 OpenBot、Codex、DSH、WorkBuddy、千问装在本机的 skills 收进一个网页，浏览、搜索、分类、批量开关「注入」，不用再翻各个隐藏目录。

A local control panel for AI agent skills. It scans the skill folders of OpenBot, Codex, DSH, WorkBuddy and Qwen on your machine, then lets you browse, search, classify and toggle each skill's injection from one page. Standard library only, runs offline, binds to `127.0.0.1`.

[![CI](https://github.com/fanuuyh/skills-console/actions/workflows/ci.yml/badge.svg)](https://github.com/fanuuyh/skills-console/actions/workflows/ci.yml)
[![CodeQL](https://github.com/fanuuyh/skills-console/actions/workflows/codeql.yml/badge.svg)](https://github.com/fanuuyh/skills-console/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

![Skills Console 界面](docs/screenshot.png)

## 它能做什么

- **一处看全**：把各工具、各 agent 的技能合并成卡片。同名技能合并，展开「来源」可看每个副本和它的开关。
- **按上下文看技能**：展开 OpenBot 查看助手与会话，展开 DSH、WorkBuddy、Codex、千问或 Antigravity 查看项目与会话。助手页列出该助手实际加载的技能（自有 + 共享/全局），项目页列出该项目生效的技能（项目内 + 工具级），会话页列出该会话继承的技能，都可以直接搜索、筛选和开关注入。导航里的数字是生效技能的来源数，悬停可看会话数。
- **搜索与分类**：关键词、拼音全拼、拼音首字母都能搜；自动标 1–2 个用途分类，也能手动改判并持久保存；分类、关键词、注入状态可叠加筛选。
- **注入开关**：每个技能按「注入位置」单独开关，也能对当前筛选结果一键开或一键关。关闭只是让工具不再加载，技能文件仍在，随时恢复。
- **导入文件夹**：选一个文件夹，递归识别里面的 `SKILL.md`，按组显示；勾选 agent 后可批量安装并开启。
- **装到 agent**：把技能库或某个目录里的技能复制给指定 agent，同时写 `.agents/skills` 和 `.claude/skills`。
- **新建与移除**：新建带 `SKILL.md` 骨架的技能目录；移除只删该 agent 的那一份，移进本项目的 `.trash/`，可手动找回。

## 快速开始

要求 **Python 3.10 或更新版本**，无第三方依赖、无需联网。

### Windows

双击 `start.bat`（`启动技能管理台.bat` 是兼容旧快捷方式的同名入口），浏览器会自动打开 <http://127.0.0.1:17890/>。关掉窗口即停止。

### macOS / Linux

```sh
./start.sh
```

### 任意平台

```sh
python server.py            # 自动打开浏览器
python server.py --no-browser
python server.py --port 18000
python server.py --version
```

只想确认能跑，不想打开浏览器：

```sh
SKILLS_CONSOLE_NO_BROWSER=1 python server.py --port 17999
```

页面右上角「停止」或 `Ctrl+C` 退出。

## 支持的工具和目录

| 工具 | 默认扫描位置 |
|---|---|
| OpenBot | `~/OpenBot/Agents/*/.agents/skills`、`.claude/skills`、`~/.agents/skills`、`~/.claude/skills`、技能库 `%APPDATA%/OpenBot/local-skills`、内置模板、已安装插件 |
| DSH | `~/.dsh/skills`、`~/.agents/skills`、配置档与已登记项目 |
| WorkBuddy | `~/.workbuddy/skills`、`~/.codebuddy/skills`、`~/WorkBuddy/Claw/skills`、插件、已登记项目 |
| Codex | `~/.agents/skills`、`$CODEX_HOME/skills`、内置技能 `skills/.system`、已启用插件缓存、项目 `.agents/skills` |
| 千问 | 桌面端各配置档的 `.cloud-skills.json` / `.local-skills.json`、千问办公、`~/.qwen` |
| Antigravity | `~/.gemini/config/skills`、App / IDE / CLI 的本机技能目录、CLI 共享 `~/.gemini/skills`、项目 `.agents/skills` 和旧版 `.agent/skills` |

总览只读本机已落盘的技能。找不到时先确认对应工具确实把技能装在这些目录，或在 `skill-roots.json` 里补充。

会话从各工具的本地记录读取标题和更新时间。会话页可以返回所属助手或项目的技能页。云端会话需要先在相应客户端同步到本机。

## 开关是怎么生效的

| 来源 | 关闭方式 | 生效时机 |
|---|---|---|
| 普通技能目录、DSH、Codex、Antigravity、共享目录 | `SKILL.md` 改名为 `.skills-manager-off-SKILL.md`；独立 `.md` 技能加 `.off` | 下次加载技能时 |
| Codex / Antigravity 链接技能 | 暂存链接，原始技能文件可从其来源管理 | 下次加载技能时 |
| WorkBuddy | `~/.workbuddy/settings.json` 的 `skillOverrides` 写 `off` | 下次启动或重载 |
| WorkBuddy 插件技能 | 插件缓存内的 `SKILL.md` 改名 | 插件重载；插件升级后可能恢复 |
| 千问 | 配置档里 `enabled` 字段置 `false`，记录版本号递增 | **重启千问桌面端** |
| OpenBot 原生安装技能 | 原子移动目录并在 `skills-lock.json` 记录 | 新会话 |
| OpenBot 内置模板 | 工作区副本的 managed 注入状态 | 新会话 |

- 关闭前会校验文件内容与安装版本一致，保护手工改过的技能。
- 同一份目录被多个工具共用时（例如 `~/.agents/skills`），关掉会同时影响它们，界面会分别列出这些来源。
- 插件升级、缓存重建或千问自己回写状态后，旧的关闭可能失效，重新关一次即可。

## 配置

| 变量 | 默认 | 作用 |
|---|---|---|
| `SKILLS_CONSOLE_PORT` | `17890` | 监听端口，等价于 `--port` |
| `SKILLS_CONSOLE_NO_BROWSER` | 空 | 置 `1` 不自动开浏览器 |
| `OPENBOT_HOME` | `~/OpenBot` | OpenBot 主目录 |
| `DSH_HOME` / `DSH_AGENTS_HOME` | `~/.dsh` / `~/.agents` | DSH 目录 |
| `CODEX_HOME` | `~/.codex` | Codex 目录 |
| `WORKBUDDY_CONFIG_DIR` | `~/.workbuddy` | WorkBuddy 配置目录 |

模板见 [`.env.example`](.env.example)。程序不自动读取 `.env`，请先导出变量再启动。

自定义技能目录写在项目旁的 `skill-roots.json`（不让 git 跟踪），格式同 [`skill-roots.example.json`](skill-roots.example.json)：

```json
{
  "dsh": ["/absolute/path/to/another/skills"],
  "openbot": [],
  "workbuddy": [],
  "codex": [],
  "qwen": [],
  "antigravity": []
}
```

保存后点界面上的「↻ 扫描」。

## 安全模型

- 只绑定 `127.0.0.1`，不监听局域网。
- 所有 `/api/*` 请求校验 `Host` 和 `Origin` 必须是本机页面，写接口还要求 `Content-Type: application/json`，用来挡 DNS rebinding 和跨站提交。
- 没有账号、没有云同步、**没有遥测**，运行时不发起任何外部网络请求。
- 本机会话索引以只读方式读取。页面显示标题、更新时间和归档状态。
- 开关和删除会改本机文件；删除只移动到本项目 `.trash/`。首次用于重要目录前建议先备份，或先在测试目录上试。
- 仓库不含任何密钥、令牌或个人路径。示例截图使用虚构的技能数据。

发现问题请按 [SECURITY.md](SECURITY.md) 私下报告。

## 常见问题

**为什么某个工具下是空的？**
该工具没装技能、装在别的目录，或配置档读不到。用「从文件夹…」添加，或在 `skill-roots.json` 补目录后重新扫描。

**关掉后工具里还能看到？**
会话级别的技能列表通常在启动时读取。OpenBot/Codex 开新会话，千问重启客户端，WorkBuddy 重载后再看。

**关闭时提示「文件与安装版本不一致」？**
说明这份技能被手工改过。确认要覆盖式停用时再继续，否则先备份改动。

**能远程用吗？**
不建议，也刻意不支持。需要从别的机器看，用 SSH 端口转发：`ssh -L 17890:127.0.0.1:17890 host`。

**为什么没有 Docker？**
它要读写宿主机的技能目录、插件缓存和桌面端配置，容器里跑要么挂载整个家目录、要么权限错乱，收益不如直接跑一个 Python 文件。

**数据存在哪？**
`categories.json`（手动分类）、`skill-folders.json`（导入的文件夹）、`.trash/`（移除的技能）都在项目目录，均已被 `.gitignore` 排除。

## 项目结构

```
server.py                 扫描、注入开关、HTTP 接口（标准库）
project_sessions.py       读取各工具的本地项目和会话索引
index.html                单页界面，无构建步骤
pinyin-data.json          离线拼音表（8,836 个常用简繁汉字）
start.bat / start.sh      一键启动
tests/test_server.py      unittest 测试
docs/                     截图与设计说明
```

没有 `requirements.txt` / lockfile：运行时零第三方依赖，开发时只需要可选的 `ruff`。

## 开发

```sh
python -m unittest discover -s tests -v    # 测试，会重定向 HOME 到临时目录
python -m ruff check server.py project_sessions.py tests  # 代码检查（可选装 ruff）
```

接口只有几个：`GET /api/health`、`GET /api/inventory`，写操作走 `POST /api/injection`、`/api/injection-batch`、`/api/install`、`/api/category`、`/api/folders`、`/api/create`、`/api/remove`。详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 数据来源与许可

- 代码以 [MIT](LICENSE) 发布。
- `pinyin-data.json` 由 Windows ICU 的 Han–Latin 转写结果整理，覆盖 GB2312 与常用 Big5 汉字，仅用于本机搜索匹配。Unicode / ICU 数据受 [Unicode License](https://www.unicode.org/license.txt) 约束，转载时请保留此说明。

## 维护状态

个人项目，按需维护，不承诺响应时间。欢迎 Issue 和 PR；安全问题请走私密渠道。版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)，变更记录见 [CHANGELOG.md](CHANGELOG.md)。
