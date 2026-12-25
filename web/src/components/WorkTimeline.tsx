import { useEffect, useState } from "react";
import { CalendarDays, ChevronRight, Download, RefreshCw } from "lucide-react";
import { tr, stepText } from "../locale";
import { getData, projectApi, stateText, type Project } from "../projects";
import { TurnProgress, type Progress } from "./TurnProgress";
interface Entry extends Progress {
  project_key: string;
  stream_id: string;
  actor: string;
  duration_sec: number;
  result?: string | null;
  demoStatus?: string;
}
type Report = { date: string; timezone: string; entries: Entry[]; owner?: boolean };
function label(e: Entry) {
  if (e.demoStatus) return e.demoStatus;
  if (e.event === "task_result")
    return e.result === "completed"
      ? tr("上报完成", "Reported complete")
      : e.result === "failed"
        ? tr("上报失败", "Reported failure")
        : tr("已取消", "Cancelled");
  return (
    (
      {
        start: tr("开工", "Started"),
        activity: tr("进展", "Activity"),
        wait: tr("等待确认", "Needs input"),
        interrupt: tr("中断", "Interrupted"),
        checkout: tr("已签退", "Signed out"),
        turn_end: tr("本轮结束", "Turn ended"),
      } as Record<string, string>
    )[e.event] || e.event
  );
}
function sample(projects: Project[]): Report {
  const entries = projects
    .flatMap((p) =>
      p.threads.map((t) => ({
        ...t,
        current_action: t.summary,
        methods: [t.summary],
        goal: "",
        artifacts: [],
        started_at: t.at,
        updated_at: t.at,
        duration_sec: 0,
        demoStatus: stateText(t),
      })),
    )
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
  const day = entries[0]?.updated_at.slice(0, 10);
  return {
    entries: entries.filter((e) => e.updated_at.slice(0, 10) === day),
    date: "",
    timezone: tr("演练数据", "Demo data"),
  };
}
export function WorkTimeline({
  projects,
  demo,
  select,
}: {
  projects: Project[];
  demo: boolean;
  select: (key: string) => void;
}) {
  const [date, setDate] = useState("");
  const [scope, setScope] = useState("");
  const [result, setResult] = useState<Report>();
  const [error, setError] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [limit, setLimit] = useState(30);
  useEffect(() => {
    if (demo) return;
    const ac = new AbortController();
    let busy = false;
    const load = async () => {
      if (document.hidden || busy) return;
      busy = true;
      try {
        const q = new URLSearchParams();
        if (date) q.set("date", date);
        if (scope) q.set("project_key", scope);
        const report = await getData<Report>("/journal?" + q, ac.signal);
        if (!ac.signal.aborted) {
          setResult(report);
          setError(false);
        }
      } catch {
        if (!ac.signal.aborted) {
          setResult(undefined);
          setError(true);
        }
      } finally {
        busy = false;
      }
    };
    void load();
    const timer = window.setInterval(load, 30000);
    document.addEventListener("visibilitychange", load);
    return () => {
      ac.abort();
      clearInterval(timer);
      document.removeEventListener("visibilitychange", load);
    };
  }, [demo, date, scope, refresh]);
  const report = demo ? sample(projects) : result;
  const rows = (report?.entries || []).filter((e) => !scope || e.project_key === scope);
  const names = new Map(projects.map((p) => [p.project_key, p]));
  function change(fn: () => void) {
    setResult(undefined);
    setLimit(30);
    setError(false);
    fn();
  }
  const q = new URLSearchParams({ date: report?.date || "" });
  if (scope) q.set("project_key", scope);
  return (
    <section className="wt-panel" aria-label={tr("工作时间轴", "Work timeline")}>
      <header>
        <div>
          <h2>{date ? tr("工作时间轴", "Work timeline") : tr("今日时间轴", "Today’s timeline")}</h2>
          {report && (
            <small>
              {report.timezone} · {rows.length} {tr("条记录", "entries")} ·{" "}
              {new Set(rows.map((e) => e.stream_id)).size} {tr("个进程", "sessions")}
            </small>
          )}
        </div>
        {!demo && report && (
          <div className="wt-export">
            {["md", "jsonl"].map((fmt) => (
              <a key={fmt} href={projectApi + "/journal?" + q + "&format=" + fmt} download>
                <Download size={13} />
                {fmt.toUpperCase()}
              </a>
            ))}
          </div>
        )}
      </header>
      <div className="wt-controls">
        <select
          aria-label={tr("时间轴项目", "Timeline project")}
          value={scope}
          onChange={(e) => change(() => setScope(e.target.value))}
        >
          <option value="">{tr("全部项目", "All projects")}</option>
          {projects.map((p) => (
            <option key={p.project_key} value={p.project_key}>
              {p.display_name}
            </option>
          ))}
        </select>
        {!demo && (
          <>
            <label>
              <CalendarDays size={15} />
              <input
                type="date"
                aria-label={tr("日期", "Date")}
                value={date || report?.date || ""}
                onChange={(e) => change(() => setDate(e.target.value))}
              />
            </label>
            {date && <button onClick={() => change(() => setDate(""))}>{tr("今天", "Today")}</button>}
            <button
              aria-label={tr("刷新时间轴", "Refresh timeline")}
              onClick={() => setRefresh((n) => n + 1)}
            >
              <RefreshCw size={15} />
            </button>
          </>
        )}
      </div>
      {error ? (
        <p role="alert">
          {tr("暂时读不到进展，请刷新重试。", "Unable to load activity. Refresh to retry.")}
        </p>
      ) : !report ? (
        <p>{tr("正在读取…", "Loading…")}</p>
      ) : !rows.length ? (
        <p className="pv-empty">{tr("这一天还没有工作记录。", "No activity for this day.")}</p>
      ) : null}
      {rows.slice(0, limit).map((e) => {
        const p = names.get(e.project_key);
        return (
          <article key={e.event_id}>
            <time dateTime={e.updated_at}>{e.updated_at.slice(11, 16)}</time>
            <div className="wt-entry">
              <div className="wt-meta">
                <i style={{ background: p?.color || "#9da4ac" }} />
                {p ? (
                  <button onClick={() => select(e.project_key)}>
                    {p.display_name}
                    <ChevronRight size={13} />
                  </button>
                ) : (
                  e.project_key
                )}
                <span>{e.actor}</span>
                <span className={"wt-kind wt-" + e.event}>{label(e)}</span>
              </div>
              {e.goal && e.goal !== e.current_action && <strong className="wt-goal">{e.goal}</strong>}
              <p>{stepText(e.current_action)}</p>
              <details>
                <summary>
                  {tr("进程详情", "Session details")}
                  {e.duration_sec >= 60 &&
                    " · " + e.started_at.slice(11, 16) + " – " + e.updated_at.slice(11, 16)}
                </summary>
                <small>{e.stream_id}</small>
                <TurnProgress data={e} project={e.project_key} stream={e.stream_id} owner={report?.owner} />
              </details>
            </div>
          </article>
        );
      })}
      {rows.length > limit && (
        <button className="pv-btn" onClick={() => setLimit((n) => n + 30)}>
          {tr("查看更多", "Show more")}
        </button>
      )}
    </section>
  );
}
