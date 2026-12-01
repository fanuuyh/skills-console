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
- **按上下文看技能**：展开 OpenBot 查看助手与会话，展开 DSH、WorkBuddy、Codex、千问、Antigravity 或 Qoder CN 查看项目与会话。助手页列出自有和共享技能，项目页列出项目内和工具级技能，会话页可单独配置这些技能。导航数字是扫描到的技能来源数，悬停可看会话数。
- **搜索与分类**：关键词、拼音全拼、拼音首字母都能搜；自动标 1–2 个用途分类，也能手动改判并持久保存；分类、关键词、注入状态可叠加筛选。
- **注入开关**：工具、助手、项目和会话各自保存单项和批量设置；自己的技能直接改来源，继承/共享的技能按页记录并标注「仅记录」。
- **导入文件夹**：选一个文件夹，递归识别里面的 `SKILL.md`，按组显示。安装位置按工具、然后是「用户技能 / 助手 / 项目」分组，和左侧导航同一套分类；同名项目会附路径以便区分。默认「添加并开启」，一次完成复制和开启；取消勾选就只登记、不复制。
- **移除文件夹登记**：点文件夹行的「✕」，或打开文件夹后点「移除管理与注入」。只撤销这条登记和它装出去的副本，源文件夹和别的登记项都不动；副本移到各安装目录下的 `.skills-console-removed/`，可手动找回；归属不确定的副本保留原处并逐条列原因。
- **装到 agent**：把技能库或某个目录里的技能复制给指定 agent，同时写 `.agents/skills` 和 `.claude/skills`。默认「安装并开启」，会恢复该位置之前关掉的副本，并清掉这些注入位置在各级页面上保存的关闭记录；同名且内容相同的副本直接开启，不重复复制。
- **新建与移除**：新建带 `SKILL.md` 骨架的技能目录；技能卡上的「移除」只删那一份副本，移进本项目的 `.trash/`，可手动找回。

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
| Qoder CN | `~/.qoder-cn/skills`、`~/.agents/skills`、项目 `.qoder/skills` 和 `.agents/skills`、已登记项目 |

总览只读本机已落盘的技能。找不到时先确认对应工具确实把技能装在这些目录，或在 `skill-roots.json` 里补充。

会话从各工具的本地记录读取标题和更新时间。会话页可以返回所属助手或项目的技能页。云端会话需要先在相应客户端同步到本机。

## 开关是怎么生效的

### 工具、助手、项目和会话

每个工具、助手、项目和会话都有自己的开关，状态互不影响。工具自己的技能、助手自有技能、项目内技能会直接修改来源，只作用于所在工具、助手或项目；从上层继承或与其他范围共用的技能标「仅记录」，只保存在管理台，不改变客户端加载。

会话没有自己的技能文件，所以 OpenBot、DSH、WorkBuddy、千问和 Antigravity 的会话开关都是记录；要立即改变加载，请到助手、项目或共享位置页操作。Codex 页面可复制启动或恢复命令，在终端执行时把当前页的「随命令生效」设置带入这次 Codex CLI 运行。启动后重新加载这次运行才能应用新设置，直接启动 Codex 不会应用。点击「恢复来源默认」可清除本页记录，批量开关只作用于本页筛选结果。

### 直接管理来源

这些操作修改原始注入位置，在「全部技能」「共享位置」、安装副本、技能库以及工具/助手/项目自己的技能卡上提供。一个位置被多个工具或会话共用时，它们都会看到来源状态的变化。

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
| `SKILLS_CONSOLE_CODEX` | 空 | 可选，指定 Codex CLI 可执行文件 |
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
- 单独的开关写入本地管理台设置；来源开关改本机技能来源。删除会移动到本项目 `.trash/`。
- 仓库不含任何密钥、令牌或个人路径。示例截图使用虚构的技能数据。

发现问题请按 [SECURITY.md](SECURITY.md) 私下报告。

## 常见问题

**为什么某个工具下是空的？**
该工具没装技能、装在别的目录，或配置档读不到。用「从文件夹…」添加，或在 `skill-roots.json` 补目录后重新扫描。

**关掉后工具里还能看到？**
先看开关所在页面。Codex 的本页设置随启动或恢复命令加载。其他工具的客户端仍读取各自的原生设置。直接修改来源后，按上表的生效时机重新加载。

**关闭时提示「文件与安装版本不一致」？**
说明这份技能被手工改过。确认要覆盖式停用时再继续，否则先备份改动。

**能远程用吗？**
不建议，也刻意不支持。需要从别的机器看，用 SSH 端口转发：`ssh -L 17890:127.0.0.1:17890 host`。

**为什么没有 Docker？**
它要读写宿主机的技能目录、插件缓存和桌面端配置，容器里跑要么挂载整个家目录、要么权限错乱，收益不如直接跑一个 Python 文件。

**数据存在哪？**
`injection-scopes.sqlite3`（各页开关设置）、`categories.json`（手动分类）、`skill-folders.json`（导入的文件夹登记）、`.trash/`（移除的技能）都在项目目录；安装副本移除后的存档在各安装位置的 `.skills-console-removed/`。这些都已被 `.gitignore` 排除。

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
