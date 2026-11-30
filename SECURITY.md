# 安全说明

## 报告问题

请**不要**用公开 Issue 报告安全漏洞。用 GitHub 仓库的 **Security → Report a vulnerability** 提交私密报告（Security Advisory），写清楚：

- 受影响的版本或提交；
- 复现步骤和实际影响（能读到什么、改到什么）；
- 你建议的修复方向，如果已经有想法。

会尽快确认，修好后在 Advisory 和 Release 说明里致谢（你可以要求匿名）。

## 支持范围

只有最新发布版本会收到修复。这是本机工具，不提供托管服务。

## 已知的安全边界

- 服务只绑定 `127.0.0.1`，没有账号体系；能访问本机回环端口的人就能操作它。
- `/api/*` 校验 `Host` 与 `Origin`，写接口要求 JSON，用来挡 DNS rebinding 和跨站请求伪造。反向代理或改端口后，Host 必须是 `127.0.0.1:端口` 或 `localhost:端口`。
- 它按设计会修改本机文件：改名 `SKILL.md`、写 WorkBuddy/千问配置、移动 OpenBot 技能目录。删除只会移到项目内 `.trash/`。
- 不发起外部网络请求，不收集遥测。技能内容只在本机解析和展示。
- 扫描到的 `SKILL.md` 是外部内容，只被解析成名称、介绍等字段展示，不会被执行。

## 依赖与供应链

运行时零第三方依赖（Python 标准库）。CI 只使用 GitHub 官方 Actions；Dependabot 跟踪 Actions 版本，CodeQL 与 Secret Scanning 在仓库上启用。
