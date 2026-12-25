import {runtimeLabel,wakeLine} from "./presence";
import { english, tr, stepText } from "./locale";
import type {
  CyberGroupId,
  CyberWorkspaceSnapshot,
  CyberWorkstation,
} from "./types";

export type DepartingGhost = {
  thread_id: string;
  name: string;
  group: CyberGroupId;
  seat_id?: string | null;
  project_color: string;
  reason: string;
};

export type WorkspaceAlert = {
  id: string;
  kind: "arrival" | "checkout" | "wait" | "timeout" | "complete" | "runner";
  actor: string;
  project_name: string;
  project_color: string;
  message: string;
  at: string;
};

export type WorkspaceDiff = {
  arrivedThreadIds: string[];
  departedGhosts: DepartingGhost[];
  queueEnteredIds: string[];
  newlyWaitingIds: string[];
  completedDelta: number;
  alerts: WorkspaceAlert[];
};

export type SandboxAction =
  | "spawn_codex"
  | "spawn_antigravity"
  | "spawn_claude"
  | "spawn_flexible"
  | "trigger_wait"
  | "complete_checkout"
  | "simulate_timeout"
  | "simulate_running" | "schedule_sleep" | "wake_late" | "resume_turn"
  | "attach_runner";

/** Stable component & 3D actor key: residents strictly key by role_id (CW/1 2.4 Appendix A). */
export function workstationStableKey(desk: Pick<CyberWorkstation, "thread_id" | "role_id" | "resident">): string {
  if (desk.resident && desk.role_id) return `role:${desk.role_id}`;
  return desk.thread_id;
}

/** Active project key used for project-collaboration spotlight (idle residents excluded per 2.4 Appendix D). */
export function workstationSpotlightProject(desk: CyberWorkstation): string | null {
  if (desk.resident) {
    return desk.spotlight_project_key ?? (desk.current_task ? desk.project_key : null);
  }
  return desk.project_key;
}

/**
 * Pure CW/1 (+ 2.4) transition detector.
 *
 * Rules:
 * - On initial load (`prev === null`), never replay historical seating/checkout animations.
 * - Fixed residents (`resident === true`) NEVER trigger walk-in or walk-out animations.
 * - Only animate an arrival when an already-mounted page sees a new non-null `arrival_id`
 *   on a dynamic workstation that was not in `seenArrivalIds`.
 */
