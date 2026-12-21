import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { CyberWorkspace } from "./CyberWorkspace";
import { SupervisorAlerts } from "./SupervisorAlerts";
import { computeOfficeLayout } from "./office3d/officeLayout";
import {
  applySandboxAction,
  diffWorkspaceSnapshots,
  formatWorkstationCardLines,
  workstationSpotlightProject,
  workstationStableKey,
} from "../cyberWorkspace";
import type { CyberWorkspaceSnapshot } from "../types";

beforeEach(() => {
  const values = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    clear: () => values.clear(),
  });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function sampleSnapshot(): CyberWorkspaceSnapshot {
  const now = "2026-12-20T09:10:00+08:00";
  return {
    schema_version: "cw/1.0",
    server_time: now,
    workstations: [
      {
        thread_id: "codex.demo.s1", seq: 10, event_id: "codex.demo.s1:10",
        name: "Codex 01", group: "codex", group_label: "Codex 组", source: "codex",
        seat_id: null, registered: true, project_key: "sample-web", project_name: "应用前端",
        project_color: "#2979C5", status: "working", reported_status: "working", event: "activity",
        light: "red", reason: "activity", reason_label: "工作中", explicit_wait: false,
        task_summary: "验证应用前端的布局。", summary_kind: "explicit",
        turn_id: "t4", task_id: "bal-01", result: null, last_active_at: now, age_seconds: 30,
        arrival_id: "codex.demo.s1:1", project_path: null, resume_note: "下一步校验边界",
        jobs: [{
          job_id: "runner.demo.r1", name: "GPU 测试 #1", parent_stream: "codex.demo.s1",
          project_key: "sample-web", status: "working", reported_status: "working", light: "red",
          reason: "activity", reason_label: "工作中", stale_progress: false,
          summary: "正在构建第 4/6 个模块", last_active_at: now, age_seconds: 40,
        }],
        has_active_job: true,
      },
      {
        thread_id: "codex.demo.s2", seq: 4, event_id: "codex.demo.s2:4",
        name: "Codex 02", group: "codex", group_label: "Codex 组", source: "codex",
        seat_id: null, registered: true, project_key: "sample-ui", project_name: "界面设计",
        project_color: "#0E9AA7", status: "working", reported_status: "working", event: "activity",
        light: "red", reason: "activity", reason_label: "工作中", explicit_wait: false,
        task_summary: "运行后端回归测试。", summary_kind: "explicit",
        last_active_at: now, age_seconds: 60, arrival_id: "codex.demo.s2:1",
        project_path: null, jobs: [], has_active_job: false,
      },
      {
        thread_id: "codex.demo.s3", seq: 5, event_id: "codex.demo.s3:5",
        name: "Codex 03", group: "codex", group_label: "Codex 组", source: "codex",
        seat_id: null, registered: true, project_key: "sample-api", project_name: "接口服务",
        project_color: "#2A9D8F", status: "standby", reported_status: "standby", event: "wait",
        light: "blue", reason: "wait", reason_label: "等你确认", explicit_wait: true,
        task_summary: "等待确认缓存过期时间。", summary_kind: "explicit",
        last_active_at: now, age_seconds: 120, arrival_id: "codex.demo.s3:1",
        project_path: null, jobs: [], has_active_job: false,
      },
      {
        thread_id: "codex.demo.s4", seq: 2, event_id: "codex.demo.s4:2",
        name: "Codex 04", group: "codex", group_label: "Codex 组", source: "codex",
        seat_id: null, registered: true, project_key: "sample-web", project_name: "应用前端",
        project_color: "#2979C5", status: "standby", reported_status: "working", event: "activity",
        light: "blue", reason: "idle_10m", reason_label: "近期无新活动（≥10 分钟）", explicit_wait: false,
        task_summary: "整理测试对比表格。", summary_kind: "rule",
        last_active_at: now, age_seconds: 720, arrival_id: "codex.demo.s4:1",
        project_path: null, jobs: [], has_active_job: false,
      },
      {
        thread_id: "team.lead.slot1", seq: 9, event_id: "team.lead.slot1:9",
        name: "协调员", group: "residents", group_label: "常驻团队", source: "team",
        seat_id: "team.lead", registered: true, project_key: "sample-web", project_name: "应用前端",
        project_color: "#2979C5", status: "working", reported_status: "working", event: "activity",
        light: "red", reason: "activity", reason_label: "工作中", explicit_wait: false,
        task_summary: "协调应用前端发布进度。", summary_kind: "explicit",
        last_active_at: now, age_seconds: 45, arrival_id: "team.lead.slot1:1",
        project_path: null, jobs: [], has_active_job: false,
      },
      {
        thread_id: "agent.cloud.slot1", seq: 3, event_id: "agent.cloud.slot1:3",
        name: "Research agent", group: "independent", group_label: "扩展工位", source: "agent",
        seat_id: "research", registered: true, project_key: "sample-ui", project_name: "界面设计",
        project_color: "#0E9AA7", status: "working", reported_status: "working", event: "activity",
        light: "red", reason: "activity", reason_label: "工作中", explicit_wait: false,
        task_summary: "跟进今日新增需求提醒。", summary_kind: "explicit",
        last_active_at: now, age_seconds: 90, arrival_id: "agent.cloud.slot1:1",
        project_path: null, jobs: [], has_active_job: false,
      },
    ],
    queues: {
      codex: [{
        thread_id: "codex.demo.done1", seq: 15, event_id: "codex.demo.done1:15",
        name: "Codex 05", group: "codex", group_label: "Codex 组", source: "codex",
        seat_id: null, registered: true, project_key: "sample-web", project_name: "应用前端",
        project_color: "#2979C5", status: "offline", reported_status: "offline", event: "task_result",
        light: "grey", reason: "task_result", reason_label: "提交结论并签退", explicit_wait: false,
        task_summary: "已完成浏览器兼容性测试。", summary_kind: "explicit",
        task_id: "ut-01", result: "completed", last_active_at: now, age_seconds: 1400,
        arrival_id: null, project_path: null, resume_note: "可在原分支续跑", jobs: [], has_active_job: false,
      }],
      antigravity: [],
      claude: [],
      agent: [],
    },
    stats: {
      today_completed: 3,
      week_completed: 9,
      active_threads: 4,
      standby_threads: 2,
      offline_threads: 1,
      retention_days: 50,
      by_project: [
        { project_key: "sample-web", display_name: "应用前端", color: "#2979C5", active: 2, standby: 1, offline: 1, completed_today: 2, completed_week: 5, unassigned: false },
        { project_key: "sample-ui", display_name: "界面设计", color: "#0E9AA7", active: 2, standby: 0, offline: 0, completed_today: 1, completed_week: 3, unassigned: false },
        { project_key: "sample-api", display_name: "接口服务", color: "#2A9D8F", active: 0, standby: 1, offline: 0, completed_today: 0, completed_week: 1, unassigned: false },
      ],
      by_group: [
        { group: "codex", label: "Codex 组", active: 2, standby: 2, offline: 1, completed_today: 2, completed_week: 5 },
        { group: "antigravity", label: "反重力组", active: 0, standby: 0, offline: 0, completed_today: 0, completed_week: 2 },
        { group: "residents", label: "常驻团队", active: 1, standby: 0, offline: 0, completed_today: 1, completed_week: 1 },
        { group: "independent", label: "扩展工位", active: 1, standby: 0, offline: 0, completed_today: 0, completed_week: 1 },
      ],
    },
    sync: {
      mode: "demo",
      configured: false,
      enabled: true,
      state_ok_at: now,
      history_ok_at: now,
      state_age_seconds: 0,
      stale: false,
      degraded: false,
      data_delay: false,
      duplicate_count: 0,
      conflict_count: 0,
      issues: [],
    },
    projects: [
      { project_key: "sample-web", display_name: "应用前端", color: "#2979C5", enabled: true },
      { project_key: "sample-ui", display_name: "界面设计", color: "#0E9AA7", enabled: true },
      { project_key: "sample-api", display_name: "接口服务", color: "#2A9D8F", enabled: true },
    ],
    roster: {
      team: [
        { seat_id: "team.lead", name: "协调员", role: "桌头总协调", position: "head" },
        { seat_id: "team.operator", name: "调度员", role: "流程管家", position: "top-1" },
        { seat_id: "team.analyst", name: "分析员", role: "数据分析", position: "top-2" },
        { seat_id: "team.scout", name: "调研员", role: "信息检索", position: "top-3" },
        { seat_id: "team.tester", name: "测试员", role: "测试检查", position: "top-4" },
        { seat_id: "team.planner", name: "设计师", role: "界面设计", position: "bottom-1" },
        { seat_id: "team.builder", name: "开发者", role: "代码工具", position: "bottom-2" },
        { seat_id: "team.writer", name: "编辑", role: "文字润色", position: "bottom-3" },
        { seat_id: "team.observer", name: "巡检员", role: "服务巡检", position: "bottom-4" },
      ],
      independent: [
        { seat_id: "research", name: "Research agent", role: "外部助手", position: "pod-1" },
        { seat_id: "work", name: "Work", role: "工作助手", position: "pod-2" },
      ],
    },
    recent_events: [],
  };
}

