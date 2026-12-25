import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUpRight,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  CircleDot,
  Clock3,
  Folder,
  Layers,
  Search,
  Users,
  X,
} from "lucide-react";
import { tr, english, stepText } from "../locale";
import { formatRelativeTimeFromIso } from "../cyberWorkspace";
import {
  counts,
  getData,
  groupRoles,
  phase,
  phases,
  role,
  stateLabel,
  stateText,
  type Milestone,
  type Process,
  type Project,
} from "../projects";
import { TurnProgress } from "./TurnProgress";
import { WorkTimeline } from "./WorkTimeline";
import { EvidenceFacts } from "./EvidenceFacts";
import { wakeLine } from "../presence";
import { RolePortrait } from "./RolePortrait";

const active = (p: Process) =>
  p.current &&
  (["running", "wait", "quiet", "sleep"].includes(phase(p)) ||
    (phase(p) === "unverified" && p.event !== "task_result"));
type Filter = "sleep" | "quiet" | "unverified" | "all" | "running" | "wait" | "history";
function GroupCard({
  group,
  chosen,
  choose,
}: {
  group: ReturnType<typeof groupRoles>[number];
  chosen: boolean;
  choose: () => void;
}) {
  const c = counts(group.threads);
  const description = phases
    .filter((k) => c[k])
    .map((k) => stateLabel(k) + " " + c[k])
    .join(" · ");
  return (
    <button
      type="button"
      className="pv-person"
      aria-pressed={chosen}
      aria-label={group.label + " · " + description}
      title={description}
      onClick={choose}
    >
      <RolePortrait identity={group.id} threads={group.threads} />
      <strong>{group.label}</strong>
      <div className="pv-marks">
        {group.threads.slice(0, 10).map((p) => (
          <i
            key={p.stream_id}
            className={"pv-marker pv-" + phase(p)}
            title={p.actor + " · " + stateText(p)}
          />
        ))}
        {group.threads.length > 10 && <small>+{group.threads.length - 10}</small>}
      </div>
      <span className="pv-person-state">{description}</span>
    </button>
  );
}