export function diffWorkspaceSnapshots(
  prev: CyberWorkspaceSnapshot | null,
  next: CyberWorkspaceSnapshot,
  seenArrivalIds: Set<string>,
): WorkspaceDiff {
  if (!prev) {
    return {
      arrivedThreadIds: [],
      departedGhosts: [],
      queueEnteredIds: [],
      newlyWaitingIds: [],
      completedDelta: 0,
      alerts: [],
    };
  }

  const prevDeskMap = new Map(prev.workstations.map(w => [workstationStableKey(w), w]));
  const nextDeskMap = new Map(next.workstations.map(w => [workstationStableKey(w), w]));
  const nextQueueAll = [...next.queues.codex, ...next.queues.antigravity, ...next.queues.claude, ...next.queues.agent];
  const nextQueueMap = new Map(nextQueueAll.map(w => [w.thread_id, w]));
  const prevQueueIds = new Set([
    ...prev.queues.codex.map(w => w.thread_id),
    ...prev.queues.antigravity.map(w => w.thread_id),
    ...prev.queues.claude.map(w => w.thread_id),
    ...prev.queues.agent.map(w => w.thread_id),
  ]);

  const arrivedThreadIds: string[] = [];
  const newlyWaitingIds: string[] = [];
  const alerts: WorkspaceAlert[] = [];

  for (const desk of next.workstations) {
    const key = workstationStableKey(desk);
    const prior = prevDeskMap.get(key);
    if (!desk.resident && desk.arrival_id && !seenArrivalIds.has(desk.arrival_id)) {
      arrivedThreadIds.push(desk.thread_id);
      alerts.push({
        id: `arr:${desk.arrival_id}`,
        kind: "arrival",
        actor: desk.name,
        project_name: desk.project_name,
        project_color: desk.project_color,
        message: (english ? `${desk.name} joined ${desk.group_label} · ${desk.project_name}` : `${desk.name} 入座 ${desk.group_label} · ${desk.project_name}`),
        at: desk.last_active_at || next.server_time,
      });
    } else if (desk.explicit_wait && (!prior || !prior.explicit_wait)) {
      newlyWaitingIds.push(key);
      alerts.push({
        id: `wait:${key}:${desk.seq}`,
        kind: "wait",
        actor: desk.name,
        project_name: desk.project_name,
        project_color: desk.project_color,
        message: (english ? `${desk.name} needs your input` : `${desk.name} 正在等你确认`),
        at: desk.last_active_at || next.server_time,
      });
    } else if (desk.has_active_job && (!prior || !prior.has_active_job)) {
      alerts.push({
        id: `run:${key}:${desk.jobs[0]?.job_id || desk.seq}`,
        kind: "runner",
        actor: desk.name,
        project_name: desk.project_name,
        project_color: desk.project_color,
        message: (english ? `${desk.name} added a job: ${desk.jobs[0]?.name || ""}` : `${desk.name} 挂载了后台作业 ${desk.jobs[0]?.name || ""}`).trim(),
        at: desk.last_active_at || next.server_time,
      });
    }
  }

  const departedGhosts: DepartingGhost[] = [];
  const queueEnteredIds: string[] = [];

  for (const prevDesk of prev.workstations) {
    if (prevDesk.resident) continue; // Fixed team members never leave the conference table!
    const key = workstationStableKey(prevDesk);
    if (!nextDeskMap.has(key)) {
      const landed = nextQueueMap.get(prevDesk.thread_id);
      const reason = landed?.reason || "checkout";
      departedGhosts.push({
        thread_id: prevDesk.thread_id,
        name: prevDesk.name,
        group: prevDesk.group,
        seat_id: prevDesk.seat_id,
        project_color: prevDesk.project_color,
        reason,
      });
      if (landed && !prevQueueIds.has(landed.thread_id)) {
        queueEnteredIds.push(landed.thread_id);
        const isTimeout = reason === "timeout";
        const isCompleted = landed.result === "completed";
        alerts.push({
          id: `dep:${landed.thread_id}:${landed.seq}`,
          kind: isTimeout ? "timeout" : isCompleted ? "complete" : "checkout",
          actor: landed.name,
          project_name: landed.project_name,
          project_color: landed.project_color,
          message: isTimeout
            ? (english ? `${landed.name} moved to the queue after 30 minutes of inactivity` : `${landed.name} 超过 30 分钟无更新，已自动转入离线队列`)
            : isCompleted
              ? (english ? `${landed.name} completed a task` : `${landed.name} 完工签退 · 已计入统计`)
              : (english ? `${landed.name} signed out` : `${landed.name} 已签退离座`),
          at: landed.last_active_at || next.server_time,
        });
      }
    }
  }

  const completedDelta = Math.max(0, next.stats.today_completed - prev.stats.today_completed);
  return {
    arrivedThreadIds,
    departedGhosts,
    queueEnteredIds,
    newlyWaitingIds,
    completedDelta,
    alerts: alerts.slice(0, 4),
  };
}

export function formatRelativeAge(ageSeconds?: number | null): string {
  if (ageSeconds == null || !Number.isFinite(ageSeconds)) return tr("时间未知", "Unknown time");
  const clamped = Math.max(0, Math.floor(ageSeconds));
  if (clamped < 60) return tr("刚刚", "Just now");
  const mins = Math.floor(clamped / 60);
  if (mins < 60) return (english ? `${mins}m ago` : `${mins} 分钟前`);
  const hours = Math.floor(mins / 60);
  if (hours < 24) return (english ? `${hours}h ago` : `${hours} 小时前`);
  const days = Math.floor(hours / 24);
  return (english ? `${days}d ago` : `${days} 天前`);
}

/** Client-side relative age directly from absolute ISO timestamp + calibrated clock (CW/1 2.4 Appendix C). */
export function formatRelativeTimeFromIso(iso?: string | null, nowMs?: number): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  const ref = nowMs ?? Date.now();
  const diffSec = Math.max(0, Math.floor((ref - dt.getTime()) / 1000));
  if (diffSec < 60) return tr("刚刚", "Just now");
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return (english ? `${mins}m ago` : `${mins} 分钟前`);
  const hours = Math.floor(mins / 60);
  if (hours < 24) return (english ? `${hours}h ago` : `${hours} 小时前`);
  const days = Math.floor(hours / 24);
  if (days < 7) return (english ? `${days}d ago` : `${days} 天前`);
  return dt.toLocaleDateString(tr("zh-CN", "en-US"), {  month: "2-digit", day: "2-digit" });
}

