import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { createPortal } from "react-dom";
import {
  Activity,
  AlertTriangle,
  Box,
  CheckCircle2,
  Clock3,
  Cpu,
  Eye,
  FolderGit2,
  LoaderCircle,
  Moon,
  PauseCircle,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Shirt,
  Sparkles,
  Sun,
  UserCheck,
  Users,
  WifiOff,
  X,
} from "lucide-react";
import { ApiError, api } from "../api";
import {
  applySandboxAction,
  diffWorkspaceSnapshots,
  formatLocalDateTime,
  formatClockStamp,
  formatRelativeAge,
  formatRelativeTimeFromIso,
  formatWorkstationCardLines,
  lightBadgeText,
  workstationSpotlightProject,
  workstationStableKey,
  type DepartingGhost,
  type SandboxAction,
  type WorkspaceAlert,
} from "../cyberWorkspace";
import type {
  CyberJob,
  CyberWorkspaceSnapshot,
  CyberWorkstation,
} from "../types";
import type {
  OfficeCameraView,
  OfficeStudioLighting,
} from "./office3d/CyberOffice3D";
import { overlayTarget } from "./overlayTarget";

const CyberOffice3D = lazy(() =>
  import("./office3d/CyberOffice3D").then(m => ({ default: m.CyberOffice3D })),
);

const POLL_MS = 5000;
const MOTION_KEY = "cw-ui-motion";
const MODE_KEY = "cw-ui-mode";
const LIGHTING_KEY = "cw-ui-studio-light";
const VIEW_KEY = "cw-ui-cam-view";

function initialMotionEnabled(): boolean {
  try {
    const saved = localStorage.getItem(MOTION_KEY);
    if (saved === "off") return false;
    if (saved === "on") return true;
  } catch { /* ignore */ }
  if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
    return !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  return true;
}

function initialMode(): "live" | "demo" {
  try {
    const saved = localStorage.getItem(MODE_KEY);
    if (saved === "demo" || saved === "live") return saved;
  } catch { /* ignore */ }
  return "demo";
}

function initialLighting(): OfficeStudioLighting {
  try {
    const saved = localStorage.getItem(LIGHTING_KEY);
    if (saved === "white" || saved === "evening") return saved;
  } catch { /* ignore */ }
  return "white";
}

function initialCameraView(): OfficeCameraView {
  try {
    const saved = localStorage.getItem(VIEW_KEY);
    if (saved === "elevated" || saved === "iso") return saved;
  } catch { /* ignore */ }
  return "elevated";
}

function avatarGlyph(name: string, source: CyberWorkstation["source"]): string {
  const clean = name.trim();
  if (!clean) return "?";
  if (source === "codex") {
    const num = clean.match(/\d+/);
    return num ? `C${num[0]}` : "CX";
  }
  if (source === "antigravity") {
    const num = clean.match(/\d+/);
    return num ? `A${num[0]}` : "AG";
  }
  if (source === "claude") return "CC";
  if (source === "dot") return "DT";
  if (source === "work") return clean.toLowerCase().includes("night") ? "NA" : "WK";
  if (/[\u4e00-\u9fa5]/.test(clean)) return clean.slice(0, 2);
  return clean.slice(0, 2).toUpperCase();
}

function summaryKindLabel(kind: CyberWorkstation["summary_kind"]): string {
  if (kind === "explicit") return "显式上报";
  if (kind === "rule") return "规则映射";
  return "兜底摘要";
}

function sourceLabel(source: CyberWorkstation["source"]): string {
  switch (source) {
    case "codex": return "Codex";
    case "claude": return "Claude Code";
    case "antigravity": return "Antigravity";
    case "team": return "常驻助手";
    case "agent": return "Agent";
    case "dot": return "Dot";
    case "work": return "Work / 扩展";
    case "runner": return "后台 Runner";
  }
}

function eventActionLabel(event: string, result?: string | null): string {
  switch (event) {
    case "start": return "入座上工";
    case "activity": return "推进中";
    case "wait": return "等你确认";
    case "turn_end": return "本轮结束";
    case "interrupt": return "本轮中断";
    case "checkout": return "签退离座";
    case "task_result": return result === "completed" ? "完工签退" : `结束 (${result || "done"})`;
    default: return event;
  }
}

function LightDot({ light, explicitWait }: { light: CyberWorkstation["light"]; explicitWait?: boolean }) {
  return (
    <span
      className={`cw-light cw-light-${light} ${explicitWait ? "cw-light-wait-ping" : ""}`}
      aria-hidden="true"
    />
  );
}

/** Cute uniform-styled avatar token used in queues & inspector drawer so it matches the 3D figurines */
function UniformAvatar({
  desk,
  size = "md",
}: {
  desk: CyberWorkstation;
  size?: "sm" | "md" | "lg";
}) {
  const style = {
    "--proj-color": desk.project_color || "#7E8B97",
  } as CSSProperties;
  const isUnassigned = desk.project_key === "unassigned";
  return (
    <span
      className={`cw-avatar cw-avatar-${size} cw-avatar-light-${desk.light} ${isUnassigned ? "unassigned" : ""}`}
      style={style}
      aria-hidden="true"
    >
      <svg className="cw-avatar-mini-figure" viewBox="0 0 36 36" fill="none">
        {/* Head */}
        <circle cx="18" cy="11.5" r="5.2" fill="#f6d5be" />
        <path d="M12.8 11c.4-3.6 2.6-5.3 5.2-5.3 2.7 0 4.8 1.8 5.2 5.3-1.4-1.2-3.2-1.7-5.2-1.7s-3.8.5-5.2 1.7Z" fill="#2c3340" />
        {/* Uniform shoulders & collar */}
        <path d="M8.5 30.5c1.1-6.2 4.6-9.5 9.5-9.5s8.4 3.3 9.5 9.5H8.5Z" fill="var(--proj-color)" />
        <path d="M15.2 21.2L18 24.4l2.8-3.2" stroke="#ffffff" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="cw-avatar-tag">{isUnassigned ? "?" : avatarGlyph(desk.name, desk.source)}</span>
      <LightDot light={desk.light} explicitWait={desk.explicit_wait} />
    </span>
  );
}