function historyLabel(e: Milestone) {
  if (e.event === "task_result" && !e.verified) return stateLabel("unverified");
  const code = e.event === "task_result" ? e.result : e.event;
  const titles: Record<string, string> = {
    completed: tr("完成", "Completed"),
    failed: tr("失败", "Failed"),
    cancelled: tr("取消", "Cancelled"),
    wait: tr("等你确认", "Needs input"),
    turn_end: tr("本轮结束", "Turn ended"),
    start: tr("开始", "Started"),
    checkout: tr("已签退", "Signed out"),
    interrupt: tr("中断", "Interrupted"),
    activity: tr("进展", "Progress"),
  };
  return titles[code || ""] || tr("更新", "Update");
}
function History({ thread, demo, close }: { thread: Process; demo: boolean; close: () => void }) {
  const modal = useRef<HTMLDialogElement>(null);
  const [rows, setRows] = useState<Milestone[]>([]);
  const [before, setBefore] = useState<number>();
  const [more, setMore] = useState(false);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [loading, setLoading] = useState(!demo);
  const [pageHead, setPageHead] = useState(thread.event_id);
  useEffect(() => {
    const node = modal.current;
    if (!node) return;
    if (typeof node.showModal === "function") node.showModal();
    else node.setAttribute("open", "");
    return () => node.close?.();
  }, []);
  useEffect(() => {
    if (demo) return;
    if (pageHead !== thread.event_id) {
      setPageHead(thread.event_id);
      setBefore(undefined);
      setRows([]);
      return;
    }
    const ac = new AbortController();
    const q = new URLSearchParams({ project_key: thread.project_key, stream_id: thread.stream_id });
    if (before) q.set("before_seq", String(before));
    setLoading(true);
    setError(false);
    getData<{ items: Milestone[]; more: boolean }>("/project-history?" + q, ac.signal)
      .then((r) => {
        if (ac.signal.aborted) return;
        setRows((prev) => (before ? [...prev, ...r.items] : r.items));
        setMore(r.more);
      })
      .catch(() => {
        if (!ac.signal.aborted) setError(true);
      })
      .finally(() => {
        if (!ac.signal.aborted) setLoading(false);
      });
    return () => ac.abort();
  }, [before, pageHead, thread.event_id, thread.project_key, thread.stream_id, demo, retry]);
  const fragment = new URLSearchParams({ stream: thread.stream_id, project: thread.project_key });
  return (
    <dialog
      ref={modal}
      className="pv-modal"
      aria-label={tr("进程详情", "Process details")}
      onCancel={close}
      onClick={(e) => {
        if (e.target === modal.current) close();
      }}
    >
      <section>
        <header>
          <h2>{thread.actor}</h2>
          <button aria-label={tr("关闭", "Close")} onClick={close}>
            <X size={19} />
          </button>
        </header>
        <p className="pv-muted">
          {role(thread).label} · {thread.stream_id}
        </p>
        <div className="pv-current">
          <span className={"pv-tag pv-" + phase(thread)}>{stateText(thread)}</span>
          <p>{stepText(thread.progress?.current_action || thread.summary)}</p>
          <EvidenceFacts data={thread} />
        </div>
        {!demo && (
          <TurnProgress data={thread.progress} stream={thread.stream_id} project={thread.project_key} />
        )}
        {!thread.current && (
          <p className="pv-muted">
            {tr(
              "此线程已转到其他项目，仅展示在本项目中的记录。",
              "This thread moved. Only its activity in this project is shown.",
            )}
          </p>
        )}
        {demo ? (
          <p className="pv-muted">
            {tr(
              "演练数据只在当前页面展示，不访问真实消息。",
              "Demo data only. Live messages are not accessed.",
            )}
          </p>
        ) : (
          <>
            {thread.current && !["runner", "team"].includes(thread.source) && (
              <a className="pv-btn" href={"/channel.html#" + fragment} target="_blank" rel="noreferrer">
                {tr("打开对应工位消息", "Open linked messages")}
                <ArrowUpRight size={15} />
              </a>
            )}
            <h3>{tr("历史进展", "History")}</h3>
            <ul className="pv-log">
              {rows.map((row) => (
                <li key={row.event_id}>
                  <small>
                    {historyLabel(row)} · {new Date(row.at).toLocaleString(english ? "en-US" : "zh-CN")}
                  </small>
                  <p>{stepText(row.summary)}</p>
                </li>
              ))}
            </ul>
            {loading ? (
              <p>{tr("读取中…", "Loading…")}</p>
            ) : error ? (
              <button className="pv-btn" onClick={() => setRetry(retry + 1)}>
                {tr("读取失败，重试", "Failed to load. Retry")}
              </button>
            ) : (
              more && (
                <button className="pv-btn" onClick={() => setBefore(rows[rows.length - 1].seq)}>
                  {tr("查看更早记录", "Load older events")}
                  <ChevronDown size={16} />
                </button>
              )
            )}
          </>
        )}
      </section>
    </dialog>
  );
}