test("diffWorkspaceSnapshots never animates cold load and only triggers arrival on unseen arrival_id", () => {
  const s1 = sampleSnapshot();
  const seen = new Set<string>();
  const cold = diffWorkspaceSnapshots(null, s1, seen);
  expect(cold.arrivedThreadIds).toEqual([]);
  expect(cold.departedGhosts).toEqual([]);

  for (const w of s1.workstations) if (w.arrival_id) seen.add(w.arrival_id);

  // Spawn new Codex desk -> revives queued Codex 05 cleanly with strict mutual exclusion
  const s2 = applySandboxAction(s1, "spawn_codex");
  expect(s2.queues.codex.some(q => q.name === "Codex 05")).toBe(false);
  expect(s2.workstations.some(w => w.name === "Codex 05")).toBe(true);
  const d2 = diffWorkspaceSnapshots(s1, s2, seen);
  expect(d2.arrivedThreadIds.length).toBe(1);
  expect(d2.alerts[0]?.kind).toBe("arrival");
  for (const w of s2.workstations) if (w.arrival_id) seen.add(w.arrival_id);

  // Same snapshot again -> no replay
  const d2Repeat = diffWorkspaceSnapshots(s2, s2, seen);
  expect(d2Repeat.arrivedThreadIds).toEqual([]);

  // Complete checkout -> departure ghost + queue enter + completedDelta=1, remaining Codex desks stay in place
  const s3 = applySandboxAction(s2, "complete_checkout");
  const d3 = diffWorkspaceSnapshots(s2, s3, seen);
  expect(d3.departedGhosts.length).toBe(1);
  expect(d3.queueEnteredIds.length).toBe(1);
  expect(d3.completedDelta).toBe(1);
  const layoutAfterCheckout = computeOfficeLayout(s3.workstations, s3.roster.team, s3.roster.independent);
  expect(layoutAfterCheckout.codexSlots[0]?.desk).toBeUndefined();
  expect(layoutAfterCheckout.codexSlots[1]?.desk?.name).toBe("Codex 02");

  // Missing evidence is neither a departure nor a completion.
  const s4 = applySandboxAction(s3, "simulate_timeout");
  const d4 = diffWorkspaceSnapshots(s3, s4, seen);
  expect(d4.departedGhosts).toHaveLength(0);
  expect(s4.workstations.some(w=>w.reason==="progress_unverified")).toBe(true);
  expect(d4.completedDelta).toBe(0);
});

