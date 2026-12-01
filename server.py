#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Skills Console - 本机 AI 技能管理台。

扫描 OpenBot、DSH、WorkBuddy、千问等工具安装在本机的 skills，在一个网页里
浏览、搜索、分类、批量开关注入、复制到 agent、新建和移除。只用标准库。

Local control panel for AI agent skills: scans the skill folders of OpenBot,
DSH, WorkBuddy and Qwen on this machine, then browses, searches, classifies and
toggles their injection from one page. Standard library only.

用法: python server.py [--port 17890] [--no-browser]
"""
from __future__ import annotations

import argparse
from contextlib import closing
import errno
import hashlib
from dataclasses import dataclass, field
import json
import os
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import webbrowser
import zipfile
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from project_sessions import (
    ANTIGRAVITY_CLIENTS,
    antigravity_projects,
    codex_projects,
    dsh_profiles,
    dsh_projects,
    openbot_sessions,
    qoder_projects,
    qwen_projects,
    read_json_object,
    workbuddy_projects,
)

VERSION = "1.3.1"
HERE = Path(__file__).resolve().parent
HOME = Path(os.path.expanduser("~"))

OPENBOT_HOME = Path(os.environ.get("OPENBOT_HOME") or (HOME / "OpenBot"))
AGENTS_DIR = OPENBOT_HOME / "Agents"
APPDATA = Path(os.environ.get("APPDATA") or (HOME / "AppData" / "Roaming"))
LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA") or (HOME / "AppData" / "Local"))

DB_PATH = APPDATA / "OpenBot" / "openbot.db"
STORE_DIR = APPDATA / "OpenBot" / "local-skills"
GLOBAL_AGENTS = HOME / ".agents" / "skills"
GLOBAL_CLAUDE = HOME / ".claude" / "skills"
MANAGED_DIR = LOCALAPPDATA / "Programs" / "OpenBot" / "resources" / "managed-skills"
TRASH_DIR = HERE / ".trash"
FOLDERS_FILE = HERE / "skill-folders.json"
CATEGORIES_FILE = HERE / "categories.json"
INJECTION_SCOPES_DB = HERE / "injection-scopes.sqlite3"
PINYIN_FILE = HERE / "pinyin-data.json"
BATCH_LIMIT = 500
OFF_PREFIX = ".skills-manager-off-"
OFF_SUFFIX = ".off"
MANAGED_OWNER = ".openbot-managed.json"
MANAGED_BLOCK = ".skills-manager-disabled"
LIBRARY_ORIGIN = ".skills-manager-library.json"
FOLDER_ORIGIN = ".skills-manager-folder.json"
MUTATIONS = threading.RLock()
INVENTORY_TTL = 15.0
INVENTORY_CACHE = {"data": None, "time": 0.0}

SKIP_DIRS = {"__pycache__", ".git", ".github", ".idea", ".vscode", "node_modules", ".pytest_cache"}
SLUG_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
FRONT_RE = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", re.S)
PLATFORMS = {
    "openbot": ("OpenBot", ""),
    "dsh": ("DSH", "DeepSeek Harness"),
    "workbuddy": ("WorkBuddy", "workbudy CodeBuddy"),
    "codex": ("Codex", "OpenAI"),
    "qwen": ("千问", "Qianwen Qwen QwenWork 通义"),
    "antigravity": ("Antigravity", "Google Gemini"),
    "qoder-cn": ("Qoder CN", "QoderCN Qoder 中国版"),
}
PROJECT_SKILL_DIRS = {
    "dsh": (".dsh", ".agents"),
    "workbuddy": (".codebuddy", ".workbuddy", ".agents"),
    "codex": (".agents",),
    "qwen": (".qwen", ".agents"),
    "antigravity": (".agents", ".agent"),
    "qoder-cn": (".qoder", ".agents"),
}
LINK_SKILL_PLATFORMS = {"codex", "antigravity", "qoder-cn"}

CATEGORY_TERMS = {
    "编程开发": (
        "编程|代码|调试|重构|单元测试|自动化测试|后端|部署|运维|API|backend|coding|code|debug|debugging|refactor|deploy|TDD|git|CI/CD",
        "写代码|修改代码|代码审查|调试程序|修复漏洞|单元测试|后端开发|部署服务|code review|write code|write tests|software development|test driven|debugging code|deploy applications",
    ),
    "搜索": (
        "搜索|检索|查找|搜图|search|lookup|retrieve|retrieval|查文献",
        "网页搜索|学术搜索|学术检索|检索论文|查找论文|搜索引擎|搜索网页|搜索图片|找文件|找论文|查找文件|web search|search the web|search for papers|find papers|search files|image search",
    ),
    "办公": (
        "办公|文档|电子表格|表格|幻灯片|扫描件|网盘|简历|公文|Word|docx|Excel|xlsx|PPT|pptx|PDF|PowerPoint|spreadsheet|resume",
        "日常办公|文档转换|处理文档|撰写文档|生成公文|扫描件|编辑简历|制作简历|Word 文档|Excel 表格|制作幻灯片|处理PDF|PDF文件|office documents|convert documents|create spreadsheets|edit presentations|create presentations|PDF files",
    ),
    "教育": (
        "教育|小学|初中|高中|试卷|真题|出题|组卷|错题|批改|申论|四六级|考研|公考|教学|教案|备课|复习|班主任|家校|CET|K12|education|teaching|tutor|tutoring|lesson|exam",
        "教学辅导|教学资源|教学活动|学生作业|试卷检索|出题组卷|作业批改|批改作文|家校沟通|学习计划|复习计划|课程教案|lesson plan|generate exam|grade assignments|exam preparation",
    ),
    "研究": (
        "研究|调研|研报|产业分析|行业分析|论文精读|论文推荐|论文解读|前沿进展|深度阅读|research|survey paper|literature review|paper reading",
        "深度研究|深度调研|研究报告|调研报告|研究综述|论文精读|论文解读|论文推荐|学术前沿|行业分析|deep research|literature review|research report|analyze research|industry analysis|read academic papers",
    ),
    "前端设计": (
        "前端|网页设计|网页生成|网页排版|页面设计|落地页|可视化|图表|看板|示意图|HTML|H5|UI|frontend|front end|mermaid|dashboard|data visualization",
        "网页设计|生成网页|网页排版|构建网站|生成图表|数据可视化|设计界面|交互原型|landing page|build a website|build websites|website design|data visualization|design interfaces|create charts",
    ),
    "剪辑": (
        "视频|剪辑|逐镜|字幕|ffmpeg|文生视频|图生视频|video|video editing|motion graphics",
        "生成视频|视频处理|视频剪辑|分析视频|逐镜拆解|文生视频|图生视频|视频封面|剪辑视频|视频转录|video editing|video generation|edit videos|generate videos|video analysis",
    ),
    "运营": (
        "舆情|社交媒体|小红书|微博|起号|博主|自媒体|内容运营|运营|social media|creator marketing|content strategy",
        "舆情收集|舆情分析|博主运营|自媒体运营|内容运营|社媒运营|账号起号|选题策划|社交媒体运营|manage social media|social media monitoring|content strategy",
    ),
}
META_CATEGORY = "对接人类需求"
UNCATEGORIZED = "未分类"
CATEGORY_NAMES = (*CATEGORY_TERMS, META_CATEGORY, UNCATEGORIZED)


# ---------------------------------------------------------------- 解析

def read_text(path: Path, limit: int = 400_000) -> str:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(limit)
        return raw.decode("utf-8-sig", "replace")
    except OSError:
        return ""


def _clean_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        quote = value[0]
        value = value[1:-1]
        if quote == '"':
            value = value.replace('\\"', '"').replace("\\n", "\n")
        else:
            value = value.replace("''", "'")
    return value.strip()


def parse_front_matter(text: str):
    """返回 (front_matter_dict, body)。足够处理 SKILL.md 的 name/description。"""
    match = FRONT_RE.match(text)
    if not match:
        return {}, text
    block, body = match.group(1), text[match.end():]
    fm: dict[str, str] = {}
    key = None
    buf: list[str] = []

    def flush():
        if key is None:
            return
        raw = "\n".join(buf).strip()
        header, _, block = raw.partition("\n")
        if re.fullmatch(r"[>|][-+1-9]*", header):
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            fm[key] = (" " if header.startswith(">") else "\n").join(lines)
        else:
            fm[key] = _clean_scalar(raw)

    for raw_line in block.splitlines():
        if not raw_line.strip():
            continue
        if raw_line[:1] in " \t":
            if key:
                buf.append(raw_line.strip())
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", raw_line)
        if not m:
            continue
        flush()
        key = m.group(1).lower()
        buf = [m.group(2)]
    flush()
    return fm, body


def first_paragraph(body: str) -> str:
    for chunk in re.split(r"\n\s*\n", body.strip()):
        line = " ".join(x.strip() for x in chunk.splitlines() if x.strip())
        line = re.sub(r"^#+\s*", "", line).strip()
        if line and not line.startswith("|"):
            return line[:400]
    return ""


def count_tree(root: Path):
    files = size = 0
    newest = 0
    pending = [str(root)]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.casefold() not in SKIP_DIRS:
                                pending.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            details = entry.stat(follow_symlinks=False)
                            files += 1
                            size += details.st_size
                            if details.st_mtime > newest:
                                newest = details.st_mtime
                    except OSError:
                        continue
        except OSError:
            continue
    return files, size, newest


def file_hash(path: Path, length=16) -> str:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()[:length]
    except OSError:
        return ""


def definition_name(name):
    if name.casefold() == OFF_PREFIX + "skill.md":
        return name[len(OFF_PREFIX):]
    if name.casefold().endswith(OFF_SUFFIX) and name[:-len(OFF_SUFFIX)].casefold().endswith(".md"):
        return name[:-len(OFF_SUFFIX)]
    return name


def skill_from_file(md: Path, root: Path, scope: str, label: str, read_only: bool):
    active_name = definition_name(md.name)
    relative = md.with_name(active_name).relative_to(root)
    is_bundle = active_name.casefold() == "skill.md"
    slug = md.parent.name if is_bundle else Path(active_name).stem
    fm, body = parse_front_matter(read_text(md))
    name = fm.get("name") or slug
    desc = fm.get("description") or first_paragraph(body)
    if is_bundle:
        files, size, mtime = count_tree(md.parent)
    else:
        try:
            stat = md.stat()
            files, size, mtime = 1, stat.st_size, stat.st_mtime
        except OSError:
            files, size, mtime = 0, 0, 0
    direct_bundle = is_bundle and len(relative.parts) == 2 and bool(SLUG_RE.fullmatch(slug))
    return {
        "slug": slug,
        "name": name,
        "description": desc,
        "path": str(md.parent),
        "definition": str(md),
        "relativePath": relative.as_posix(),
        "scope": scope,
        "scopeLabel": label,
        "files": files,
        "sizeKB": round(size / 1024, 1),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime else "",
        "hash": file_hash(md),
        "issues": [] if desc else ["无介绍"],
        "readOnly": read_only or not direct_bundle,
        "disabled": md.name != active_name,
    }


def skill_definitions(root: Path, flat_files: bool = False, excluded_folders=(), *,
                      include_disabled=False, confined=False, max_depth=None):
    pending = [(root, 0)]
    seen = set()
    boundary = root if confined else None
    while pending:
        directory, depth = pending.pop()
        try:
            resolved = directory.resolve(strict=True)
            if resolved in seen or (boundary and resolved != boundary and boundary not in resolved.parents):
                continue
            with os.scandir(directory) as children:
                entries = sorted(children, key=lambda entry: entry.name.casefold())
        except (OSError, RuntimeError):
            continue
        seen.add(resolved)
        subdirectories = []
        for entry in entries:
            is_disabled = include_disabled and definition_name(entry.name) != entry.name
            if (entry.name.startswith(".") and not is_disabled) or entry.name.casefold() in SKIP_DIRS:
                continue
            if directory == root and entry.name.casefold() in excluded_folders:
                continue
            try:
                if entry.is_dir():
                    if max_depth is None or depth < max_depth:
                        subdirectories.append((Path(entry.path), depth + 1))
                elif entry.is_file() and (
                    is_disabled or entry.name.casefold() == "skill.md"
                    or (flat_files and directory == root and entry.name.lower().endswith(".md"))
                ):
                    path = Path(entry.path)
                    if not boundary or boundary in path.resolve(strict=True).parents:
                        yield path
            except (OSError, RuntimeError):
                continue
        pending.extend(reversed(subdirectories))


def scan_skills_dir(
    root: Path, scope: str, label: str, *, flat_files=False, read_only=False, excluded_folders=(),
    include_disabled=False, confined=False,
):
    return [
        skill_from_file(path, root, scope, label, read_only)
        for path in skill_definitions(root, flat_files, excluded_folders,
                                      include_disabled=include_disabled, confined=confined)
    ]


@dataclass(frozen=True)
class SkillRoot:
    path: Path
    label: str
    flat_files: bool = False
    excluded_folders: frozenset[str] = frozenset()
    search_aliases: dict[str, str] = field(default_factory=dict)
    project_id: str = ""
    max_depth: int | None = None


def category_pattern(terms):
    patterns = []
    for term in terms.lower().split("|"):
        pattern = re.escape(term)
        if term[0].isascii() and term[0].isalnum():
            pattern = r"(?<![a-z0-9])" + pattern
        if term[-1].isascii() and term[-1].isalnum():
            pattern += r"(?![a-z0-9])"
        patterns.append(pattern)
    return re.compile("|".join(patterns))


CATEGORY_PATTERNS = {
    label: tuple(category_pattern(terms) for terms in pair)
    for label, pair in CATEGORY_TERMS.items()
}
META_TITLE = category_pattern(
    "对接人类需求|潜在需求|需求澄清|需求预判|协作思考|头脑风暴|thinking partner|brainstorming"
)
META_PURPOSE = re.compile(
    r"^(?:(?:用于|帮助(?:用户|你)?|专注于)\s*)?"
    r"(?:分析(?:用户)?(?:请求背后的|的)?潜在需求|预判(?:用户)?需求|协作思考|头脑风暴|"
    r"(?:act as |serve as )?a thinking partner\b|brainstorm (?:ideas|with)\b)"
)


def category_text(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("-", " ").replace("_", " ")


def automatic_categories(skills):
    scores = dict.fromkeys(CATEGORY_NAMES[:-1], 0)
    descriptions = {(skill["name"], skill.get("slug", ""), skill.get("description", ""),
                     skill.get("searchAliases", "")) for skill in skills}
    for name, slug, description, aliases in descriptions:
        title = category_text(f"{name} {slug}")
        purpose = re.split(r"[。！？\r\n]|(?<=\.)\s+", category_text(description), maxsplit=1)[0][:240]
        alias_text = category_text(aliases)[:260]
        for label, (title_pattern, purpose_pattern) in CATEGORY_PATTERNS.items():
            title_hits = set(title_pattern.findall(title))
            purpose_hits = set(purpose_pattern.findall(purpose + " " + alias_text))
            score = 6 * min(3, len(title_hits)) + 2 * min(3, len(purpose_hits))
            scores[label] = max(scores[label], score)
        if (category_text(name) in {"需求分析", "用户需求分析"} or META_TITLE.search(title)
                or META_PURPOSE.match(purpose)):
            scores[META_CATEGORY] = 12
    ranked = sorted(scores, key=scores.get, reverse=True)
    return [label for label in ranked[:2] if scores[label]] or [UNCATEGORIZED]


@lru_cache(maxsize=1)
def pinyin_map():
    syllables = read_json_object(PINYIN_FILE).get("syllables", {})
    return {char: syllable for syllable, chars in syllables.items() for char in chars}


def pinyin_terms(text, mapping):
    full, initials = [], []
    contains_han = False
    for char in unicodedata.normalize("NFKC", text).casefold():
        syllable = mapping.get(char)
        if syllable:
            full.append(syllable)
            initials.append(syllable[0])
            contains_han = True
        elif char.isascii() and char.isalnum():
            full.append(char)
            initials.append(char)
        elif ord(char) >= 0x3400:
            full.append(" ")
            initials.append(" ")
    return ("".join(full), "".join(initials)) if contains_han else ("", "")


def valid_categories(labels):
    return (isinstance(labels, list) and 1 <= len(labels) <= 2
            and all(isinstance(label, str) and label in CATEGORY_NAMES for label in labels)
            and len(set(labels)) == len(labels))


def read_category_overrides():
    try:
        raw = CATEGORIES_FILE.read_bytes()
    except FileNotFoundError:
        return {}, None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        overrides = data.get("overrides") if isinstance(data, dict) and data.get("version") == 1 else None
        if not isinstance(overrides, dict) or not all(valid_categories(value) for value in overrides.values()):
            raise ValueError
    except ValueError as exc:
        raise ValueError("分类记录格式有误，请检查 categories.json") from exc
    return overrides, raw


def active_definition(path):
    return os.path.normcase(str(path.with_name(definition_name(path.name))))


def category_path(skill):
    if skill["scope"].startswith("store:"):
        return STORE_DIR / skill["skillId"] / "SKILL.md"
    if "nativeInjection" in skill:
        agent = skill["scope"].split(":", 1)[1]
        return AGENTS_DIR / agent / ".agents" / "skills" / skill["relativePath"]
    return Path(skill["definition"])


def classify_skills(skills):
    error = ""
    try:
        overrides, _ = read_category_overrides()
    except (OSError, ValueError) as exc:
        overrides, error = {}, str(exc)
    groups, keys = {}, {}
    mapping = pinyin_map()
    for skill in skills:
        path = category_path(skill)
        if path not in keys:
            keys[path] = active_definition(path.resolve())
        key = skill["categoryKey"] = keys[path]
        groups.setdefault(skill["hash"] or key, []).append(skill)
        skill["pinyin"], skill["pinyinInitials"] = pinyin_terms(skill["name"], mapping)
    order = {key: index for index, key in enumerate(overrides)}
    for group in groups.values():
        saved = max((skill["categoryKey"] for skill in group if skill["categoryKey"] in order),
                    key=order.get, default=None)
        labels = overrides[saved] if saved else automatic_categories(group)
        for skill in group:
            skill.update(categories=labels, categoryManual=saved is not None)
    return error


def known_dir(value):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(os.path.expandvars(os.path.expanduser(value)))
    try:
        return path if path.is_absolute() and path.is_dir() else None
    except OSError:
        return None


def installed_plugins(file: Path):
    plugins = read_json_object(file).get("plugins")
    if not isinstance(plugins, dict):
        return
    for value in plugins.values():
        records = value if isinstance(value, list) else [value]
        for record in records:
            if not isinstance(record, dict):
                continue
            installation = record.get("installation")
            details = installation if isinstance(installation, dict) else record
            path = known_dir(details.get("installPath") or details.get("localPath"))
            if path:
                yield SkillRoot(path, "已安装插件")


def codex_plugin_roots(codex: Path):
    # Read the configured plugin tables instead of indexing every downloaded cache version.
    config = read_text(codex / "config.toml")
    for section in re.split(r"(?m)(?=^\[)", config):
        header = re.match(r"""^\[plugins\.["']([^"']+)["']\]""", section)
        if not header or re.search(r"(?m)^\s*enabled\s*=\s*false\b", section):
            continue
        name, separator, market = header.group(1).rpartition("@")
        if not separator or not all(SLUG_RE.fullmatch(p) and p not in (".", "..") for p in (name, market)):
            continue
        installed = codex / "plugins" / "cache" / market / name
        try:
            versions = [path for path in installed.iterdir() if path.is_dir() and not path.name.startswith(".")]
            if versions:
                selected = max(versions, key=lambda path: path.stat().st_mtime)
                yield SkillRoot(selected / "skills", "Codex 已安装插件")
        except OSError:
            continue


def dsh_custom_roots(file: Path):
    indentation = None
    for line in read_text(file).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        if indentation is not None:
            if depth > indentation and stripped.startswith("- "):
                candidate = known_dir(_clean_scalar(stripped[2:]))
                if candidate:
                    yield SkillRoot(candidate, "自定义技能目录", flat_files=True)
                continue
            indentation = None
        if stripped == "customSkillDirs:":
            indentation = depth


def skill_records(file: Path):
    records = read_json_object(file).get("skills")
    if isinstance(records, dict):
        records = records.values()
    elif not isinstance(records, list):
        return []
    return [record for record in records if isinstance(record, dict)]


def qianwen_root(path: Path):
    aliases = {}
    fields = ("displayName", "nameCn", "descriptionCn", "name", "description")
    for filename in (".cloud-skills.json", ".local-skills.json"):
        for record in skill_records(path / filename):
            folder = qwen_record_folder(record, path)
            if folder:
                aliases[folder] = " ".join(record[key] for key in fields if isinstance(record.get(key), str))
    return SkillRoot(path, "桌面端技能", search_aliases=aliases)


def workbuddy_config_dir():
    return Path(os.environ.get("WORKBUDDY_CONFIG_DIR") or HOME / ".workbuddy")


def tool_homes():
    return {
        "dsh": Path(os.environ.get("DSH_HOME") or HOME / ".dsh"),
        "workbuddy": workbuddy_config_dir(),
        "codex": Path(os.environ.get("CODEX_HOME") or HOME / ".codex"),
        "qwen": LOCALAPPDATA / "Qianwen" / "User Data" / "qwen-agent",
        "antigravity": HOME / ".gemini",
        "qoder-cn": HOME / ".qoder-cn",
    }


def tool_projects(homes):
    return {
        "dsh": dsh_projects(homes["dsh"]),
        "workbuddy": workbuddy_projects(homes["workbuddy"]),
        "codex": codex_projects(homes["codex"]),
        "qwen": qwen_projects(homes["qwen"], HOME / "Qianwen" / "AgentWorkspaces"),
        "antigravity": antigravity_projects(homes["antigravity"]),
        "qoder-cn": qoder_projects(homes["qoder-cn"], APPDATA / "com.qodercn.app.stable" / "main.sqlite"),
    }


def user_install_roots(homes):
    return {
        "dsh": homes["dsh"] / "skills",
        "workbuddy": homes["workbuddy"] / "skills",
        "codex": homes["codex"] / "skills",
        "qwen": HOME / ".qwen" / "skills",
        "antigravity": homes["antigravity"] / "config" / "skills",
        "qoder-cn": homes["qoder-cn"] / "skills",
    }


def repository_paths(start):
    paths = []
    for current in (start, *start.parents):
        paths.append(current)
        if (current / ".git").exists():
            return paths
    return [start]


def catalog_roots(homes=None, projects=None):
    if homes is None:
        homes = tool_homes()
    if projects is None:
        projects = tool_projects(homes)
    dsh, workbuddy, codex, qianwen, gemini = (homes[name] for name in (
        "dsh", "workbuddy", "codex", "qwen", "antigravity",
    ))
    dsh_agents = Path(os.environ.get("DSH_AGENTS_HOME") or HOME / ".agents")
    qwen_code = HOME / ".qwen"
    roots = {
        "openbot": list(installed_plugins(HOME / ".claude" / "plugins" / "installed_plugins.json")),
        "dsh": [
            SkillRoot(dsh / "skills", "用户技能", flat_files=True),
            SkillRoot(dsh_agents / "skills", "共享技能", flat_files=True),
        ],
        "workbuddy": [
            SkillRoot(workbuddy / "skills", "用户技能"),
            SkillRoot(HOME / ".codebuddy" / "skills", "CodeBuddy 用户技能"),
            SkillRoot(HOME / "WorkBuddy" / "Claw" / "skills", "Claw 技能"),
            *installed_plugins(workbuddy / "plugins" / "installed_plugins.json"),
        ],
        "codex": [
            SkillRoot(GLOBAL_AGENTS, "共享技能"),
            SkillRoot(codex / "skills", "Codex 用户技能"),
            SkillRoot(codex / "skills" / ".system", "Codex 内置技能"),
            *codex_plugin_roots(codex),
        ],
        "qwen": [
            qianwen_root(qianwen / "skills"),
            SkillRoot(HOME / ".qwen-agent" / "skills", "千问用户技能"),
            SkillRoot(HOME / ".qwenworkcn" / "skills", "千问办公"),
            SkillRoot(qwen_code / "skills", "Qwen Code 用户技能"),
            *(SkillRoot(path, "Qwen Code 扩展") for path in (qwen_code / "extensions").glob("*/skills")),
        ],
        "antigravity": [
            SkillRoot(gemini / "config" / "skills", "Antigravity 用户技能", max_depth=1),
            SkillRoot(gemini / "skills", "Antigravity CLI 共享技能", max_depth=1),
            SkillRoot(gemini / "antigravity" / "global_skills", "Antigravity 旧版全局技能", max_depth=1),
            *(SkillRoot(gemini / client / "skills", f"{client} 用户技能", max_depth=1)
              for client in ANTIGRAVITY_CLIENTS),
            *(SkillRoot(gemini / client / "builtin" / "skills", f"{client} 内置技能", max_depth=1)
              for client in ANTIGRAVITY_CLIENTS),
        ],
        "qoder-cn": [
            SkillRoot(homes["qoder-cn"] / "skills", "Qoder CN 用户技能"),
            SkillRoot(GLOBAL_AGENTS, "共享技能"),
        ],
    }
    for profile in dsh_profiles(dsh):
        roots["dsh"].append(SkillRoot(profile / "skills", "配置档技能", flat_files=True))
        for name in ("cordis.yml", "cordis.patch.yml"):
            roots["dsh"].extend(dsh_custom_roots(profile / name))

    for path in workbuddy.glob("*/skills"):
        roots["workbuddy"].append(SkillRoot(path, "账户技能"))

    for path in qianwen.glob("*/skills"):
        roots["qwen"].append(qianwen_root(path))
        roots["qwen"].extend(installed_plugins(path.parent / "plugins" / "installed_plugins.json"))

    for platform, groups in projects.items():
        for project in groups:
            for path in project["paths"]:
                workspace = Path(path)
                candidates = repository_paths(workspace) if platform in ("codex", "antigravity") else [workspace]
                for directory in candidates:
                    for folder in PROJECT_SKILL_DIRS[platform]:
                        roots[platform].append(SkillRoot(
                            directory / folder / "skills", "项目技能", flat_files=platform == "dsh",
                            project_id=project["id"], max_depth=1 if platform == "antigravity" else None,
                        ))

    additional = read_json_object(HERE / "skill-roots.json")
    for platform, paths in roots.items():
        configured = additional.get(platform)
        if isinstance(configured, list):
            for value in configured:
                path = known_dir(value)
                if path:
                    paths.append(SkillRoot(path, "附加技能目录", flat_files=platform == "dsh"))
    return roots


def workbuddy_overrides():
    value = read_json_object(workbuddy_config_dir() / "settings.json").get("skillOverrides")
    return value if isinstance(value, dict) else {}


def qwen_enabled_map(root: Path):
    states = {}
    for filename in (".cloud-skills.json", ".local-skills.json"):
        for record in skill_records(root / filename):
            folder = qwen_record_folder(record, root)
            if folder:
                states[folder] = record.get("enabled") is not False
    return states


def is_plugin_root(root):
    return root.label in ("已安装插件", "Codex 已安装插件", "Codex 内置技能") or any(
        part.casefold() in ("plugins", "connectors") for part in root.path.parts)


def parked_links(root):
    return root.with_name(f"{OFF_PREFIX}links-{root.name}")


def platform_definitions(root, allow_links):
    for file in skill_definitions(root.path, root.flat_files, root.excluded_folders,
                                  include_disabled=True, max_depth=root.max_depth):
        relative = file.relative_to(root.path)
        alias = allow_links and len(relative.parts) == 2 and relative.name.casefold() == "skill.md"
        yield file, root.path, file.parent.name if alias and file.parent.is_symlink() else "", False
    if not allow_links:
        return
    parked = parked_links(root.path)
    if not parked.is_dir() or parked.is_symlink():
        return
    for link in parked.iterdir():
        if not link.is_symlink():
            continue
        try:
            target = root.path / link.readlink()
            file = target / "SKILL.md"
            if not file.is_file():
                file = target / (OFF_PREFIX + "SKILL.md")
            if file.is_file():
                yield file, target.parent, link.name, True
        except OSError:
            continue


def scan_platforms(known_roots, openbot_copies, projects):
    overrides = workbuddy_overrides()
    shared = (GLOBAL_AGENTS.resolve(), GLOBAL_CLAUDE.resolve())
    platforms = []
    for platform, (label, aliases) in PLATFORMS.items():
        skills, paths = [], []
        sources, seen_files = {}, {}
        for root in known_roots[platform]:
            try:
                normalized = root.path.resolve(strict=True)
                if not normalized.is_dir():
                    continue
            except (OSError, RuntimeError):
                continue
            _, project_ids = sources.setdefault(normalized, (root, set()))
            if root.project_id:
                project_ids.add(root.project_id)
        for root, project_ids in sources.values():
            paths.append(str(root.path))
            qwen_states = qwen_enabled_map(root.path) if platform == "qwen" else {}
            plugin = is_plugin_root(root)
            for file, source_path, alias, parked in platform_definitions(root, platform in LINK_SKILL_PLATFORMS):
                try:
                    normalized_file = file.resolve(strict=True)
                except (OSError, RuntimeError):
                    continue
                key = root.path.resolve() / alias if alias else normalized_file
                if key in seen_files:
                    item = seen_files[key]
                    item["projectIds"] = sorted(set(item["projectIds"]) | project_ids)
                else:
                    item = skill_from_file(file, source_path, f"platform:{platform}", root.label, True)
                    item["projectIds"] = sorted(project_ids)
                    seen_files[key] = item
                    folder = (alias or file.relative_to(root.path).parts[0]).casefold()
                    if folder in root.search_aliases:
                        item["searchAliases"] = root.search_aliases[folder]
                    mechanism, mode = "file", ""
                    if alias:
                        mechanism = "link"
                        item["relativePath"] = f"{alias}/SKILL.md"
                        item["disabled"] = parked
                    elif platform == "qwen" and folder in qwen_states:
                        item["disabled"] = item["disabled"] or not qwen_states[folder]
                        mechanism = "qwen"
                    elif platform == "workbuddy" and not (plugin or project_ids or (file.parent / FOLDER_ORIGIN).is_file()):
                        mechanism = "workbuddy"
                        override = overrides.get(item["name"])
                        if override in ("on", "name-only", "user-invocable-only", "off"):
                            mode = override
                            item["disabled"] = item["disabled"] or override == "off"
                    item["plugin"] = plugin
                    item["injection"] = {
                        "scope": f"platform:{platform}",
                        "relativePath": item["relativePath"],
                        "root": str(root.path),
                        "enabled": not item["disabled"],
                        "mechanism": mechanism,
                        "mode": mode,
                        "source": root.label,
                        "plugin": plugin,
                    }
                    if mechanism == "file":
                        item["injection"].update(
                            fileKey=active_definition(normalized_file),
                            shared=(len(item["projectIds"]) > 1 or AGENTS_DIR in normalized_file.parents
                                    or any(location in normalized_file.parents for location in shared)),
                        )
                    skills.append(item)
        platforms.append({
            "id": platform, "label": label, "aliases": aliases, "paths": paths, "skills": skills,
            "projects": projects.get(platform, []),
            "count": len(skills) + (len(openbot_copies) if platform == "openbot" else 0),
        })
    uses = {}
    for platform in platforms:
        for skill in platform["skills"]:
            injection = skill["injection"]
            if key := injection.get("fileKey"):
                uses.setdefault(key, []).append(injection)
    for group in uses.values():
        if len({injection["scope"] for injection in group}) > 1:
            for injection in group:
                injection["shared"] = True
    return platforms


# ---------------------------------------------------------------- agent 名单

def agent_profiles():
    """从 openbot.db 读 agent 名字；失败就返回空。"""
    info = {}
    if not DB_PATH.is_file():
        return info
    try:
        uri = "file:" + DB_PATH.as_posix().replace("?", "%3f").replace("#", "%23") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=3)
        try:
            rows = con.execute("select agent_json from projection_agents").fetchall()
        finally:
            con.close()
        for (raw,) in rows:
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            aid = data.get("id")
            if aid:
                info[aid] = {
                    "name": data.get("name") or aid,
                    "title": data.get("title") or "",
                }
    except sqlite3.Error:
        pass
    return info


def skill_lock_path(agent_dir):
    return agent_dir / ".openbot" / "skills-lock.json"


def read_skill_lock(agent_dir, *, strict=False):
    try:
        raw = skill_lock_path(agent_dir).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("skills"), dict):
            raise ValueError("技能记录格式有误")
        return data, raw
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        if strict:
            raise ValueError("无法读取 OpenBot 的技能安装记录") from exc
    return {"skills": {}}, None


def read_lock(agent_dir: Path, *, strict=False):
    return read_skill_lock(agent_dir, strict=strict)[0]["skills"]


def entry_folders(entry):
    extra = entry.get("folders")
    return [entry.get("slug"), *(extra if isinstance(extra, list) else [])]


def lock_by_folder(entries):
    folders = {}
    for entry in entries.values():
        if not isinstance(entry, dict) or not isinstance(entry.get("slug"), str):
            continue
        for name in entry_folders(entry):
            if isinstance(name, str):
                folders[name.casefold()] = entry
    return folders


def add_injection_state(skills, scope, locked_folders):
    copies = {}
    for skill in skills:
        relative = skill["relativePath"].casefold()
        folder = relative.split("/", 1)[0]
        entry = locked_folders.get(folder)
        if entry:
            active = entry.get("enabled") is not False
            skill["nativeInjection"] = active
            skill["libraryId"] = entry.get("skillId", "")
            skill["injection"] = {"scope": scope, "relativePath": f"{entry['slug']}/SKILL.md", "enabled": active}
        else:
            copies.setdefault(relative, []).append(skill)
    for group in copies.values():
        first = group[0]
        states = {not skill["disabled"] for skill in group}
        injection = {
            "scope": scope,
            "relativePath": first["relativePath"],
            "enabled": states.pop() if len(states) == 1 else None,
        }
        if scope.startswith("global:"):
            injection.update(
                shared=True, fileKey=active_definition(Path(first["definition"]).resolve()),
            )
        for index, copy in enumerate(group):
            copy["injection"] = injection
            if index:
                copy["injectionMirror"] = True


def scan_agents(managed=()):
    profiles = agent_profiles()
    bundled = {s["relativePath"].casefold(): s for s in managed}
    agents = []
    if not AGENTS_DIR.is_dir():
        return agents
    for agent_dir in sorted(AGENTS_DIR.iterdir(), key=lambda p: p.name):
        if not agent_dir.is_dir() or not agent_dir.name.startswith("agent-"):
            continue
        aid = agent_dir.name
        meta = profiles.get(aid, {})
        label = meta.get("name") or aid
        scope = f"agent:{aid}"
        skills = scan_skills_dir(agent_dir / ".agents" / "skills", scope, label, include_disabled=True)
        primary = {s["relativePath"].casefold(): s for s in skills}
        for item in scan_skills_dir(agent_dir / ".claude" / "skills", scope, f"{label} · .claude",
                                    include_disabled=True):
            mirror = primary.get(item["relativePath"].casefold())
            if mirror:
                item["readOnly"] = True
            else:
                item["issues"].append("只在 .claude/skills")
            skills.append(item)
        locked_folders = lock_by_folder(read_lock(agent_dir))
        has_disabled = any(entry.get("enabled") is False for entry in locked_folders.values())
        native_disabled = scan_skills_dir(agent_dir / ".openbot" / "skills-disabled", scope, label,
                                         read_only=True) if has_disabled else []
        for item in native_disabled:
            folder = item["relativePath"].split("/", 1)[0].casefold()
            if locked_folders.get(folder, {}).get("enabled") is False:
                skills.append(item)
        add_injection_state(skills, scope, locked_folders)
        for item in skills:
            template = bundled.get(item["relativePath"].casefold())
            if template and "nativeInjection" not in item:
                item["injection"]["mechanism"] = "managed"
                directory = Path(item["path"])
                if (item["hash"] == template["hash"] or (directory / MANAGED_OWNER).is_file()
                        or (directory / (OFF_PREFIX + MANAGED_OWNER)).is_file()):
                    item["bundled"] = True
            item["tracked"] = "nativeInjection" in item or bool(item.get("bundled"))
        agents.append({
            "id": aid,
            "name": meta.get("name") or aid,
            "title": meta.get("title") or "",
            "path": str(agent_dir),
            "skills": skills,
            "untracked": sum(1 for s in skills if not s["tracked"]),
        })
    agents.sort(key=lambda a: (a["name"].lower(), a["id"]))
    return agents


# ---------------------------------------------------------------- 技能库 / 模板

def scan_store():
    out = []
    if not STORE_DIR.is_dir():
        return out
    for skill_dir in sorted(STORE_DIR.iterdir(), key=lambda p: p.name):
        if not skill_dir.is_dir():
            continue
        revs = [p for p in skill_dir.iterdir() if p.is_dir() and p.name.isdigit()]
        if not revs:
            continue
        rev = max(revs, key=lambda p: int(p.name))
        bundle = rev / "bundle.zip"
        item = {
            "skillId": skill_dir.name,
            "slug": "",
            "name": skill_dir.name,
            "description": "",
            "version": int(rev.name),
            "path": str(bundle if bundle.is_file() else rev),
            "scope": f"store:{skill_dir.name}",
            "scopeLabel": "技能库",
            "files": 0,
            "sizeKB": round(bundle.stat().st_size / 1024, 1) if bundle.is_file() else 0,
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(bundle.stat().st_mtime)) if bundle.is_file() else "",
            "hash": "",
            "revisionHashes": [],
            "issues": [],
        }
        if not bundle.is_file():
            item["issues"].append("缺 bundle.zip")
            out.append(item)
            continue
        try:
            with zipfile.ZipFile(bundle) as zf:
                names = zf.namelist()
                item["files"] = len(names)
                md_name = next((n for n in names if n.split("/")[-1].lower() == "skill.md"), None)
                if md_name:
                    definition = zf.read(md_name)
                    text = definition.decode("utf-8-sig", "replace")
                    fm, body = parse_front_matter(text)
                    parent = Path(md_name).parent.name
                    item["slug"] = parent if parent not in ("", ".") and SLUG_RE.match(parent) else ""
                    item["name"] = (fm.get("name") or item["slug"] or item["name"]).strip()
                    if not item["slug"]:
                        ascii_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", item["name"]).strip("-.").lower()
                        item["slug"] = ascii_slug if SLUG_RE.match(ascii_slug or "") else skill_dir.name
                    item["description"] = (fm.get("description") or first_paragraph(body)).strip()
                    item["hash"] = hashlib.sha256(definition).hexdigest()[:16]
                else:
                    item["issues"].append("包里没有 SKILL.md")
        except (zipfile.BadZipFile, OSError):
            item["issues"].append("bundle.zip 读不了")
        for older in revs:
            if older == rev:
                continue
            try:
                with zipfile.ZipFile(older / "bundle.zip") as zf:
                    name = next((n for n in zf.namelist() if n.rsplit("/", 1)[-1].lower() == "skill.md"), None)
                    if name:
                        item["revisionHashes"].append(hashlib.sha256(zf.read(name)).hexdigest()[:16])
            except (zipfile.BadZipFile, OSError):
                continue
        out.append(item)
    out.sort(key=lambda x: x["name"].lower())
    return out


def injection_location(skill, label=None):
    return {
        "label": label or skill["scopeLabel"],
        "path": skill.get("definition", skill["path"]),
        "injection": skill["injection"],
    }


def set_locations(skill, locations):
    controls = {}
    for location in locations:
        injection = location["injection"]
        key = (injection["scope"], injection.get("root"), injection["relativePath"].casefold())
        controls.setdefault(key, location)
    skill["locations"] = list(controls.values())


def link_catalog(store, managed, agents, globals_):
    library_ids = {skill["skillId"] for skill in store}
    by_id, by_hash = {}, {}
    managed_by_agent = {}
    for agent in agents:
        origins = {}
        workspace = Path(agent["path"])
        slots = {}
        for skill in agent["skills"]:
            relative = skill["relativePath"]
            if skill["injection"].get("mechanism") == "managed":
                slots.setdefault(relative.casefold(), skill)
            library_id = skill.get("libraryId")
            folder, separator, _ = relative.partition("/")
            if not library_id and separator and "nativeInjection" not in skill:
                root = next((p for p in skill_dirs(workspace) if p in Path(skill["path"]).parents), None)
                key = (root, folder)
                if root and key not in origins:
                    origins[key] = read_json_object(root / folder / LIBRARY_ORIGIN).get("skillId")
                library_id = origins.get(key)
            location = injection_location(skill, agent["name"])
            if isinstance(library_id, str) and library_id in library_ids:
                by_id.setdefault(library_id, []).append(location)
            elif not library_id and skill["hash"]:
                by_hash.setdefault(skill["hash"], []).append(location)
        managed_by_agent[agent["id"]] = slots
    for group in globals_:
        for skill in group["skills"]:
            if skill["hash"]:
                by_hash.setdefault(skill["hash"], []).append(injection_location(skill, group["label"]))
    for skill in store:
        locations = list(by_id.get(skill["skillId"], ()))
        for digest in {skill["hash"], *skill.pop("revisionHashes")}:
            locations.extend(by_hash.get(digest, ()))
        set_locations(skill, locations)
    for template in managed:
        relative = template["relativePath"]
        locations = []
        for agent in agents:
            copy = managed_by_agent[agent["id"]].get(relative.casefold())
            if copy:
                label = agent["name"] if copy.get("bundled") else f"{agent['name']} · 同名技能"
                locations.append(injection_location(copy, label))
            else:
                locations.append({
                    "label": agent["name"],
                    "path": str(Path(agent["path"]) / ".agents" / "skills" / relative),
                    "injection": {"scope": f"agent:{agent['id']}", "relativePath": relative,
                                  "enabled": True, "mechanism": "managed", "mode": "pending"},
                })
        set_locations(template, locations)


def inventory():
    managed = scan_skills_dir(MANAGED_DIR, "managed", "OpenBot 内置模板")
    agents = scan_agents(managed)
    sessions = openbot_sessions(DB_PATH)
    for agent in agents:
        agent["sessions"] = sessions.get(agent["id"], [])
    globals_ = [
        {
            "scope": "global:agents",
            "label": "全局 ~/.agents/skills",
            "path": str(GLOBAL_AGENTS),
            "skills": scan_skills_dir(GLOBAL_AGENTS, "global:agents", "全局",
                                      flat_files=True, include_disabled=True),
        },
        {
            "scope": "global:claude",
            "label": "全局 ~/.claude/skills",
            "path": str(GLOBAL_CLAUDE),
            "skills": scan_skills_dir(GLOBAL_CLAUDE, "global:claude", "全局（.claude）", include_disabled=True),
        },
    ]
    store = scan_store()
    installed = [s for a in agents for s in a["skills"]] + [s for g in globals_ for s in g["skills"]]
    for group in globals_:
        add_injection_state(group["skills"], group["scope"], {})
    link_catalog(store, managed, agents, globals_)
    openbot_copies = installed + store + managed
    homes = tool_homes()
    projects = tool_projects(homes)
    targets = install_targets(homes, projects, agents)
    platforms = scan_platforms(catalog_roots(homes, projects), openbot_copies, projects)
    platform_skills = [s for platform in platforms for s in platform["skills"]]
    folders, folder_error = [], ""
    try:
        folders = scan_registered_folders(targets, installed + platform_skills)
    except (OSError, ValueError, KeyError, TypeError):
        folder_error = "无法读取技能文件夹记录"
    every = openbot_copies + platform_skills + [skill for folder in folders for skill in folder["skills"]]
    category_error = classify_skills(every)
    by_hash: dict[str, int] = {}
    for s in every:
        if s["hash"]:
            by_hash[s["hash"]] = by_hash.get(s["hash"], 0) + 1
    for s in every:
        s["copies"] = by_hash.get(s["hash"], 1) if s["hash"] else 1
        if injection := s.get("injection"):
            injection["id"] = injection_source_id(injection)

    scope_error = ""
    try:
        scope_overrides = read_scope_overrides()
    except (OSError, sqlite3.Error):
        scope_overrides = {}
        scope_error = "无法读取单独的注入设置，请检查 injection-scopes.sqlite3。"

    return {
        "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        "roots": {
            "agents": str(AGENTS_DIR),
            "db": str(DB_PATH),
            "globalAgents": str(GLOBAL_AGENTS),
            "globalClaude": str(GLOBAL_CLAUDE),
            "store": str(STORE_DIR),
            "managed": str(MANAGED_DIR),
            "trash": str(TRASH_DIR),
        },
        "agents": agents,
        "folders": folders,
        "installTargets": [target.summary() for target in targets.values()],
        "folderError": folder_error,
        "globals": globals_,
        "store": store,
        "managed": managed,
        "platforms": platforms,
        "scopeOverrides": scope_overrides,
        "scopeError": scope_error,
        "codexScopeCommand": codex_scope_command(),
        "categoryNames": CATEGORY_NAMES,
        "categoryError": category_error,
        "batchLimit": BATCH_LIMIT,
        "stats": {
            "agents": len(agents),
            "copies": len(every),
            "unique": len({s["hash"] or (s["scope"], s.get("definition", s["path"])) for s in every}),
            "store": len(store),
            "managed": len(managed),
        },
    }


# ---------------------------------------------------------------- 操作

def registered_folders():
    try:
        value = json.loads(FOLDERS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict) or any(
        not isinstance(record, dict) or not isinstance(record.get("path"), str)
        or not isinstance(record.get("installs"), dict) for record in value.values()
    ):
        raise ValueError("技能文件夹记录格式有误")
    return value


def write_json(path, data, expected=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}-",
                                     delete=False, mode="w", encoding="utf-8") as file:
        pending = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.close()
            if expected is not None and path.read_bytes() != expected:
                raise ValueError("OpenBot 技能状态刚有变动，请重新扫描后再操作")
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def injection_source_id(injection):
    """Identify the installation slot, including when its definition is parked or edited."""
    key = (
        injection["scope"],
        os.path.normcase(injection.get("root") or ""),
        os.path.normcase(injection["relativePath"]),
    )
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]


def read_scope_overrides():
    if not INJECTION_SCOPES_DB.exists():
        return {}
    overrides = {}
    uri = INJECTION_SCOPES_DB.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        for scope, source, enabled in db.execute("SELECT view, source, enabled FROM scope_injection"):
            overrides.setdefault(scope, {})[source] = bool(enabled)
    return overrides


def skills_for_scope(data, scope):
    if not isinstance(scope, str):
        raise ValueError("请选择工具、助手、项目或会话")
    parts = scope.split(":")
    kind = parts[0]
    if len(parts) != {"platform": 2, "agent": 2, "project": 3, "session": 4}.get(kind):
        raise ValueError("请选择工具、助手、项目或会话")
    tool = "openbot" if kind == "agent" else parts[1]
    platform = next((item for item in data["platforms"] if item["id"] == tool), None)
    if platform is None or (kind == "project" and tool == "openbot"):
        raise ValueError("找不到这个工具或项目")

    shared = [skill for skill in platform["skills"] if not skill["projectIds"]]
    if tool == "openbot":
        shared = [skill for group in data["globals"] for skill in group["skills"]]
    if kind == "platform":
        return shared + platform["skills"] if tool == "openbot" else shared

    groups = data["agents"] if tool == "openbot" else platform["projects"]
    group_id = parts[2] if kind == "session" else parts[-1]
    group = next((item for item in groups if item["id"] == group_id), None)
    if group is None:
        raise ValueError("找不到这个助手或项目，请重新扫描")
    if kind == "session" and not any(item["id"] == parts[3] for item in group["sessions"]):
        raise ValueError("找不到这个会话，请重新扫描")
    own = group["skills"] if tool == "openbot" else [
        skill for skill in platform["skills"] if group["id"] in skill["projectIds"]
    ]
    return own + shared


def update_scope_injection(data, snapshot=None):
    scope, items, enabled = data.get("view"), data.get("items"), data.get("enabled")
    if "enabled" not in data or (enabled is not None and type(enabled) is not bool):
        raise ValueError("请选择开启、关闭或恢复来源默认")
    if not isinstance(items, list) or not 1 <= len(items) <= BATCH_LIMIT:
        raise ValueError(f"请选择 1 到 {BATCH_LIMIT} 个注入位置")
    if not all(isinstance(item, str) and re.fullmatch(r"[a-f0-9]{24}", item) for item in items):
        raise ValueError("注入位置格式有误")

    # Validate against this view, never pass a scoped edit through to the source mutators.
    if snapshot is None:
        snapshot = inventory()
    allowed = {skill["injection"]["id"] for skill in skills_for_scope(snapshot, scope)
               if "injection" in skill}
    unique = set(items)
    if not unique <= allowed:
        raise ValueError("有技能已不在这个范围，请重新扫描")
    try:
        with closing(sqlite3.connect(INJECTION_SCOPES_DB, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS scope_injection (
                view TEXT NOT NULL, source TEXT NOT NULL,
                enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                PRIMARY KEY (view, source)
            )""")
            if enabled is None:
                cursor = db.executemany("DELETE FROM scope_injection WHERE view = ? AND source = ?",
                                        ((scope, source) for source in unique))
            else:
                cursor = db.executemany("""INSERT INTO scope_injection VALUES (?, ?, ?)
                    ON CONFLICT (view, source) DO UPDATE SET enabled = excluded.enabled
                    WHERE enabled <> excluded.enabled
                """, ((scope, source, int(enabled)) for source in unique))
            changed = cursor.rowcount
            current = {source: bool(value) for source, value in db.execute(
                "SELECT source, enabled FROM scope_injection WHERE view = ?", (scope,),
            )}
    except sqlite3.Error as exc:
        raise ValueError("无法保存单独的注入设置，请检查 injection-scopes.sqlite3。") from exc
    return {"ok": True, "changed": changed, "skipped": len(unique) - changed,
            "scopeOverrides": {scope: current}}