interface Props {
  projects: Project[];
  selected?: Project;
  demo: boolean;
  error: boolean;
  loading: boolean;
  onSelect: (key: string) => void;
  onAsk: (p: Project, selected: Process[]) => void;
}
export function ProjectSpace({ projects, selected, demo, error, loading, onSelect, onAsk }: Props) {
  const [timeline, setTimeline] = useState(false);
  const select = (key: string) => {
    setTimeline(false);
    onSelect(key);
  };
  const [search, setSearch] = useState("");
  const visible = projects.filter((p) =>
    (p.display_name + " " + p.project_key).toLowerCase().includes(search.toLowerCase().trim()),
  );
  return (
    <section className="pv-layout" aria-label={tr("项目空间", "Project space")}>
      <aside className="pv-projects">
        <button className="wt-tab" aria-pressed={timeline} onClick={() => setTimeline(!timeline)}>
          <Clock3 size={17} />
          {tr("今日时间轴", "Today’s timeline")}
          <ChevronRight size={15} />
        </button>
        <div className="pv-row">
          <h2>{tr("我的项目", "My projects")}</h2>
          <small>{projects.length}</small>
        </div>
        <label className="pv-search">
          <Search size={15} />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            type="search"
            placeholder={tr("搜索项目", "Find a project")}
            aria-label={tr("搜索项目", "Find a project")}
          />
        </label>
        <div className="pv-project-list">
          {visible.map((p) => {
            const n = counts(p.threads);
            return (
              <button
                key={p.project_key}
                aria-pressed={!timeline && selected?.project_key === p.project_key}
                onClick={() => select(p.project_key)}
              >
                <span className="pv-folder" style={{ color: p.color }}>
                  <Folder size={20} fill="currentColor" fillOpacity={0.14} />
                </span>
                <span>
                  <strong>{p.display_name}</strong>
                  <small>
                    {p.threads.length} {tr("条进程", "sessions")}
                  </small>
                </span>
                {n.wait > 0 ? <b aria-label={n.wait + tr(" 条等你确认", " waiting")}>{n.wait}</b> : null}
              </button>
            );
          })}
          {!visible.length && search && <p className="pv-muted">{tr("没有匹配的项目", "No matches")}</p>}
        </div>
      </aside>
      <div className="pv-main">
        {error && (
          <div role="alert" className="pv-warning">
            {tr("项目更新失败，稍后自动重试。", "Project refresh failed. Retrying shortly.")}
          </div>
        )}
        {timeline ? (
          <WorkTimeline demo={demo} projects={projects} select={select} />
        ) : selected ? (
          <ProjectDetail key={selected.project_key} project={selected} demo={demo} onAsk={onAsk} />
        ) : (
          <div className="pv-empty">
            <Layers size={32} />
            <h2>
              {loading
                ? tr("正在读取项目…", "Loading projects…")
                : tr("还没有项目进程", "No project sessions yet")}
            </h2>
            {!loading && (
              <p>
                {tr(
                  "项目首次上报后会出现在这里。也可以切换到沙盒查看示例。",
                  "Projects appear after their first event. Switch to demo for a preview.",
                )}
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function ProjectDetail({
  project: p,
  demo,
  onAsk,
}: {
  project: Project;
  demo: boolean;
  onAsk: Props["onAsk"];
}) {
  const [focus, setFocus] = useState<string>();
  const [filter, setFilter] = useState<Filter>("all");
  const [show, setShow] = useState<Process>();
  const [ids, setIds] = useState<string[]>([]);
  const [limit, setLimit] = useState(12);
  const roles = useMemo(() => groupRoles(p.threads), [p.threads]);
  const chosen = roles.find((r) => r.id === focus);
  const threads = chosen?.threads || p.threads;
  const c = counts(threads);
  const lifetime = counts(p.threads);
  const jobs = new Set(
    p.threads.filter((t) => t.source === "runner" && phase(t) === "running").map((t) => t.parent_stream),
  );
  const pending = p.threads.filter((t) => ids.includes(t.event_id));
  const warningCount = c.failed + c.unverified;
  const all = [...threads].sort(
    (a, b) =>
      Number(phase(b) === "wait") - Number(phase(a) === "wait") || Date.parse(b.at) - Date.parse(a.at),
  );
  const ongoing = all.filter(active),
    past = all.filter((t) => !active(t));
  const filters: [Filter, string, number][] = [
    ["all", tr("全部", "All"), threads.length],
    ["wait", tr("等你确认", "Waiting"), c.wait],
    ["running", tr("进行中", "Running"), c.running],
    ...(c.sleep ? [["sleep", tr("休眠", "Sleeping"), c.sleep] as [Filter, string, number]] : []),
    ...(c.quiet ? [["quiet", tr("静默", "Quiet"), c.quiet] as [Filter, string, number]] : []),
    ...(c.unverified
      ? [["unverified", tr("待核实", "Unverified"), c.unverified] as [Filter, string, number]]
      : []),
    ["history", tr("过往", "Past"), past.length],
  ];
  const groups: [string, Process[]][] = [
    [tr("当前进程", "Current"), ongoing.filter((t) => filter === "all" || phase(t) === filter)],
    [
      tr("过往进程", "Past"),
      filter === "history" || filter === "all" ? past : past.filter((t) => phase(t) === filter),
    ],
  ];
  const selectRole = (id?: string) => {
    setFocus(focus === id ? undefined : id);
    setFilter("all");
    setLimit(12);
  };
  return (
    <>
      <header className="pv-head">
        <div>
          <h1>{p.display_name}</h1>
          <p className="pv-muted">
            {roles.length} {tr("个角色", "roles")} · {p.threads.length} {tr("条进程", "sessions")} ·{" "}
            {tr("累计确认完成", "Verified tasks")} {lifetime.deliveries}
          </p>
        </div>
        <button className="pv-btn" onClick={() => onAsk(p, pending)}>
          <Users size={16} />
          {tr("问主管", "Ask supervisor")}
          {pending.length > 0 ? " · " + pending.length : ""}
        </button>
      </header>
      <div className="pv-stage" role="group" aria-label={tr("项目成员", "Project members")}>
        <div className="pv-strip">
          {roles.map((group) => (
            <GroupCard
              group={group}
              chosen={chosen?.id === group.id}
              key={group.id}
              choose={() => selectRole(group.id)}
            />
          ))}
        </div>
      </div>
      <div className="pv-row pv-headline">
        <div className="pv-row">
          <h2>{tr("项目汇总", "Project overview")}</h2>
          {chosen && (
            <button className="pv-chip" onClick={() => selectRole()}>
              {chosen.label}
              <X size={13} />
            </button>
          )}
        </div>
        <div className="pv-filters">
          {filters.map(([k, label, num]) => (
            <button
              key={k}
              aria-pressed={filter === k}
              onClick={() => {
                setFilter(k);
                setLimit(12);
              }}
            >
              {label} <b>{num}</b>
            </button>
          ))}
        </div>
      </div>
      {warningCount > 0 && (
        <p className="pv-warning">
          {tr("需留意", "Review")} ·{" "}
          {[
            c.failed ? c.failed + tr(" 条未完成", " unfinished") : "",
            c.unverified ? c.unverified + tr(" 条状态待核实", " unverified") : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {!demo && pending.length > 0 && (
        <p className="pv-muted">
          {tr("已选", "Selected")} {pending.length} / 8 ·{" "}
          {tr("只在你点击发送后共享勾选摘要", "Only submitted summaries will be shared")}{" "}
          <button onClick={() => setIds([])}>{tr("清空", "Clear")}</button>
        </p>
      )}
      {groups.map(
        ([heading, list], i) =>
          list.length > 0 && (
            <section key={heading} className="pv-section">
              <h3>
                {i ? <Clock3 size={14} /> : <CircleDot size={14} />} {heading} · {list.length}
              </h3>
              {list.slice(0, limit).map((t) => {
                const checked = ids.includes(t.event_id);
                return (
                  <div className="pv-item" key={t.stream_id}>
                    {!demo && (
                      <input
                        type="checkbox"
                        aria-label={tr("选入主管提问", "Select for supervisor") + " · " + t.actor}
                        checked={checked}
                        disabled={!checked && pending.length >= 8}
                        onChange={() =>
                          setIds(
                            checked
                              ? ids.filter((id) => id !== t.event_id)
                              : [...pending.map((r) => r.event_id), t.event_id],
                          )
                        }
                      />
                    )}
                    <button className="pv-line" onClick={() => setShow(t)}>
                      <span className={"pv-tag pv-" + phase(t)}>
                        <i />
                        {stateText(t)}
                      </span>
                      <span className="pv-actor" title={t.stream_id}>
                        {t.actor}
                      </span>
                      <span className="pv-copy">
                        {t.wake_at && <b className="pv-wake">{wakeLine(t)}</b>}
                        {jobs.has(t.stream_id) && (
                          <b className="pv-background">{tr("后台作业运行中", "Background job running")}</b>
                        )}
                        {t.wake_at || t.reason === "idle_10m" || t.reason === "progress_unverified"
                          ? tr("上次上报 · ", "Last report · ")
                          : ""}
                        {stepText(t.progress?.current_action || t.summary)}
                        {t.progress?.goal && t.progress.goal !== t.progress.current_action && (
                          <small className="tp-goal">{t.progress.goal}</small>
                        )}
                      </span>
                      <span className="pv-time">
                        {t.completions > 0 && (
                          <small title={tr("已确认完成", "Verified tasks")}>
                            <CheckCheck size={13} />
                            {t.completions}
                          </small>
                        )}
                        {formatRelativeTimeFromIso(t.last_progress_at || t.at)}
                      </span>
                      <ChevronRight size={15} />
                    </button>
                  </div>
                );
              })}
              {list.length > limit && (
                <button className="pv-btn" onClick={() => setLimit(limit + 12)}>
                  {tr("更多进程", "Show more")}
                  <ChevronDown size={14} />
                </button>
              )}
            </section>
          ),
      )}
      {!groups.some(([, items]) => items.length > 0) && (
        <p className="pv-empty">{tr("此筛选下没有进程", "No matching sessions")}</p>
      )}
      {show && (
        <History
          thread={p.threads.find((t) => t.stream_id === show.stream_id) || show}
          demo={demo}
          close={() => setShow(undefined)}
        />
      )}
    </>
  );
}
