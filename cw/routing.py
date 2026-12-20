"""Project attribution from local path evidence, independent of the transport.

Call inside the collector's transaction. The stream identity and snapshot root
stay tied to the launch workspace. Only the effective project changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
from collections import Counter
from pathlib import Path
from uuid import UUID

MARKERS = (
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "Package.swift",
    "CMakeLists.txt",
    "build.gradle",
    "Cargo.lock",
)
IGNORED = frozenset(
    (
        "tmp temp work build output outputs dist shared cache logs artifacts "
        "artifacts-tmp public private screenshots node_modules tools src test "
        "tests docs assets static bin downloads data home vendor"
    ).split()
)
PATH_KEYS = (
    "workdir",
    "working_directory",
    "workingDirectory",
    "cwd",
    "path",
    "file",
    "filePath",
    "file_path",
    "notebook_path",
    "TargetFile",
    "AbsolutePath",
    "DirectoryPath",
    "Cwd",
    "target_file",
)
SHELL_TOOLS = {"Bash", "exec_command", "shell_command", "run_command", "shell"}
MIXED = {"pkey": "multi-project", "caption": "跨项目", "origin": "mixed"}


def _get(db, key):
    row = db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
    return row[0] if row else None


def _put(db, key, value):
    db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, value))


def set_container(db, root, enabled):
    _put(db, "container:" + str(root), "1" if enabled else "0")


def _container(db, base):
    return _get(db, "container:" + base["root"]) == "1"


def _alias(db, directory, origin):
    # Stable across both adapters on this installation. Don't publish a basename
    # or a predictable, unsalted digest of a private local path.
    key = _get(db, "project_alias_salt")
    if not key:
        key = secrets.token_hex(32)
        _put(db, "project_alias_salt", key)
    suffix = hashlib.blake2s(
        os.fsencode(directory), key=bytes.fromhex(key), digest_size=8
    ).hexdigest()
    return {"pkey": "auto-" + suffix, "caption": "项目 " + suffix[:6], "origin": origin}


def _owned(directory):
    stat = directory.stat()
    return directory.is_dir() and stat.st_uid == os.getuid() and not stat.st_mode & 0o022


def _git(directory):
    marker = directory / ".git"
    return not marker.is_symlink() and (marker.is_file() or marker.is_dir())


def classify(db, base, raw, workspace=None):
    """Return the most specific allowed target, inspecting names, never file contents."""
    if base["pkey"] == "temporary" or not isinstance(raw, str) or not raw or len(raw) > 2048:
        return None
    if any(c in raw for c in ("\n", "\r", "\x00", "://", "*", "$", "~", "`")):
        return None
    root = Path(base["root"])
    try:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        if not path.is_relative_to(root):
            # Hosts can spell the launch root using an alias (e.g. a platform's
            # system temp directory). Normalize only that proven root prefix.
            # Symlinks and upward traversal *inside* the project remain invalid.
            if not isinstance(workspace, str) or not workspace:
                return None
            launch = Path(workspace)
            if (
                not launch.is_absolute()
                or ".." in launch.parts
                or not path.is_relative_to(launch)
                or launch.resolve(strict=True) != root
            ):
                return None
            path = root / path.relative_to(launch)
        rel = path.relative_to(root)
        if any(part.startswith(".") or part == "node_modules" for part in rel.parts):
            return None
        if path.resolve() != path:
            return None
        folder = path if path.is_dir() else path.parent
        if not folder.is_dir() or not folder.is_relative_to(root):
            return None
        if folder == root:
            if base["pkey"] == "unassigned" and _git(root) and _owned(root):
                return _alias(db, root, "git")
            return None
        for row in db.execute("SELECT root,pkey,caption FROM projects ORDER BY length(root) DESC"):
            registered = Path(row["root"])
            if (
                registered != root
                and registered.is_relative_to(root)
                and folder.is_relative_to(registered)
            ):
                return {"pkey": row["pkey"], "caption": row["caption"], "origin": "registered"}

        # Registered single projects stay intact even when they contain package manifests.
        is_container = _container(db, base)
        if not is_container and base["pkey"] != "unassigned":
            return None
        first = root / rel.parts[0]
        if first.name.lower() in IGNORED or not _owned(first):
            return None
        for ancestor in (folder, *folder.parents):
            if ancestor == root:
                break
            if _git(ancestor):
                return _alias(db, ancestor, "git") if _owned(ancestor) else None
        if any((first / name).is_file() and not (first / name).is_symlink() for name in MARKERS):
            return _alias(db, first, "manifest")
        if base["pkey"] == "unassigned" and _git(root):
            return _alias(db, root, "git")
        if is_container:
            return _alias(db, first, "folder")
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def tool_paths(payload, src):
    call = payload.get("toolCall")
    call = call if isinstance(call, dict) else {}
    inputs = payload.get("tool_input") if src in ("codex", "claude") else call.get("args")
    args = inputs if isinstance(inputs, dict) else {}
    # Prefer the tool's actual paths over session-level cwd.
    found = False
    for k in PATH_KEYS:
        value = args.get(k)
        if isinstance(value, str) and value:
            found = True
            yield value
    tool = payload.get("tool_name") if src in ("codex", "claude") else call.get("name")
    if not isinstance(tool, str):
        return
    if tool in ("apply_patch", "edit_file", "write_file"):
        patch = inputs if isinstance(inputs, str) else args.get("patch", args.get("input", ""))
        if isinstance(patch, str):
            for line in patch[:65536].splitlines():
                match = re.fullmatch(
                    r"\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)", line
                )
                if match:
                    found = True
                    yield match[1]
    if tool in SHELL_TOOLS:
        cmd = args.get("command", args.get("cmd", args.get("CommandLine", "")))
        if isinstance(cmd, list):
            if cmd[:2] == ["git", "-C"] and len(cmd) > 2 and isinstance(cmd[2], str):
                found = True
                yield cmd[2]
            cmd = cmd[-1] if len(cmd) > 2 and cmd[-2] in ("-c", "-lc") else ""
        if isinstance(cmd, str):
            try:
                # Recognize literal navigation prefixes only. No shell evaluation.
                first = cmd[:2048].splitlines()[0] if cmd else ""
                lexer = shlex.shlex(first, posix=True, punctuation_chars=True)
                lexer.whitespace_split = True
                parts = list(lexer)
                index = None
                if parts[:1] == ["cd"]:
                    index = 2 if parts[1:2] == ["--"] else 1
                if parts[:2] == ["git", "-C"]:
                    index = 2
                if index is not None and len(parts) > index:
                    found = True
                    yield parts[index]
            except ValueError:
                pass
    if not found:
        for k in PATH_KEYS:
            value = payload.get(k)
            if isinstance(value, str) and value:
                yield value


def _state(db, desk):
    state = json.loads(_get(db, "route:" + desk["stream"]) or "{}")
    if state.get("turn") != desk["turn"]:
        return {"turn": desk["turn"], "votes": [], "ids": []}
    return state


def _choose(state, candidate):
    votes = state["votes"] = (state["votes"] + [candidate])[-6:]
    names = [x["pkey"] for x in votes]
    winner, n = Counter(names).most_common(1)[0]
    if len(names) >= 3 and len(set(names[-3:])) == 1:
        state["selected"] = candidate
    elif len(names) >= 4 and n * 2 <= len(names) and max(Counter(names[-4:]).values()) <= 2:
        state["selected"] = MIXED
    elif not state.get("selected") and winner == candidate["pkey"] and n * 3 >= 2 * len(names):
        if n >= (3 if candidate["origin"] == "folder" else 2):
            state["selected"] = candidate


def effective(db, desk, base, *, started=False, workspace=None, payload=None, call_id=None):
    """Select an alias for this turn, without changing native session identity."""
    if base["pkey"] == "temporary":
        return base
    state = _state(db, desk)
    owner = db.execute(
        "SELECT pkey FROM assignments WHERE stream=? AND turn=? AND final_id IS NULL LIMIT 1",
        (desk["stream"], desk["turn"]),
    ).fetchone()
    if owner:
        return dict(base, pkey=owner[0], caption=(state.get("selected") or base)["caption"])
    if os.environ.get("CW_ADAPTIVE", "1") == "0":
        return base
    dirty = False
    if started:
        state = {"turn": desk["turn"], "votes": [], "ids": []}
        # auto_project already resolved an unregistered Git checkout. Launching
        # under src/ or tests/ should use that checkout, not a child named src.
        direct = classify(
            db, base, base["root"] if base["pkey"] == "unassigned" else workspace or base["root"]
        )
        if direct:
            state["selected"] = direct
        dirty = True
    if payload is not None:
        ref = hashlib.sha256(str(call_id).encode()).hexdigest() if call_id is not None else None
        if ref is None or ref not in state["ids"]:
            options = {}
            for index, path in enumerate(tool_paths(payload, desk["src"])):
                if index >= 20:
                    break
                candidate = classify(db, base, path, workspace=workspace)
                if candidate:
                    options[candidate["pkey"]] = candidate
            if options:
                if ref:
                    state["ids"] = (state["ids"] + [ref])[-24:]
                _choose(state, next(iter(options.values())) if len(options) == 1 else MIXED)
                dirty = True
    if dirty:
        _put(db, "route:" + desk["stream"], json.dumps(state, ensure_ascii=False))
    return dict(base, **state["selected"]) if state.get("selected") else base


def allow_state_change(db, remote, event, page_id, compare):
    """Only a proven transition from our own prior acknowledged Notion row may change its key."""
    if (
        db is None
        or remote["stream_id"] != event["stream_id"]
        or remote["source"] != event["source"]
    ):
        return False
    prev = db.execute(
        """SELECT e.payload,d.page FROM events e JOIN deliveries d USING(eid)
        WHERE e.eid=? AND e.stream=? AND d.target='state' AND d.state='acked'""",
        (remote["event_id"], event["stream_id"]),
    ).fetchone()
    try:
        if (
            not prev
            or str(UUID(prev["page"])) != page_id
            or not compare(json.loads(prev["payload"]), remote)
        ):
            return False
    except (TypeError, ValueError, AttributeError):
        return False
    latest = db.execute(
        "SELECT last_ev FROM desks WHERE stream=? AND seq=?", (event["stream_id"], event["seq"])
    ).fetchone()
    if not latest or json.loads(latest[0]) != event:
        return False
    return bool(
        db.execute(
            "SELECT 1 FROM seen WHERE stream=? AND k LIKE 'route-change:%' AND seq>? AND seq<=?",
            (event["stream_id"], remote["seq"], event["seq"]),
        ).fetchone()
    )