def codex_scope_command():
    args = [sys.executable, str(HERE / "server.py"), "--codex-scope"]
    if os.name == "nt":
        return "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in args)
    return shlex.join(args)


def codex_executable():
    configured = os.environ.get("SKILLS_CONSOLE_CODEX")
    found = shutil.which(configured or "codex")
    if found and (os.name != "nt" or Path(found).suffix.casefold() == ".exe"):
        return found
    if not configured and os.name == "nt":
        runtimes = APPDATA / "OpenBot" / "provider-runtimes" / "codex"
        candidates = list(runtimes.glob("win*/*/bin/codex.exe"))
        if candidates:
            return str(max(candidates, key=lambda path: path.stat().st_mtime))
    raise ValueError("找不到 Codex CLI，请将其加入 PATH 或用 SKILLS_CONSOLE_CODEX 指定可执行文件")


def codex_skill_config(executable, cwd, env):
    """Read the merged skill settings through Codex, including trusted project settings."""
    requests = (
        {"id": 0, "method": "initialize",
         "params": {"clientInfo": {"name": "skills-console", "version": VERSION}}},
        {"method": "initialized"},
        {"id": 1, "method": "config/read", "params": {"includeLayers": False, "cwd": str(cwd)}},
    )
    with subprocess.Popen([executable, "app-server"], cwd=cwd, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8") as process:
        timer = threading.Timer(12, process.kill)
        timer.start()
        try:
            for request in requests:
                process.stdin.write(json.dumps({"jsonrpc": "2.0", **request}) + "\n")
            process.stdin.flush()
            for line in process.stdout:
                response = json.loads(line)
                if response.get("id") == 1:
                    config = response.get("result", {}).get("config")
                    if isinstance(config, dict):
                        return (config.get("skills") or {}).get("config") or []
                    break
        finally:
            timer.cancel()
            process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
    raise ValueError("无法读取 Codex 的技能配置，已取消这次启动")


def encode_codex_skill_config(entries):
    rows = []
    for entry in entries:
        values = [f"{key}={json.dumps(entry[key], ensure_ascii=False)}" for key in ("name", "path") if key in entry]
        if len(values) != 1 or type(entry.get("enabled")) is not bool:
            raise ValueError("Codex 返回了无法保留的技能设置")
        values.append("enabled=" + str(entry["enabled"]).lower())
        rows.append("{" + ",".join(values) + "}")
    return "skills.config=[" + ",".join(rows) + "]"


def run_codex_scope(scope):
    kind, separator, tool = scope.partition(":")
    if not separator or tool.split(":")[0] != "codex":
        raise ValueError("请选择管理台中的 Codex 工具、项目或会话")
    snapshot = inventory()
    skills = skills_for_scope(snapshot, scope)
    if snapshot["scopeError"]:
        raise ValueError(snapshot["scopeError"])
    policy = snapshot["scopeOverrides"].get(scope, {})

    home = tool_homes()["codex"]
    cwd, sid = Path.cwd(), ""
    if kind != "platform":
        _, _, project_id, *session_ids = scope.split(":")
        project = next((row for row in codex_projects(home, include_runtime=True) if row["id"] == project_id), None)
        if project is None:
            raise ValueError("找不到这个 Codex 项目")
        if session_ids:
            session = next((row for row in project["sessions"] if row["id"] == session_ids[0]), None)
            if not session or not re.fullmatch(r"[a-fA-F0-9-]{36}", session.get("runtimeId", "")):
                raise ValueError("找不到可以在 CLI 恢复的本机会话")
            sid = session["runtimeId"]
            if session.get("cwd"):
                cwd = Path(session["cwd"])
            elif project["paths"]:
                cwd = Path(project["paths"][0])
        elif project["paths"]:
            cwd = Path(project["paths"][0])
        else:
            raise ValueError("这个项目没有可打开的本机目录")
    if not cwd.is_dir():
        raise ValueError("找不到该范围的工作目录")

    executable = codex_executable()
    env = {**os.environ, "CODEX_HOME": str(home)}
    command = [executable, *(["resume", sid] if sid else []), "--cd", str(cwd)]
    overrides = {}
    for skill in skills:
        source = skill["injection"]
        if source["id"] not in policy:
            continue
        path = Path(source["root"], source["relativePath"])
        if not path.is_file():
            if policy[source["id"]]:
                print(f"技能来源已关闭或移走，Codex 无法加载：{skill['name']}", file=sys.stderr)
            continue
        overrides[str(path)] = policy[source["id"]]
    if overrides:
        entries = codex_skill_config(executable, cwd, env)
        command += ["--config", encode_codex_skill_config(entries + [
            {"path": path, "enabled": enabled} for path, enabled in overrides.items()
        ])]
    if os.name == "nt" and len(subprocess.list2cmdline(command).encode("utf-16-le")) >= 65534:
        raise ValueError("该范围的技能设置超过 Windows 单次命令长度，请减少单独设置的技能数")
    return subprocess.call(command, cwd=cwd, env=env)


def update_skill_categories(data):
    key = data.get("key")
    labels = data.get("categories")
    if not isinstance(key, str) or not key:
        raise ValueError("缺少技能分类标识")
    if "categories" not in data or (labels is not None and not valid_categories(labels)):
        raise ValueError("请选择 1 到 2 个分类")
    overrides, original = read_category_overrides()
    current = inventory()
    groups = current["agents"] + current["globals"] + current["platforms"] + current["folders"]
    skills = current["store"] + current["managed"] + [skill for group in groups for skill in group["skills"]]
    target = next((skill for skill in skills if skill["categoryKey"] == key), None)
    if target is None:
        raise ValueError("找不到该技能，重新扫描后再试")
    group_id = target["hash"] or key
    related = [skill for skill in skills if (skill["hash"] or skill["categoryKey"]) == group_id]
    keys = sorted({skill["categoryKey"] for skill in related})
    updated = overrides.copy()
    for related_key in keys:
        updated.pop(related_key, None)
        if labels is not None:
            updated[related_key] = labels
    if updated != overrides:
        write_json(CATEGORIES_FILE, {"version": 1, "overrides": updated}, expected=original)
    return {"ok": True, "keys": keys, "categories": labels or automatic_categories(related),
            "categoryManual": labels is not None}


def save_folders(folders, expected=None):
    write_json(FOLDERS_FILE, folders, expected=expected)


@dataclass(frozen=True)
class InstallTarget:
    id: str
    platform: str
    label: str
    roots: tuple[Path, ...]
    view: str
    workspace: Path | None = None

    def summary(self):
        return {"id": self.id, "platform": self.platform, "label": self.label, "view": self.view,
                "path": str(self.roots[0])}


def install_targets(homes=None, projects=None, agents=None):
    homes = tool_homes() if homes is None else homes
    projects = tool_projects(homes) if projects is None else projects
    if agents is None:
        profiles = agent_profiles()
        agents = [{"id": path.name, "name": profiles.get(path.name, {}).get("name") or path.name}
                  for path in AGENTS_DIR.glob("agent-*") if path.is_dir()]
    targets = {}
    for agent in sorted(agents, key=lambda item: item["name"].casefold()):
        aid, name = agent["id"], agent["name"]
        try:
            workspace = agent_skill_root(aid)
        except ValueError:
            continue
        targets[aid] = InstallTarget(aid, "openbot", name, tuple(skill_dirs(workspace)), "agent:" + aid, workspace)
    for platform, root in user_install_roots(homes).items():
        view = "platform:" + platform
        label = "用户技能 · Qwen Code" if platform == "qwen" else "用户技能"
        targets[view] = InstallTarget(view, platform, label, (root,), view)
        for project in projects[platform]:
            view = f"project:{platform}:{project['id']}"
            for value in project["paths"]:
                directory = Path(value)
                if not directory.is_dir():
                    continue
                directory = directory.resolve()
                root = directory / PROJECT_SKILL_DIRS[platform][0] / "skills"
                key = hashlib.sha256(os.path.normcase(directory).encode("utf-8")).hexdigest()[:16]
                target_id = f"{view}:{key}"
                label = project["name"]
                if len(project["paths"]) > 1:
                    label += f" · {directory.name}"
                targets[target_id] = InstallTarget(target_id, platform, label, (root,), view)
    return targets


def selected_install_targets(value, targets):
    if not isinstance(value, list) or any(not isinstance(key, str) or key not in targets for key in value):
        raise ValueError("安装位置无效，请重新扫描")
    unique = {}
    for key in value:
        target = targets[key]
        unique.setdefault(target.roots, target)
    return unique.values()


def folder_definitions(root):
    definitions = {}
    for md in skill_definitions(root, include_disabled=True, confined=True):
        relative = md.with_name(definition_name(md.name)).relative_to(root).as_posix()
        if relative not in definitions or md.name == definition_name(md.name):
            definitions[relative] = md
    return definitions


def scan_registered_folders(targets, installed):
    controls = {}
    slots = {}
    for skill in installed:
        if "injection" in skill:
            controls.setdefault(os.path.normcase(skill["definition"]), skill)
            key = (skill["scope"], os.path.normcase(skill["definition"]))
            slots.setdefault(key, skill)
    result = []
    for folder_id, record in registered_folders().items():
        root = Path(record["path"])
        available = root.is_dir()
        name = root.name or str(root)
        skills = [skill_from_file(md, root, f"folder:{folder_id}", name, True)
                  for md in folder_definitions(root).values()] if available else []
        locations = {skill["relativePath"]: [] for skill in skills}
        for skill in skills:
            source = controls.get(os.path.normcase(skill["definition"]))
            if source:
                locations[skill["relativePath"]].append(injection_location(source))
        copies = []
        for target_id, bindings in record["installs"].items():
            target = targets.get(target_id)
            if not target:
                continue
            scope = target.view if target.workspace else "platform:" + target.platform
            items = {}
            label = target.label if target.workspace else f"{PLATFORMS[target.platform][0]} · {target.label}"
            for relative, slug in bindings.items():
                for root_path in target.roots:
                    active = root_path / slug / Path(relative).name
                    off = active.with_name(OFF_PREFIX + active.name)
                    item = slots.get((scope, os.path.normcase(active))) or slots.get((scope, os.path.normcase(off)))
                    if item and "nativeInjection" not in item and not item.get("bundled"):
                        items[slug] = item
                        if relative in locations:
                            locations[relative].append(injection_location(item, label))
                        break
            if items:
                copies.append({"targetId": target_id, "name": label, "skills": list(items.values())})
        for skill in skills:
            set_locations(skill, locations[skill["relativePath"]])
        result.append({"id": folder_id, "path": str(root), "name": name, "available": available,
                       "skills": skills, "copies": copies})
    return result


def agent_skill_root(agent_id):
    if not agent_id.startswith("agent-") or not SLUG_RE.fullmatch(agent_id):
        raise ValueError("找不到这个 agent")
    workspace = AGENTS_DIR / agent_id
    if not workspace.is_dir() or workspace.resolve() != workspace.absolute():
        raise ValueError("找不到这个 agent 的技能目录")
    return workspace


def skill_dirs(workspace):
    return [workspace / provider / "skills" for provider in (".agents", ".claude")]


def check_real_path(path):
    if path.resolve() != path.absolute():
        raise ValueError("这个技能路径指向其他目录，无法在这里修改")


class MoveRollbackError(OSError):
    pass


def rename_paths(moves):
    done = []
    try:
        for source, target in moves:
            if target.exists():
                raise FileExistsError(f"已有同名文件：{target.name}")
            source.rename(target)
            done.append((source, target))
    except OSError:
        errors = []
        for source, target in reversed(done):
            try:
                target.rename(source)
            except OSError as exc:
                errors.append(str(exc))
        if errors:
            raise MoveRollbackError("有技能文件无法复位：" + errors[0])
        raise


def set_managed_injection(workspace, path, enabled):
    template = MANAGED_DIR / path
    stage = Path(tempfile.mkdtemp(dir=workspace, prefix=".skills-manager-"))
    keep_stage = False
    try:
        moves = []
        for index, root in enumerate(skill_dirs(workspace)):
            active = root / path
            archive = active.with_name(OFF_PREFIX + active.name)
            marker = active.with_name(MANAGED_OWNER)
            parked_marker = marker.with_name(OFF_PREFIX + marker.name)
            block = active / MANAGED_BLOCK
            for entry in (active, archive, marker, parked_marker):
                check_real_path(entry)
            blocked = active.is_dir() and block.is_file()
            if blocked:
                check_real_path(block)
                if any(child != block for child in active.iterdir()):
                    raise ValueError(f"停用位置有其他文件：{active}")
            if active.exists() and not (active.is_file() or blocked):
                raise ValueError(f"技能位置已被其他文件夹占用：{active}")
            if (archive.exists() and (not archive.is_file() or active.is_file())
                    or marker.exists() and (not marker.is_file() or blocked)
                    or parked_marker.exists() and (not parked_marker.is_file() or marker.exists())):
                raise ValueError(f"技能副本或停用备份有冲突：{active.parent}")
            if (enabled and active.is_file()) or (not enabled and blocked):
                continue

            active.parent.mkdir(parents=True, exist_ok=True)
            pending = stage / str(index)
            pending.mkdir()
            if enabled and blocked:
                moves.append((active, pending / "block"))
            if not active.is_file() and not archive.is_file():
                definition = pending / "definition"
                shutil.copyfile(template, definition)
                moves.append((definition, active if enabled else archive))
                if not marker.exists() and not parked_marker.exists():
                    ownership = pending / "ownership"
                    ownership.write_bytes((json.dumps({
                        "managedBy": "openbot", "slug": path.parts[0], "version": 1,
                    }, separators=(",", ":")) + "\n").encode("utf-8"))
                    moves.append((ownership, marker if enabled else parked_marker))
            elif enabled:
                moves.append((archive, active))
            elif active.is_file():
                moves.append((active, archive))

            if enabled:
                if parked_marker.is_file():
                    moves.append((parked_marker, marker))
            else:
                if marker.is_file():
                    moves.insert(0, (marker, parked_marker))
                # OpenBot preserves an occupied target without its ownership marker.
                # A directory at SKILL.md gives providers no skill definition to load.
                placeholder = pending / "block"
                placeholder.mkdir()
                (placeholder / MANAGED_BLOCK).touch()
                moves.append((placeholder, active))
        rename_paths(moves)
        return bool(moves)
    except MoveRollbackError as exc:
        keep_stage = True
        raise OSError(f"{exc}。文件已保留在 {stage}") from exc
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)


