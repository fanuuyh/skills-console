"""Read project and conversation metadata from the tools' local indexes."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname


def read_json_object(path):
    try:
        with path.open(encoding="utf-8-sig") as stream:
            return as_object(json.load(stream))
    except (OSError, ValueError):
        return {}


def as_object(value):
    return value if isinstance(value, dict) else {}


def records(value):
    return (row for row in value if isinstance(row, dict)) if isinstance(value, list) else ()


def local_path(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        return None
    if value.startswith("file:"):
        try:
            uri = urlsplit(value)
            if uri.netloc not in ("", "localhost"):
                return None
            value = url2pathname(uri.path)
        except (OSError, ValueError):
            return None
    if os.name == "nt" and value.startswith("\\\\?\\"):
        value = value[4:]
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith("\\\\") or "\x00" in value:
        return None
    return Path(os.path.normpath(path))


def timestamp(value):
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if abs(value) >= 100_000_000_000 else value
            moment = datetime.fromtimestamp(seconds, timezone.utc)
        else:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        return moment.isoformat(timespec="seconds")
    except (AttributeError, OSError, OverflowError, TypeError, ValueError):
        return ""


def mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def short_label(value):
    return " ".join(value.split())[:240] if isinstance(value, str) else ""


def record_id(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def add_session(sessions, key, title, updated, archived=False):
    if not isinstance(key, str) or not key:
        return
    sid = record_id(key)
    previous = sessions.get(sid, {})
    date = timestamp(updated) if updated else ""
    label = short_label(title)
    if previous and (previous["updatedAt"] > date or not label):
        label = previous["title"] or label
    sessions[sid] = {
        "id": sid, "title": label,
        "updatedAt": max(date, previous.get("updatedAt", "")),
        "archived": bool(archived),
    }


def sorted_sessions(sessions):
    return sorted(sessions.values(), key=lambda row: (row["updatedAt"], row["id"]), reverse=True)


class Projects:
    def __init__(self):
        self.by_id = {}
        self.by_path = {}

    def group(self, name="", paths=(), key=""):
        paths = list(dict.fromkeys(path for value in paths if (path := local_path(value))))
        if not key:
            if paths and paths[0] in self.by_path:
                return self.by_path[paths[0]]
            key = f"path:{os.path.normcase(paths[0])}" if paths else "unassigned"
        if key not in self.by_id:
            label = short_label(name) or ((paths[0].name or str(paths[0])) if paths else "未归类会话")
            self.by_id[key] = {"id": record_id(key), "name": label, "paths": [], "sessions": {}}
        group = self.by_id[key]
        for path in paths:
            if str(path) not in group["paths"]:
                group["paths"].append(str(path))
            self.by_path.setdefault(path, group)
        return group

    def result(self):
        return [
            {**group, "sessions": sorted_sessions(group["sessions"])}
            for group in sorted(self.by_id.values(), key=lambda item: (not item["paths"], item["name"].casefold()))
        ]


def sqlite_rows(path, query):
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.4)) as db:
            return db.execute(query).fetchall()
    except (OSError, RuntimeError, sqlite3.Error):
        return []


def openbot_sessions(db_path):
    groups = {}
    query = """
        SELECT agent_id, thread_id, title, updated_at, 0 FROM projection_threads
        UNION ALL
        SELECT agent_id, thread_id, title, updated_at, archived_at IS NOT NULL FROM projection_agent_threads
    """
    rows = sqlite_rows(db_path, query) or sqlite_rows(
        db_path, "SELECT agent_id, thread_id, title, updated_at, 0 FROM projection_threads",
    )
    for agent, sid, title, updated, archived in rows:
        add_session(groups.setdefault(agent, {}), sid, title, updated, archived)
    return {agent: sorted_sessions(sessions) for agent, sessions in groups.items()}


def dsh_profiles(root):
    return [root, *((root / "profiles").glob("*"))]


def dsh_projects(root):
    projects = Projects()
    for profile in dsh_profiles(root):
        for path in (profile / "projects").glob("*"):
            if path.is_dir():
                projects.group(paths=[str(path)])
        for row in records(read_json_object(profile / "projects.json").get("projects")):
            path = row.get("rootPath") or row.get("projectPath") or row.get("path")
            if path:
                projects.group(row.get("name"), [path])

        state = read_json_object(profile / "storages" / "workspace.json")
        workspaces = as_object(as_object(state.get("tables")).get("workspaces"))
        archived = as_object(state.get("global")).get("archivedSessionIds")
        archived = set(value for value in archived if isinstance(value, str)) if isinstance(archived, list) else set()
        membership = {}
        for wid, data in workspaces.items():
            row = as_object(data)
            group = projects.group(row.get("title"), [row.get("path")], f"{profile}:{wid}")
            session_ids = row.get("sessionIds")
            for sid in session_ids if isinstance(session_ids, list) else ():
                if isinstance(sid, str):
                    membership.setdefault(sid, []).append(group)

        cache = profile / "storages" / "session_projcache" / "sessions"
        for directory in (profile / "sessions").glob("*/*"):
            if not directory.is_dir():
                continue
            sid = directory.name
            record = as_object(read_json_object(cache / f"{sid}.json").get("record"))
            fields = as_object(record.get("rows"))
            cwd = as_object(record.get("identity")).get("cwd")
            title = as_object(fields.get("title")).get("val")
            modified = max((mtime(path) for path in directory.glob("session*")), default=mtime(directory))
            for group in membership.get(sid) or [projects.group(paths=[cwd])]:
                add_session(group["sessions"], sid, title, modified, sid in archived)
    return projects.result()


def json_lines(path, max_lines=None):
    """Read a limited prefix when metadata is stored alongside full messages."""
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            count = 0
            while max_lines is None or count < max_lines:
                line = stream.readline(256 * 1024)
                if not line or len(line) == 256 * 1024 and not line.endswith("\n"):
                    break
                count += 1
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def workbuddy_projects(root):
    projects = Projects()
    for path in (root / "projects").glob("*/*.jsonl"):
        cwd = title = ""
        for row in json_lines(path, max_lines=24):
            cwd = cwd or row.get("cwd")
            if row.get("type") == "ai-title":
                title = row.get("aiTitle") or title
            if cwd and title:
                break
        group = projects.group(paths=[cwd])
        add_session(group["sessions"], path.stem, title, mtime(path))
    return projects.result()


def codex_projects(root, *, include_runtime=False):
    projects = Projects()
    state = read_json_object(root / ".codex-global-state.json")
    index, imported_ids = {}, set()
    for pid, data in as_object(state.get("local-projects")).items():
        row = as_object(data)
        paths = row.get("rootPaths")
        index[pid] = projects.group(row.get("name"), paths if isinstance(paths, list) else (), f"codex:{pid}")
    for aliases in as_object(state.get("app-server-project-id-by-legacy-project-id-by-host")).values():
        for old, new in as_object(aliases).items():
            if old in index and isinstance(new, str):
                index[new] = index[old]
    old_paths = state.get("electron-saved-workspace-roots")
    for path in old_paths if isinstance(old_paths, list) else ():
        if local_path(path):
            projects.group(paths=[path])
    assignments = as_object(state.get("thread-project-assignments"))
    raw_projectless = state.get("projectless-thread-ids")
    projectless = {sid for sid in raw_projectless if isinstance(sid, str)} if isinstance(raw_projectless, list) else set()

    def add(sid, title, cwd, updated, stored_pid="", archived=False):
        assignment = as_object(assignments.get(sid))
        pid = stored_pid or assignment.get("projectId")
        if sid in projectless:
            group = projects.group()
        elif isinstance(pid, str) and pid in index:
            group = index[pid]
        else:
            group = projects.group(paths=[cwd])
        add_session(group["sessions"], sid, title, updated, archived)
        if isinstance(sid, str) and sid:
            if include_runtime:
                info = group["sessions"][record_id(sid)]
                info["runtimeId"] = sid
                workspace = local_path(cwd)
                if workspace:
                    info["cwd"] = str(workspace)
            imported_ids.add(sid)

    versions = [path for path in root.glob("state_*.sqlite") if path.stem[6:].isdigit()]
    db_path = max(versions, key=lambda path: int(path.stem[6:]), default=root / "state_5.sqlite")
    rows = sqlite_rows(db_path, "SELECT id, title, cwd, updated_at, project_id, archived FROM threads")
    if not rows:
        rows = sqlite_rows(db_path, "SELECT id, title, cwd, updated_at, NULL, archived FROM threads")
    for row in rows:
        add(*row)

    local_index = {
        row["id"]: row for row in json_lines(root / "session_index.jsonl")
        if isinstance(row.get("id"), str) and row["id"] not in imported_ids
    }
    if not rows or local_index:
        files = (root / "sessions").rglob("rollout-*.jsonl")
        archives = (root / "archived_sessions").glob("rollout-*.jsonl")
        for archived, paths in ((False, files), (True, archives)):
            for path in paths:
                first = next(json_lines(path, max_lines=1), {})
                meta = as_object(first.get("payload")) if first.get("type") == "session_meta" else {}
                sid = meta.get("id")
                if isinstance(sid, str) and sid not in imported_ids:
                    row = local_index.pop(sid, {})
                    add(sid, row.get("thread_name"), meta.get("cwd"), row.get("updated_at") or mtime(path),
                        archived=archived)
    for sid, row in local_index.items():
        add(sid, row.get("thread_name"), None, row.get("updated_at"))
    return projects.result()


def qwen_projects(root, workspaces):
    projects = Projects()
    for index in (workspaces / "users").glob("*/workspace.json"):
        for row in records(read_json_object(index).get("items")):
            if row.get("rootPath"):
                projects.group(row.get("name"), [row["rootPath"]])
    for profile in [root, *root.glob("*")]:
        index = {}
        for row in records(read_json_object(profile / "projects.json").get("projects")):
            pid = row.get("id")
            if isinstance(pid, str) and pid:
                index[pid] = projects.group(row.get("name"), [row.get("projectPath") or row.get("rootPath")])
        for path in (profile / "projects").glob("*/sessions/sessions.json"):
            project = index.get(path.parents[1].name)
            for row in records(read_json_object(path).get("threads")):
                group = project or projects.group(paths=[row.get("cwd")])
                add_session(group["sessions"], row.get("id"), row.get("title"),
                            row.get("lastActiveAt") or row.get("createdAt"), row.get("archived"))
    return projects.result()


ANTIGRAVITY_CLIENTS = ("antigravity", "antigravity-ide", "antigravity-cli")


def antigravity_projects(root):
    projects = Projects()
    index = {}
    for path in (root / "config" / "projects").glob("*.json"):
        data = read_json_object(path)
        if not data:
            continue
        pid = data.get("id") or path.stem
        if not isinstance(pid, str):
            continue
        resources = as_object(data.get("projectResources")).get("resources")
        index[pid] = projects.group(
            data.get("name"), [record.get("folderUri") for record in records(resources)], f"antigravity:{pid}",
        )
    for client in ANTIGRAVITY_CLIENTS:
        db_path = root / client / "conversation_summaries.db"
        rows = sqlite_rows(db_path, """
            SELECT conversation_id, title, last_modified_time, workspace_uris, project_id
            FROM conversation_summaries
        """)
        for sid, title, updated, uris, pid in rows:
            if pid in index:
                group = index[pid]
            else:
                try:
                    paths = json.loads(uris)
                except (ValueError, TypeError):
                    paths = [uris]
                group = projects.group(paths=paths if isinstance(paths, list) else ())
            add_session(group["sessions"], sid, title, updated)
    return projects.result()


def qoder_projects(root, desktop_db):
    projects = Projects()
    workspaces = {}
    for key, name, encoded in sqlite_rows(
        desktop_db, "SELECT workspace_id, name, root_paths_json FROM workspaces WHERE deleted_at IS NULL",
    ):
        try:
            paths = json.loads(encoded)
        except (ValueError, TypeError):
            continue
        workspaces[key] = projects.group(name, paths if isinstance(paths, list) else [])
    for sid, title, cwd, workspace_id, updated, archived in sqlite_rows(
        desktop_db, "SELECT session_id, title, cwd, workspace_id, updated_at, archived "
        "FROM chat_sessions WHERE deleted_at IS NULL",
    ):
        group = workspaces.get(workspace_id) or projects.group(paths=[cwd])
        add_session(group["sessions"], sid, title, updated, archived)
    for path in (root / "projects").glob("*/*.jsonl"):
        cwd = title = ""
        for row in json_lines(path, max_lines=80):
            cwd = cwd or row.get("cwd")
            title = title or row.get("customTitle") or row.get("title")
            if not title and row.get("type") == "user":
                title = short_label(as_object(row.get("message")).get("content"))
            if cwd and title:
                break
        group = projects.group(paths=[cwd], key="" if local_path(cwd) else f"qoder-cli:{path.parent.name}")
        add_session(group["sessions"], path.stem, title, mtime(path))
    return projects.result()