export function formatWaitingDurationFromIso(iso?: string | null, nowMs?: number): { text: string; stale: boolean } {
  if (!iso) return { text: tr("等待中", "Waiting"), stale: false };
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return { text: tr("等待中", "Waiting"), stale: false };
  const ref = nowMs ?? Date.now();
  const diffSec = Math.max(0, Math.floor((ref - dt.getTime()) / 1000));
  const mins = Math.floor(diffSec / 60);
  const stale = mins >= 30;
  if (diffSec < 60) return { text: tr("刚刚发起等待", "Just started waiting"), stale: false };
  if (mins < 60) return { text: (english ? `Waiting ${mins}m${stale ? " · stale" : ""}` : `已等待 ${mins} 分钟${stale ? " · 久未更新" : ""}`), stale };
  const hours = Math.floor(mins / 60);
  if (hours < 24) return { text: (english ? `Waiting ${hours}h${stale ? " · stale" : ""}` : `已等待 ${hours} 小时${stale ? " · 久未更新" : ""}`), stale };
  return { text: (english ? `Waiting ${Math.floor(hours / 24)}d · stale` : `已等待 ${Math.floor(hours / 24)} 天 · 久未更新`), stale: true };
}

export function formatLocalDateTime(iso?: string | null): string {
  if (!iso) return tr("暂无时间记录", "No timestamp");
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return String(iso);
  const formatted = dt.toLocaleString(tr("zh-CN", "en-US"), {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit",
    minute: "2-digit", second: "2-digit", hour12: false,
  });
  return formatted + tr(" (本地时间)", " (local time)");
}

/** Formats the CW/1 2.4 two-line card copy using client-calibrated live clock (zero Notion writes). */
export function formatWorkstationCardLines(
  desk: CyberWorkstation,
  nowMs?: number,
): { primary: string; secondary: string; timeTooltip: string } {
  if(!desk.resident && (desk.wake_at || desk.reason==="confirmed_running" || desk.reason==="idle_10m" || desk.reason==="progress_unverified")){
    const progress=desk.last_progress_at||desk.last_active_at;
    const recent=progress?tr("最近进展 ","Last progress ")+formatRelativeTimeFromIso(progress,nowMs):"";
    return {primary:stepText(desk.progress?.current_action || desk.task_summary),secondary:[wakeLine(desk,nowMs)||desk.project_name,recent].filter(Boolean).join(" · "),timeTooltip:formatLocalDateTime(progress)};
  }
  if (!desk.resident && !desk.card_primary) {
    const rel = desk.last_active_at ? formatRelativeTimeFromIso(desk.last_active_at, nowMs) : formatRelativeAge(desk.age_seconds);
    return {
      primary: stepText(desk.progress?.current_action || desk.task_summary),
      secondary: `${desk.project_name} · ${rel}`,
      timeTooltip: formatLocalDateTime(desk.last_active_at),
    };
  }
  const primary = desk.card_primary || desk.task_summary;
  const prefix = desk.card_secondary_prefix || desk.project_name;
  const mode = desk.card_time_mode || "none";
  const ts = desk.card_time_at ?? desk.last_active_at;
  const timeTooltip = formatLocalDateTime(ts);

  if (mode === "none" || !ts) {
    return { primary, secondary: prefix, timeTooltip };
  }
  if (mode === "waiting") {
    const w = formatWaitingDurationFromIso(ts, nowMs);
    return { primary, secondary: `${prefix} · ${w.text}`, timeTooltip };
  }
  const rel = formatRelativeTimeFromIso(ts, nowMs);
  if (mode === "updated") {
    const suffix = rel === tr("刚刚", "Just now") ? tr("刚刚更新", "Just updated") : (english ? `Updated ${rel}` : `${rel}更新`);
    return { primary, secondary: `${prefix} · ${suffix}`, timeTooltip };
  }
  return { primary, secondary: `${prefix} · ${rel}`, timeTooltip };
}