test("shows readable 503 state in live mode and switches cleanly to interactive 2.5D sandbox", async () => {
  const snap = sampleSnapshot();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("mode=demo")) {
      return {
        ok: true,
        status: 200,
        statusText: "OK",
        headers: new Headers({ ETag: '"demo-etag"' }),
        json: async () => snap,
      };
    }
    return {
      ok: false,
      status: 503,
      statusText: "Service Unavailable",
      headers: new Headers(),
      json: async () => ({ detail: "后端暂时不可用" }),
    };
  }));

  localStorage.setItem('cw-ui-mode','live');
  render(<CyberWorkspace active />);

  // Live mode shows explicit 503 explanation instead of faking an empty office
  expect(await screen.findByText("赛博工位实时通道尚未就绪")).toBeInTheDocument();
  expect(screen.getByText(/请确认本地服务/)).toBeInTheDocument();

  // Switch to sandbox demo mode
  fireEvent.click(screen.getByRole("button", { name: /进入沙盒演练预览 2\.5D 大屏/ }));

  // Verify T13 elements: >3 Codex desks, Boss Office, Team table with 协调员, research agent, 4 queues, stats without quota
  expect(await screen.findByText("主控室")).toBeInTheDocument();
  expect(screen.getByText("Codex 04")).toBeInTheDocument();
  expect(screen.getByText("协调员")).toBeInTheDocument();
  expect(screen.getByText("调度员")).toBeInTheDocument();
  expect(screen.getByText("Research agent")).toBeInTheDocument();
  expect(screen.getByText("Codex 队列")).toBeInTheDocument();
  expect(screen.getByText("Antigravity 队列")).toBeInTheDocument();
  expect(screen.getByText("Claude Code 队列")).toBeInTheDocument();
  expect(screen.getByText("Agent 队列")).toBeInTheDocument();
  expect(screen.queryByText(/额度/)).not.toBeInTheDocument();

  // Click offline queue avatar -> opens Detail Inspector drawer
  const queueCard = screen.getByRole("listitem", { name: /Codex 05/ });
  fireEvent.click(queueCard);
  const dialog = await screen.findByRole("dialog", { name: "Codex 05" });
  expect(within(dialog).getByText("已完成浏览器兼容性测试。")).toBeInTheDocument();
  expect(within(dialog).getByText("可在原分支续跑")).toBeInTheDocument();

  // Escape closes drawer
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

  // Motion toggle works cleanly
  const motionBtn = screen.getByRole("button", { name: /动效 开/ });
  fireEvent.click(motionBtn);
  expect(screen.getByRole("button", { name: /动效 关/ })).toBeInTheDocument();

  // Interactive sandbox spawn increases dynamic Codex desk count from 4 to 5
  fireEvent.click(screen.getByRole("button", { name: "+ Codex 上工" }));
  expect(await screen.findByText("Codex 05", { selector: ".cw-fallback-seat strong" })).toBeInTheDocument();
});