def native_hashes_by_folder(entry, names):
    files = entry.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("这个技能缺少安装时的文件校验记录")
    hashes = {name: {} for name in names}
    children = {name.casefold(): name for name in names[1:]}
    for relative, digest in files.items():
        first, separator, rest = relative.partition("/")
        folder = children.get(first.casefold()) if separator else None
        hashes[folder or names[0]][rest if folder else relative] = digest
    return hashes


def native_file_hashes(root):
    if not root.is_dir():
        raise ValueError(f"找不到技能文件夹 {root.name}")
    hashes = {}
    for path in root.rglob("*"):
        check_real_path(path)
        if path.is_file():
            digest = file_hash(path, 64)
            if not digest:
                raise ValueError(f"无法读取技能文件 {path.name}")
            hashes[path.relative_to(root).as_posix()] = digest
    if not any(name.casefold() == "skill.md" for name in hashes):
        raise ValueError(f"技能文件夹 {root.name} 缺少 SKILL.md")
    return hashes


def set_native_injection(workspace, document, original, entry, enabled):
    if (entry.get("enabled") is not False) == enabled:
        return False
    if document.get("version", 1) != 1:
        raise ValueError("这个 OpenBot 安装记录版本暂不支持切换")
    names = entry_folders(entry)
    if not all(isinstance(name, str) and SLUG_RE.fullmatch(name) and not name.startswith(".")
               and not name.endswith(".") and not Path(name).is_reserved() for name in names):
        raise ValueError("技能安装目录无效")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("技能安装记录有重复目录")

    lock_path = skill_lock_path(workspace)
    check_real_path(lock_path)
    archives = lock_path.parent / "skills-disabled"
    expected = native_hashes_by_folder(entry, names) if not enabled else {}
    stage = Path(tempfile.mkdtemp(dir=lock_path.parent, prefix=".skills-manager-"))
    keep_stage = False
    try:
        moves = []
        for index, name in enumerate(names):
            active = [root / name for root in skill_dirs(workspace)]
            archive = archives / name
            staged = stage / str(index)
            for path in [*active, archive]:
                check_real_path(path)
            if enabled:
                if any(path.exists() for path in active):
                    raise ValueError(f"目标已有同名技能 {name}，无法恢复")
                native_file_hashes(archive)
                shutil.copytree(archive, staged)
                moves.extend(zip((archive, staged), active))
            else:
                if archive.exists():
                    raise ValueError(f"已有停用备份 {name}，请先检查 OpenBot 的技能状态")
                current = [path for path in active if path.exists()]
                if not current:
                    raise ValueError(f"找不到已安装的技能 {name}")
                if any(native_file_hashes(path) != expected[name] for path in current):
                    raise ValueError(f"技能 {name} 的文件与安装版本不同，请先在 OpenBot 中检查该技能")
                moves.extend(zip(current, (archive, staged)))

        for _, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
        if lock_path.read_bytes() != original:
            raise ValueError("OpenBot 技能状态刚有变动，请重新扫描后再操作")
        rename_paths(moves)
        try:
            if enabled:
                entry.pop("enabled", None)
            else:
                entry["enabled"] = False
            write_json(lock_path, document, expected=original)
        except (OSError, ValueError):
            try:
                rename_paths([(target, source) for source, target in reversed(moves)])
            except OSError as exc:
                raise MoveRollbackError("技能状态保存失败，部分文件无法复位") from exc
            raise
    except MoveRollbackError as exc:
        keep_stage = True
        raise OSError(f"{exc}。文件已保留在 {stage}") from exc
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)
    return True