function RunnerMiniBadge({ jobs }: { jobs: CyberJob[] }) {
  if (!jobs.length) return null;
  const activeCount = jobs.filter(j => j.status === "working" || j.status === "standby").length;
  const stale = jobs.some(j => j.stale_progress);
  return (
    <span
      className={`cw-runner-pill ${activeCount > 0 ? "running" : stale ? "stale" : "idle"}`}
      title={jobs.map(j => `${j.name} · ${j.reason_label}`).join(" / ")}
    >
      <Cpu size={11} />
      <span>{activeCount > 0 ? `作业 ${activeCount}` : stale ? "进度未知" : `作业 ${jobs.length}`}</span>
    </span>
  );
}

function lastTaskOutcomeBadge(
  lastTask: NonNullable<CyberWorkstation["last_task"]>,
): { label: string; tone: "completed" | "failed" | "interrupted" | "unverified" } {
  if (lastTask.verified_result) {
    if (lastTask.result === "completed") return { label: "已核验完成", tone: "completed" };
    if (lastTask.result === "failed") return { label: "已核验失败", tone: "failed" };
    if (lastTask.result === "cancelled") return { label: "已核验取消", tone: "unverified" };
    return { label: "已核验结论", tone: "completed" };
  }
  if (lastTask.outcome_kind === "interrupt") return { label: "异常中断", tone: "interrupted" };
  return { label: "已上报处理（未核验）", tone: "unverified" };
}