test("computeOfficeLayout expands dynamically beyond 3 desks and keeps existing seats stable", () => {
  const s1 = sampleSnapshot();
  const l1 = computeOfficeLayout(s1.workstations, s1.roster.team, s1.roster.independent);
  expect(l1.codexSlots.length).toBe(4);
  expect(l1.agSlots.length).toBe(3);
  expect(l1.teamSlots.length).toBe(9);
  expect(l1.codexSlots[0].desk?.name).toBe("Codex 01");
  expect(l1.codexSlots[0].entryPath.length).toBeGreaterThanOrEqual(4);

  const s2 = applySandboxAction(s1, "spawn_codex");
  const l2 = computeOfficeLayout(s2.workstations, s2.roster.team, s2.roster.independent);
  expect(l2.codexSlots.length).toBe(5);
  // Existing seated devs keep their exact desk bay index (no musical chairs!)
  expect(l2.codexSlots[0].desk?.name).toBe("Codex 01");
  expect(l2.codexSlots[3].desk?.name).toBe("Codex 04");
  expect(l2.codexSlots[4].desk?.name).toBe("Codex 05");
  expect(l2.floorDepth).toBeGreaterThan(l1.floorDepth);
});

test("CW/1 2.4: client-side per-minute relative time, resident zero walk-in/out, and 10th Team seat stability", () => {
  const s = sampleSnapshot();
  const tDone = "2026-12-20T09:34:00+08:00";
  const t1000 = Date.parse("2026-12-20T10:00:00+08:00");
  const t1001 = Date.parse("2026-12-20T10:01:00+08:00");

  const tester = {
    ...s.workstations[4],
    thread_id: "team.tester.slot1",
    role_id: "tester",
    resident: true,
    connected: true,
    seat_id: "team.tester",
    name: "测试员",
    status: "standby" as const,
    light: "blue" as const,
    reason: "idle_after_result",
    reason_label: "待命",
    explicit_wait: false,
    spotlight_project_key: null,
    current_task: null,
    card_primary: "待命",
    card_secondary_prefix: "上次完成检查接口兼容性",
    card_time_at: tDone,
    card_time_mode: "ago" as const,
    last_active_at: tDone,
    arrival_id: "team.tester.slot1:9",
    last_task: {
      task_id: "exp-01",
      project_key: "sample-ui",
      project_name: "界面设计",
      summary: "检查接口兼容性",
      result: "completed",
      outcome_kind: "verified_result" as const,
      verified_result: true,
      at: tDone,
      stream_id: "team.tester.slot1",
    },
  };

  // Relative time ticks locally from 26 分钟前 -> 27 分钟前 with zero API calls
  const at1000 = formatWorkstationCardLines(tester, t1000);
  const at1001 = formatWorkstationCardLines(tester, t1001);
  expect(at1000.primary).toBe("待命");
  expect(at1000.secondary).toBe("上次完成检查接口兼容性 · 26 分钟前");
  expect(at1001.secondary).toBe("上次完成检查接口兼容性 · 27 分钟前");
  expect(at1000.timeTooltip).toContain("本地时间");

  // Waiting duration adds 久未更新 once >= 30m
  const writerWait = {
    ...tester,
    role_id: "writer",
    name: "编辑",
    explicit_wait: true,
    card_primary: "等你确认润色语气",
    card_secondary_prefix: "界面设计",
    card_time_at: "2026-12-20T09:42:00+08:00",
    card_time_mode: "waiting" as const,
  };
  expect(formatWorkstationCardLines(writerWait, t1000).secondary).toBe("界面设计 · 已等待 18 分钟");
  expect(formatWorkstationCardLines(writerWait, Date.parse("2026-12-20T10:17:00+08:00")).secondary).toBe(
    "界面设计 · 已等待 35 分钟 · 久未更新",
  );

  // Idle resident is excluded from spotlight and keys by role_id
  expect(workstationStableKey(tester)).toBe("role:tester");
  expect(workstationSpotlightProject(tester)).toBeNull();

  // Fixed residents NEVER trigger walk-in or walk-out animations in diffWorkspaceSnapshots
  const sPrev: CyberWorkspaceSnapshot = { ...s, workstations: [tester] };
  const sNext: CyberWorkspaceSnapshot = {
    ...s,
    workstations: [{ ...tester, thread_id: "team.tester.slot2", arrival_id: "team.tester.slot2:1" }],
  };
  const diff = diffWorkspaceSnapshots(sPrev, sNext, new Set());
  expect(diff.arrivedThreadIds).toEqual([]);
  expect(diff.departedGhosts).toEqual([]);

  // Adding a 10th Team member preserves all original 9 coordinates and appends top-5 cleanly
  const l9 = computeOfficeLayout(s.workstations, s.roster.team, s.roster.independent);
  const roster10 = [
    ...s.roster.team,
    { seat_id: "team.scribe", role_id: "scribe", name: "记录员", role: "会议纪要", position: "top-5", seat_order: 9 },
  ];
  const l10 = computeOfficeLayout(s.workstations, roster10, s.roster.independent);
  expect(l10.teamSlots.length).toBe(10);
  for (let i = 0; i < 9; i += 1) {
    expect(l10.teamSlots[i].slotKey).toBe(l9.teamSlots[i].slotKey);
    expect(l10.teamSlots[i].seatPos).toEqual(l9.teamSlots[i].seatPos);
  }
  expect(l10.teamSlots[9].slotKey).toBe("role:scribe");
  expect(l10.teamTableLength).toBeGreaterThan(l9.teamTableLength);
});