def platform_root_path(platform, value, known_roots=None):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("缺少技能目录，重新扫描后再试")
    try:
        candidate = Path(value).resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("技能目录不存在，重新扫描后再试")
    roots = catalog_roots() if known_roots is None else known_roots
    for meta in roots.get(platform) or []:
        try:
            if meta.path.resolve(strict=True) == candidate:
                return candidate, meta
        except (OSError, RuntimeError):
            continue
    raise ValueError("这个目录不属于该工具的技能来源，重新扫描后再试")


def set_file_injection(active: Path, enabled):
    name = active.name
    disabled = active.with_name(OFF_PREFIX + name) if name.casefold() == "skill.md" \
        else active.with_name(name + OFF_SUFFIX)
    for path in (active, disabled):
        check_real_path(path)
    if active.exists() and disabled.exists():
        raise ValueError("该目录同时有启用和关闭两份技能说明，请先处理同名文件")
    source, target = (disabled, active) if enabled else (active, disabled)
    if not source.is_file():
        if target.is_file():
            return False
        raise ValueError("找不到这个技能说明，重新扫描后再试")
    rename_paths([(source, target)])
    return True


def set_link_injection(base, folder, enabled):
    active = base / folder
    parking = parked_links(base)
    inactive = parking / folder
    check_real_path(parking)
    source, target = (inactive, active) if enabled else (active, inactive)
    if source.is_symlink():
        if target.exists() or target.is_symlink():
            raise ValueError("技能目录已有同名文件，无法切换链接")
        if enabled:
            original = base / source.readlink()
            if not (original / "SKILL.md").is_file():
                raise ValueError("链接的技能说明尚未开启，请先在原来源恢复")
        else:
            if not (source / "SKILL.md").is_file():
                raise ValueError("这个链接的技能说明不可用")
            parking.mkdir(exist_ok=True)
        rename_paths([(source, target)])
        if enabled:
            try:
                parking.rmdir()
            except OSError:
                pass
        return True
    if target.is_symlink():
        if enabled and not (target / "SKILL.md").is_file():
            raise ValueError("链接的技能说明尚未开启，请先在原来源恢复")
        return False
    raise ValueError("找不到这个技能链接，重新扫描后再试")


