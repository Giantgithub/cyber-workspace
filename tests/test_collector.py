"""No network, keychain or real Notion access. Run with python3 test_cw.py."""

import importlib.machinery
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

os.environ.update(CW_TRANSPORT="off", CW_DISCOVER="1", CW_PROJECT_MD="1", CW_ADAPTIVE="1")
os.environ.pop("CW_HOME", None)
SRC = Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader("cw", str(SRC / "cyberctl"))
cw = types.ModuleType("cw")
cw.__file__ = str(SRC / "cyberctl")
sys.dont_write_bytecode = True
loader.exec_module(cw)
cw.DS = {"state": "test-state", "history": "test-history"}


class SimulatedNotion(cw.Notion):
    def __init__(self):
        self.rows = {k: [] for k in cw.DS}
        self.writes = []
        self.timeout = False

    def call(self, m, path, body=None):
        if m == "GET":
            dest = next(k for k, v in cw.DS.items() if v in path)
            return {
                "properties": {
                    k: {
                        "type": cw.prop_type(k, dest),
                        "select": {"options": [{"name": o} for o in cw.SELECTS.get(k, [])]},
                    }
                    for k in cw.FIELDS
                }
            }
        if m == "POST" and path.startswith("data_sources/"):
            self_check = parse_qs(urlsplit(path).query)
            assert self_check["filter_properties"] == cw.FIELDS
            dest = next(k for k, v in cw.DS.items() if v in path)
            res = [
                r
                for r in self.rows[dest]
                if cw.extract(r, dest)[body["filter"]["property"]]
                == body["filter"]["title"]["equals"]
            ]
            return {"results": res}
        if m == "POST" and path == "pages":
            dest = next(k for k, v in cw.DS.items() if v == body["parent"]["data_source_id"])
            row = {"id": str(uuid.uuid4())}
            self.rows[dest].append(row)
        elif m == "PATCH" and path.startswith("pages/"):
            dest = "state"
            row = next(r for r in self.rows[dest] if r["id"] == path[6:])
        else:
            raise AssertionError(path)
        row["properties"] = json.loads(json.dumps(body["properties"]))
        for k, v in row["properties"].items():
            for t in ("rich_text", "title"):
                for part in v.get(t, []):
                    part["plain_text"] = part["text"]["content"]
        self.writes.append((m, dest))
        if self.timeout:
            self.timeout = False
            raise cw.Problem("network", 10)
        return {"id": row["id"]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory(
            prefix="CW test ", dir=os.environ.get("CW_TEST_TMP")
        )
        self.addCleanup(self.sandbox.cleanup)
        self.p = Path(self.sandbox.name).resolve()
        from unittest.mock import patch

        env = patch.dict(os.environ, HOME=str(self.p))
        env.start()
        self.addCleanup(env.stop)
        cw.DATA = self.p / "db"
        self.db = cw.setup()
        self.root = self.p / "demo"
        self.root.mkdir()
        cw.register(self.db, self.root, "demo", "演示项目")
        self.n = SimulatedNotion()
        self.t = time.time()

    def tearDown(self):
        self.db.close()

    def cx(self, ev="UserPromptSubmit", turn="r1", dt=0, session="session-1", **kw):
        return cw.ingest(
            self.db,
            "codex",
            dict(
                cwd=str(self.root),
                session_id=session,
                turn_id=turn,
                hook_event_name=ev,
                prompt="PRIVATE_RAW_CANARY",
                **kw,
            ),
            self.t + dt,
        )

    def ag(self, ev="PreInvocation", **kw):
        return cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd=str(self.root),
                conversationId="ag",
                hookEventName=ev,
                lastUserInput="PRIVATE_RAW_CANARY",
                **kw,
            ),
            self.t,
        )

    def count(self):
        return self.db.execute("SELECT count(*) FROM events").fetchone()[0]

    def backfill(self):
        meta = {"session": "nohook", "cwd": str(self.root), "observed": int(self.t)}
        t = {
            "id": "global-1",
            "startedAt": int(self.t - 4000),
            "completedAt": None,
            "status": "interrupted",
        }
        return meta, t

    def test_quiet_live_thread(self):
        meta, t = self.backfill()
        self.assertEqual(cw.recover_metadata(self.db, meta, t, self.t, True), "would_start")
        self.assertEqual(self.count(), 0)
        self.assertEqual(cw.recover_metadata(self.db, meta, t, self.t), "registered")
        self.assertEqual(cw.recover_metadata(self.db, meta, t, self.t + 500), "present")
        e = [json.loads(r[0]) for r in self.db.execute("select payload from events order by seq")]
        self.assertEqual([x["event"] for x in e], ["start"])
        self.assertEqual(e[0]["at"], cw.stamp(t["startedAt"]))
        self.assertFalse(e[0]["task_id"] or e[0]["result"])
        self.assertEqual(e[0]["status"],"working")
        self.assertEqual(
            cw.recover_metadata(
                self.db,
                meta,
                dict(t, completedAt=int(self.t + 70), status="completed"),
                self.t + 71,
            ),
            "closed",
        )
        self.assertEqual(self.count(), 2)
        self.assertEqual(self.db.execute("SELECT phase FROM desks").fetchone()[0], "standby")

    def test_skip_ended_unconfirmed(self):
        meta, t = self.backfill()
        self.assertEqual(
            cw.recover_metadata(
                self.db, meta, dict(t, status="completed", completedAt=int(self.t - 1)), self.t
            ),
            "finished",
        )
        self.assertEqual(
            cw.recover_metadata(self.db, dict(meta, observed=None), t, self.t), "unconfirmed"
        )
        self.assertEqual(self.count(), 0)

    def test_backfill_native_handoff(self):
        meta, t = self.backfill()
        cw.recover_metadata(self.db, meta, t, self.t)
        self.assertIsNone(self.cx(turn=t["id"], session=meta["session"]))
        self.assertEqual(
            self.cx("PostToolUse", turn=t["id"], session=meta["session"], dt=1)["event"], "activity"
        )
        self.cx("Stop", turn=t["id"], session=meta["session"], dt=2)
        self.assertEqual(cw.recover_metadata(self.db, meta, t, self.t + 3), "present")
        self.assertEqual(self.count(), 3)
        self.cx(turn="new-id", session=meta["session"], dt=4)
        self.assertEqual(cw.recover_metadata(self.db, meta, t, self.t + 5), "older")
        self.assertEqual(self.count(), 4)

    def test_metadata_only_discovery(self):
        def serve(action, args, idx):
            self.assertEqual(action, "thread/list")
            self.assertTrue(
                args["currentAccountOnly"] and args["useStateDbOnly"] and not args["archived"]
            )
            row = {
                "id": "t1",
                "source": "vscode",
                "cwd": str(self.root),
                "updatedAt": self.t,
                "preview": "not-for-logs",
                "status": {"type": "notLoaded"},
            }
            return {
                "data": [
                    row,
                    dict(row, id="child", parentThreadId="t1"),
                    dict(row, id="temporary", ephemeral=True),
                    dict(row, id="task", source="exec"),
                ]
            }

        ms = list(cw.iter_recent(serve, self.t, {}))
        self.assertEqual(len(ms), 1)
        self.assertNotIn("preview", ms[0])

        def turns(action, args, idx):
            self.assertEqual(action, "thread/turns/list")
            self.assertEqual(args["itemsView"], "notLoaded")
            return {"data": [dict(items=["content"], itemsView="full")]}

        with self.assertRaises(cw.Problem):
            cw.read_turns(turns, "t1", 1, 9)

    def test_discover_new_after_global(self):
        meta, t = self.backfill()
        cw.put(self.db, "global_since", str(int(self.t - 200)))
        short = dict(t, startedAt=int(self.t - 50))
        self.assertEqual(
            cw.recover_metadata(self.db, dict(meta, observed=None), short, self.t), "registered"
        )
        self.assertEqual(self.count(), 1)
        cw.drain(self.db, self.n)
        self.assertEqual(len(self.n.rows["state"]), 1)
        self.assertEqual(len(self.n.rows["history"]), 1)

    def test_offline_restart_two_destinations(self):
        self.cx()
        self.assertIsNone(self.cx())
        self.cx("PermissionRequest")
        self.cx("PostToolUse", tool_use_id="x")
        self.cx("Stop")
        self.cx("SessionEnd")
        self.assertEqual(self.count(), 5)
        self.db.close()
        self.db = cw.setup()
        self.assertEqual(cw.drain(self.db)["mode"], "local_only")
        self.n.check()
        h = cw.drain(self.db, self.n)
        self.assertEqual(h["queue"]["history"]["acked"], 5)
        self.assertEqual(len(self.n.rows["state"]), 1)
        self.assertEqual(cw.extract(self.n.rows["state"][0], "state")["seq"], 5)
        self.assertEqual(self.cx(turn="r2")["seq"], 6)
        self.assertIsNone(self.cx("Stop", turn="r1"))
        cw.drain(self.db, self.n)
        self.assertIn(("PATCH", "state"), self.n.writes)
        self.assertNotIn("PRIVATE_RAW_CANARY", str(list(self.db.iterdump())))

    def test_antigravity_child_and_idle(self):
        self.ag("SessionStart")
        self.ag()
        for i in range(4):
            self.ag(invocationNum=i)
        self.assertIsNone(self.ag("Stop", rootConversationId="other"))
        self.assertEqual(self.ag("Stop", fullyIdle=False)["status"], "working")
        self.assertEqual(self.ag("Stop", fullyIdle=True)["event"], "turn_end")
        self.ag()
        self.assertEqual(self.ag("Stop", terminationReason="USER_CANCELED")["event"], "interrupt")
        self.assertEqual(self.count(), 5)

    def test_optional_receipt_and_redaction(self):
        self.cx()
        h = cw.issue_handle(
            self.db, "codex", dict(session="session-1", turn="r1", task_id="a1", cwd=str(self.root))
        )
        p = dict(handle=h["handle"], task_id="a1", summary="API Key: private_123456")
        cw.submit(self.db, "describe", p)
        self.assertNotIn("private_123456", str(list(self.db.iterdump())))
        p.update(summary="测试通过。", result="completed")
        cw.submit(self.db, "result", p)
        self.assertTrue(cw.submit(self.db, "result", p)["repeat"])
        self.assertIsNone(self.cx("Stop"))
        self.cx(turn="r2")
        with self.assertRaises(cw.Problem):
            cw.submit(self.db, "result", p)

    def test_crash_after_create_and_retry(self):
        self.cx()
        self.n.timeout = True
        cw.drain(self.db, self.n)
        self.assertEqual(len(self.n.rows["state"]), 1)
        cw.put(self.db, "retry_time", "0")
        self.db.execute("UPDATE deliveries SET due=0")
        cw.drain(self.db, self.n)
        self.assertEqual(len(self.n.rows["state"]), 1)
        self.assertEqual(cw.doctor(self.db)["queue"]["state"]["acked"], 1)

    def test_explicit_adapter_notes_never_fall_back_to_prompt(self):
        first = self.cx(cw_progress="Check map labels")
        self.assertEqual(first["summary_kind"], "explicit")
        self.assertEqual(first["summary"], "Check map labels")
        e = self.cx("PostToolUse", tool_use_id="stage", cw_progress="Updated label spacing")
        self.assertEqual(e["summary"], "Updated label spacing")
        end = self.cx("Stop", cw_progress="24 checks passed", last_assistant_message="PRIVATE_END")
        self.assertEqual(end["summary"], "24 checks passed")
        self.assertNotIn("PRIVATE", str(list(self.db.iterdump())))
        other = self.cx(session="b", cw_progress="token=PRIVATE")
        self.assertEqual(other["summary_kind"], "fallback")

    def test_safe_progress_changes_and_duplicate_tool(self):
        self.cx()
        params=dict(tool_name="exec_command",tool_input={"cmd":"npm run build --private NO_ARGUMENTS"})
        first=self.cx("PostToolUse",tool_use_id="1",dt=2,**params)
        self.assertEqual(first["summary"],"构建前端")
        self.assertIsNone(self.cx("PostToolUse",tool_use_id="2",dt=3,**params))
        params["tool_input"]={"cmd":"npm test --match NO_ARGUMENTS"}
        second=self.cx("PostToolUse",tool_use_id="3",dt=4,**params)
        self.assertEqual(second["summary"],"运行前端测试")
        self.assertIsNone(self.cx("PostToolUse",tool_use_id="3",dt=6,**params))
        self.assertNotIn("NO_ARGUMENTS",str(list(self.db.iterdump())))
        self.assertNotIn("PRIVATE_RAW_CANARY",str(list(self.db.iterdump())))

    def test_progress_for_native_adapters(self):
        self.ag()
        a=self.ag("PostToolUse",toolCall={"id":"call1","name":"run_command","args":{"CommandLine":"git diff"}})
        self.assertEqual(a["summary"],"检查 Git 差异")
        self.ag("Stop",last_assistant_message="Test reply")
        self.assertIn("Test reply",str(cw.bridge.batch(self.db,cw.val(self.db,"device"))))
        self.cc()
        c=self.cc("PostToolUse",tool_name="Bash",tool_input={"command":"pytest"},tool_use_id="use1")
        self.assertEqual(c["summary"],"运行 Python 测试")

    def test_cross_day_pulse(self):
        a = self.cx()
        self.assertIsNone(self.cx("PostToolUse", dt=60, tool_use_id="tool1"))
        self.assertIsNone(self.cx("PostToolUse", dt=315, tool_use_id="tool1"))
        b = self.cx("PostToolUse", dt=86400, tool_use_id="tool2")
        self.assertEqual((b["event"], a["stream_id"]), ("pulse", b["stream_id"]))
        self.assertEqual(len(list((self.root / ".cyber-status").glob("*.md"))), 2)
        cw.drain(self.db, self.n)
        self.assertEqual(len(self.n.rows["history"]), 1)

    def test_split_ack_and_rate_limit(self):
        self.cx()

        class Denied:
            def send(self, d, e, previous):
                if d == "state":
                    raise cw.Problem("http_403")

        h = cw.drain(self.db, Denied())
        self.assertEqual(h["queue"]["state"]["paused"], 1)
        self.assertEqual(cw.drain(self.db, self.n)["queue"]["history"]["acked"], 1)
        self.cx("Stop")

        class Limit:
            def send(self, *args):
                raise cw.Problem("http_429", 120)

        cw.drain(self.db, Limit())
        self.assertGreaterEqual(float(cw.val(self.db, "retry_time")), self.t + 120)
        self.assertEqual(cw.drain(self.db, self.n)["queue"]["history"]["pending"], 1)

    def test_symlink_and_unknown(self):
        (self.root / ".cyber-status").symlink_to(self.p)
        self.cx()
        self.assertEqual(cw.doctor(self.db)["md_pending"], 1)
        self.assertFalse(list(self.p.glob("*.md")))
        with self.assertRaises(cw.Problem):
            cw.project(self.db, str(self.p))

    def test_two_sources_interleaved(self):
        self.cx()
        self.ag()
        self.cx(session="session-2")
        self.assertEqual(len(list((self.root / ".cyber-status").glob("*.md"))), 3)
        self.assertNotIn("PRIVATE_RAW_CANARY", str(list(self.db.iterdump())))

    def test_first_activity_without_register(self):
        repo = self.p / "unlisted-sensitive-name"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        nested = repo / "src"
        nested.mkdir()
        rootignore = repo / ".gitignore"
        rootignore.write_text("*.log\n")
        data = dict(cwd=str(nested), session_id="new-session", turn_id="r1")
        cw.ingest(self.db, "codex", dict(data, hook_event_name="SessionStart"))
        self.assertFalse((repo / ".cyber-status").exists())
        a = cw.ingest(self.db, "codex", dict(data, hook_event_name="UserPromptSubmit"))
        self.assertTrue(a["project_key"].startswith("auto-"))
        self.assertNotIn(repo.name, str(a))
        folder = repo / ".cyber-status"
        self.assertTrue(folder.is_dir())
        self.assertFalse((nested / ".cyber-status").exists())
        b = cw.ingest(self.db, "codex", dict(data, hook_event_name="Stop"))
        self.assertEqual(a["stream_id"], b["stream_id"])
        self.assertEqual(len(list(folder.glob("*.md"))), 1)
        self.assertIn(b["event_id"], next(folder.glob("*.md")).read_text())
        cw.ingest(
            self.db, "codex", dict(data, session_id="another", hook_event_name="UserPromptSubmit")
        )
        self.assertEqual(len(list(folder.glob("*.md"))), 2)
        self.assertEqual(rootignore.read_text(), "*.log\n")
        self.assertEqual(
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(repo),
                    "status",
                    "--porcelain",
                    "--untracked-files=all",
                    "--",
                    ".cyber-status",
                ]
            ),
            b"",
        )
        self.assertEqual(
            cw.register(self.db, repo, "friendly-key", "测试新项目")["registered"], True
        )
        mapped = cw.ingest(
            self.db, "codex", dict(data, turn_id="r2", hook_event_name="UserPromptSubmit")
        )
        self.assertEqual(mapped["project_key"], "friendly-key")

    def test_unlisted_non_git(self):
        folder = self.p / "empty"
        folder.mkdir()
        a = cw.ingest(
            self.db,
            "codex",
            dict(cwd=str(folder), session_id="u", turn_id="x", hook_event_name="UserPromptSubmit"),
        )
        self.assertEqual(a["project_key"], "unassigned")
        b = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd=str(folder), conversationId="u", hookEventName="PreInvocation"),
        )
        self.assertEqual(b["project_key"], "unassigned")
        self.assertEqual(len(list((folder / ".cyber-status").glob("*.md"))), 2)
        with self.assertRaises(cw.Problem):
            cw.project(self.db, str(folder))

    def test_no_project(self):
        for i, root in enumerate(("", str(Path.home()), "/", str(self.p / ".private"))):
            a = cw.ingest(
                self.db,
                "codex",
                dict(
                    cwd=root,
                    session_id="tmp" + str(i),
                    turn_id="x",
                    hook_event_name="UserPromptSubmit",
                ),
            )
            self.assertEqual(a["project_key"], "temporary")
        self.assertEqual(len(list((cw.DATA / ".cyber-status").glob("*.md"))), 4)

    def test_blocked_snapshot_recover(self):
        from unittest.mock import patch

        original = cw.validate_folder

        def denied(p):
            if p == self.root:
                raise PermissionError(13, "test")
            return original(p)

        with patch.object(cw, "validate_folder", side_effect=denied):
            self.cx()
        self.assertEqual(cw.doctor(self.db)["md_mirrored"], 1)
        self.assertEqual(cw.doctor(self.db)["md_pending"], 0)
        self.cx("Stop")
        self.assertEqual(cw.doctor(self.db)["md_mirrored"], 0)
        self.assertEqual(len(list((self.root / ".cyber-status").glob("*.md"))), 1)

    def test_real_tool_without_submit(self):
        e = self.cx("PostToolUse", tool_use_id="u")
        self.assertEqual(e["event"], "start")
        self.assertIsNone(self.cx("UserPromptSubmit"))
        self.cx("Stop")
        self.assertEqual(self.count(), 2)

    def test_metadata_poll(self):
        self.cx("SessionStart")
        cfg = dict(
            binding=cw.sha("codex", "demo", "session-1"),
            sid="session-1",
            root=str(self.root),
            key="demo",
            since=self.t,
        )
        a = dict(id="r1", startedAt=self.t, completedAt=None, status="interrupted")

        def poll(*rows):
            cw.reconcile(self.db, cfg, rows, self.t + 50)

        poll(
            a,
            dict(
                a, id="other", startedAt=self.t - 100, completedAt=self.t - 50, status="completed"
            ),
        )
        poll(a)
        self.assertEqual(self.count(), 1)
        self.assertIsNone(self.cx())
        done = dict(a, status="completed", completedAt=self.t + 10)
        poll(done)
        poll(done)
        self.assertEqual(self.count(), 2)
        self.assertEqual(self.db.execute("SELECT phase FROM desks").fetchone()[0], "standby")
        b = dict(a, id="r2", startedAt=self.t + 20)
        poll(b, done)
        self.cx("Stop", "r2", dt=25)
        poll(dict(b, status="completed", completedAt=self.t + 25), done)
        self.assertEqual(self.count(), 4)

    def test_explicit_native_turn_replaces_fallback(self):
        self.cx()
        self.cx("Stop")
        cfg = dict(
            binding=cw.sha("codex", "demo", "session-1"),
            sid="session-1",
            root=str(self.root),
            key="demo",
            since=self.t,
        )
        cw.reconcile(
            self.db,
            cfg,
            [dict(id="r1", startedAt=self.t, completedAt=self.t + 4, status="completed")],
            self.t + 50,
        )
        self.assertEqual(self.count(), 2)

    def collection(self):
        """Create disposable fixtures with no external workspace or user data."""
        cw.register(self.db, self.root, "demo", "演示项目", container=True)
        for item in ("red/sub", "blue/sub", "lib/.git", "known/src", "plain/sub", "tmp/ignored"):
            (self.root / item).mkdir(parents=True, exist_ok=True)
        cw.register(self.db, self.root / "known", "known", "已登记")
        return cw.project(self.db, str(self.root))

    def route_call(self, i, folder, turn="r1"):
        return self.cx(
            "PostToolUse",
            turn=turn,
            tool_name="exec_command",
            tool_use_id=str(i),
            tool_input={"workdir": folder, "cmd": "IGNORE_COMMAND_BODY"},
        )

    def latest(self, stream):
        return json.loads(
            self.db.execute("SELECT last_ev FROM desks WHERE stream=?", (stream,)).fetchone()[0]
        )

    def test_route_registered_child_and_turn_reset(self):
        self.collection()
        sid = self.cx()["stream_id"]
        self.route_call(1, "known/src")
        self.route_call(1, "known/src")
        self.assertEqual(self.latest(sid)["project_key"], "demo")
        self.route_call(2, "known")
        self.assertEqual(self.latest(sid)["project_key"], "known")
        self.assertEqual(self.cx("Stop")["project_key"], "known")
        fresh = self.cx(turn="r2")
        self.assertEqual(fresh["stream_id"], sid)
        self.assertEqual(fresh["project_key"], "demo")
        self.assertEqual(cw.doctor(self.db)["project_changes"], 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM desks").fetchone()[0], 1)

    def test_route_two_clients_one_anonymous_project(self):
        self.collection()
        sid = self.cx()["stream_id"]
        self.route_call(1, "plain")
        self.route_call(2, "plain/sub")
        self.assertEqual(self.latest(sid)["project_key"], "demo")
        self.route_call(3, "plain")
        key = self.latest(sid)["project_key"]
        self.assertRegex(key, "^auto-[0-9a-f]{16}$")
        ag = self.ag()["stream_id"]
        for idx in range(3):
            self.ag(
                "PostToolUse",
                toolCall={
                    "id": str(idx),
                    "name": "run_command",
                    "args": {"Cwd": str(self.root / "plain/sub")},
                },
            )
        self.assertEqual(self.latest(ag)["project_key"], key)
        self.assertNotEqual(ag, sid)
        self.db.close()
        self.db = cw.setup()
        self.assertEqual(
            cw.routing.classify(self.db, cw.project(self.db, str(self.root)), "plain")["pkey"], key
        )
        outbound = self.db.execute("SELECT payload FROM events").fetchall()
        for r in outbound:
            for value in ("IGNORE_COMMAND_BODY", "PRIVATE_RAW_CANARY", "plain", str(self.root)):
                self.assertNotIn(value, r[0])

    def test_route_all_markers_and_git_file(self):
        base = self.collection()
        for name in cw.routing.MARKERS:
            with self.subTest(marker=name):
                marker = self.root / "red" / name
                marker.touch()
                self.assertEqual(
                    cw.routing.classify(self.db, base, "red/sub")["origin"], "manifest"
                )
                marker.unlink()
        (self.root / "red/.git").touch()
        self.assertEqual(cw.routing.classify(self.db, base, "red/sub")["origin"], "git")
        self.assertEqual(cw.routing.classify(self.db, base, "lib")["origin"], "git")
        (self.root / "known/src/package.json").touch()
        self.assertEqual(cw.routing.classify(self.db, base, "known/src")["pkey"], "known")

    def test_route_container_is_opt_in(self):
        child = self.root / "sub"
        child.mkdir()
        (child / "package.json").touch()
        base = cw.project(self.db, str(self.root))
        self.assertIsNone(cw.routing.classify(self.db, base, "sub"))
        cw.register(self.db, self.root, "demo", "演示项目", container=True)
        self.assertEqual(cw.routing.classify(self.db, base, "sub")["origin"], "manifest")
        cw.register(self.db, self.root, "demo", "演示项目", container=False)
        self.assertIsNone(cw.routing.classify(self.db, base, "sub"))

    def test_route_discovery_remains_separate(self):
        from unittest.mock import patch

        self.collection()
        other = self.p / "external"
        other.mkdir()
        with patch.dict(os.environ, CW_DISCOVER="0", CW_ADAPTIVE="1"):
            with self.assertRaises(cw.Problem):
                cw.ingest(
                    self.db,
                    "codex",
                    dict(
                        cwd=str(other),
                        session_id="t",
                        turn_id="1",
                        hook_event_name="UserPromptSubmit",
                    ),
                )
        with patch.dict(os.environ, CW_ADAPTIVE="0"):
            self.cx()
            for i in range(4):
                self.route_call(i, "known")
            self.assertEqual(
                self.db.execute(
                    "SELECT count(*) FROM seen WHERE k LIKE 'route-change:%'"
                ).fetchone()[0],
                0,
            )

    def test_route_rejects_unsafe_and_generic_paths(self):
        base = self.collection()
        (self.root / "escape").symlink_to(self.p)
        for item in (
            "",
            "/",
            "../outside",
            "tmp/ignored",
            "./.credentials",
            "src",
            "escape",
            "$DATA",
            "https://example.org/path",
            "red/../blue",
            "~/private",
        ):
            self.assertIsNone(cw.routing.classify(self.db, base, item), item)

    def test_route_literal_shell_and_patch_evidence(self):
        paths = cw.routing.tool_paths
        for cmd in (
            "cd -- 'red/sub' && true",
            "git -C red/sub status",
            ["git", "-C", "red/sub", "status"],
            ["sh", "-lc", "cd red/sub; true"],
        ):
            self.assertEqual(
                list(paths({"tool_name": "Bash", "tool_input": {"command": cmd}}, "codex")),
                ["red/sub"],
            )
        self.assertEqual(
            list(paths({"tool_name": "Bash", "tool_input": {"command": "echo red"}}, "codex")), []
        )
        patch = "*** Begin Patch\n*** Update File: known/abc.py\n+UNSAVED_CONTENT\n*** End Patch"
        self.assertEqual(
            list(paths({"tool_name": "apply_patch", "tool_input": patch}, "codex")),
            ["known/abc.py"],
        )

    def test_route_canonical_workspace_alias(self):
        base = self.collection()
        launch = self.p / "shortcut"
        launch.symlink_to(self.root)
        for target in ("known", "lib", "red"):
            with self.subTest(target=target):
                self.assertEqual(
                    cw.routing.classify(self.db, base, str(launch / target), str(launch)),
                    cw.routing.classify(self.db, base, target),
                )
        self.assertIsNone(cw.routing.classify(self.db, base, str(launch / "known"), str(self.p)))
        self.assertIsNone(cw.routing.classify(self.db, base, str(launch / "../other"), str(launch)))

    def test_route_ambiguous_then_recovers(self):
        self.collection()
        sid = self.cx()["stream_id"]
        for i, path in enumerate(("red", "blue", "red", "blue")):
            self.route_call(i, path)
        self.assertEqual(self.latest(sid)["project_key"], "multi-project")
        for i in range(3):
            self.route_call(10 + i, "known/src")
        self.assertEqual(self.latest(sid)["project_key"], "known")
        self.route_call(14, "lib")
        self.assertEqual(self.latest(sid)["project_key"], "known")

    def test_route_explicit_owner_keeps_assignment(self):
        self.collection()
        sid = self.cx()["stream_id"]
        handle = cw.issue_handle(
            self.db,
            "codex",
            dict(session="session-1", turn="r1", task_id="build", cwd=str(self.root)),
        )
        for i in range(3):
            self.route_call(i, "known/src")
        self.assertEqual(self.latest(sid)["project_key"], "demo")
        cw.submit(
            self.db,
            "result",
            dict(**handle, summary="检查完成。", task_id="build", result="completed"),
        )
        self.assertEqual(self.latest(sid)["project_key"], "demo")

    def test_route_notion_ack_and_foreign_conflict(self):
        self.collection()
        self.cx()
        cw.drain(self.db, self.n)
        self.route_call(1, "known")
        self.route_call(2, "known")
        cw.drain(self.db, self.n)
        self.assertEqual(len(self.n.rows["state"]), 1)
        e = cw.extract(self.n.rows["state"][0], "state")
        self.assertEqual(e["project_key"], "known")
        self.assertEqual(cw.extract(self.n.rows["history"][0], "history")["project_key"], "demo")
        self.assertEqual(cw.doctor(self.db)["issues"], [])
        self.n.rows["state"][0]["id"] = str(uuid.uuid4())
        self.cx(turn="r2")
        cw.drain(self.db, self.n)
        self.assertIn("identity_conflict", cw.doctor(self.db)["issues"])

    def test_route_local_snapshot_and_archive(self):
        from cw.engine import Local

        self.collection()
        local = Local(self.p / "archive.sqlite")
        sid = self.cx()["stream_id"]
        cw.drain(self.db, local)
        self.route_call(1, "lib")
        self.route_call(2, "lib")
        cw.drain(self.db, local)
        snap = local.snapshot()
        self.assertEqual(len(snap["workstations"]), 1)
        self.assertEqual(snap["workstations"][0]["thread_id"], sid)
        self.assertTrue(snap["workstations"][0]["project_key"].startswith("auto-"))
        local.daily()
        self.assertEqual(len(local.store.query_daily_summaries()), 2)

    # Synthetic protocol payloads only. No real Claude Code process is launched.
    def cc(self, name="UserPromptSubmit", prompt_id="p-1", **extra):
        return cw.ingest(
            self.db,
            "claude",
            {
                "session_id": "cc-demo",
                "hook_event_name": name,
                "cwd": str(self.root),
                "prompt_id": prompt_id,
                "prompt": "DO_NOT_STORE_INPUT",
                "last_assistant_message": "DO_NOT_STORE_OUTPUT",
                "transcript_path": "DO_NOT_OPEN",
                **extra,
            },
            self.t + self.count(),
        )

    def test_claude_standard_turn_and_stale_callbacks(self):
        self.assertIsNone(self.cc("SessionStart", None))
        a = self.cc()
        self.assertEqual((a["source"], a["event"]), ("claude", "start"))
        self.assertIsNone(self.cc())
        self.assertEqual(self.cc("PermissionRequest", tool_name="Bash")["event"], "wait")
        self.assertIsNone(self.cc("PermissionRequest", tool_name="Bash"))
        self.assertEqual(
            self.cc("PostToolUse", tool_name="Bash", tool_use_id="tool-1")["event"], "activity"
        )
        self.assertIsNone(self.cc("PostToolUse", tool_name="Bash", tool_use_id="tool-1"))
        self.assertEqual(self.cc("Stop")["status"], "standby")
        self.assertIsNone(self.cc("Stop"))
        self.assertIsNone(self.cc("PostToolUse", tool_name="Bash", tool_use_id="late"))
        b = self.cc(prompt_id="p-2")
        self.assertEqual(a["stream_id"], b["stream_id"])
        self.assertNotEqual(a["turn_id"], b["turn_id"])
        self.assertIsNone(self.cc("Stop", prompt_id="p-1"))
        self.assertEqual(self.cc("Interrupt", prompt_id="p-2")["event"], "interrupt")
        self.assertIsNone(self.cc("SessionEnd", None))
        self.assertNotIn("DO_NOT_", str(list(self.db.iterdump())))

    def test_claude_permission_and_question(self):
        self.assertIsNone(self.cc("PreToolUse", tool_name="Read"))
        a = self.cc("PreToolUse", tool_name="AskUserQuestion")
        self.assertEqual(a["event"], "wait")
        self.assertIsNone(self.cc())
        self.assertEqual(
            self.cc("PostToolUse", tool_name="AskUserQuestion", tool_use_id="q")["status"],
            "working",
        )
        self.assertEqual(self.cc("SessionEnd", None)["event"], "checkout")
        self.assertIsNone(self.cc("SessionEnd", None))

    def test_claude_no_id_resume_and_child_filter(self):
        self.assertIsNone(self.cc(agent_id="child", agent_type="worker"))
        self.assertEqual(self.count(), 0)
        a = self.cc(prompt_id=None, agent_type="custom-main")
        self.assertIsNone(self.cc("PostToolUse", None, agent_id="child", tool_name="Read"))
        self.assertEqual(self.cc("Stop", None)["event"], "turn_end")
        self.db.close()
        self.db = cw.setup()
        self.assertIsNone(self.cc("SessionStart", None, source="resume"))
        b = self.cc(prompt_id=None)
        self.assertNotEqual(a["turn_id"], b["turn_id"])
        self.assertEqual(a["stream_id"], b["stream_id"])

    def test_claude_tool_failure_no_task_result(self):
        self.cc()
        err = self.cc("PostToolUseFailure", tool_use_id="f1", error="DO_NOT_STORE_ERROR")
        self.assertEqual(err["event"], "activity")
        self.assertIsNone(self.cc("PostToolUseFailure", tool_use_id="f1"))
        fail = self.cc("StopFailure", error_details="DO_NOT_STORE_DETAILS")
        self.assertEqual(fail["event"], "interrupt")
        self.assertIsNone(fail["result"])
        self.assertNotIn("DO_NOT_", str(list(self.db.iterdump())))

    def test_claude_adaptive_paths_and_task_pin(self):
        self.collection()
        a = self.cc(
            "PostToolUse",
            tool_name="Edit",
            tool_use_id="e1",
            tool_input={
                "file_path": str(self.root / "known/src/a.py"),
                "new_string": "DO_NOT_STORE_FILE",
            },
        )
        b = self.cc(
            "PostToolUse",
            tool_name="Read",
            tool_use_id="e2",
            tool_input={"file_path": str(self.root / "known/src/b.py")},
            tool_response="DO_NOT_STORE_TOOL",
        )
        self.assertEqual(a["stream_id"], b["stream_id"])
        self.assertEqual(b["project_key"], "known")
        handle = cw.issue_handle(
            self.db,
            "claude",
            {"session": "cc-demo", "cwd": str(self.root), "turn": "p-1", "task_id": "review"},
        )
        for i in range(4):
            self.cc(
                "PostToolUse",
                tool_name="Bash",
                tool_use_id=f"pin-{i}",
                tool_input={"command": "cd red && pwd"},
            )
        out = cw.submit(
            self.db,
            "result",
            dict(
                handle=handle["handle"], task_id="review", result="completed", summary="审阅完成。"
            ),
        )
        self.assertIn("event_id", out)
        self.assertEqual(self.latest(a["stream_id"])["project_key"], "known")
        self.assertNotIn("DO_NOT_", str(list(self.db.iterdump())))

    def test_claude_generated_command_is_silent_local_and_non_overwriting(self):
        b = self.p / "bin"
        b.mkdir()
        shutil.copy2(SRC / "cyberctl", b / "cyberctl")
        shutil.copytree(SRC / "cw", b / "cw")
        ctl = str(b / "cyberctl")
        env = dict(
            os.environ, CW_HOME=str(self.p / "collector"), CLAUDE_CONFIG_DIR=str(self.p / "config")
        )

        def run(*args):
            return json.loads(subprocess.check_output([ctl, *args], env=env, text=True))

        run("register", str(self.root), "demo", "项目")
        cfg = run("hooks", "claude")
        self.assertEqual(set(cfg["hooks"]), set(cw.claude.EVENTS))
        self.assertEqual(cfg["hooks"]["PreToolUse"][0]["matcher"], "^AskUserQuestion$")
        run("install-hook", "claude", str(self.root))
        path = self.root / ".claude/settings.local.json"
        self.assertEqual(json.loads(path.read_text()), cfg)
        existing = path.read_bytes()
        refused = subprocess.run(
            [ctl, "install-hook", "claude", str(self.root)], env=env, capture_output=True
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(path.read_bytes(), existing)
        command = shlex.split(cfg["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])
        for raw in (
            json.dumps(
                {"session_id": "x", "cwd": str(self.root), "hook_event_name": "UserPromptSubmit"}
            ),
            "bad-json",
        ):
            p = subprocess.run(command, input=raw, env=env, capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        self.assertEqual(run("doctor")["queue"]["history"]["pending"], 1)

    def test_claude_notion_mock_and_local_lifecycle(self):
        from cw.engine import Local

        first = self.cc()
        self.cc("Stop")
        self.cc("SessionEnd", None)
        cw.drain(self.db, self.n)
        self.assertEqual(cw.extract(self.n.rows["state"][0], "state")["source"], "claude")
        local = Local(self.p / "board.db")
        for item in self.n.rows["history"]:
            local.send("history", cw.extract(item, "history"))
        local.daily()
        snap = local.snapshot()
        self.assertEqual(snap["queues"]["claude"][0]["thread_id"], first["stream_id"])
        self.assertEqual(snap["stats"]["today_completed"], 0)
        self.assertEqual(local.store.query_daily_summaries()[0]["source"], "claude")
        self.assertFalse(snap["queues"]["codex"] or snap["queues"]["agent"])

    def test_process_hooks_and_locks(self):
        b = self.p / "bin"
        b.mkdir()
        for name in ("cyberctl", "cyber-sync"):
            shutil.copy2(SRC / name, b / name)
        shutil.copytree(SRC / "cw", b / "cw")

        def run(*args):
            return json.loads(subprocess.check_output([str(b / "cyberctl"), *args], text=True))

        run("register", str(self.root), "demo", "试验")
        for src in ("codex", "antigravity"):
            run("install-hook", src, str(self.root))
        hook = json.loads((self.root / ".codex/hooks.json").read_text())["hooks"][
            "UserPromptSubmit"
        ][0]["hooks"][0]["command"]
        procs = [
            subprocess.Popen(
                shlex.split(hook), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
            )
            for i in range(8)
        ]
        for i, p in enumerate(procs):
            p.stdin.write(
                json.dumps(
                    dict(
                        cwd=str(self.root),
                        session_id="S" + str(i // 2),
                        turn_id="T",
                        hook_event_name="UserPromptSubmit",
                    )
                )
            )
            p.stdin.close()
        for p in procs:
            self.assertEqual(p.stdout.read().strip(), "{}")
            p.stdout.close()
            self.assertEqual(p.wait(), 0)
        stat = json.loads(subprocess.check_output([str(b / "cyber-sync"), "drain"]))
        self.assertEqual(stat["queue"]["history"]["pending"], 4)
        self.assertIsNone(stat["hook_error"])
        self.assertEqual(stat["md_pending"], 0)

    def test_antigravity_unlisted_git_and_workspace_paths(self):
        repo = self.p / "ag-secret-repo-name"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        nested = repo / "src"
        nested.mkdir()
        rootignore = repo / ".gitignore"
        rootignore.write_text("*.tmp\n")
        e = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd=str(nested),
                conversationId="ag-git-1",
                hookEventName="PreInvocation",
                lastUserInput="RAW_SECRET_PROMPT",
            ),
        )
        self.assertTrue(e["project_key"].startswith("auto-"))
        self.assertNotIn(repo.name, str(e))
        self.assertNotIn("RAW_SECRET_PROMPT", str(list(self.db.iterdump())))
        self.assertTrue((repo / ".cyber-status").is_dir())
        self.assertFalse((nested / ".cyber-status").exists())
        self.assertEqual(rootignore.read_text(), "*.tmp\n")
        self.assertEqual(
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(repo),
                    "status",
                    "--porcelain",
                    "--untracked-files=all",
                    "--",
                    ".cyber-status",
                ]
            ),
            b"",
        )
        t0 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="", workspacePaths=[], conversationId="ag-empty", hookEventName="PreInvocation"
            ),
        )
        self.assertEqual(t0["project_key"], "temporary")
        sub1 = self.root / "sub1"
        sub1.mkdir()
        sub2 = self.root / "sub2"
        sub2.mkdir()
        r1 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(sub1)],
                conversationId="ag-wp-1",
                hookEventName="PreInvocation",
            ),
        )
        self.assertEqual(r1["project_key"], "demo")
        r2 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(sub1), str(sub2)],
                conversationId="ag-wp-same",
                hookEventName="PreInvocation",
            ),
        )
        self.assertEqual(r2["project_key"], "demo")
        other = self.p / "other-reg"
        other.mkdir()
        cw.register(self.db, other, "other", "另一项目")
        r3 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(self.root), str(other)],
                conversationId="ag-wp-diff",
                hookEventName="PreInvocation",
            ),
        )
        self.assertEqual(r3["project_key"], "temporary")
        r4 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(self.root), str(repo)],
                conversationId="ag-wp-mix",
                hookEventName="PreInvocation",
            ),
        )
        self.assertEqual(r4["project_key"], "temporary")
        for i, bad in enumerate((str(Path.home()), "/", str(self.p / ".hidden"))):
            tb = cw.ingest(
                self.db,
                "antigravity",
                dict(cwd=bad, conversationId="ag-bad-" + str(i), hookEventName="PreInvocation"),
            )
            self.assertEqual(tb["project_key"], "temporary")

    def test_antigravity_transition_and_handle_isolation(self):
        a = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd="", conversationId="ag-move", hookEventName="PreInvocation"),
            self.t,
        )
        self.assertEqual((a["project_key"], a["status"]), ("temporary", "working"))
        b = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd=str(self.root), conversationId="ag-move", hookEventName="PreInvocation"),
            self.t + 10,
        )
        self.assertEqual((b["project_key"], b["status"]), ("demo", "working"))
        self.assertNotEqual(a["stream_id"], b["stream_id"])
        old_desk = self.db.execute(
            "SELECT phase,closed,last_ev FROM desks WHERE stream=?", (a["stream_id"],)
        ).fetchone()
        self.assertEqual((old_desk["phase"], old_desk["closed"]), ("offline", 1))
        self.assertEqual(json.loads(old_desk["last_ev"])["event"], "checkout")
        d1 = self.p / "dirA"
        d1.mkdir()
        d2 = self.p / "dirB"
        d2.mkdir()
        u1 = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd=str(d1), conversationId="ag-u", hookEventName="PreInvocation"),
            self.t + 20,
        )
        u2 = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd=str(d2), conversationId="ag-u", hookEventName="PreInvocation"),
            self.t + 30,
        )
        self.assertEqual((u1["project_key"], u2["project_key"]), ("unassigned", "unassigned"))
        self.assertNotEqual(u1["stream_id"], u2["stream_id"])
        self.assertEqual(
            self.db.execute(
                "SELECT closed FROM desks WHERE stream=?", (u1["stream_id"],)
            ).fetchone()[0],
            1,
        )
        cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(d1)],
                conversationId="ag-h1",
                hookEventName="PreInvocation",
            ),
            self.t + 40,
        )
        cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd="",
                workspacePaths=[str(d1)],
                conversationId="ag-h2",
                hookEventName="PreInvocation",
            ),
            self.t + 41,
        )
        h1 = cw.issue_handle(
            self.db,
            "antigravity",
            dict(cwd="", workspacePaths=[str(d1)], session="ag-h1", turn="t1", task_id="job1"),
        )
        h2 = cw.issue_handle(self.db, "antigravity", dict(cwd=str(d1), session="ag-h2", turn="t1"))
        with self.assertRaises(cw.Problem):
            cw.issue_handle(
                self.db,
                "antigravity",
                dict(cwd=str(d1), session="ag-h2", turn="t1", task_id="job1"),
            )
        with self.assertRaises(cw.Problem):
            cw.submit(
                self.db,
                "result",
                dict(handle=h2["handle"], task_id="job1", result="completed", summary="冒领"),
            )
        cw.register(self.db, d1, "late-reg", "后登记项目")
        res = cw.submit(
            self.db,
            "result",
            dict(handle=h1["handle"], task_id="job1", result="completed", summary="验收通过。"),
        )
        self.assertEqual(res["delivery"], "local_pending")
        ev_res = json.loads(
            self.db.execute(
                "SELECT payload FROM events WHERE eid=?", (res["event_id"],)
            ).fetchone()[0]
        )
        self.assertEqual((ev_res["project_key"], ev_res["result"]), ("unassigned", "completed"))

    def test_antigravity_posttooluse_recovery_and_template(self):
        e1 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd=str(self.root),
                conversationId="ag-old",
                hookEventName="PostToolUse",
                stepIdx=7,
                toolCall=dict(
                    id="call_1", name="run_command", args=dict(CommandLine="SECRET_CMD_ARG")
                ),
                result="RAW_TOOL_RESULT",
            ),
            self.t,
        )
        self.assertEqual((e1["event"], e1["status"], e1["turn_id"]), ("start", "working", "t1"))
        self.assertNotIn("SECRET_CMD_ARG", str(list(self.db.iterdump())))
        self.assertNotIn("RAW_TOOL_RESULT", str(list(self.db.iterdump())))
        self.assertIsNone(
            cw.ingest(
                self.db,
                "antigravity",
                dict(
                    cwd=str(self.root),
                    conversationId="ag-old",
                    hookEventName="PostToolUse",
                    stepIdx=7,
                    toolCall=dict(id="call_1", name="edit_file"),
                ),
                self.t + 5,
            )
        )
        e2 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd=str(self.root),
                conversationId="ag-old",
                hookEventName="PostToolUse",
                stepIdx=8,
                toolCall=dict(id="call_2", name="edit_file"),
            ),
            self.t + 10,
        )
        self.assertEqual((e2["event"], e2["summary_kind"]), ("activity", "rule"))
        self.assertIsNone(
            cw.ingest(
                self.db,
                "antigravity",
                dict(
                    cwd=str(self.root),
                    conversationId="ag-old",
                    hookEventName="PostToolUse",
                    stepIdx=9,
                    toolCall=dict(id="call_3", name="read_file"),
                ),
                self.t + 60,
            )
        )
        e3 = cw.ingest(
            self.db,
            "antigravity",
            dict(
                cwd=str(self.root),
                conversationId="ag-old",
                hookEventName="PostToolUse",
                stepIdx=10,
                toolCall=dict(id="call_4", name="read_file"),
            ),
            self.t + 320,
        )
        self.assertEqual(e3["event"], "pulse")
        self.assertIsNone(
            cw.ingest(
                self.db,
                "antigravity",
                dict(
                    cwd=str(self.root),
                    conversationId="ag-sub",
                    rootConversationId="ag-old",
                    hookEventName="PostToolUse",
                    stepIdx=1,
                    toolCall=dict(id="sub_1", name="run_command"),
                ),
                self.t + 330,
            )
        )
        e4 = cw.ingest(
            self.db,
            "antigravity",
            dict(cwd=str(self.root), conversationId="ag-old", hookEventName="Stop", fullyIdle=True),
            self.t + 340,
        )
        self.assertEqual((e4["event"], e4["status"]), ("turn_end", "standby"))
        self.assertIsNone(
            cw.ingest(
                self.db,
                "antigravity",
                dict(
                    cwd=str(self.root),
                    conversationId="ag-old",
                    hookEventName="PostToolUse",
                    stepIdx=11,
                    toolCall=dict(id="call_5", name="run_command"),
                ),
                self.t + 350,
            )
        )
        h = cw.drain(self.db, self.n)
        self.assertEqual(h["queue"]["history"]["acked"], 3)
        self.assertEqual(len(self.n.rows["state"]), 1)
        self.assertEqual(cw.extract(self.n.rows["state"][0], "state")["seq"], 4)
        tpl = cw.hooks("antigravity")["cyber-workspace"]
        self.assertIn("PostToolUse", tpl)
        self.assertEqual(tpl["PostToolUse"][0]["matcher"], "*")
        self.assertEqual(tpl["PostToolUse"][0]["hooks"][0]["type"], "command")

    def test_antigravity_cli_hook_and_unwritable_degrade(self):
        b = self.p / "bin-ag"
        b.mkdir()
        for name in ("cyberctl", "cyber-sync"):
            shutil.copy2(SRC / name, b / name)
        shutil.copytree(SRC / "cw", b / "cw")

        def hook(payload):
            p = subprocess.run(
                [str(b / "cyberctl"), "hook", "antigravity"],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                check=True,
            )
            return json.loads(p.stdout)

        subprocess.check_output(
            [str(b / "cyberctl"), "register", str(self.root), "demo", "演示项目"]
        )
        unlisted = self.p / "plain-unlisted"
        unlisted.mkdir()
        self.assertEqual(
            hook(dict(hookEventName="PreInvocation", conversationId="c1", cwd=str(self.root))), {}
        )
        self.assertEqual(
            hook(dict(hookEventName="PreInvocation", conversationId="c2", cwd=str(unlisted))), {}
        )
        self.assertEqual(
            hook(
                dict(hookEventName="PreInvocation", conversationId="c3", cwd="", workspacePaths=[])
            ),
            {},
        )
        self.assertEqual(
            hook(
                dict(
                    hookEventName="PreInvocation",
                    conversationId="c4",
                    cwd="",
                    workspacePaths=[str(self.root)],
                )
            ),
            {},
        )
        self.assertEqual(
            hook(
                dict(
                    hookEventName="PreInvocation",
                    conversationId="c5",
                    cwd="",
                    workspacePaths=[str(self.root), str(unlisted)],
                )
            ),
            {},
        )
        self.assertEqual(
            hook(
                dict(hookEventName="Stop", conversationId="c1", cwd=str(self.root), fullyIdle=True)
            ),
            {"decision": "stop"},
        )
        doc = json.loads(subprocess.check_output([str(b / "cyberctl"), "doctor"], text=True))
        self.assertIsNone(doc["hook_error"])
        self.assertEqual(doc["queue"]["history"]["pending"], 6)
        self.assertEqual(doc["md_pending"], 0)
        ro = self.p / "ro-dir"
        ro.mkdir()
        ro.chmod(0o500)
        try:
            self.assertEqual(
                hook(dict(hookEventName="PreInvocation", conversationId="c6", cwd=str(ro))), {}
            )
            doc2 = json.loads(subprocess.check_output([str(b / "cyberctl"), "doctor"], text=True))
            self.assertEqual(doc2["queue"]["history"]["pending"], 7)
            self.assertEqual(doc2["md_mirrored"], 1)
            self.assertEqual(doc2["md_pending"], 0)
        finally:
            ro.chmod(0o700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
