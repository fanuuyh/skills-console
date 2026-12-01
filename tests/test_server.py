# -*- coding: utf-8 -*-
"""Skills Console 的核心逻辑测试。只用标准库 unittest，不碰本机真实技能目录。

运行: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

SANDBOX = Path(tempfile.mkdtemp(prefix="skills-console-test-")).resolve()
for name, value in {
    "HOME": SANDBOX,
    "USERPROFILE": SANDBOX,
    "APPDATA": SANDBOX / "AppData" / "Roaming",
    "LOCALAPPDATA": SANDBOX / "AppData" / "Local",
    "OPENBOT_HOME": SANDBOX / "OpenBot",
    "DSH_HOME": SANDBOX / ".dsh",
    "DSH_AGENTS_HOME": SANDBOX / ".agents",
    "CODEX_HOME": SANDBOX / ".codex",
    "WORKBUDDY_CONFIG_DIR": SANDBOX / ".workbuddy",
}.items():
    os.environ[name] = str(value)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

META_FRONT = """---
name: demo-skill
description: >
  一行介绍
  第二行
---

正文第一段。

正文第二段。
"""


def write_skill(root: Path, slug: str, name: str, description: str, body: str = "") -> Path:
    folder = root / slug
    folder.mkdir(parents=True, exist_ok=True)
    document = folder / "SKILL.md"
    document.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body or description}\n",
        encoding="utf-8",
    )
    return document


class SandboxCase(unittest.TestCase):
    def setUp(self):
        self.case_dir = Path(tempfile.mkdtemp(dir=SANDBOX)).resolve()
        self.addCleanup(shutil.rmtree, self.case_dir, True)
        shutil.rmtree(server.GLOBAL_AGENTS, ignore_errors=True)
        shutil.rmtree(server.GLOBAL_CLAUDE, ignore_errors=True)


class FrontMatterTests(unittest.TestCase):
    def test_folded_scalar_and_body(self):
        fm, body = server.parse_front_matter(META_FRONT)
        self.assertEqual(fm["name"], "demo-skill")
        self.assertEqual(fm["description"], "一行介绍 第二行")
        self.assertIn("正文第一段", body)

    def test_missing_front_matter(self):
        fm, body = server.parse_front_matter("# 只有正文\n\n介绍")
        self.assertEqual(fm, {})
        self.assertIn("只有正文", body)

    def test_first_paragraph_skips_tables(self):
        body = "| a | b |\n|---|---|\n\n真正的一段话。\n\n第二段。"
        self.assertEqual(server.first_paragraph(body), "真正的一段话。")

    def test_first_paragraph_strips_heading_mark(self):
        self.assertEqual(server.first_paragraph("# 标题\n\n正文"), "标题")


class ScanTests(SandboxCase):
    def test_finds_bundles_nested_and_flat_files(self):
        root = self.case_dir
        write_skill(root, "alpha", "Alpha 技能", "处理 alpha 的说明")
        write_skill(root / "group", "beta", "Beta 技能", "处理 beta 的说明")
        (root / "notes.md").write_text("---\nname: 笔记技能\ndescription: 独立 md\n---\n", encoding="utf-8")
        (root / ".hidden").mkdir()
        write_skill(root / ".hidden", "secret", "隐藏", "不该出现")

        found = {skill["slug"] for skill in server.scan_skills_dir(root, "global:agents", "测试")}
        self.assertEqual(found, {"alpha", "beta"})
        flat = {skill["slug"] for skill in server.scan_skills_dir(root, "dsh", "测试", flat_files=True)}
        self.assertIn("notes", flat)
        self.assertNotIn("secret", flat)

    def test_bundle_metadata_and_relative_path(self):
        root = self.case_dir
        document = write_skill(root, "alpha", "Alpha 技能", "处理 alpha 的说明", "正文")
        (root / "alpha" / "extra.txt").write_text("x", encoding="utf-8")
        skill = server.scan_skills_dir(root, "global:agents", "测试")[0]
        self.assertEqual(skill["name"], "Alpha 技能")
        self.assertEqual(skill["relativePath"], "alpha/SKILL.md")
        self.assertEqual(skill["files"], 2)
        self.assertFalse(skill["disabled"])
        self.assertEqual(skill["hash"], server.file_hash(document))

    def test_disabled_skill_is_still_listed(self):
        root = self.case_dir
        document = write_skill(root, "alpha", "Alpha 技能", "说明")
        document.rename(document.with_name(server.OFF_PREFIX + "SKILL.md"))

        hidden = server.scan_skills_dir(root, "global:agents", "测试")
        self.assertEqual(hidden, [])

        shown = server.scan_skills_dir(root, "global:agents", "测试", include_disabled=True)
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0]["disabled"])
        self.assertEqual(shown[0]["relativePath"], "alpha/SKILL.md")

    def test_missing_description_is_flagged(self):
        root = self.case_dir
        (root / "alpha").mkdir()
        (root / "alpha" / "SKILL.md").write_text("---\nname: 无介绍\n---\n", encoding="utf-8")
        skill = server.scan_skills_dir(root, "global:agents", "测试")[0]
        self.assertEqual(skill["issues"], ["无介绍"])


class FileInjectionTests(SandboxCase):
    def test_toggle_roundtrip(self):
        document = write_skill(self.case_dir, "alpha", "Alpha", "说明")
        self.assertTrue(server.set_file_injection(document, False))
        disabled = document.with_name(server.OFF_PREFIX + "SKILL.md")
        self.assertTrue(disabled.is_file())
        self.assertFalse(document.exists())
        self.assertFalse(server.set_file_injection(document, False))
        self.assertTrue(server.set_file_injection(document, True))
        self.assertTrue(document.is_file())
        self.assertFalse(disabled.exists())

    def test_conflicting_copies_are_refused(self):
        document = write_skill(self.case_dir, "alpha", "Alpha", "说明")
        disabled = document.with_name(server.OFF_PREFIX + "SKILL.md")
        disabled.write_text("---\nname: Alpha\n---\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            server.set_file_injection(document, False)

    def test_scope_validation(self):
        with self.assertRaises(ValueError):
            server.set_injection("global:agents", "../escape/SKILL.md", False)
        with self.assertRaises(ValueError):
            server.set_injection("global:agents", "alpha/notes.txt", False)
        with self.assertRaises(ValueError):
            server.set_injection("store:xyz", "alpha/SKILL.md", False)

    def test_global_scope_toggles(self):
        document = write_skill(server.GLOBAL_AGENTS, "alpha", "Alpha", "说明")
        self.assertTrue(server.set_injection("global:agents", "alpha/SKILL.md", False))
        self.assertFalse(document.exists())
        self.assertTrue(server.set_injection("global:agents", "alpha/SKILL.md", True))
        self.assertTrue(document.exists())


class PlatformInjectionTests(SandboxCase):
    def test_dsh_root_toggle(self):
        root = self.case_dir / "dsh-skills"
        document = write_skill(root, "alpha", "Alpha", "说明")
        roots = {"dsh": [server.SkillRoot(root, "用户技能", flat_files=True)]}
        self.assertTrue(server.set_platform_injection("dsh", str(root), "alpha/SKILL.md", False,
                                                      known_roots=roots))
        self.assertFalse(document.exists())
        self.assertTrue(server.set_platform_injection("dsh", str(root), "alpha/SKILL.md", True,
                                                      known_roots=roots))
        self.assertTrue(document.exists())

    def test_unknown_root_is_refused(self):
        with self.assertRaises(ValueError):
            server.set_platform_injection("dsh", str(self.case_dir), "alpha/SKILL.md", False,
                                          known_roots={"dsh": []})

    def test_codex_and_antigravity_project_switches_survive_a_scan(self):
        for platform in ("codex", "antigravity"):
            with self.subTest(platform=platform):
                root = self.case_dir / platform / ".agents" / "skills"
                document = write_skill(root, "alpha", "Alpha", "项目技能")
                other = root / "alpha" / "notes.md"
                other.write_text("related documentation", encoding="utf-8")
                roots = {key: [] for key in server.PLATFORMS}
                roots[platform] = [server.SkillRoot(root, "项目技能", project_id="demo")]

                def scanned():
                    return next(p["skills"][0] for p in server.scan_platforms(roots, [], {}) if p["id"] == platform)

                skill = scanned()
                self.assertEqual(skill["projectIds"], ["demo"])
                self.assertTrue(skill["injection"]["enabled"])
                self.assertTrue(server.apply_injection_item(skill["injection"], False, known_roots=roots))
                self.assertFalse(document.exists())
                self.assertFalse(scanned()["injection"]["enabled"])
                self.assertTrue(server.apply_injection_item(scanned()["injection"], True, known_roots=roots))
                self.assertTrue(document.exists())
                self.assertTrue(scanned()["injection"]["enabled"])
                with self.assertRaises(ValueError):
                    server.set_platform_injection(platform, str(root), "alpha/notes.md", False, known_roots=roots)
                self.assertTrue(other.exists())

    def test_antigravity_shared_link_switch_preserves_target(self):
        source = write_skill(self.case_dir / "shared", "alpha", "Alpha", "共享技能")
        root = self.case_dir / "skills"
        root.mkdir()
        link = root / "linked-alpha"
        try:
            link.symlink_to(Path("..") / source.parent.relative_to(self.case_dir), target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"无法创建目录链接：{exc}")
        roots = {key: [] for key in server.PLATFORMS}
        roots["antigravity"] = [server.SkillRoot(root, "共享链接", max_depth=1)]

        def injection():
            platform = server.scan_platforms(roots, [], {})[-1]
            return platform["skills"][0]["injection"]

        self.assertEqual(injection()["mechanism"], "link")
        self.assertTrue(server.apply_injection_item(injection(), False, known_roots=roots))
        self.assertFalse(link.is_symlink())
        self.assertFalse(injection()["enabled"])
        self.assertTrue(source.is_file())
        self.assertTrue(server.apply_injection_item(injection(), True, known_roots=roots))
        self.assertTrue((link / "SKILL.md").is_file())
        self.assertTrue(injection()["enabled"])

    def test_workbuddy_override(self):
        self.assertTrue(server.set_workbuddy_override("demo-skill", False))
        settings = server.workbuddy_config_dir() / "settings.json"
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(data["skillOverrides"], {"demo-skill": "off"})
        self.assertFalse(server.set_workbuddy_override("demo-skill", False))
        self.assertTrue(server.set_workbuddy_override("demo-skill", True))
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertNotIn("skillOverrides", data)

    def test_qwen_record_toggle(self):
        root = self.case_dir / "qwen"
        root.mkdir(parents=True)
        (root / "demo").mkdir()
        state = root / ".cloud-skills.json"
        state.write_text(json.dumps({
            "recordRevisionCounter": 3,
            "skills": {"demo": {"slug": "demo", "enabled": True, "revision": 3}},
        }), encoding="utf-8")
        found, changed = server.set_qwen_enabled(root, "demo", False)
        self.assertTrue(found and changed)
        data = json.loads(state.read_text(encoding="utf-8"))
        record = data["skills"]["demo"]
        self.assertFalse(record["enabled"])
        self.assertEqual(record["revision"], 4)
        found, changed = server.set_qwen_enabled(root, "demo", True)
        self.assertTrue(found and changed)
        self.assertTrue(json.loads(state.read_text(encoding="utf-8"))["skills"]["demo"]["enabled"])

    def test_qwen_unknown_record(self):
        root = self.case_dir / "qwen"
        root.mkdir(parents=True)
        (root / ".cloud-skills.json").write_text("{}", encoding="utf-8")
        self.assertEqual(server.set_qwen_enabled(root, "nope", False), (False, False))


class ProjectSessionTests(SandboxCase):
    def test_inventory_groups_local_sessions_under_their_tool(self):
        project = self.case_dir / "demo project"
        write_skill(project / ".agents" / "skills", "alpha", "Alpha", "项目技能")
        cwd = str(project)
        home = self.case_dir / "home"
        db = home / "openbot.db"
        home.mkdir()
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE projection_agents(agent_json)")
            connection.execute("CREATE TABLE projection_threads(agent_id, thread_id, title, updated_at)")
            connection.execute("INSERT INTO projection_agents VALUES (?)", (json.dumps({
                "id": "agent-test", "name": "测试助手",
            }),))
            connection.execute("INSERT INTO projection_threads VALUES (?, ?, ?, ?)",
                               ("agent-test", "thread-a", "OpenBot 会话", "2026-01-01T09:00:00Z"))
        connection.close()
        agents = home / "OpenBot" / "Agents"
        (agents / "agent-test").mkdir(parents=True)
        homes = {name: home / name for name in server.PLATFORMS if name != "openbot"}

        def store(path, data):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")

        dsh = homes["dsh"]
        store(dsh / "storages" / "workspace.json", {"tables": {"workspaces": {"a": {
            "path": cwd, "title": "DSH 项目", "sessionIds": ["session-a"],
        }}}})
        (dsh / "sessions" / "demo" / "session-a").mkdir(parents=True)
        store(dsh / "storages" / "session_projcache" / "sessions" / "session-a.json", {
            "record": {"rows": {"title": {"val": "DSH 会话"}}},
        })
        buddy = homes["workbuddy"] / "projects" / "demo" / "thread.jsonl"
        buddy.parent.mkdir(parents=True)
        buddy.write_text(json.dumps({"type": "ai-title", "cwd": cwd, "aiTitle": "WorkBuddy 会话"}), encoding="utf-8")
        codex = homes["codex"]
        store(codex / ".codex-global-state.json", {
            "local-projects": {"a": {"name": "Codex 项目", "rootPaths": [cwd]}},
            "thread-project-assignments": {"codex-a": {"projectId": "a"}},
        })
        store(codex / "session_index.jsonl", {"id": "codex-a", "thread_name": "Codex 会话"})
        qwen = homes["qwen"] / "profile"
        store(qwen / "projects.json", {"projects": [{"id": "a", "name": "千问项目", "projectPath": cwd}]})
        store(qwen / "projects" / "a" / "sessions" / "sessions.json", {
            "threads": [{"id": "qwen-a", "title": "千问会话", "preview": "do not expose transcript"}],
        })
        gemini = homes["antigravity"]
        store(gemini / "config" / "projects" / "a.json", {
            "id": "a", "name": "Antigravity 项目", "projectResources": {"resources": [{"folderUri": project.as_uri()}]},
        })
        summaries = gemini / "antigravity" / "conversation_summaries.db"
        summaries.parent.mkdir()
        with sqlite3.connect(summaries) as connection:
            connection.execute("CREATE TABLE conversation_summaries("
                               "conversation_id, title, last_modified_time, workspace_uris, project_id)")
            connection.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)",
                               ("agy-a", "Antigravity 会话", "2026-01-01T09:00:00Z", None, "a"))
        connection.close()
        with patch.object(server, "DB_PATH", db), patch.object(server, "AGENTS_DIR", agents), \
                patch.object(server, "tool_homes", return_value=homes):
            data = server.inventory()

        self.assertEqual(data["agents"][0]["sessions"][0]["title"], "OpenBot 会话")
        for platform, label in zip(data["platforms"][1:], ("DSH ", "WorkBuddy ", "Codex ", "千问", "Antigravity ")):
            with self.subTest(platform=platform["id"]):
                group, = platform["projects"]
                session, = group["sessions"]
                self.assertEqual(group["paths"], [cwd])
                self.assertEqual(session["title"], label + "会话")
                self.assertNotIn("preview", session)
                self.assertTrue(any(group["id"] in skill["projectIds"] for skill in platform["skills"]))
        self.assertNotIn("codex", data["platforms"][0]["paths"])


class CategoryTests(SandboxCase):
    def test_pinyin_terms(self):
        mapping = server.pinyin_map()
        self.assertEqual(server.pinyin_terms("教育", mapping), ("jiaoyu", "jy"))
        self.assertEqual(server.pinyin_terms("pdf", mapping), ("", ""))

    def test_valid_categories(self):
        self.assertTrue(server.valid_categories(["教育"]))
        self.assertFalse(server.valid_categories([]))
        self.assertFalse(server.valid_categories(["不存在"]))
        self.assertFalse(server.valid_categories(["教育", "教育"]))

    def test_automatic_categories(self):
        samples = {
            ("视频剪辑助手", "剪辑视频并生成字幕"): "剪辑",
            ("网页设计器", "生成网页和落地页"): "前端设计",
            ("论文精读", "深度阅读论文并写研究综述"): "研究",
            ("试卷组卷", "按知识点出题组卷"): "教育",
        }
        for (name, description), expected in samples.items():
            labels = server.automatic_categories([{"name": name, "slug": "demo", "description": description}])
            self.assertIn(expected, labels, msg=f"{name} -> {labels}")

    def test_meta_category(self):
        labels = server.automatic_categories([
            {"name": "需求分析", "slug": "demo", "description": "分析用户请求背后的潜在需求"}])
        self.assertEqual(labels, [server.META_CATEGORY])

    def test_classify_uses_saved_override(self):
        document = write_skill(server.GLOBAL_AGENTS, "alpha", "Alpha", "随便一段介绍")
        original = server.CATEGORIES_FILE
        server.CATEGORIES_FILE = self.case_dir / "categories.json"
        self.addCleanup(setattr, server, "CATEGORIES_FILE", original)
        skill = server.scan_skills_dir(server.GLOBAL_AGENTS, "global:agents", "测试")[0]
        server.classify_skills([skill])
        key = skill["categoryKey"]
        self.assertIn(key, [key])
        document.write_text(document.read_text(encoding="utf-8"), encoding="utf-8")
        server.CATEGORIES_FILE.write_text(json.dumps({"version": 1, "overrides": {key: ["办公"]}}),
                                          encoding="utf-8")
        skill = server.scan_skills_dir(server.GLOBAL_AGENTS, "global:agents", "测试")[0]
        server.classify_skills([skill])
        self.assertEqual(skill["categories"], ["办公"])
        self.assertTrue(skill["categoryManual"])

    def test_broken_categories_file_reports_error(self):
        original = server.CATEGORIES_FILE
        server.CATEGORIES_FILE = self.case_dir / "categories.json"
        self.addCleanup(setattr, server, "CATEGORIES_FILE", original)
        server.CATEGORIES_FILE.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            server.read_category_overrides()


class BatchTests(SandboxCase):
    def test_batch_rejects_bad_payload(self):
        with self.assertRaises(ValueError):
            server.injection_batch({"enabled": "yes", "items": []})
        with self.assertRaises(ValueError):
            server.injection_batch({"enabled": True, "items": []})
        with self.assertRaises(ValueError):
            server.injection_batch({"enabled": True, "items": [{}] * (server.BATCH_LIMIT + 1)})

    def test_batch_continues_after_failure(self):
        write_skill(server.GLOBAL_AGENTS, "alpha", "Alpha", "说明")
        result = server.injection_batch({"enabled": False, "items": [
            {"scope": "global:agents", "relativePath": "alpha/SKILL.md", "name": "Alpha"},
            {"scope": "global:agents", "relativePath": "missing/SKILL.md", "name": "缺失"},
        ]})
        self.assertEqual((result["changed"], result["failed"]), (1, 1))
        self.assertTrue(result["results"][0]["ok"])
        self.assertFalse(result["results"][1]["ok"])


class EnvTests(unittest.TestCase):
    def test_env_flag(self):
        os.environ["SKILLS_CONSOLE_NO_BROWSER"] = "1"
        self.addCleanup(os.environ.pop, "SKILLS_CONSOLE_NO_BROWSER", None)
        self.assertTrue(server.env_flag("SKILLS_CONSOLE_NO_BROWSER"))
        os.environ["SKILLS_CONSOLE_NO_BROWSER"] = "0"
        self.assertFalse(server.env_flag("SKILLS_CONSOLE_NO_BROWSER"))

    def test_env_int(self):
        os.environ["SKILLS_CONSOLE_PORT"] = "18001"
        self.addCleanup(os.environ.pop, "SKILLS_CONSOLE_PORT", None)
        self.assertEqual(server.env_int("SKILLS_CONSOLE_PORT", 17890), 18001)
        os.environ["SKILLS_CONSOLE_PORT"] = "abc"
        self.assertEqual(server.env_int("SKILLS_CONSOLE_PORT", 17890), 17890)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.SkillsHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(5)

    def request(self, method, path, body=None, host=None, origin=None, ctype="application/json"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if body is not None:
            headers["Content-Type"] = ctype
        if origin:
            headers["Origin"] = origin
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        try:
            connection.request(method, path, body=payload, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_health(self):
        status, raw = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["version"], server.VERSION)

    def test_index_is_served(self):
        status, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", raw.lower())

    def test_foreign_host_is_refused(self):
        status, _ = self.request("GET", "/api/inventory", host="evil.example")
        self.assertEqual(status, 403)

    def test_cross_site_post_is_refused(self):
        status, _ = self.request("POST", "/api/shutdown", {}, origin="http://evil.example")
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/category", {"key": "x"}, ctype="text/plain")
        self.assertEqual(status, 403)

    def test_unknown_route(self):
        status, _ = self.request("GET", "/api/nope")
        self.assertEqual(status, 404)


def tearDownModule():
    shutil.rmtree(SANDBOX, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