test("Claude Code sandbox has its own developer desks, queue, and stable revival identity", () => {
  const s = sampleSnapshot();
  s.stats.by_group.push({ group: "claude", label: "Claude Code", active: 0, standby: 0, offline: 0, completed_today: 0, completed_week: 0 });
  const added = applySandboxAction(s, "spawn_claude");
  const desk = added.workstations.find(d => d.source === "claude")!;
  expect(desk.group).toBe("claude");
  expect(desk.name).toMatch(/^Claude Code /);
  const layout=computeOfficeLayout(added.workstations,added.roster.team,added.roster.independent);
  expect(layout.claudeSlots[0].desk?.thread_id).toBe(desk.thread_id);
  expect(new Set(layout.allSlots.map(t => t.slotKey)).size).toBe(layout.allSlots.length);
  expect(new Set([layout.codexSlots[0], layout.agSlots[0], layout.claudeSlots[0]].map(t=>t.deskPos[0])).size).toBe(3);
  const solo = { ...added,workstations:[desk] };
  const quiet=applySandboxAction(solo,"simulate_timeout");
  expect(quiet.queues.claude).toHaveLength(0);
  expect(quiet.workstations[0].reason).toBe("progress_unverified");
  const exited = applySandboxAction(quiet,"complete_checkout");
  expect(exited.queues.claude[0].thread_id).toBe(desk.thread_id);
  expect(exited.queues.agent.some(d=>d.thread_id===desk.thread_id)).toBe(false);
  expect(exited.stats.by_group.find(g=>g.group==="claude")?.offline).toBe(1);
  const revived=applySandboxAction(exited,"spawn_claude");
  expect(revived.workstations[0].thread_id).toBe(desk.thread_id);
  expect(revived.queues.claude).toHaveLength(0);
  expect(revived.stats.by_group.find(g=>g.group==="claude")?.active).toBe(1);
});