function QueueLane({
  title,
  subtitle,
  items,
  enteringIds,
  spotlightProject,
  selectedId,
  clientNowMs,
  onSelect,
}: {
  title: string;
  subtitle: string;
  items: CyberWorkstation[];
  enteringIds: Set<string>;
  spotlightProject: string | null;
  selectedId: string | null;
  clientNowMs: number;
  onSelect: (desk: CyberWorkstation) => void;
}) {
  return (
    <div className="cw-queue-lane">
      <div className="cw-queue-lane-head">
        <div>
          <h4>{title}</h4>
          <small>{subtitle}</small>
        </div>
        <span className="cw-queue-count">{items.length}</span>
      </div>
      <div className="cw-queue-track" role="list" aria-label={title}>
        {items.length === 0 ? (
          <div className="cw-queue-empty">暂无离线休眠记录</div>
        ) : (
          items.map(item => {
            const projKey = workstationSpotlightProject(item);
            const dimmed = Boolean(spotlightProject && projKey !== spotlightProject);
            const highlighted = Boolean(spotlightProject && projKey === spotlightProject);
            const entering = enteringIds.has(item.thread_id);
            const stableKey = workstationStableKey(item);
            const selected = selectedId === stableKey || selectedId === item.thread_id;
            const style = { "--proj-color": item.project_color } as CSSProperties;
            const relText = item.last_active_at
              ? formatRelativeTimeFromIso(item.last_active_at, clientNowMs)
              : formatRelativeAge(item.age_seconds);
            return (
              <button
                key={stableKey}
                type="button"
                role="listitem"
                className={[
                  "cw-queue-card",
                  entering ? "cw-queue-entering" : "",
                  dimmed ? "cw-dimmed" : "",
                  highlighted ? "cw-spotlight" : "",
                  selected ? "cw-selected" : "",
                  !item.registered ? "unregistered" : "",
                ].filter(Boolean).join(" ")}
                style={style}
                onClick={() => onSelect(item)}
                aria-label={`${item.name}，${item.project_name}，${lightBadgeText(item)}，${item.task_summary}`}
              >
                <UniformAvatar desk={item} size="sm" />
                <div className="cw-queue-card-body">
                  <div className="cw-queue-card-top">
                    <strong>{item.name}</strong>
                    <span className={`cw-reason-tag ${item.reason === "timeout" ? "timeout" : item.result === "completed" ? "completed" : ""}`}>
                      {lightBadgeText(item)}
                    </span>
                  </div>
                  <div className="cw-queue-card-meta">
                    <span className="cw-project-chip tiny"><i />{item.project_name}</span>
                    <small title={formatLocalDateTime(item.last_active_at)}>{relText}</small>
                  </div>
                  {item.jobs.length > 0 && <RunnerMiniBadge jobs={item.jobs} />}
                </div>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}

function DeskDetailDrawer({
  desk,
  clientNowMs,
  spotlightProject,
  onToggleSpotlight,
  onClose,
}: {
  desk: CyberWorkstation;
  clientNowMs: number;
  spotlightProject: string | null;
  onToggleSpotlight: (projectKey: string) => void;
  onClose: () => void;
}) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus?.({ preventScroll: true });
    };
  }, []);

  const spotlightKey = workstationSpotlightProject(desk);
  const isSpotlit = Boolean(spotlightKey && spotlightProject === spotlightKey);
  const style = { "--proj-color": desk.project_color } as CSSProperties;
  const cardLines = formatWorkstationCardLines(desk, clientNowMs);
  const activeTasks = desk.active_tasks || [];
  const lastTask = desk.last_task || null;
  const lastBadge = lastTask ? lastTaskOutcomeBadge(lastTask) : null;

  return createPortal(
    <div
      className="cw-drawer-backdrop"
      onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}
    >
      <aside
        className="cw-drawer pixel-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="cw-drawer-title"
        style={style}
      >
        <header className="cw-drawer-header">
          <div className="cw-drawer-identity">
            <UniformAvatar desk={desk} size="lg" />
            <div>
              <p className="eyebrow">
                {desk.group_label} · {sourceLabel(desk.source)}
                {desk.resident ? " · 常驻固定席位" : ""}
              </p>
              <h3 id="cw-drawer-title">{desk.name}</h3>
            </div>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label="关闭工位详情">
            <X size={18} />
          </button>
        </header>

        <div className="cw-drawer-badges">
          <span className={`cw-status-pill cw-pill-${desk.light}`}>
            <LightDot light={desk.light} explicitWait={desk.explicit_wait} />
            {desk.reason_label}
          </span>
          {spotlightKey ? (
            <button
              type="button"
              className={`cw-project-spotlight-btn ${isSpotlit ? "active" : ""}`}
              onClick={() => onToggleSpotlight(spotlightKey)}
            >
              <Shirt size={13} />
              <span>工服 · {desk.project_name}</span>
              <small>{isSpotlit ? "取消高亮" : "高亮同项目"}</small>
            </button>
          ) : (
            <span className="cw-resident-standby-chip">
              <Shirt size={12} />
              <span>常规工服 · 暂不计入项目协作</span>
            </span>
          )}
          {(desk.active_task_count || 0) > 1 && (
            <span className="cw-status-pill cw-pill-red">并行 {desk.active_task_count} 项任务</span>
          )}
        </div>

        <section className="cw-drawer-block">
          <div className="cw-drawer-block-head">
            <span>{desk.resident ? "当前席位视图" : "当前工作说明"}</span>
            <small>{summaryKindLabel(desk.summary_kind)}</small>
          </div>
          <p className="cw-drawer-summary">{cardLines.primary}</p>
          <p className="cw-drawer-subline" title={cardLines.timeTooltip}>{cardLines.secondary}</p>
          {desk.task_summary && desk.task_summary !== cardLines.primary && (
            <p className="cw-drawer-raw-summary">{desk.task_summary}</p>
          )}
        </section>

        {activeTasks.length > 0 && (
          <section className="cw-drawer-block">
            <div className="cw-drawer-block-head">
              <span>当前挂载任务</span>
              <small>{activeTasks.length} 项并行跟踪</small>
            </div>
            <ul className="cw-drawer-task-list">
              {activeTasks.map((task, idx) => {
                const taskTime = task.bucket === "waiting" ? (task.wait_since || task.at) : task.at;
                const taskKey = `${task.task_id || ""}:${task.stream_id || idx}`;
                return (
                  <li key={taskKey} className="cw-drawer-task-item">
                    <div className="cw-drawer-task-top">
                      <strong>
                        <LightDot light={task.light} explicitWait={task.bucket === "waiting"} />
                        <span>{task.summary}</span>
                      </strong>
                      <span className="cw-drawer-task-age" title={formatLocalDateTime(taskTime)}>
                        {formatRelativeTimeFromIso(taskTime, clientNowMs)}
                      </span>
                    </div>
                    <div className="cw-drawer-task-meta">
                      <span>{task.project_name}</span>
                      <code>{task.task_id || task.stream_id || "active"}</code>
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {desk.resident && (
          <section className="cw-drawer-block cw-drawer-last-task">
            <div className="cw-drawer-block-head">
              <span>上次任务记录（持久留存）</span>
              {lastBadge ? (
                <span className={`cw-last-badge ${lastBadge.tone}`}>{lastBadge.label}</span>
              ) : (
                <small>暂无记录</small>
              )}
            </div>
            {lastTask ? (
              <div className="cw-last-task-body">
                <p className="cw-last-task-summary">{lastTask.summary}</p>
                <div className="cw-last-task-meta">
                  <span>项目：{lastTask.project_name || "未归类"}</span>
                  <span title={formatLocalDateTime(lastTask.at)}>
                    {formatLocalDateTime(lastTask.at)} · {formatRelativeTimeFromIso(lastTask.at, clientNowMs)}
                  </span>
                </div>
                {(lastTask.task_id || lastTask.stream_id) && (
                  <small className="cw-last-task-ref">
                    {lastTask.task_id ? `task_id: ${lastTask.task_id}` : ""}
                    {lastTask.task_id && lastTask.stream_id ? " · " : ""}
                    {lastTask.stream_id ? `stream: ${lastTask.stream_id}` : ""}
                  </small>
                )}
              </div>
            ) : (
              <p className="cw-stat-empty">该常驻席位尚未记录到已收尾的历史任务。</p>
            )}
          </section>
        )}

        <dl className="cw-drawer-facts">
          {desk.resident && desk.role_id && (
            <div>
              <dt>固定角色 (role_id)</dt>
              <dd><code>{desk.role_id}</code>{desk.seat_id ? ` · ${desk.seat_id}` : ""}</dd>
            </div>
          )}
          <div>
            <dt>{desk.resident ? "活跃通道 (stream_id)" : "工位标识 (stream_id)"}</dt>
            <dd>
              <code>{desk.thread_id}</code>
              {desk.streams && desk.streams.length > 1 && (
                <span className="muted"> (+{desk.streams.length - 1} 通道)</span>
              )}
            </dd>
          </div>
          <div>
            <dt>最后活动时间 (at)</dt>
            <dd title={formatLocalDateTime(desk.last_active_at)}>
              {desk.last_active_at
                ? `${formatClockStamp(desk.last_active_at)} · ${formatRelativeTimeFromIso(desk.last_active_at, clientNowMs)}`
                : "暂无时间记录"}
            </dd>
          </div>
          <div>
            <dt>项目键 (project_key)</dt>
            <dd><code>{desk.project_key}</code></dd>
          </div>
          <div>
            <dt>事件序号 / 上报状态</dt>
            <dd>seq #{desk.seq} · {desk.event} ({desk.reported_status})</dd>
          </div>
          {desk.task_id && (
            <div>
              <dt>交付单号 (task_id)</dt>
              <dd><code>{desk.task_id}</code>{desk.result ? ` · ${desk.result}` : ""}</dd>
            </div>
          )}
          {desk.turn_id && (
            <div>
              <dt>轮次 (turn_id)</dt>
              <dd><code>{desk.turn_id}</code></dd>
            </div>
          )}
          <div>
            <dt>本地目录</dt>
            <dd>{desk.project_path ? <code>{desk.project_path}</code> : <span className="muted">未上报本地路径</span>}</dd>
          </div>
          {desk.resume_note && (
            <div className="wide">
              <dt>唤起备注</dt>
              <dd>{desk.resume_note}</dd>
            </div>
          )}
        </dl>

        {desk.jobs.length > 0 && (
          <section className="cw-drawer-block">
            <div className="cw-drawer-block-head">
              <span>关联后台作业 (Runner)</span>
              <small>{desk.jobs.length} 项 · 独立计鲜度</small>
            </div>
            <ul className="cw-drawer-jobs">
              {desk.jobs.map(job => (
                <li key={job.job_id} className={`cw-job-row cw-job-${job.light}`}>
                  <div className="cw-job-top">
                    <strong><LightDot light={job.light} />{job.name}</strong>
                    <span className={job.stale_progress ? "stale" : ""}>{job.reason_label}</span>
                  </div>
                  <p>{job.summary}</p>
                  <small title={formatLocalDateTime(job.last_active_at)}>
                    {job.job_id} · {formatClockStamp(job.last_active_at)} ({formatRelativeTimeFromIso(job.last_active_at, clientNowMs) || formatRelativeAge(job.age_seconds)})
                  </small>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </div>,
    overlayTarget(),
  );
}

export function CyberWorkspace({ active }: { active: boolean }) {
  const [mode, setMode] = useState<"live" | "demo">(initialMode);
  const [lighting, setLighting] = useState<OfficeStudioLighting>(initialLighting);
  const [cameraView, setCameraView] = useState<OfficeCameraView>(initialCameraView);
  const [motionEnabled, setMotionEnabled] = useState<boolean>(initialMotionEnabled);
  const [snapshot, setSnapshot] = useState<CyberWorkspaceSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [spotlightProject, setSpotlightProject] = useState<string | null>(null);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [nowTick, setNowTick] = useState<number>(() => Date.now());

  const [arrivedIds, setArrivedIds] = useState<Set<string>>(() => new Set());
  const [departingGhosts, setDepartingGhosts] = useState<DepartingGhost[]>([]);
  const [queueEnteredIds, setQueueEnteredIds] = useState<Set<string>>(() => new Set());
  const [completedPop, setCompletedPop] = useState<number>(0);
  const [alerts, setAlerts] = useState<WorkspaceAlert[]>([]);

  const etagRef = useRef<string | undefined>(undefined);
  const prevSnapshotRef = useRef<CyberWorkspaceSnapshot | null>(null);
  const seenArrivalIdsRef = useRef<Set<string>>(new Set());
  const serverClockDeltaRef = useRef<number>(0);
  const timersRef = useRef<number[]>([]);

  useEffect(() => {
    try { localStorage.setItem(MOTION_KEY, motionEnabled ? "on" : "off"); } catch { /* ignore */ }
  }, [motionEnabled]);
  useEffect(() => {
    try { localStorage.setItem(MODE_KEY, mode); } catch { /* ignore */ }
  }, [mode]);
  useEffect(() => {
    try { localStorage.setItem(LIGHTING_KEY, lighting); } catch { /* ignore */ }
  }, [lighting]);
  useEffect(() => {
    try { localStorage.setItem(VIEW_KEY, cameraView); } catch { /* ignore */ }
  }, [cameraView]);

  const clearAnimTimers = useCallback(() => {
    for (const id of timersRef.current) window.clearTimeout(id);
    timersRef.current = [];
  }, []);

  useEffect(() => clearAnimTimers, [clearAnimTimers]);

  const applyIncomingSnapshot = useCallback((next: CyberWorkspaceSnapshot, allowAnimate: boolean) => {
    const prev = prevSnapshotRef.current;
    if (allowAnimate && prev) {
      const diff = diffWorkspaceSnapshots(prev, next, seenArrivalIdsRef.current);
      if (diff.arrivedThreadIds.length) {
        setArrivedIds(cur => new Set([...cur, ...diff.arrivedThreadIds]));
        const t = window.setTimeout(() => {
          setArrivedIds(cur => {
            const copy = new Set(cur);
            for (const id of diff.arrivedThreadIds) copy.delete(id);
            return copy;
          });
        }, 4200);
        timersRef.current.push(t);
      }
      if (diff.departedGhosts.length) {
        setDepartingGhosts(cur => [...cur, ...diff.departedGhosts]);
        const ghostIds = new Set(diff.departedGhosts.map(g => g.thread_id));
        const t = window.setTimeout(() => {
          setDepartingGhosts(cur => cur.filter(g => !ghostIds.has(g.thread_id)));
        }, 3400);
        timersRef.current.push(t);
      }
      if (diff.queueEnteredIds.length) {
        setQueueEnteredIds(cur => new Set([...cur, ...diff.queueEnteredIds]));
        const t = window.setTimeout(() => {
          setQueueEnteredIds(cur => {
            const copy = new Set(cur);
            for (const id of diff.queueEnteredIds) copy.delete(id);
            return copy;
          });
        }, 1200);
        timersRef.current.push(t);
      }
      if (diff.completedDelta > 0) {
        setCompletedPop(diff.completedDelta);
        const t = window.setTimeout(() => setCompletedPop(0), 1800);
        timersRef.current.push(t);
      }
      if (diff.alerts.length) {
        setAlerts(cur => [...diff.alerts, ...cur].slice(0, 4));
        const ids = new Set(diff.alerts.map(a => a.id));
        const t = window.setTimeout(() => {
          setAlerts(cur => cur.filter(a => !ids.has(a.id)));
        }, 4800);
        timersRef.current.push(t);
      }
    }

    for (const desk of next.workstations) {
      if (desk.arrival_id) seenArrivalIdsRef.current.add(desk.arrival_id);
    }
    const parsedServer = Date.parse(next.server_time);
    if (Number.isFinite(parsedServer)) {
      serverClockDeltaRef.current = parsedServer - Date.now();
    }
    setNowTick(Date.now());
    prevSnapshotRef.current = next;
    setSnapshot(next);
  }, []);

  const fetchSnapshot = useCallback(async (targetMode: "live" | "demo", force = false) => {
    if (force) setRefreshing(true);
    try {
      const res = await api.cyberWorkspace(targetMode, force ? undefined : etagRef.current);
      if (res.etag) etagRef.current = res.etag;
      setError("");
      setErrorStatus(null);
      if (!res.notModified && res.data) {
        const sameMode = prevSnapshotRef.current?.sync.mode === targetMode;
        applyIncomingSnapshot(res.data, sameMode);
      }
    } catch (reason) {
      const msg = reason instanceof Error ? reason.message : "赛博工位数据加载失败";
      setError(msg);
      setErrorStatus(reason instanceof ApiError ? reason.status : null);
      if (targetMode === "live" && prevSnapshotRef.current?.sync.mode !== "live") {
        setSnapshot(null);
        prevSnapshotRef.current = null;
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [applyIncomingSnapshot]);

  const switchMode = useCallback((nextMode: "live" | "demo") => {
    if (nextMode === mode) return;
    clearAnimTimers();
    etagRef.current = undefined;
    prevSnapshotRef.current = null;
    seenArrivalIdsRef.current = new Set();
    setArrivedIds(new Set());
    setDepartingGhosts([]);
    setQueueEnteredIds(new Set());
    setAlerts([]);
    setLoading(true);
    setError("");
    setErrorStatus(null);
    setMode(nextMode);
  }, [clearAnimTimers, mode]);

  useEffect(() => {
    if (!active) return;
    void fetchSnapshot(mode, true);
    if (mode !== "live") return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void fetchSnapshot("live", false);
    }, POLL_MS);
    const onVis = () => {
      if (!document.hidden) void fetchSnapshot("live", false);
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [active, mode, fetchSnapshot]);

  useEffect(() => {
    if (!active) return;
    const tick = window.setInterval(() => setNowTick(Date.now()), 15_000);
    return () => window.clearInterval(tick);
  }, [active]);

  const clientNowMs = nowTick + serverClockDeltaRef.current;

  const runSandbox = useCallback((action: SandboxAction) => {
    if (!snapshot || mode !== "demo") return;
    const updated = applySandboxAction(snapshot, action);
    applyIncomingSnapshot(updated, true);
  }, [snapshot, mode, applyIncomingSnapshot]);

  const toggleSpotlight = useCallback((projectKey: string) => {
    setSpotlightProject(cur => (cur === projectKey ? null : projectKey));
  }, []);

  const selectedDesk = useMemo(() => {
    if (!snapshot || !selectedKey) return null;
    const all = [
      ...snapshot.workstations,
      ...snapshot.queues.codex,
      ...snapshot.queues.antigravity,
      ...snapshot.queues.claude,
      ...snapshot.queues.agent,
    ];
    return (
      all.find(w => workstationStableKey(w) === selectedKey) ||
      all.find(w => w.thread_id === selectedKey) ||
      all.find(w => w.streams?.includes(selectedKey)) ||
      null
    );
  }, [snapshot, selectedKey]);

  return (
    <main className="cw-page page-enter" data-motion={motionEnabled ? "on" : "off"}>
      {/* Header & Scene Controls */}
      <header className="cw-header">
        <div className="cw-header-title">
          <p className="eyebrow">CYBER WORKSPACE · CW/1</p>
          <div className="cw-title-row">
            <h2>赛博工位</h2>
            {mode === "demo" ? (
              <span className="cw-mode-pill demo">沙盒演练</span>
            ) : snapshot?.sync.data_delay ? (
              <span className="cw-mode-pill warn">数据延迟</span>
            ) : snapshot?.sync.degraded ? (
              <span className="cw-mode-pill warn">部分降级</span>
            ) : snapshot ? (
              <span className="cw-mode-pill live">实时同步</span>
            ) : (
              <span className="cw-mode-pill muted">待接入</span>
            )}
          </div>
        </div>

        <div className="cw-header-controls">
          <div className="cw-segmented" role="group" aria-label="数据源模式">
            <button type="button" className={mode === "live" ? "active" : ""} aria-pressed={mode === "live"} onClick={() => switchMode("live")}>
              <Radio size={14} />实时工位
            </button>
            <button type="button" className={mode === "demo" ? "active" : ""} aria-pressed={mode === "demo"} onClick={() => switchMode("demo")}>
              <Sparkles size={14} />沙盒演练
            </button>
          </div>

          <div className="cw-segmented" role="group" aria-label="办公室光影">
            <button type="button" className={lighting === "white" ? "active" : ""} aria-pressed={lighting === "white"} onClick={() => setLighting("white")} title="明亮现代白色办公室">
              <Sun size={14} />白厅
            </button>
            <button type="button" className={lighting === "evening" ? "active" : ""} aria-pressed={lighting === "evening"} onClick={() => setLighting("evening")} title="夜班暖光办公室">
              <Moon size={14} />夜灯
            </button>
          </div>

          <div className="cw-segmented" role="group" aria-label="2.5D 机位">
            <button type="button" className={cameraView === "elevated" ? "active" : ""} aria-pressed={cameraView === "elevated"} onClick={() => setCameraView("elevated")}>
              <Eye size={14} />俯视
            </button>
            <button type="button" className={cameraView === "iso" ? "active" : ""} aria-pressed={cameraView === "iso"} onClick={() => setCameraView("iso")}>
              <Box size={14} />轴测
            </button>
          </div>

          <button
            type="button"
            className={`cw-ctrl-btn ${motionEnabled ? "active" : ""}`}
            aria-pressed={motionEnabled}
            onClick={() => setMotionEnabled(v => !v)}
            title="开启或关闭走入上工、打字、挥手与离开动效"
          >
            {motionEnabled ? <Play size={14} /> : <PauseCircle size={14} />}
            <span>{motionEnabled ? "动效 开" : "动效 关"}</span>
          </button>

          <button
            type="button"
            className="cw-ctrl-btn"
            disabled={refreshing}
            onClick={() => void fetchSnapshot(mode, true)}
            title="立即刷新工位快照"
            aria-label="立即刷新工位快照"
          >
            <RefreshCw size={14} className={refreshing ? "spin" : ""} />
            <span>{snapshot?.sync.state_ok_at ? formatClockStamp(snapshot.sync.state_ok_at) : "刷新"}</span>
          </button>
        </div>
      </header>

      {/* Degraded / Delay Telemetry Banner */}
      {snapshot && mode === "live" && (snapshot.sync.data_delay || snapshot.sync.degraded) && (
        <div className="cw-telemetry-banner warn" role="status">
          <AlertTriangle size={16} />
          <div>
            <strong>{snapshot.sync.data_delay ? "观察链路数据延迟（超过 90 秒未完成状态拉取）" : "同步暂时受限"}</strong>
            <span>
              当前展示本地归档缓存快照（状态同步：{formatClockStamp(snapshot.sync.state_ok_at)} · 历史截止：{formatClockStamp(snapshot.sync.history_ok_at)}）。
            </span>
          </div>
        </div>
      )}

      {/* Sandbox Interactive Animation Bar */}
      {mode === "demo" && snapshot && (
        <section className="cw-sandbox-bar pixel-card" aria-label="动效与状态演练条">
          <div className="cw-sandbox-label">
            <Sparkles size={14} />
            <strong>动画演练台</strong>
            <small>点按查看小人走门入座、挥手待命、完工起身离场与远程 Runner 绕飞</small>
          </div>
          <div className="cw-sandbox-actions">
            <button type="button" onClick={() => runSandbox("spawn_codex")}>+ Codex 上工</button>
            <button type="button" onClick={() => runSandbox("spawn_antigravity")}>+ 反重力上工</button>
            <button type="button" onClick={() => runSandbox("spawn_claude")}>+ Claude Code 上工</button>
            <button type="button" onClick={() => runSandbox("spawn_flexible")}>+ 扩展代理</button>
            <button type="button" onClick={() => runSandbox("trigger_wait")}>挥手待命</button>
            <button type="button" onClick={() => runSandbox("complete_checkout")}>完工离座</button>
            <button type="button" onClick={() => runSandbox("simulate_timeout")}>30m 超时</button>
            <button type="button" onClick={() => runSandbox("attach_runner")}>挂载 Runner</button>
            <button
              type="button"
              className="subtle"
              onClick={() => {
                etagRef.current = undefined;
                prevSnapshotRef.current = null;
                seenArrivalIdsRef.current = new Set();
                void fetchSnapshot("demo", true);
              }}
            >
              <RotateCcw size={13} />重置
            </button>
          </div>
        </section>
      )}

      {/* Uniform Color Project Legend & Status Legend */}
      {snapshot && (
        <section className="cw-legend-bar" aria-label="工服颜色与项目图例">
          <div className="cw-project-strip">
            <span className="cw-uniform-caption"><Shirt size={13} />工服颜色 = 项目</span>
            <button
              type="button"
              className={`cw-proj-filter ${spotlightProject === null ? "active" : ""}`}
              onClick={() => setSpotlightProject(null)}
            >
              全部
            </button>
            {snapshot.stats.by_project.map(proj => (
              <button
                key={proj.project_key}
                type="button"
                className={`cw-proj-filter ${spotlightProject === proj.project_key ? "active" : ""} ${proj.unassigned ? "unassigned" : ""}`}
                style={{ "--proj-color": proj.color } as CSSProperties}
                onClick={() => toggleSpotlight(proj.project_key)}
                aria-pressed={spotlightProject === proj.project_key}
              >
                <i />
                <span>{proj.display_name}</span>
                <small>{proj.active + proj.standby}</small>
              </button>
            ))}
          </div>
          <div className="cw-status-legend">
            <span><LightDot light="red" /> 红灯 · 工作中</span>
            <span><LightDot light="blue" /> 蓝灯 · 待命/挥手</span>
            <span><LightDot light="grey" /> 灰灯 · 队列/待核实</span>
          </div>
        </section>
      )}

      {/* Loading / Live Unconfigured 503 State */}
      {!snapshot && loading && (
        <section className="cw-empty-state pixel-card">
          <LoaderCircle size={24} className="spin" />
          <p>正在拉取赛博工位快照……</p>
        </section>
      )}

      {!snapshot && !loading && error && (
        <section className="cw-empty-state pixel-card" role="alert">
          <div className="cw-empty-icon"><WifiOff size={28} /></div>
          <h3>{errorStatus === 503 ? "赛博工位实时通道尚未就绪" : "无法读取赛博工位数据"}</h3>
          <p>{error}</p>
          <p className="cw-empty-hint">
            请确认本地服务正在运行，也可切换到演示数据。
            你可以先一键进入沙盒演练，直接体验 2.5D 白色现代办公室模型和小人动画。
          </p>
          <div className="cw-empty-actions">
            <button type="button" className="primary-button" onClick={() => switchMode("demo")}>
              <Sparkles size={16} />进入沙盒演练预览 2.5D 大屏
            </button>
            <button type="button" className="secondary-button" onClick={() => void fetchSnapshot("live", true)}>
              <RefreshCw size={15} />重试实时连接
            </button>
          </div>
        </section>
      )}

      {/* Main Layout: 2.5D 3D Modeled Office + Lower Queues (Left) & Historical Stats (Right) */}
      {snapshot && (
        <div className="cw-workspace-grid">
          <div className="cw-main-stage">
            <section className="cw-office-3d-shell pixel-card" aria-label="2.5D 现代办公大屏">
              <Suspense
                fallback={
                  <div className="cw-3d-loading">
                    <LoaderCircle size={22} className="spin" />
                    <span>正在加载 2.5D 办公室场景……</span>
                  </div>
                }
              >
                <CyberOffice3D
                  snapshot={snapshot}
                  clientNowMs={clientNowMs}
                  lighting={lighting}
                  cameraView={cameraView}
                  motionEnabled={motionEnabled}
                  arrivedIds={arrivedIds}
                  departingGhosts={departingGhosts}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  onSelectDesk={d => setSelectedKey(workstationStableKey(d))}
                  onClearSpotlight={() => setSpotlightProject(null)}
                />
              </Suspense>
            </section>

            {/* Lower Section: Mutually Exclusive Horizontal Queues */}
            <section className="cw-queues-panel pixel-card" aria-label="离线与休眠队列">
              <div className="cw-queues-header">
                <div>
                  <p className="eyebrow">OFFLINE & ARCHIVE QUEUES</p>
                  <h3>休眠与签退队列</h3>
                </div>
                <small>按最近活动排序 · 固定成员保留座位</small>
              </div>
              <div className="cw-queues-stack">
                <QueueLane
                  title="Codex 队列"
                  subtitle="已签退或超时的 Codex 线程"
                  items={snapshot.queues.codex}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title="Antigravity 队列"
                  subtitle="已签退或超时的反重力线程"
                  items={snapshot.queues.antigravity}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title="Claude Code 队列"
                  subtitle="已签退或超时的 Claude Code 线程"
                  items={snapshot.queues.claude}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title="Agent 队列"
                  subtitle="独立接入的自动化工具和代理"
                  items={snapshot.queues.agent}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
              </div>
            </section>
          </div>

          {/* Right Historical Statistics & Activity Feed (No Quota Module) */}
          <aside className="cw-stats-rail" aria-label="历史统计面板">
            <section className="pixel-card cw-stats-card">
              <div className="cw-stats-head">
                <div>
                  <p className="eyebrow">HISTORY & OUTPUT</p>
                  <h3>历史统计</h3>
                </div>
                <span className="cw-retention-chip" title="本机 SQLite 事件归档">本机归档</span>
              </div>

              <div className="cw-kpi-grid">
                <div className={`cw-kpi ${completedPop > 0 ? "cw-kpi-pop" : ""}`}>
                  <span><CheckCircle2 size={14} />今日完成</span>
                  <strong>{snapshot.stats.today_completed}</strong>
                  {completedPop > 0 && <em className="cw-kpi-delta">+{completedPop}</em>}
                  <small>已确认历史结果</small>
                </div>
                <div className="cw-kpi">
                  <span><Activity size={14} />本周完成</span>
                  <strong>{snapshot.stats.week_completed}</strong>
                  <small>周一 00:00 起计</small>
                </div>
                <div className="cw-kpi">
                  <span><UserCheck size={14} />当前在岗</span>
                  <strong>{snapshot.stats.active_threads + snapshot.stats.standby_threads}</strong>
                  <small>
                    工作 {snapshot.stats.active_threads}
                    {(snapshot.stats.waiting_threads ?? 0) > 0 ? ` · 待确认 ${snapshot.stats.waiting_threads}` : ""}
                    {` · 其他待命 ${Math.max(0, snapshot.stats.standby_threads - (snapshot.stats.waiting_threads ?? 0))}`}
                  </small>
                </div>
                <div className="cw-kpi">
                  <span><Clock3 size={14} />队列归档</span>
                  <strong>{snapshot.stats.offline_threads}</strong>
                  <small>仅动态工位</small>
                </div>
              </div>

              {(snapshot.stats.resident_total ?? 0) > 0 && (
                <div className="cw-resident-kpi-strip" aria-label="常驻席位统计">
                  <span className="cw-resident-strip-title">常驻 {snapshot.stats.resident_total} 席</span>
                  <span className="cw-resident-strip-nums">
                    <em className="cw-num-red">忙碌 {snapshot.stats.resident_busy ?? 0}</em>
                    <em className="cw-num-blue">待确认 {snapshot.stats.resident_waiting ?? 0}</em>
                    <i>闲置 {Math.max(0, (snapshot.stats.resident_total ?? 0) - (snapshot.stats.resident_busy ?? 0) - (snapshot.stats.resident_waiting ?? 0))}</i>
                  </span>
                </div>
              )}

              <div className="cw-stat-section">
                <div className="cw-stat-section-head">
                  <h4><FolderGit2 size={14} />按项目分布</h4>
                  <small>点击高亮同工服成员</small>
                </div>
                <div className="cw-project-stats">
                  {snapshot.stats.by_project.length === 0 ? (
                    <p className="cw-stat-empty">暂无项目记录</p>
                  ) : (
                    snapshot.stats.by_project.map(proj => {
                      const activeTotal = proj.active + proj.standby;
                      const maxRef = Math.max(1, ...snapshot.stats.by_project.map(p => p.completed_week + p.active + p.standby));
                      const barPct = Math.round(((proj.completed_week + activeTotal) / maxRef) * 100);
                      const isActive = spotlightProject === proj.project_key;
                      return (
                        <button
                          key={proj.project_key}
                          type="button"
                          className={`cw-project-stat-row ${isActive ? "active" : ""}`}
                          style={{ "--proj-color": proj.color } as CSSProperties}
                          onClick={() => toggleSpotlight(proj.project_key)}
                        >
                          <div className="cw-project-stat-top">
                            <span className="cw-project-stat-name"><i />{proj.display_name}</span>
                            <span className="cw-project-stat-nums">
                              <em>在岗 {activeTotal}</em>
                              <b>周完 {proj.completed_week}</b>
                            </span>
                          </div>
                          <div className="cw-stat-bar"><i style={{ width: `${Math.max(6, barPct)}%` }} /></div>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              <div className="cw-stat-section">
                <div className="cw-stat-section-head">
                  <h4><Users size={14} />按组参与与产出</h4>
                  <small>忙碌与完成分开统计</small>
                </div>
                <div className="cw-group-table">
                  <div className="cw-group-row head">
                    <span>分组</span>
                    <span>参与 (红/蓝)</span>
                    <span>产出 (今/周)</span>
                  </div>
                  {snapshot.stats.by_group.map(grp => (
                    <div key={grp.group} className="cw-group-row">
                      <strong>{grp.label}</strong>
                      <span>
                        <em className="cw-num-red">{grp.active}</em> / <em className="cw-num-blue">{grp.standby}</em>
                      </span>
                      <span>
                        <b>{grp.completed_today}</b> / {grp.completed_week}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            <section className="pixel-card cw-events-card">
              <div className="cw-stat-section-head">
                <h4><Activity size={14} />工位动态流</h4>
                <small>点击查看详情</small>
              </div>
              <ul className="cw-event-feed">
                {snapshot.recent_events.length === 0 ? (
                  <li className="cw-stat-empty">暂无最近变更事件</li>
                ) : (
                  snapshot.recent_events.slice(0, 8).map(ev => (
                    <li key={ev.event_id}>
                      <button
                        type="button"
                        className="cw-event-item"
                        style={{ "--proj-color": ev.project_color } as CSSProperties}
                        onClick={() => setSelectedKey(ev.thread_id)}
                      >
                        <div className="cw-event-item-top">
                          <span><i /><b>{ev.actor}</b> · {eventActionLabel(ev.event, ev.result)}</span>
                          <small>{formatClockStamp(ev.at)}</small>
                        </div>
                        <p>{ev.summary}</p>
                      </button>
                    </li>
                  ))
                )}
              </ul>

              <div className="cw-sync-foot">
                <div>
                  <span>状态同步</span>
                  <b>{formatClockStamp(snapshot.sync.state_ok_at)}</b>
                </div>
                <div>
                  <span>历史截止</span>
                  <b>{formatClockStamp(snapshot.sync.history_ok_at)}</b>
                </div>
                {snapshot.sync.issues.length > 0 && (
                  <div className="cw-sync-issues">
                    <ShieldAlert size={13} />
                    <span>隔离异常 {snapshot.sync.issues.length} 条</span>
                  </div>
                )}
              </div>
            </section>
          </aside>
        </div>
      )}

      {/* Ephemeral Alert Stack */}
      {alerts.length > 0 && (
        <div className="cw-alert-stack" role="status" aria-live="polite">
          {alerts.map(alert => (
            <div
              key={alert.id}
              className={`cw-alert-toast cw-alert-${alert.kind}`}
              style={{ "--proj-color": alert.project_color } as CSSProperties}
            >
              <span className="cw-alert-dot" aria-hidden="true" />
              <div className="cw-alert-copy">
                <strong>{alert.message}</strong>
                <small>{formatClockStamp(alert.at)}</small>
              </div>
              <button
                type="button"
                aria-label="关闭提醒"
                onClick={() => setAlerts(cur => cur.filter(a => a.id !== alert.id))}
              >
                <X size={13} />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Detail Inspector Drawer */}
      {selectedDesk && (
        <DeskDetailDrawer
          desk={selectedDesk}
          clientNowMs={clientNowMs}
          spotlightProject={spotlightProject}
          onToggleSpotlight={toggleSpotlight}
          onClose={() => setSelectedKey(null)}
        />
      )}
    </main>
  );
}
