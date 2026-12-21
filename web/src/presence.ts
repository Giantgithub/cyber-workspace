import { english, tr } from "./locale";

export interface Evidence {
  last_progress_at?: string | null;
  last_observed_at?: string | null;
  device_seen_at?: string | null;
  sleep_since?: string | null;
  wake_at?: string | null;
}
export function runtimeLabel(reason: string) {
  const labels: Record<string, string> = {
    scheduled_sleep: tr("计划休眠", "Sleeping"),
    wake_pending: tr("等待恢复信号", "Awaiting wake"),
    wake_unverified: tr("唤醒待核实", "Wake unverified"),
    progress_unverified: tr("状态待核实", "Unverified"),
    idle_10m: tr("暂无进度上报", "No recent update"),
    confirmed_running: tr("持续运行", "Still running"),
    observed_running: tr("工作中", "Working"),
    turn_end: tr("本轮结束", "Turn ended"),
    timeout: tr("状态待核实", "Unverified"),
  };
  return labels[reason] || "";
}

export function formatWake(iso?: string | null, now = Date.now()) {
  if (!iso || !Number.isFinite(Date.parse(iso))) return "";
  const when = new Date(iso),
    today = new Date(now);
  return when.toLocaleString(english ? "en-GB" : "zh-CN", {
    ...(when.toDateString() !== today.toDateString() ? { month: "short", day: "numeric" } : {}),
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function wakeLine(p: Evidence, now = Date.now()) {
  const date = formatWake(p.wake_at, now);
  if (!date || !p.wake_at) return "";
  const delta = Date.parse(p.wake_at) - now;
  const minutes = Math.ceil(Math.abs(delta) / 60000);
  return delta > 0
    ? tr(`预计 ${date} 唤醒 · 还剩 ${minutes} 分钟`, `Wake at ${date} · ${minutes} min left`)
    : tr(`计划 ${date} 唤醒 · 尚未确认恢复`, `Scheduled at ${date} · no wake confirmation`);
}