def set_workbuddy_override(name, enabled, *, preserve_active=False):
    path = workbuddy_config_dir() / "settings.json"
    raw = path.read_bytes() if path.is_file() else None
    try:
        data = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except ValueError as exc:
        raise ValueError("WorkBuddy 设置文件读不了，先修好再开关") from exc
    if not isinstance(data, dict):
        raise ValueError("WorkBuddy 设置文件格式有误")
    overrides = data.get("skillOverrides")
    if not isinstance(overrides, dict):
        overrides = {}
        data["skillOverrides"] = overrides
    if preserve_active and enabled and overrides.get(name) != "off":
        return False
    if enabled:
        changed = overrides.pop(name, None) is not None
    else:
        changed = overrides.get(name) != "off"
        overrides[name] = "off"
    if not overrides:
        data.pop("skillOverrides", None)
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, data, expected=raw)
    return changed


def qwen_record_folder(record, root):
    local = record.get("localPath")
    if isinstance(local, str) and local.strip():
        return Path(os.path.expandvars(os.path.expanduser(local))).name.casefold()
    slug = record.get("slug") or record.get("skillId")
    if isinstance(slug, str) and SLUG_RE.fullmatch(slug) and slug not in (".", ".."):
        if (root / slug).is_dir():
            return slug.casefold()
        matches = [folder for folder in root.glob(f"*-{slug}") if folder.is_dir()]
        if len(matches) == 1:
            return matches[0].name.casefold()
    for key in ("name", "displayName"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().casefold()
    return ""


def qwen_state_files(root: Path):
    out = []
    for filename in (".cloud-skills.json", ".local-skills.json"):
        path = root / filename
        if not path.is_file():
            continue
        raw = path.read_bytes()
        data = read_json_object(path)
        records = data.get("skills")
        if isinstance(records, dict):
            records = records.values()
        elif not isinstance(records, list):
            continue
        out.append((path, raw, data, [record for record in records if isinstance(record, dict)]))
    return out


def qwen_has_record(root: Path, folder: str):
    return any(qwen_record_folder(record, root) == folder.casefold()
               for _, _, _, records in qwen_state_files(root) for record in records)


def set_qwen_enabled(root: Path, folder: str, enabled, *, preserve_active=False):
    found = changed = False
    for path, raw, data, records in qwen_state_files(root):
        touched = []
        for record in records:
            if qwen_record_folder(record, root) == folder.casefold():
                found = True
                current = record.get("enabled")
                if preserve_active:
                    current = current is not False
                if current is not enabled:
                    record["enabled"] = enabled
                    touched.append(record)
        if not touched:
            continue
        counter = data.get("recordRevisionCounter")
        counter = (counter if isinstance(counter, int) and counter >= 0 else 0) + 1
        data["recordRevisionCounter"] = counter
        for record in touched:
            record["revision"] = counter
        write_json(path, data, expected=raw)
        changed = True
    return found, changed


def set_platform_injection(platform, root, relative, enabled, *, known_roots=None, preserve_active=False):
    base, meta = platform_root_path(platform, root, known_roots)
    path = Path(relative)
    if path.anchor or ".." in path.parts or not path.parts:
        raise ValueError("技能路径无效")
    bundle = path.name.casefold() == "skill.md"
    if not bundle and not (meta.flat_files and len(path.parts) == 1 and path.suffix.casefold() == ".md"):
        raise ValueError("技能路径无效")
    if meta.max_depth is not None and len(path.parts) > meta.max_depth + 1:
        raise ValueError("技能路径不在扫描范围内")
    active = base / path
    if platform in LINK_SKILL_PLATFORMS and bundle and len(path.parts) == 2:
        if active.parent.is_symlink() or (parked_links(base) / path.parts[0]).is_symlink():
            return set_link_injection(base, path.parts[0], enabled)
    if not active.is_file() and active.with_name(OFF_PREFIX + active.name).is_file():
        return set_file_injection(active, enabled)
    if platform == "qwen":
        folder = path.parts[0]
        if qwen_has_record(base, folder):
            _, changed = set_qwen_enabled(base, folder, enabled, preserve_active=preserve_active)
            return changed
    if (platform == "workbuddy" and not (is_plugin_root(meta) or meta.project_id
                                         or (active.parent / FOLDER_ORIGIN).is_file())):
        name = ""
        for candidate in (active, active.with_name(OFF_PREFIX + active.name)):
            if candidate.is_file():
                fm, _ = parse_front_matter(read_text(candidate))
                name = (fm.get("name") or path.parts[0]).strip()
                break
        if name:
            return set_workbuddy_override(name, enabled, preserve_active=preserve_active)
    return set_file_injection(active, enabled)


def set_injection(scope, relative, enabled, root=None, *, known_roots=None, preserve_active=False):
    path = Path(relative)
    if path.anchor or ".." in path.parts or not path.parts:
        raise ValueError("技能路径无效")
    if scope.startswith("platform:") or (scope == "global:agents" and len(path.parts) == 1):
        if path.name.casefold() != "skill.md" and path.suffix.casefold() != ".md":
            raise ValueError("技能路径无效")
    elif path.name.casefold() != "skill.md":
        raise ValueError("技能路径无效")
    if scope.startswith("agent:"):
        workspace = agent_skill_root(scope.split(":", 1)[1])
        document, raw = read_skill_lock(workspace, strict=True)
        entry = lock_by_folder(document["skills"]).get(path.parts[0].casefold())
        if entry:
            return set_native_injection(workspace, document, raw, entry, enabled)
        if len(path.parts) == 2 and (MANAGED_DIR / path).is_file():
            return set_managed_injection(workspace, path, enabled)
        roots = skill_dirs(workspace)
    elif scope.startswith("platform:"):
        return set_platform_injection(scope.split(":", 1)[1], root, relative, enabled,
                                      known_roots=known_roots, preserve_active=preserve_active)
    elif scope in ("global:agents", "global:claude"):
        return set_file_injection((GLOBAL_AGENTS if scope == "global:agents" else GLOBAL_CLAUDE) / path, enabled)
    else:
        raise ValueError("这个来源没有注入开关")

    moves = []
    found = False
    for root in roots:
        active = root / path
        inactive = active.with_name(OFF_PREFIX + active.name)
        if not active.is_file() and not inactive.is_file():
            continue
        check_real_path(active)
        check_real_path(inactive)
        if active.exists() and inactive.exists():
            raise ValueError("该目录同时有启用和关闭两份技能说明，请先处理同名文件")
        found = True
        source, target = (inactive, active) if enabled else (active, inactive)
        if source.is_file():
            moves.append((source, target))
    if not found:
        raise ValueError("找不到这个技能，重新扫描后再试")
    rename_paths(moves)
    return bool(moves)


def clear_scope_overrides_for(sources):
    """删掉这些注入位置在所有页保存过的开关记录。"""
    if not sources or not INJECTION_SCOPES_DB.exists():
        return 0
    try:
        with closing(sqlite3.connect(INJECTION_SCOPES_DB, timeout=5)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS scope_injection (
                view TEXT NOT NULL, source TEXT NOT NULL,
                enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
                PRIMARY KEY (view, source)
            )""")
            cursor = db.executemany("DELETE FROM scope_injection WHERE source = ?",
                                    ((source,) for source in sorted(sources)))
            return max(cursor.rowcount, 0)
    except sqlite3.Error as exc:
        raise ValueError("无法更新单独的注入设置，请检查 injection-scopes.sqlite3。") from exc


def enable_install_slots(target, slugs):
    """把刚安装的副本改为开启，并清掉此前按页保存的关闭记录。"""
    slugs = sorted({slug for slug in slugs if SLUG_RE.fullmatch(slug)})
    if not slugs:
        return {"changed": 0, "cleared": 0, "errors": []}
    scope = f"agent:{target.id}" if target.workspace else f"platform:{target.platform}"
    roots = skill_dirs(Path(target.workspace)) if target.workspace else list(target.roots)
    changed, errors = 0, []
    for slug in slugs:
        try:
            if set_injection(scope, f"{slug}/SKILL.md", True, root=str(target.roots[0])):
                changed += 1
        except (OSError, ValueError) as exc:
            errors.append(f"{slug}：{exc}")
    sources = {injection_source_id({"scope": scope, "root": str(root),
                                    "relativePath": f"{slug}/SKILL.md"})
               for root in roots for slug in slugs}
    cleared = 0
    try:
        cleared = clear_scope_overrides_for(sources)
    except ValueError as exc:
        errors.append(str(exc))
    return {"changed": changed, "cleared": cleared, "errors": errors}


def enable_results(results, targets, enabled):
    """按安装位置汇总开启结果，挂在对应结果项上。"""
    if enabled is not True:
        return
    by_target = {}
    for item in results:
        if item.get("ok") and item.get("slug"):
            by_target.setdefault(item["targetId"], set()).add(item["slug"])
    for target in targets:
        slugs = by_target.get(target.id)
        if not slugs:
            continue
        summary = enable_install_slots(target, slugs)
        for item in results:
            if item.get("targetId") == target.id and item.get("ok"):
                item["enable"] = summary


def folder_injection_items(folder_id, target_id):
    folders = registered_folders()
    record = folders.get(str(folder_id), {})
    targets = install_targets()
    target = targets.get(target_id)
    bindings = record.get("installs", {}).get(target_id, {})
    items = []
    if target and bindings:
        sources = folder_definitions(Path(record["path"]))
        claims = folder_claims(folders, targets)
        for relative, slug in bindings.items():
            bundles = folder_copy_bundles(target, slug, claims, (str(folder_id), target_id, relative),
                                          sources.get(relative))
            if bundles:
                items.append({"name": slug, "scope": target.view if target.workspace else f"platform:{target.platform}",
                              "relativePath": (Path(slug) / Path(relative).name).as_posix(),
                              "root": str(target.roots[0])})
    if not items:
        raise ValueError("这个位置没有该组技能")
    return items


def apply_injection_item(item, enabled, *, known_roots=None, preserve_active=False):
    return set_injection(str(item.get("scope") or ""), str(item.get("relativePath") or ""),
                         enabled, item.get("root"), known_roots=known_roots,
                         preserve_active=preserve_active)


def injection_batch(data):
    enabled = data.get("enabled")
    items = data.get("items")
    if not isinstance(enabled, bool):
        raise ValueError("请指定开启或关闭")
    if not isinstance(items, list) or not items:
        raise ValueError("没有可操作的注入位置")
    if len(items) > BATCH_LIMIT:
        raise ValueError(f"每批最多 {BATCH_LIMIT} 个注入位置，请分批提交")

    pending = []
    for item in items:
        if not isinstance(item, dict):
            pending.append(({}, "注入位置格式有误"))
        elif item.get("folderId") is not None:
            try:
                folder_items = folder_injection_items(item["folderId"], str(item.get("targetId") or item.get("agentId") or ""))
                pending.extend((target, "") for target in folder_items)
            except (OSError, ValueError) as exc:
                pending.append((item, str(exc)))
        else:
            pending.append((item, ""))
    if len(pending) > BATCH_LIMIT:
        raise ValueError(f"展开文件夹后超过 {BATCH_LIMIT} 个注入位置，请分批提交")

    results = []
    roots = None
    for item, problem in pending:
        name = str(item.get("name") or item.get("relativePath") or item.get("folderId") or "未知技能")
        try:
            if problem:
                raise ValueError(problem)
            if str(item.get("scope") or "").startswith("platform:") and roots is None:
                roots = catalog_roots()
            changed = apply_injection_item(item, enabled, known_roots=roots, preserve_active=True)
            results.append({"name": name, "ok": True, "changed": changed})
        except (OSError, ValueError) as exc:
            results.append({"name": name, "ok": False, "error": str(exc)})
    return {
        "ok": True,
        "changed": sum(result.get("changed", False) for result in results),
        "skipped": sum(result["ok"] and not result["changed"] for result in results),
        "failed": sum(not result["ok"] for result in results),
        "results": results,
    }


def folder_skill_slug(relative, directory, taken):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", directory.name).strip(".-")[:64].rstrip(".")
    slug = slug or "skill"
    if slug.casefold() in taken or Path(slug).is_reserved():
        suffix = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:10]
        prefix = slug[:48]
        slug = f"{prefix}-{suffix}"
        index = 2
        while slug.casefold() in taken:
            slug = f"{prefix}-{suffix}-{index}"
            index += 1
    return slug


def installed_copy_matches(source_md, folder):
    """已存在的同名目录是否就是这份技能（含已关闭的副本）。"""
    document = Path(folder) / "SKILL.md"
    parked = Path(folder) / (OFF_PREFIX + "SKILL.md")
    for candidate in (document, parked):
        try:
            if candidate.is_file() and candidate.read_bytes() == Path(source_md).read_bytes():
                return True
        except OSError:
            continue
    return False


def install_folder_skill(md, target, slug, excluded, overwrite, library_id=None, owner=None, commit=None):
    source = md.parent.resolve(strict=True)
    destinations = [root / slug for root in target.roots]
    for dest in destinations:
        check_real_path(dest)
        if dest == source or dest in source.parents or source in dest.parents:
            raise ValueError("来源和目标目录重叠")
        if dest.exists() and (not overwrite or not dest.is_dir()):
            raise ValueError("目标已存在同名技能")

    ignore_base = shutil.ignore_patterns(
        *SKIP_DIRS, "*.pyc", ".DS_Store", MANAGED_OWNER, OFF_PREFIX + MANAGED_OWNER, FOLDER_ORIGIN,
    )

    def ignore(directory, names):
        ignored = set(ignore_base(directory, names))
        for name in names:
            if name in ignored:
                continue
            path = Path(directory) / name
            resolved = path.resolve()
            other_off_definition = (path.parent == source and name != md.name
                                    and definition_name(name) != name)
            placeholder = (name.casefold() == "skill.md" and path.is_dir()
                           and (path / MANAGED_BLOCK).is_file())
            if resolved in excluded or other_off_definition or placeholder:
                ignored.add(name)
            elif source not in resolved.parents or resolved != path.absolute():
                raise ValueError(f"技能资源包含目录链接或文件链接：{name}")
        return ignored

    staging_root = destinations[0].parent
    staging_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=staging_root, prefix=".skills-manager-") as tmp:
        staging = Path(tmp)
        primary = staging / "primary"
        shutil.copytree(source, primary, ignore=ignore)
        active = primary / definition_name(md.name)
        if not active.is_file():
            (primary / md.name).rename(active)
        if library_id:
            write_json(primary / LIBRARY_ORIGIN, {"skillId": library_id})
        if owner:
            write_json(primary / FOLDER_ORIGIN, {"owner": list(owner)})
        stages = [primary]
        for index in range(1, len(destinations)):
            stages.append(shutil.copytree(primary, staging / f"mirror-{index}"))
        moves = []
        for index, (stage, dest) in enumerate(zip(stages, destinations)):
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                if any(definition_name(p.name) != p.name for p in dest.iterdir()):
                    current = stage / active.name
                    current.rename(current.with_name(OFF_PREFIX + current.name))
                moves.append((dest, staging / f"previous-{index}"))
            moves.append((stage, dest))
        rename_paths(moves)
        if commit:
            try:
                commit()
            except (OSError, ValueError):
                rename_paths([(destination, stage) for stage, destination in reversed(moves)])
                raise


def folder_claims(folders, targets):
    claims = {}
    for folder_id, record in folders.items():
        for target_id, bindings in record["installs"].items():
            if target := targets.get(target_id):
                for relative, slug in bindings.items():
                    for root in target.roots:
                        key = os.path.normcase(root / slug)
                        claims.setdefault(key, set()).add((folder_id, target_id, relative))
    return claims


def folder_copy_bundles(target, slug, claims, owner, original):
    if not SLUG_RE.fullmatch(slug) or slug.startswith(".") or slug.endswith("."):
        raise ValueError("安装记录的目录名无效")
    if target.workspace and (slug.casefold() in lock_by_folder(read_lock(target.workspace, strict=True))
                             or (MANAGED_DIR / slug / "SKILL.md").is_file()):
        raise ValueError("这个位置现在由 OpenBot 管理")
    bundles = []
    relative = owner[2]
    for base in target.roots:
        bundle = base / slug
        check_real_path(bundle)
        if claims.get(os.path.normcase(bundle), set()) - {owner}:
            raise ValueError("这个位置也被其他导入项使用")
        if not bundle.exists():
            continue
        if not bundle.is_dir():
            raise ValueError("安装位置已被其他文件占用")
        marker = bundle / FOLDER_ORIGIN
        check_real_path(marker)
        if marker.exists():
            if read_json_object(marker).get("owner") != list(owner):
                raise ValueError("安装归属已经变化")
        definitions = folder_definitions(bundle)
        name = Path(relative).name
        current = definitions.get(name)
        if len(definitions) != 1 or not current or (bundle / name).is_file() and (
            bundle / (OFF_PREFIX + name)
        ).is_file():
            raise ValueError("安装位置的技能说明已变化")
        if not marker.exists() and (not original or current.read_bytes() != original.read_bytes()):
            raise ValueError("旧安装记录无法确认归属")
        bundles.append(bundle)
    return bundles


def paths_overlap(path, root):
    return path == root or path in root.parents or root in path.parents


def remove_folder_registration(data):
    folder_id = str(data.get("folderId") or "")
    expected = FOLDERS_FILE.read_bytes() if FOLDERS_FILE.is_file() else None
    folders = registered_folders()
    record = folders.get(folder_id)
    if not record:
        raise ValueError("找不到这个技能文件夹，重新扫描后再试")
    targets = install_targets()
    claims = folder_claims(folders, targets)
    original = folder_definitions(Path(record["path"]))
    source_roots = {Path(item["path"]).resolve() for item in folders.values()}
    archive_id = f"{time.time_ns()}-{folder_id}" if re.fullmatch(r"[a-f0-9]{16}", folder_id) else str(time.time_ns())
    moves, retained, removed = [], [], 0
    for target_id, bindings in record["installs"].items():
        target = targets.get(target_id)
        for relative, slug in bindings.items():
            try:
                if not target:
                    raise ValueError("安装位置已不在管理台中")
                bundles = folder_copy_bundles(target, slug, claims, (folder_id, target_id, relative),
                                              original.get(relative))
                planned = []
                for bundle in bundles:
                    if any(paths_overlap(bundle, root) for root in source_roots):
                        raise ValueError("安装位置与已登记的源文件夹重叠")
                    archive = bundle.parent.parent / ".skills-console-removed" / archive_id / bundle.name
                    check_real_path(archive)
                    planned.append((bundle, archive))
                moves.extend(planned)
                removed += bool(planned)
            except (OSError, ValueError) as exc:
                label = target.summary()["path"] if target else target_id
                retained.append({"path": label, "slug": slug, "reason": str(exc)})
    for _, archive in moves:
        archive.parent.mkdir(parents=True, exist_ok=True)
    rename_paths(moves)
    try:
        del folders[folder_id]
        save_folders(folders, expected)
    except (OSError, ValueError):
        rename_paths([(archive, bundle) for bundle, archive in reversed(moves)])
        raise
    return {"ok": True, "removed": removed, "retained": retained,
            "archives": sorted({str(archive.parent) for _, archive in moves})}


def import_folder(data):
    raw = str(data.get("path") or "").strip().strip('"').strip("'")
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("请填写存在的本机文件夹完整路径")
    root = path.resolve(strict=True)
    definitions = folder_definitions(root)
    if not definitions:
        raise ValueError("文件夹及子目录里没有找到 SKILL.md")
    selected = data.get("relativePath")
    if selected is not None and (not isinstance(selected, str) or selected not in definitions):
        raise ValueError("这个文件夹里没有该技能，重新扫描后再试")
    to_install = {selected: definitions[selected]} if selected is not None else definitions
    targets = install_targets()
    selected_targets = tuple(selected_install_targets(data.get("targets", []), targets))
    custom_slug = str(data.get("as") or "").strip()
    overwrite = data.get("overwrite") is True
    if (custom_slug or overwrite) and (len(to_install) != 1 or not selected_targets):
        raise ValueError("改名和覆盖只用于安装单个技能，请清空这两项再添加整个文件夹")
    if custom_slug and (not SLUG_RE.fullmatch(custom_slug) or custom_slug.startswith(".")
                        or custom_slug.endswith(".") or Path(custom_slug).is_reserved()):
        raise ValueError("目录名请使用字母、数字、下划线或连字符")

    folder_id = hashlib.sha256(os.path.normcase(str(root)).encode("utf-8")).hexdigest()[:16]
    folders = registered_folders()
    record = folders.setdefault(folder_id, {"path": str(root), "installs": {}})
    save_folders(folders)
    claims = folder_claims(folders, targets)
    source_roots = {Path(item["path"]).resolve() for item in folders.values()}
    results = []
    excluded = {md.parent.resolve() for md in definitions.values()}
    for target in selected_targets:
        bindings = record["installs"].setdefault(target.id, {})
        locked = lock_by_folder(read_lock(target.workspace, strict=True)) if target.workspace else {}
        taken = set(locked) | {slug.casefold() for slug in bindings.values()}
        for base in target.roots:
            if base.is_dir():
                taken.update(path.name.casefold() for path in base.iterdir())
        for relative, md in to_install.items():
            existing = bindings.get(relative)
            default = md.parent.name.casefold()
            allow_default = overwrite and not any(
                claims.get(os.path.normcase(base / md.parent.name)) for base in target.roots
            )
            slug = custom_slug or existing or folder_skill_slug(relative, md.parent,
                                                               taken - {default} if allow_default else taken)
            taken.add(slug.casefold())
            item = {"targetId": target.id, "slug": slug, "relativePath": relative}
            if target.workspace:
                item["agentId"] = target.id
            try:
                if slug.casefold() in locked or (target.workspace and (MANAGED_DIR / slug / "SKILL.md").is_file()):
                    raise ValueError("目标同名技能由 OpenBot 设置管理")
                if existing and existing != slug:
                    raise ValueError("已安装到此位置，请保留原目录名")
                owner = (folder_id, target.id, relative)
                if any(claims.get(os.path.normcase(base / slug), set()) - {owner} for base in target.roots):
                    raise ValueError("这个位置由另一条文件夹记录管理")
                if any(paths_overlap(base / slug, source) for base in target.roots for source in source_roots):
                    raise ValueError("安装位置与已登记的源文件夹重叠")
                bundles = folder_copy_bundles(target, slug, claims, owner, md) if existing else []
                if bundles and len(bundles) == len(target.roots) and not overwrite:
                    item.update(ok=True, skipped=True)
                else:
                    bindings[relative] = slug
                    try:
                        install_folder_skill(md, target, slug, excluded, overwrite, owner=owner,
                                             commit=lambda: save_folders(folders))
                    except (OSError, ValueError):
                        if not existing:
                            del bindings[relative]
                        raise
                    for base in target.roots:
                        claims.setdefault(os.path.normcase(base / slug), set()).add(owner)
                    item["ok"] = True
            except (OSError, ValueError) as exc:
                item.update(ok=False, error=str(exc))
            results.append(item)
    enable_results(results, selected_targets, data.get("enable"))
    return {"ok": True, "folderId": folder_id, "count": len(definitions), "results": results}


def resolve_source(scope: str, slug: str) -> Path | None:
    if not SLUG_RE.match(slug):
        return None
    if scope.startswith("agent:"):
        aid = scope.split(":", 1)[1]
        if not SLUG_RE.match(aid):
            return None
        for sub in (".agents", ".claude"):
            cand = AGENTS_DIR / aid / sub / "skills" / slug
            if cand.is_dir():
                return cand
        return None
    if scope == "global:agents":
        cand = GLOBAL_AGENTS / slug
        return cand if cand.is_dir() else None
    if scope == "global:claude":
        cand = GLOBAL_CLAUDE / slug
        return cand if cand.is_dir() else None
    if scope == "managed":
        cand = MANAGED_DIR / slug
        return cand if cand.is_dir() else None
    if scope.startswith("store:"):
        skill_id = scope.split(":", 1)[1]
        if not SLUG_RE.match(skill_id):
            return None
        return extract_bundle(skill_id)
    return None


def extract_bundle(skill_id: str) -> Path | None:
    """把技能库某个版本的 bundle.zip 解到临时目录，返回含 SKILL.md 的那一层。"""
    skill_dir = STORE_DIR / skill_id
    if not skill_dir.is_dir():
        return None
    revs = [p for p in skill_dir.iterdir() if p.is_dir() and p.name.isdigit()]
    if not revs:
        return None
    bundle = max(revs, key=lambda p: int(p.name)) / "bundle.zip"
    if not bundle.is_file():
        return None
    tmp = HERE / ".tmp" / f"{skill_id}-{int(time.time() * 1000)}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(bundle) as zf:
            zf.extractall(tmp)
    except (zipfile.BadZipFile, OSError):
        return None
    hits = sorted(tmp.rglob("SKILL.md")) or sorted(tmp.rglob("skill.md"))
    if not hits:
        return tmp
    return hits[0].parent


def copy_skill(src: Path, dest: Path, overwrite: bool):
    if dest.exists():
        if not overwrite:
            return False, "已存在同名技能"
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src, dest,
        ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", ".DS_Store"),
    )
    return True, ""


def mirror_to_claude(agent_id: str, slug: str):
    src = AGENTS_DIR / agent_id / ".agents" / "skills" / slug
    if not src.is_dir():
        return
    dest = AGENTS_DIR / agent_id / ".claude" / "skills" / slug
    if dest.exists():
        shutil.rmtree(dest)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", ".DS_Store"))
    except OSError:
        pass


def move_to_trash(scope: str, slug: str):
    src = resolve_source(scope, slug)
    if not src:
        return None
    if HERE in src.parents or src == HERE:
        return None
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = TRASH_DIR / f"{stamp}_{slug}"
    shutil.move(str(src), str(dest))
    if scope.startswith("agent:"):
        mirror = AGENTS_DIR / scope.split(":", 1)[1] / ".claude" / "skills" / slug
        if mirror.is_dir():
            try:
                shutil.rmtree(mirror)
            except OSError:
                pass
    return dest


def create_skill(target: str, slug: str, name: str, description: str, body: str):
    if not SLUG_RE.match(slug):
        return None, "目录名只能用字母、数字、点、下划线、连字符"
    if target == "global:agents":
        dest = GLOBAL_AGENTS / slug
    elif target == "global:claude":
        dest = GLOBAL_CLAUDE / slug
    elif target.startswith("agent:"):
        aid = target.split(":", 1)[1]
        if not (AGENTS_DIR / aid).is_dir():
            return None, "找不到这个 agent"
        dest = AGENTS_DIR / aid / ".agents" / "skills" / slug
    else:
        return None, "目标不对"
    if dest.exists():
        return None, "已存在同名技能"
    dest.mkdir(parents=True, exist_ok=True)
    text = (
        "---\n"
        f"name: {name or slug}\n"
        f"description: {description or '（补一句用途说明）'}\n"
        "---\n\n"
        f"# {name or slug}\n\n"
        f"{(body or '在这里写这个 skill 的步骤。').strip()}\n"
    )
    (dest / "SKILL.md").write_text(text, encoding="utf-8")
    if target.startswith("agent:"):
        mirror_to_claude(target.split(":", 1)[1], slug)
    return dest, ""


def open_in_explorer(path: Path):
    allowed_roots = [
        AGENTS_DIR, GLOBAL_AGENTS, GLOBAL_CLAUDE, STORE_DIR, MANAGED_DIR, HERE,
        *(root.path for values in catalog_roots().values() for root in values),
    ]
    try:
        allowed_roots.extend(Path(record["path"]) for record in registered_folders().values())
    except (OSError, ValueError):
        pass
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    if not resolved.is_dir():
        store = STORE_DIR.resolve()
        if resolved.suffix.lower() != ".zip" or store not in resolved.parents:
            return False
    for root in allowed_roots:
        try:
            resolved_root = root.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if resolved == resolved_root or resolved_root in resolved.parents:
            break
    else:
        return False
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", str(resolved)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(resolved)])
        else:
            subprocess.Popen(["xdg-open", str(resolved)])
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = f"SkillsConsole/{VERSION}"

    def log_message(self, fmt, *args):  # 安静点
        pass

    def _local_request(self):
        """只接受本机地址和本机页面发来的请求，挡住 DNS rebinding 和跨站提交。"""
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            return False
        origin = self.headers.get("Origin")
        return not origin or origin in {f"http://{host}" for host in hosts}

    def _send(self, code: int, payload, ctype="application/json; charset=utf-8"):
        if isinstance(payload, (dict, list)):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        elif isinstance(payload, bytes):
            body = payload
        else:
            body = str(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 2_000_000:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html = (HERE / "index.html").read_bytes()
            return self._send(200, html, "text/html; charset=utf-8")
        if not self._local_request():
            return self._send(403, {"error": "请从本机管理台页面操作"})
        if parsed.path == "/api/inventory":
            with MUTATIONS:
                fresh = parsed.query == "fresh=1"
                cached = INVENTORY_CACHE["data"]
                if cached is None or fresh or time.monotonic() - INVENTORY_CACHE["time"] >= INVENTORY_TTL:
                    payload = inventory()
                    INVENTORY_CACHE.update(data=payload, time=time.monotonic())
                else:
                    payload = cached
                self.server.scope_catalog = payload
            return self._send(200, payload)
        if parsed.path == "/api/health":
            return self._send(200, {"ok": True, "pid": os.getpid(), "version": VERSION})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if not self._local_request() or self.headers.get_content_type() != "application/json":
                return self._send(403, {"error": "请从本机管理台页面操作"})
        data = self._body()
        try:
            write_api = {
                "/api/install": self.api_install,
                "/api/install-path": self.api_install_path,
                "/api/remove": self.api_remove,
                "/api/create": self.api_create,
                "/api/folders": import_folder,
                "/api/folders/remove": remove_folder_registration,
                "/api/injection": self.api_injection,
                "/api/scope-injection": self.api_scope_injection,
                "/api/category": update_skill_categories,
                "/api/injection-batch": injection_batch,
            }.get(parsed.path)
            if write_api:
                with MUTATIONS:
                    if parsed.path not in ("/api/scope-injection", "/api/category"):
                        self.server.scope_catalog = None
                        INVENTORY_CACHE["data"] = None
                    result = write_api(data)
                return self._send(200, result)
            if parsed.path == "/api/open":
                return self._send(200, {"ok": open_in_explorer(Path(str(data.get("path") or "")))})
            if parsed.path == "/api/shutdown":
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self._send(200, {"ok": True})
            if parsed.path == "/api/trash":
                TRASH_DIR.mkdir(parents=True, exist_ok=True)
                return self._send(200, {"ok": open_in_explorer(TRASH_DIR)})
        except ValueError as exc:
            return self._send(400, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001 - 返回给界面，不吞
            return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})
        return self._send(404, {"error": "not found"})

    def api_scope_injection(self, data):
        if self.server.scope_catalog is None:
            self.server.scope_catalog = inventory()
        return update_scope_injection(data, self.server.scope_catalog)

    def api_injection(self, data):
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            raise ValueError("请指定开启或关闭")
        folder_id = data.get("folderId")
        if folder_id is None:
            changed = apply_injection_item(data, enabled)
            return {"ok": True, "changed": int(changed)}

        items = folder_injection_items(folder_id, str(data.get("targetId") or data.get("agentId") or ""))
        changed = 0
        errors = []
        for item in items:
            try:
                changed += apply_injection_item(item, enabled)
            except (OSError, ValueError) as exc:
                errors.append(f"{item['name']}：{exc}")
        return {"ok": not errors, "changed": changed, "errors": errors}

    def api_install(self, data):
        source = data.get("source") or {}
        scope = str(source.get("scope") or "")
        slug = str(source.get("slug") or "")
        dest_slug = str(data.get("as") or slug).strip()
        target_ids = data.get("targets")
        overwrite = data.get("overwrite") is True
        if not target_ids:
            return {"ok": False, "error": "请选择目标位置"}
        if scope.startswith("folder:"):
            record = registered_folders().get(scope.split(":", 1)[1])
            if not record or not isinstance(source.get("relativePath"), str):
                raise ValueError("找不到这个文件夹来源")
            result = import_folder({**data, "path": record["path"], "relativePath": source["relativePath"]})
            return {"ok": all(item["ok"] for item in result["results"]), "results": result["results"]}
        if (not SLUG_RE.fullmatch(dest_slug) or dest_slug.startswith(".")
                or dest_slug.endswith(".") or Path(dest_slug).is_reserved()):
            return {"ok": False, "error": "目录名只能用字母、数字、点、下划线、连字符"}
        src = resolve_source(scope, slug)
        if not src or not src.is_dir():
            return {"ok": False, "error": "找不到源技能"}
        definition = next((md for relative, md in folder_definitions(src).items()
                           if relative.casefold() == "skill.md"), None)
        if not definition:
            return {"ok": False, "error": "找不到源技能的 SKILL.md"}
        library_id = scope.split(":", 1)[1] if scope.startswith("store:") else None
        targets = install_targets()
        selected = selected_install_targets(target_ids, targets)
        claims = folder_claims(registered_folders(), targets) if overwrite else {}
        results = []
        for target in selected:
            item = {"targetId": target.id, "slug": dest_slug}
            if target.workspace:
                item["agentId"] = target.id
            try:
                if any(claims.get(os.path.normcase(root / dest_slug)) for root in target.roots):
                    raise ValueError("这个位置由另一条文件夹记录管理")
                if target.workspace and dest_slug.casefold() in lock_by_folder(read_lock(target.workspace, strict=True)):
                    raise ValueError("目标同名技能由 OpenBot 设置管理")
                slot = Path(dest_slug) / "SKILL.md"
                if target.workspace and (MANAGED_DIR / slot).is_file():
                    if scope != "managed" or dest_slug.casefold() != slug.casefold():
                        raise ValueError("这个目录名用于 OpenBot 内置技能")
                    set_managed_injection(target.workspace, slot, True)
                else:
                    existing = [root / dest_slug for root in target.roots if (root / dest_slug).exists()]
                    if existing and not overwrite:
                        if not (data.get("enable") is True and all(
                                installed_copy_matches(definition, folder) for folder in existing)):
                            raise ValueError("目标已存在同名技能，勾选「覆盖同名」可替换")
                        item["skipped"] = True
                    else:
                        install_folder_skill(definition, target, dest_slug, set(), overwrite, library_id)
                item["ok"] = True
            except (OSError, ValueError) as exc:
                item.update(ok=False, error=str(exc))
            results.append(item)
        enable_results(results, selected, data.get("enable"))
        return {"ok": all(r["ok"] for r in results), "results": results}

    def api_install_path(self, data):
        raw = str(data.get("path") or "").strip().strip('"').strip("'")
        src = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not src.is_dir():
            return {"ok": False, "error": "这个文件夹不存在"}
        if not (src / "SKILL.md").is_file() and not (src / "skill.md").is_file():
            return {"ok": False, "error": "文件夹里没有 SKILL.md"}
        slug = str(data.get("as") or src.name).strip()
        if not SLUG_RE.match(slug):
            return {"ok": False, "error": "目录名只能用字母、数字、点、下划线、连字符"}
        targets = [str(t) for t in (data.get("targets") or []) if str(t).startswith("agent-")]
        overwrite = bool(data.get("overwrite"))
        results = []
        for aid in targets:
            dest = AGENTS_DIR / aid / ".agents" / "skills" / slug
            ok, why = copy_skill(src, dest, overwrite)
            if ok:
                mirror_to_claude(aid, slug)
            results.append({"agentId": aid, "ok": ok, "error": why})
        return {"ok": bool(results) and all(r["ok"] for r in results), "results": results}

    def api_remove(self, data):
        scope = str(data.get("scope") or "")
        slug = str(data.get("slug") or "")
        dest = move_to_trash(scope, slug)
        if not dest:
            return {"ok": False, "error": "删不了，路径不对或不存在"}
        return {"ok": True, "trash": str(dest)}

    def api_create(self, data):
        dest, err = create_skill(
            str(data.get("target") or ""),
            str(data.get("slug") or "").strip(),
            str(data.get("name") or "").strip(),
            str(data.get("description") or "").strip(),
            str(data.get("body") or ""),
        )
        if err:
            return {"ok": False, "error": err}
        return {"ok": True, "path": str(dest)}


class SkillsHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    scope_catalog = None

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def env_flag(name):
    return (os.environ.get(name) or "").strip().casefold() not in ("", "0", "false", "no", "off")


def env_int(name, default):
    raw = (os.environ.get(name) or "").strip()
    return int(raw) if raw.isdigit() else default


def main():
    parser = argparse.ArgumentParser(description="Skills Console - 本机 AI 技能管理台")
    parser.add_argument("--port", type=int, default=env_int("SKILLS_CONSOLE_PORT", 17890))
    parser.add_argument("--no-browser", action="store_true",
                        default=env_flag("SKILLS_CONSOLE_NO_BROWSER"))
    parser.add_argument("--version", action="version", version=f"skills-console {VERSION}")
    parser.add_argument("--codex-scope", metavar="VIEW", help="use one scope's skill settings in Codex CLI")
    args = parser.parse_args()
    if args.codex_scope:
        try:
            return run_codex_scope(args.codex_scope)
        except (OSError, ValueError) as exc:
            parser.exit(1, f"{exc}\n")

    url = f"http://127.0.0.1:{args.port}/"
    try:
        httpd = SkillsHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) not in (10013, 10048):
            raise
        print(f"端口 {args.port} 已被占用，直接打开 {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    print(f"Skills 管理台: {url}")
    print(f"扫到的根目录: {AGENTS_DIR}, {GLOBAL_AGENTS}, {GLOBAL_CLAUDE}, {STORE_DIR}")
    print("关掉这个窗口就停止（或点界面右上角「停止」）。")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
        shutil.rmtree(HERE / ".tmp", ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
