import type { CyberWorkspaceSnapshot } from "./types";
import { tr } from "./locale";

import { runtimeLabel, type Evidence } from "./presence";
export interface Process extends Evidence {
  progress?: import("./components/TurnProgress").Progress | null;
  stream_id: string;
  event_id: string;
  project_key: string;
  source: string;
  actor: string;
  role_id?: string | null;
  role_name?: string | null;
  parent_stream?: string | null;
  seq: number;
  event: string;
  at: string;
  summary: string;
  summary_kind?: string;
  effective: string;
  reason: string;
  current: boolean;
  verified: boolean;
  result?: string | null;
  completions: number;
  changes: number;
}
export interface Project {
  project_key: string;
  display_name: string;
  color: string;
  threads: Process[];
}
export type Milestone = Pick<
  Process,
  "event_id" | "at" | "seq" | "event" | "summary" | "verified" | "result"
>;
export type Phase =
  | "sleep"
  | "quiet"
  | "wait"
  | "running"
  | "done"
  | "ended"
  | "paused"
  | "unverified"
  | "failed";

export const phases: Phase[] = [
  "wait",
  "running",
  "sleep",
  "quiet",
  "paused",
  "unverified",
  "failed",
  "done",
  "ended",
];
export function stateLabel(state: Phase) {
  return {
    sleep: tr("计划休眠", "Sleeping"),
    quiet: tr("暂无进度上报", "No recent update"),
    running: tr("进行中", "Running"),
    wait: tr("等你确认", "Needs input"),
    done: tr("已完成", "Completed"),
    ended: tr("已结束", "Ended"),
    paused: tr("暂歇", "Inactive"),
    failed: tr("未完成", "Unfinished"),
    unverified: tr("待核实", "Unverified"),
  }[state];
}
export function phase(p: Process): Phase {
  if (p.event === "task_result") {
    if (!p.verified) return "unverified";
    return p.result === "completed" ? "done" : "failed";
  }
  if (p.event === "turn_end" || p.event === "checkout") return "ended";
  if (p.event === "interrupt") return "failed";
  if (!p.current) return "paused";
  if (["wake_unverified", "progress_unverified", "timeout"].includes(p.reason)) return "unverified";
  if (p.reason === "scheduled_sleep" || p.reason === "wake_pending") return "sleep";
  if (p.reason === "idle_10m") return "quiet";
  if (p.reason === "confirmed_running" || p.reason === "observed_running") return "running";
  if (p.effective === "offline") return "paused";
  if (p.event === "wait") return "wait";
  return p.effective === "working" ? "running" : "paused";
}
export function stateText(p: Process) {
  const code = phase(p);
  if (p.current && runtimeLabel(p.reason)) return runtimeLabel(p.reason);
  if (code === "failed" && p.event === "interrupt") return tr("已中断", "Interrupted");
  if (code === "failed" && p.result === "cancelled") return tr("已取消", "Cancelled");
  if (code === "ended" && p.event === "turn_end") return tr("本轮结束", "Turn ended");
  if (code === "paused" && p.reason === "historical") return tr("已转项目", "Moved on");
  if (code === "paused" && p.reason === "timeout") return tr("已离线", "Offline");
  return stateLabel(code);
}
export function role(p: Process) {
  if (p.role_id) return { id: "member:" + p.role_id, label: p.role_name || p.actor };
  const names: Record<string, string> = {
    codex: "Codex",
    claude: "Claude Code",
    antigravity: "Antigravity",
    runner: tr("后台作业", "Jobs"),
    work: "Work",
  };
  return names[p.source]
    ? { id: "tool:" + p.source, label: names[p.source] }
    : { id: p.source + ":" + p.actor, label: p.actor };
}
export function groupRoles(threads: Process[]) {
  const groups = new Map<string, { id: string; label: string; threads: Process[] }>();
  for (const p of threads) {
    const r = role(p);
    const group = groups.get(r.id) || { ...r, threads: [] as Process[] };
    group.threads.push(p);
    groups.set(r.id, group);
  }
  return [...groups.values()].sort((a, b) => a.id.localeCompare(b.id));
}
export const newest = (a: Process, b: Process) => Date.parse(b.at) - Date.parse(a.at);
export function counts(threads: Process[]) {
  const c = {
    sleep: 0,
    quiet: 0,
    wait: 0,
    running: 0,
    done: 0,
    ended: 0,
    paused: 0,
    failed: 0,
    unverified: 0,
    deliveries: 0,
  };
  threads.forEach((item) => {
    c[phase(item)]++;
    c.deliveries += item.completions;
  });
  return c;
}

// Sandbox state is entirely in memory. Never query a real project when previewing.
export function demoProjects(snap: CyberWorkspaceSnapshot): Project[] {
  const groups = new Map<string, Project>();
  const add = (row: Process) => {
    const key = row.project_key;
    const project = snap.projects.find((p) => p.project_key === key);
    const g: Project = groups.get(key) || {
      project_key: key,
      display_name: project?.display_name || key,
      color: project?.color || "#63666b",
      threads: [],
    };
    if (!g.threads.some((t) => t.stream_id === row.stream_id)) g.threads.push(row);
    groups.set(key, g);
  };
  for (const d of [...snap.workstations, ...Object.values(snap.queues).flat()]) {
    const project = d.project_key === "unassigned" && d.last_task ? d.last_task.project_key : d.project_key;
    add({
      project_key: project,
      stream_id: d.thread_id,
      sleep_since: d.sleep_since,
      wake_at: d.wake_at,
      last_observed_at: d.last_observed_at,
      last_progress_at: d.last_progress_at,
      device_seen_at: d.device_seen_at,
      event_id: d.event_id,
      source: d.source,
      actor: d.name,
      role_id: d.role_id,
      role_name: d.name,
      seq: d.seq,
      event: d.event,
      at: d.last_active_at || snap.server_time,
      summary: d.task_summary || d.card_primary || "",
      effective: d.status,
      reason: d.reason,
      current: true,
      verified: d.event === "task_result" && !!d.result,
      result: d.result,
      completions: Number(d.result === "completed"),
      changes: 1,
    });
    for (const job of d.jobs)
      add({
        project_key: job.project_key,
        stream_id: job.job_id,
        parent_stream: d.thread_id,
        event_id: job.job_id + ":1",
        actor: job.name,
        source: "runner",
        seq: 1,
        event: job.reason,
        at: job.last_active_at,
        summary: job.summary,
        effective: job.status,
        reason: job.reason,
        current: true,
        verified: false,
        completions: 0,
        changes: 1,
      });
  }
  return [...groups.values()].map((p) => ({ ...p, threads: p.threads.sort(newest) }));
}

export const projectApi = "/api/cyber-workspace";
export async function getData<T>(url: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(projectApi + url, { cache: "no-store", signal });
  if (!r.ok) throw Error("unavailable");
  return r.json();
}