test("a scheduled rest keeps the background job active and doesn't fabricate activity",()=>{
  const data=sampleSnapshot();
  const running=applySandboxAction(data,"simulate_running");
  const sleep=applySandboxAction(running,"schedule_sleep");
  const desk=sleep.workstations.find(w=>w.reason==="scheduled_sleep")!;
  expect(desk.has_active_job).toBe(true);
  expect(desk.explicit_wait).toBe(false);
  expect(sleep.stats.active_threads).toBe(running.stats.active_threads-1);
  expect(desk.event_id).toBe(data.workstations.find(w=>w.thread_id===desk.thread_id)?.event_id);
  const late=applySandboxAction(sleep,"wake_late");
  expect(late.workstations.find(w=>w.thread_id===desk.thread_id)?.reason).toBe("wake_unverified");
  expect(late.stats.waiting_threads).toBe(sleep.stats.waiting_threads);
  const resumed=applySandboxAction(late,"resume_turn");
  expect(resumed.workstations.find(w=>w.thread_id===desk.thread_id)?.status).toBe("working");
  expect(resumed.stats.today_completed).toBe(data.stats.today_completed);
  expect(resumed.recent_events).toEqual(data.recent_events);
});

test("Supervisor alerts navigate to a project and acknowledge only the selected notice", async () => {
  const openProject = vi.fn();
  const notice = {id:"alert-1",kind:"waiting",project_key:"alpha",actor:"Reviewer",at:new Date().toISOString(),
    summary:"Review the draft",advice:"<b>Review</b>"};
  const calls: string[]=[];
  let visible=true;
  vi.stubGlobal("fetch",vi.fn(async (path:string,options:RequestInit={})=>{
    calls.push(path);
    if(path.endsWith("/session")) return {ok:true,json:async()=>({owner:true})};
    if(path.endsWith("/supervisor/alerts")) return {ok:true,json:async()=>({
      projects:[{project_key:"alpha",last_scan:123}],items:visible?[notice]:[],
    })};
    if(path.endsWith("/supervisor/dismiss") && options.method==="POST" &&
       options.body===JSON.stringify({id:notice.id})) {
      visible=false;
      return {ok:true};
    }
    return {ok:false};
  }));
  render(<SupervisorAlerts openProject={openProject}/>);
  const panel = await screen.findByRole("region",{name:/主管提醒|Supervisor alerts/});
  expect(within(panel).getByText("<b>Review</b>")).toBeVisible();
  fireEvent.click(within(panel).getByRole("button",{name:/查看项目|View project/}));
  expect(openProject).toHaveBeenCalledWith("alpha");
  fireEvent.click(within(panel).getByRole("button",{name:/标为已读|Mark read/}));
  await waitFor(()=>expect(within(panel).queryByText(notice.summary)).toBeNull());
  expect(calls.filter(p=>p.includes("/channel/"))).toEqual(["/api/cyber-workspace/channel/supervisor/dismiss"]);
});

test("Unprotected previews never load the owner's inbox",async()=>{
  const fetcher=vi.fn(async()=>({ok:true,json:async()=>({owner:false})}));
  vi.stubGlobal("fetch",fetcher);
  render(<SupervisorAlerts openProject={vi.fn()}/>);
  await waitFor(()=>expect(fetcher).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("region",{name:/主管提醒|Supervisor alerts/})).toBeNull();
});
