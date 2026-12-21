import { useEffect, useState } from "react";
import { Bell, ChevronDown, ChevronUp, Check, ArrowUpRight } from "lucide-react";
import { tr, english } from "../locale";
import { projectApi } from "../projects";

type Alert = {
  id: string;
  project_key: string;
  stream_id: string;
  actor: string;
  summary: string;
  kind: "waiting" | "wake_overdue" | "runner_failed" | "result_ready";
  advice?: string;
  at: string;
};
type Inbox = { items: Alert[]; projects: { project_key: string; last_scan: number | null }[] };
function label(kind: Alert["kind"]) {
  return {
    waiting: tr("等待确认过久", "Input overdue"),
    wake_overdue: tr("未按计划唤醒", "Wake overdue"),
    runner_failed: tr("后台作业异常", "Job interrupted"),
    result_ready: tr("新成果待验收", "Result to review"),
  }[kind];
}
function hint(kind: Alert["kind"]) {
  return {
    waiting: tr(
      "回到原线程查看需要你决定的问题。",
      "Open the original session to check the pending request.",
    ),
    wake_overdue: tr("核对唤醒计划和执行端的最新信号。", "Check the schedule and the latest host signal."),
    runner_failed: tr(
      "核对作业退出状态和已有产物，再决定是否重跑。",
      "Check the job exit status and existing results before retrying.",
    ),
    result_ready: tr(
      "对照交付要求核验成果。",
      "Check the reported result against your acceptance criteria.",
    ),
  }[kind];
}

export function SupervisorAlerts({ openProject }: { openProject: (project: string) => void }) {
  const [inbox, setInbox] = useState<Inbox>();
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState(false);
  const [revision, refresh] = useState(0);
  useEffect(() => {
    const ac = new AbortController();
    let busy = false;
    async function load() {
      if (document.hidden || busy) return;
      busy = true;
      try {
        const session = await fetch(projectApi + "/session", { cache: "no-store", signal: ac.signal });
        if (!session.ok || !(await session.json()).owner) {
          setInbox(undefined);
          return;
        }
        const r = await fetch(projectApi + "/supervisor/alerts", { cache: "no-store", signal: ac.signal });
        if (!r.ok) {
          setInbox(undefined);
          return;
        }
        const data = await r.json();
        if (!ac.signal.aborted) {
          setInbox(data);
          setError(false);
        }
      } catch {
        if (!ac.signal.aborted) {
          setError(true);
          setInbox(undefined);
        }
      } finally {
        busy = false;
      }
    }
    void load();
    const timer = window.setInterval(load, 30000);
    document.addEventListener("visibilitychange", load);
    return () => {
      ac.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", load);
    };
  }, [revision]);
  async function dismiss(id: string) {
    try {
      const r = await fetch(projectApi + "/channel/supervisor/dismiss", {
        method: "POST",
        cache: "no-store",
        redirect: "error",
        headers: { "Content-Type": "application/json", "X-CW-Console": "1" },
        body: JSON.stringify({ id }),
      });
      if (!r.ok && r.status !== 404) throw Error();
      refresh((v) => v + 1);
    } catch {
      setError(true);
    }
  }
  if (!inbox?.projects?.length) return null;
  const items = inbox.items;
  const seen = inbox.projects.map((p) => p.last_scan).filter((v): v is number => !!v);
  const last = seen.length
    ? new Date(Math.max(...seen) * 1000).toLocaleString(english ? "en-US" : "zh-CN", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      })
    : null;
  const info = last ? tr("最近巡检 ", "Last check ") + last : tr("等待首次巡检", "Awaiting first check");
  return (
    <section className="cw-monitor" aria-label={tr("主管提醒", "Supervisor alerts")}>
      <div className="monitor-head">
        <Bell size={17} />
        <strong>
          {tr("主管提醒", "Supervisor alerts")} · {items.length}
        </strong>
        <span>{info}</span>
        {items.length > 1 ? (
          <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? tr("收起", "Collapse") : tr("全部", "Show all")}
            {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        ) : (
          <a href="/settings.html#supervisor">{tr("托管设置", "Manage")}</a>
        )}
      </div>
      {error && <span role="alert">{tr("更新失败，请重试。", "Update failed. Try again.")}</span>}
      {(expanded ? items : items.slice(0, 1)).map((item) => (
        <div className="monitor-item" key={item.id}>
          <div>
            <b>{label(item.kind)}</b>{" "}
            <span>
              {item.project_key} · {item.actor} ·{" "}
              {new Date(item.at).toLocaleString(english ? "en-US" : "zh-CN")}
            </span>
            <p>{item.summary}</p>
            <p className="monitor-note">{item.advice || hint(item.kind)}</p>
          </div>
          <div className="monitor-ops">
            <button onClick={() => openProject(item.project_key)}>
              {tr("查看项目", "View project")}
              <ArrowUpRight size={14} />
            </button>
            <button onClick={() => void dismiss(item.id)}>
              <Check size={14} />
              {tr("标为已读", "Mark read")}
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}
