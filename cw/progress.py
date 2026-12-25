"""Turn native hook metadata into bounded CW/1 progress labels. No command replay or file reads."""

from __future__ import annotations

import os
import re
import shlex

# Only fixed vocabulary may leave the command parser. Never echo flags, queries or hosts.
ACTIONS = {
    "Read": "查阅文件",
    "read_file": "查阅文件",
    "view_file": "查阅文件",
    "view_image": "检查图像",
    "Grep": "检索代码",
    "Glob": "查找文件",
    "grep_search": "检索代码",
    "find_by_name": "查找文件",
    "list_dir": "查看目录",
    "apply_patch": "修改文件",
    "Edit": "修改文件",
    "edit_file": "修改文件",
    "replace_file_content": "修改文件",
    "multi_replace_file_content": "修改文件",
    "NotebookEdit": "修改笔记本",
    "Write": "写入文件",
    "write_file": "写入文件",
    "web_search": "查阅资料",
    "search_web": "查阅资料",
    "read_url_content": "查阅资料",
}
SHELL = {"Bash", "exec_command", "shell_command", "run_command", "shell"}
SUFFIX = re.compile(
    r"(?i)^[\w][\w.-]{0,43}\.(?:py|jsx?|tsx?|css|html|rs|go|java|cpp|md|tex|sql|sh|vue|swift|ipynb)$"
)
PRIVATE = re.compile(
    r"(?i)secret|token|passwd|password|credential|private|api.?key|auth|ssh|\.env|\.\.|[a-z0-9_-]{24}|\d{8}|密码|密钥|令牌"
)


def filename(path):
    if not isinstance(path, str) or "://" in path or "?" in path:
        return ""
    parts = re.split(r"[/\\]", path)
    if any(a.startswith(".") and a != "." for a in parts) or PRIVATE.search(path):
        return ""
    return parts[-1] if SUFFIX.fullmatch(parts[-1]) else ""


def command(raw):
    if isinstance(raw, list):
        parts = raw[:20]
        if not all(isinstance(x, str) for x in parts):
            return "", ""
    elif isinstance(raw, str):
        try:
            parts = shlex.split(raw[:2048])[:20]
        except ValueError:
            return "", ""
    else:
        return "", ""
    if not parts:
        return "", ""
    if parts[0] == "cd" and parts[2:3] == ["&&"]:
        parts = parts[3:]
    if not parts:
        return "", ""
    exe = parts[0].split("/")[-1]
    args = parts[1:]
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", exe):
        if args[:1] == ["-m"] and args[1:2] in (["pytest"], ["unittest"]):
            return "运行 Python 测试", ""
        if args and args[0].endswith(".py"):
            return "运行 Python 脚本", args[0]
    if exe in ("pytest", "py.test"):
        return "运行 Python 测试", ""
    if exe in ("pnpm", "npm", "yarn", "bun", "npx"):
        if args[:1] == ["run"]:
            args = args[1:]
        if args:
            return {
                "test": "运行前端测试",
                "build": "构建前端",
                "lint": "检查代码规范",
                "vitest": "运行前端测试",
                "tsc": "检查类型",
            }.get(args[0], ""), ""
    if exe == "git" and args:
        return {
            "diff": "检查 Git 差异",
            "status": "检查 Git 状态",
            "log": "查看提交记录",
            "commit": "提交代码",
            "push": "推送代码",
            "fetch": "获取远端更新",
        }.get(args[0], ""), ""
    return {
        "rg": "检索代码",
        "grep": "检索代码",
        "find": "查找文件",
        "ls": "查看目录",
        "tsc": "检查类型",
        "ruff": "检查 Python 代码",
        "vitest": "运行前端测试",
        "curl": "请求网络接口",
        "ssh": "执行远程操作",
    }.get(exe, ""), ""


def action(payload, allow_files=False):
    call = payload.get("toolCall")
    call = call if isinstance(call, dict) else {}
    name = payload.get("tool_name") or call.get("name")
    if not isinstance(name, str):
        return ""
    raw = payload.get("tool_input", call.get("args"))
    args = raw if isinstance(raw, dict) else {}
    path = ""
    if name in SHELL:
        label, path = command(args.get("command", args.get("cmd", args.get("CommandLine"))))
    elif name in ACTIONS and raw:
        label = ACTIONS[name]
        path = next(
            (
                args[k]
                for k in (
                    "file_path",
                    "path",
                    "filePath",
                    "TargetFile",
                    "AbsolutePath",
                    "file",
                    "Path",
                )
                if k in args
            ),
            "",
        )
        if name == "apply_patch" and allow_files:
            patch = raw if isinstance(raw, str) else args.get("patch", args.get("input"))
            if isinstance(patch, str):
                match = re.search(r"(?m)^\*\*\* (?:Add File|Update File): (.+)$", patch[:32768])
                if match:
                    path = match.group(1)
    else:
        return ""
    if not label:
        return ""
    file = filename(path) if allow_files and os.getenv("CW_PROGRESS_FILES") == "1" else ""
    return label + (" · " + file if file else "")