export function formatClockStamp(iso?: string | null): string {
  if (!iso) return "--:--";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "--:--";
  return dt.toLocaleTimeString(tr("zh-CN", "en-US"), {
    
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function lightBadgeText(desk: Pick<CyberWorkstation, "light" | "explicit_wait" | "reason">): string {
  if (runtimeLabel(desk.reason)) return runtimeLabel(desk.reason);
  if (desk.light === "red") return tr("工作中", "Working");
  if (desk.light === "blue") {
    if (desk.explicit_wait) return tr("等你确认", "Needs your input");
    if (desk.reason === "idle_after_interrupt") return tr("上次中断", "Last turn interrupted");
    return tr("待命", "Standby");
  }
  if (desk.reason === "upstream_degraded") return tr("进度待核实", "Unverified");
  if (desk.reason === "not_connected") return tr("未接入", "Disconnected");
  if (desk.reason === "service_paused") return tr("暂停服务", "Paused");
  if (desk.reason === "task_result") return tr("已上报结果", "Result reported");
  if (desk.reason === "unregistered_bot") return tr("未登记", "Unregistered");
  return tr("已签退", "Signed out");
}

function recomputeStats(snapshot: CyberWorkspaceSnapshot): CyberWorkspaceSnapshot {
  const allQueues = [
    ...snapshot.queues.codex,
    ...snapshot.queues.antigravity,
    ...snapshot.queues.claude,
    ...snapshot.queues.agent,
  ];
  const activeThreads = snapshot.workstations.filter(w => w.status === "working").length;
  const standbyThreads = snapshot.workstations.filter(
    w => w.status === "standby" && (!w.resident || w.current_task != null),
  ).length;
  const waitingThreads = snapshot.workstations.filter(w => w.explicit_wait).length;
  const residentTotal = snapshot.workstations.filter(w => w.resident).length;
  const residentBusy = snapshot.workstations.filter(w => w.resident && w.status === "working").length;
  const residentWaiting = snapshot.workstations.filter(w => w.resident && w.explicit_wait).length;

  const groupMap = new Map(
    snapshot.stats.by_group.map(g => [
      g.group,
      { ...g, active: 0, standby: 0, offline: 0 },
    ]),
  );
  const projectMap = new Map(
    snapshot.stats.by_project.map(p => [
      p.project_key,
      { ...p, active: 0, standby: 0, offline: 0 },
    ]),
  );

  for (const w of snapshot.workstations) {
    if (w.resident && w.status !== "working" && !w.current_task) {
      continue; // Idle residents do NOT inflate active/project collaboration stats
    }
    const g = groupMap.get(w.group);
    if (g) {
      if (w.status === "working") g.active += 1;
      else g.standby += 1;
    }
    const pk = workstationSpotlightProject(w);
    if (!pk) continue;
    let p = projectMap.get(pk);
    if (!p) {
      p = {
        project_key: pk,
        display_name: w.project_name,
        color: w.project_color,
        active: 0,
        standby: 0,
        offline: 0,
        completed_today: 0,
        completed_week: 0,
        unassigned: pk === "unassigned",
      };
      projectMap.set(pk, p);
    }
    if (w.status === "working") p.active += 1;
    else p.standby += 1;
  }

  for (const q of allQueues) {
    const g = groupMap.get(q.group);
    if (g) g.offline += 1;
    const p = projectMap.get(q.project_key);
    if (p) p.offline += 1;
  }

  return {
    ...snapshot,
    stats: {
      ...snapshot.stats,
      active_threads: activeThreads,
      standby_threads: standbyThreads,
      waiting_threads: waitingThreads,
      sleeping_threads: snapshot.workstations.filter(w=>w.reason==="scheduled_sleep"||w.reason==="wake_pending").length,
      unverified_threads:snapshot.workstations.filter(w=>w.reason==="progress_unverified"||w.reason==="wake_unverified").length,
      resident_total: residentTotal,
      resident_busy: residentBusy,
      resident_waiting: residentWaiting,
      offline_threads: allQueues.length,
      by_group: Array.from(groupMap.values()),
      by_project: Array.from(projectMap.values()),
    },
  };
}

let simCounter = 100;

/** Interactive local sandbox mutator so the user can test every CW/1 animation live. */
export function applySandboxAction(
  snapshot: CyberWorkspaceSnapshot,
  action: SandboxAction,
  now = new Date(),
): CyberWorkspaceSnapshot {
  simCounter += 1;
  const iso = now.toISOString();
  const projects = snapshot.projects.filter(p => p.project_key !== "unassigned");
  const pickProject = projects[simCounter % Math.max(1, projects.length)] || {
    project_key: "sample-web",
    display_name: tr("应用前端", "Frontend"),
    color: "#2979C5",
  };

  if(action==="simulate_running"||action==="schedule_sleep"||action==="wake_late"||action==="resume_turn"||action==="simulate_timeout"){
    const seats=snapshot.workstations.filter(w=>!w.resident&&!w.explicit_wait&&w.event!=="turn_end");
    const target=((action==="resume_turn"||action==="wake_late")?seats.find(w=>w.wake_at):undefined)
      ||seats.find(w=>w.has_active_job)||seats[0];
    if(!target)return snapshot;
    const reason=action==="schedule_sleep"?"scheduled_sleep":action==="wake_late"?"wake_unverified":
      action==="simulate_timeout"?"progress_unverified":"confirmed_running";
    const sleep=action==="schedule_sleep"||action==="wake_late";
    const known=reason==="confirmed_running";
    const ago=(mins:number)=>new Date(now.getTime()-mins*60000).toISOString();
    const updated:CyberWorkstation={...target,
      status:known?"working":"standby",reported_status:"working",
      light:known?"red":reason==="scheduled_sleep"?"blue":"grey",
      reason,reason_label:runtimeLabel(reason),explicit_wait:false,
      last_progress_at:ago(60),last_active_at:ago(60),age_seconds:3600,
      last_observed_at:known?iso:sleep?ago(action==="wake_late"?36:1):ago(5),device_seen_at:iso,
      sleep_since:sleep?ago(action==="wake_late"?36:1):null,
      wake_at:sleep?ago(action==="wake_late"?6:-29):null,
    };
    return recomputeStats({...snapshot,server_time:iso,workstations:snapshot.workstations.map(d=>d===target?updated:d)});
  }
  if (action === "spawn_codex" || action === "spawn_antigravity" || action === "spawn_claude" || action === "spawn_flexible") {
    const isCodex = action === "spawn_codex";
    const isAg = action === "spawn_antigravity";
    const isClaude = action === "spawn_claude";
    const summaries = [
      (english ? `Checking edge cases and tests for ${pickProject.display_name}.` : `正在核对 ${pickProject.display_name} 的边界条件与回归脚本。`),
      (english ? `Comparing performance for ${pickProject.display_name}.` : `生成 ${pickProject.display_name} 新一轮性能对比表。`),
      (english ? `Checking deliverables for ${pickProject.display_name}.` : `同步 ${pickProject.display_name} 关键交付清单并检查异常项。`),
    ];

    // Strict mutual exclusion: if a matching archived agent is waiting in the offline queue, revive it!
    const qKey = isCodex ? "codex" : isAg ? "antigravity" : isClaude ? "claude" : "agent";
    const revivalCandidate = isCodex || isAg || isClaude
      ? snapshot.queues[qKey][0]
      : snapshot.queues.agent.find(q => q.group === "independent");

    let desk: CyberWorkstation;
    let nextQueues = snapshot.queues;

    if (revivalCandidate) {
      const nextSeq = revivalCandidate.seq + 1;
      const evId = `${revivalCandidate.thread_id}:${nextSeq}`;
      nextQueues = {
        ...snapshot.queues,
        [qKey]: snapshot.queues[qKey].filter(q => q.thread_id !== revivalCandidate.thread_id),
      };
      desk = {
        ...revivalCandidate,
        seq: nextSeq,
        event_id: evId,
        project_key: pickProject.project_key,
        project_name: pickProject.display_name,
        project_color: pickProject.color,
        status: "working",
        reported_status: "working",
        event: "start",
        light: "red",
        reason: "start",
        reason_label: tr("工作中", "Working"),
        explicit_wait: false,
        task_summary: summaries[simCounter % summaries.length],
        summary_kind: "explicit",
        turn_id: `t${simCounter % 9 + 1}`,
        task_id: `sim-task-${simCounter}`,
        result: null,
        last_active_at: iso,
        age_seconds: 2,
        arrival_id: evId,
        resume_note: tr("由沙盒演练从休眠队列再次调起入座", "Restored from the demo queue"),
      };
    } else {
      const allKnownNames = new Set([
        ...snapshot.workstations.map(w => w.name),
        ...snapshot.queues.codex.map(w => w.name),
        ...snapshot.queues.antigravity.map(w => w.name),
        ...snapshot.queues.claude.map(w => w.name),
        ...snapshot.queues.agent.map(w => w.name),
      ]);
      let num = 1;
      const formatName = (n: number) =>
        isCodex
          ? `Codex ${String(n).padStart(2, "0")}`
          : isAg
            ? `Antigravity ${String(n).padStart(2, "0")}`
            : isClaude ? `Claude Code ${String(n).padStart(2, "0")}` : (english ? `Agent #${n}` : `扩展代理 #${n}`);
      while (allKnownNames.has(formatName(num))) num += 1;

      const streamId = isCodex
        ? `codex.sim.s${simCounter}`
        : isAg
          ? `antigravity.sim.a${simCounter}`
          : isClaude ? `claude.sim.c${simCounter}` : `work.flex.f${simCounter}`;
      desk = {
        thread_id: streamId,
        seq: 1,
        event_id: `${streamId}:1`,
        name: formatName(num),
        group: isCodex ? "codex" : isAg ? "antigravity" : isClaude ? "claude" : "independent",
        group_label: isCodex ? tr("Codex 组", "Codex") : isAg ? tr("反重力组", "Antigravity") : isClaude ? "Claude Code" : tr("扩展工位", "Agents"),
        source: isCodex ? "codex" : isAg ? "antigravity" : isClaude ? "claude" : "work",
        seat_id: isCodex || isAg || isClaude ? null : `flex-${simCounter}`,
        registered: true,
        project_key: pickProject.project_key,
        project_name: pickProject.display_name,
        project_color: pickProject.color,
        status: "working",
        reported_status: "working",
        event: "start",
        light: "red",
        reason: "start",
        reason_label: tr("工作中", "Working"),
        explicit_wait: false,
        task_summary: summaries[simCounter % summaries.length],
        summary_kind: "explicit",
        turn_id: `t${simCounter % 9 + 1}`,
        task_id: `sim-task-${simCounter}`,
        result: null,
        last_active_at: iso,
        age_seconds: 2,
        arrival_id: `${streamId}:1`,
        project_path: null,
        resume_note: tr("由沙盒演练触发的新工位入座", "Added in the demo"),
        jobs: [],
        has_active_job: false,
      };
    }

    const next: CyberWorkspaceSnapshot = {
      ...snapshot,
      server_time: iso,
      workstations: [...snapshot.workstations, desk],
      queues: nextQueues,
      recent_events: [
        {
          event_id: desk.event_id,
          thread_id: desk.thread_id,
          actor: desk.name,
          source: desk.source,
          group: desk.group,
          project_key: desk.project_key,
          project_name: desk.project_name,
          project_color: desk.project_color,
          event: "start",
          status: "working",
          at: iso,
          summary: desk.task_summary,
          result: null,
        },
        ...snapshot.recent_events,
      ].slice(0, 18),
    };
    return recomputeStats(next);
  }

  if (action === "trigger_wait") {
    const target = snapshot.workstations.find(w => w.status === "working" && !w.explicit_wait);
    if (!target) return snapshot;
    const updated: CyberWorkstation = {
      ...target,
      seq: target.seq + 1,
      event_id: `${target.thread_id}:${target.seq + 1}`,
      status: "standby",
      reported_status: "standby",
      event: "wait",
      light: "blue",
      reason: "wait",
      reason_label: tr("等你确认", "Needs your input"),
      explicit_wait: true,
      task_summary: (english ? `Draft ready for ${target.project_name}. Waiting for approval.` : `已生成 ${target.project_name} 中间方案，等待你确认是否继续执行。`),
      last_active_at: iso,
      age_seconds: 1,
    };
    const next: CyberWorkspaceSnapshot = {
      ...snapshot,
      server_time: iso,
      workstations: snapshot.workstations.map(w => (w.thread_id === target.thread_id ? updated : w)),
      recent_events: [
        {
          event_id: updated.event_id,
          thread_id: updated.thread_id,
          actor: updated.name,
          source: updated.source,
          group: updated.group,
          project_key: updated.project_key,
          project_name: updated.project_name,
          project_color: updated.project_color,
          event: "wait",
          status: "standby",
          at: iso,
          summary: updated.task_summary,
          result: null,
        },
        ...snapshot.recent_events,
      ].slice(0, 18),
    };
    return recomputeStats(next);
  }

  if (action === "complete_checkout") {
    // Dynamic desks only: fixed Team residents NEVER leave the conference table!
    const target =
      snapshot.workstations.find(w => !w.resident && w.status === "working")
      || snapshot.workstations.find(w => !w.resident);
    if (!target) return snapshot;
    const offlineDesk: CyberWorkstation = {
      ...target,
      seq: target.seq + 1,
      event_id: `${target.thread_id}:${target.seq + 1}`,
      status: "offline",
      reported_status: "offline",
      event: "task_result",
      light: "grey",
      reason: "task_result",
      reason_label: tr("提交结论并签退", "Submitted and signed out"),
      explicit_wait: false,
      result: "completed",wake_at:null,sleep_since:null,last_progress_at:iso,last_observed_at:null,
      task_summary: (english ? `Finished work on ${target.project_name} and signed out.` : `已完成 ${target.project_name} 本轮交付并提交签退。`),
      last_active_at: iso,
      age_seconds: 5,
    };

    const qKey = target.source === "codex" ? "codex" : target.source === "antigravity" ? "antigravity" : target.source === "claude" ? "claude" : "agent";
    const nextQueues = {
      ...snapshot.queues,
      [qKey]: [offlineDesk, ...snapshot.queues[qKey].filter(q => q.thread_id !== target.thread_id)],
    };

    const nextByProject = snapshot.stats.by_project.map(p =>
      p.project_key === target.project_key
        ? { ...p, completed_today: p.completed_today + 1, completed_week: p.completed_week + 1 }
        : p,
    );
    const nextByGroup = snapshot.stats.by_group.map(g =>
      g.group === target.group
        ? { ...g, completed_today: g.completed_today + 1, completed_week: g.completed_week + 1 }
        : g,
    );

    const next: CyberWorkspaceSnapshot = {
      ...snapshot,
      server_time: iso,
      workstations: snapshot.workstations.filter(w => w.thread_id !== target.thread_id),
      queues: nextQueues,
      stats: {
        ...snapshot.stats,
        today_completed: snapshot.stats.today_completed + 1,
        week_completed: snapshot.stats.week_completed + 1,
        by_project: nextByProject,
        by_group: nextByGroup,
      },
      recent_events: [
        {
          event_id: offlineDesk.event_id,
          thread_id: offlineDesk.thread_id,
          actor: offlineDesk.name,
          source: offlineDesk.source,
          group: offlineDesk.group,
          project_key: offlineDesk.project_key,
          project_name: offlineDesk.project_name,
          project_color: offlineDesk.project_color,
          event: "task_result",
          status: "offline",
          at: iso,
          summary: offlineDesk.task_summary,
          result: offlineDesk.result,
        },
        ...snapshot.recent_events,
      ].slice(0, 18),
    };
    return recomputeStats(next);
  }

  if (action === "attach_runner") {
    const target = snapshot.workstations.find(w => !w.has_active_job) || snapshot.workstations[0];
    if (!target) return snapshot;
    const job = {
      job_id: `runner.demo.r${simCounter}`,
      name: (english ? `Remote test #${simCounter % 90 + 10}` : `远程测试 #${simCounter % 90 + 10}`),
      parent_stream: target.thread_id,
      project_key: target.project_key,
      status: "working" as const,
      reported_status: "working",
      light: "red" as const,
      reason: "activity",
      reason_label: tr("工作中", "Working"),
      stale_progress: false,
      summary: tr("远程作业运行中（独立进度追踪，不占工位）。", "Remote job in progress."),
      task_id: target.task_id,
      result: null,
      last_active_at: iso,
      age_seconds: 3,
    };
    const updated: CyberWorkstation = {
      ...target,
      jobs: [job, ...target.jobs],
      has_active_job: true,
    };
    return {
      ...snapshot,
      server_time: iso,
      workstations: snapshot.workstations.map(w => (w.thread_id === target.thread_id ? updated : w)),
    };
  }

  return snapshot;
}
