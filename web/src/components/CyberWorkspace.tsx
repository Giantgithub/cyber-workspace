import {TurnProgress,ParkSeat} from "./TurnProgress";
import {EvidenceFacts} from "./EvidenceFacts";
import {runtimeLabel} from "../presence";
import { ProjectSpace } from "./ProjectSpace";
import { Supervisor } from "./Supervisor";
import { SupervisorAlerts } from "./SupervisorAlerts";
import { demoProjects, getData, type Project, type Process } from "../projects";
import { english, tr, localizeSnapshot } from "../locale";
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
  Languages,
  LayoutGrid,
  PanelsTopLeft,
  LoaderCircle,
  MessageCircle,
  Moon,
  PauseCircle,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  Settings,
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
  if (source === "work") return "WK";
  if (/[\u4e00-\u9fa5]/.test(clean)) return clean.slice(0, 2);
  return clean.slice(0, 2).toUpperCase();
}

function summaryKindLabel(kind: CyberWorkstation["summary_kind"]): string {
  if (kind === "explicit") return tr("显式上报", "Reported");
  if (kind === "rule") return tr("规则映射", "Rule-based");
  return tr("兜底摘要", "Default");
}

function sourceLabel(source: CyberWorkstation["source"]): string {
  switch (source) {
    case "codex": return "Codex";
    case "claude": return "Claude Code";
    case "antigravity": return "Antigravity";
    case "team": return tr("常驻助手", "Resident assistant");
    case "agent": return "Agent";
    case "work": return tr("Work / 扩展", "Extension");
    case "runner": return tr("后台作业", "Background job");
  }
}

function eventActionLabel(event: string, result?: string | null): string {
  switch (event) {
    case "start": return tr("入座上工", "Started");
    case "activity": return tr("推进中", "Working");
    case "wait": return tr("等你确认", "Needs your input");
    case "turn_end": return tr("本轮结束", "Turn ended");
    case "interrupt": return tr("本轮中断", "Interrupted");
    case "checkout": return tr("签退离座", "Signed out");
    case "task_result": return result === "completed" ? tr("完工签退", "Completed") : (english ? `Ended (${result ?? "done"})` : `结束 (${result || "done"})`);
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
  const activeCount = jobs.filter(j => j.status === "working").length;
  const stale = jobs.some(j => j.stale_progress);
  return (
    <span
      className={`cw-runner-pill ${activeCount > 0 ? "running" : stale ? "stale" : "idle"}`}
      title={jobs.map(j => `${j.name} · ${j.reason_label}`).join(" / ")}
    >
      <Cpu size={11} />
      <span>{activeCount > 0 ? (english ? `Jobs ${activeCount}` : `作业 ${activeCount}`) : stale ? tr("进度未知", "Unknown progress") : (english ? `Jobs ${jobs.length}` : `作业 ${jobs.length}`)}</span>
    </span>
  );
}

function lastTaskOutcomeBadge(
  lastTask: NonNullable<CyberWorkstation["last_task"]>,
): { label: string; tone: "completed" | "failed" | "interrupted" | "unverified" } {
  if (lastTask.verified_result) {
    if (lastTask.result === "completed") return { label: tr("已核验完成", "Completed · verified"), tone: "completed" };
    if (lastTask.result === "failed") return { label: tr("已核验失败", "Failed · verified"), tone: "failed" };
    if (lastTask.result === "cancelled") return { label: tr("已核验取消", "Cancelled · verified"), tone: "unverified" };
    return { label: tr("已核验结论", "Verified outcome"), tone: "completed" };
  }
  if (lastTask.outcome_kind === "interrupt") return { label: tr("异常中断", "Interrupted"), tone: "interrupted" };
  return { label: tr("已上报处理（未核验）", "Reported · unverified"), tone: "unverified" };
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
          <div className="cw-queue-empty">{tr("暂无离线休眠记录", "No inactive sessions")}</div>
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
  demo,
  refresh,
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
  demo: boolean;
  refresh: () => void;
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
              <p className="cw-source">
                {desk.group_label} · {sourceLabel(desk.source)}
                {desk.resident ? tr(" · 常驻固定席位", " · Resident") : ""}
              </p>
              <h3 id="cw-drawer-title">{desk.name}</h3>
            </div>
          </div>
          <button type="button" className="icon-button" onClick={onClose} aria-label={tr("关闭工位详情", "Close details")}>
            <X size={18} />
          </button>
        </header>

        <div className="cw-drawer-badges">
          <span className={`cw-status-pill cw-pill-${desk.light}`}>
            <LightDot light={desk.light} explicitWait={desk.explicit_wait} />
            {runtimeLabel(desk.reason)||desk.reason_label}
          </span>
          {spotlightKey ? (
            <button
              type="button"
              className={`cw-project-spotlight-btn ${isSpotlit ? "active" : ""}`}
              onClick={() => onToggleSpotlight(spotlightKey)}
            >
              <Shirt size={13} />
              <span>{tr("工服 ·", "Project ·")} {desk.project_name}</span>
              <small>{isSpotlit ? tr("取消高亮", "Clear highlight") : tr("高亮同项目", "Highlight project")}</small>
            </button>
          ) : (
            <span className="cw-resident-standby-chip">
              <Shirt size={12} />
              <span>{tr("常规工服 · 暂不计入项目协作", "Unassigned · excluded from project totals")}</span>
            </span>
          )}
          {(desk.active_task_count || 0) > 1 && (
            <span className="cw-status-pill cw-pill-red">{tr("并行", "Active")} {desk.active_task_count} {tr("项任务", "tasks")}</span>
          )}
        </div>

        <section className="cw-drawer-block">
          <div className="cw-drawer-block-head">
            <span>{desk.resident ? tr("当前席位视图", "Current seat") : tr("当前工作说明", "Current activity")}</span>
            <small>{summaryKindLabel(desk.summary_kind)}</small>
          </div>
          <p className="cw-drawer-summary">{(!desk.resident && (desk.wake_at || ["idle_10m","progress_unverified"].includes(desk.reason))) ? tr("上次上报 · ","Last report · "):""}{cardLines.primary}</p>
          {desk.has_active_job && <p className="cw-job-live"><Cpu size={14}/>{tr("后台作业运行中","Background job running")}</p>}
          <EvidenceFacts data={desk} now={clientNowMs}/>
          {!desk.wake_at && <p className="cw-drawer-subline" title={cardLines.timeTooltip}>{cardLines.secondary}</p>}
          {!desk.progress && desk.task_summary && desk.task_summary !== cardLines.primary && (
            <p className="cw-drawer-raw-summary">{desk.task_summary}</p>
          )}
        </section>

        {!demo && <TurnProgress data={desk.progress} project={desk.project_key} stream={desk.thread_id}/>}
        {!demo && desk.can_park && <ParkSeat key={desk.event_id} stream={desk.thread_id} eid={desk.event_id} refresh={refresh}/>}
        {activeTasks.length > 0 && (
          <section className="cw-drawer-block">
            <div className="cw-drawer-block-head">
              <span>{tr("当前挂载任务", "Active tasks")}</span>
              <small>{activeTasks.length} {tr("项并行跟踪", "in progress")}</small>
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
              <span>{tr("上次任务记录（持久留存）", "Last recorded task")}</span>
              {lastBadge ? (
                <span className={`cw-last-badge ${lastBadge.tone}`}>{lastBadge.label}</span>
              ) : (
                <small>{tr("暂无记录", "No records")}</small>
              )}
            </div>
            {lastTask ? (
              <div className="cw-last-task-body">
                <p className="cw-last-task-summary">{lastTask.summary}</p>
                <div className="cw-last-task-meta">
                  <span>{tr("项目：", "Project: ")}{lastTask.project_name || tr("未归类", "Unassigned")}</span>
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
              <p className="cw-stat-empty">{tr("该常驻席位尚未记录到已收尾的历史任务。", "No previous task for this seat.")}</p>
            )}
          </section>
        )}

        <dl className="cw-drawer-facts">
          {desk.resident && desk.role_id && (
            <div>
              <dt>{tr("固定角色", "Role")}</dt>
              <dd><code>{desk.role_id}</code>{desk.seat_id ? ` · ${desk.seat_id}` : ""}</dd>
            </div>
          )}
          <div>
            <dt>{desk.resident ? tr("活跃通道", "Active stream") : tr("工位标识", "Stream ID")}</dt>
            <dd>
              <code>{desk.thread_id}</code>
              {desk.streams && desk.streams.length > 1 && (
                <span className="muted"> (+{desk.streams.length - 1} {tr("通道)", "streams)")}</span>
              )}
            </dd>
          </div>
          <div>
            <dt>{tr("最后活动时间", "Last activity")}</dt>
            <dd title={formatLocalDateTime(desk.last_active_at)}>
              {desk.last_active_at
                ? `${formatClockStamp(desk.last_active_at)} · ${formatRelativeTimeFromIso(desk.last_active_at, clientNowMs)}`
                : tr("暂无时间记录", "No timestamp")}
            </dd>
          </div>
          <div>
            <dt>{tr("项目键", "Project key")}</dt>
            <dd><code>{desk.project_key}</code></dd>
          </div>
          <div>
            <dt>{tr("事件序号 / 上报状态", "Sequence / status")}</dt>
            <dd>seq #{desk.seq} · {desk.event} ({desk.reported_status})</dd>
          </div>
          {desk.task_id && (
            <div>
              <dt>{tr("交付单号", "Task ID")}</dt>
              <dd><code>{desk.task_id}</code>{desk.result ? ` · ${desk.result}` : ""}</dd>
            </div>
          )}
          {desk.turn_id && (
            <div>
              <dt>{tr("轮次", "Turn")}</dt>
              <dd><code>{desk.turn_id}</code></dd>
            </div>
          )}
          <div>
            <dt>{tr("本地目录", "Local folder")}</dt>
            <dd>{desk.project_path ? <code>{desk.project_path}</code> : <span className="muted">{tr("未上报本地路径", "No path reported")}</span>}</dd>
          </div>
          {desk.resume_note && (
            <div className="wide">
              <dt>{tr("唤起备注", "Resume note")}</dt>
              <dd>{desk.resume_note}</dd>
            </div>
          )}
        </dl>

        {desk.jobs.length > 0 && (
          <section className="cw-drawer-block">
            <div className="cw-drawer-block-head">
              <span>{tr("关联后台作业", "Background jobs")}</span>
              <small>{desk.jobs.length} {tr("项 · 独立计鲜度", "jobs · tracked separately")}</small>
            </div>
            <ul className="cw-drawer-jobs">
              {desk.jobs.map(job => (
                <li key={job.job_id} className={`cw-job-row cw-job-${job.light}`}>
                  <div className="cw-job-top">
                    <strong><LightDot light={job.light} />{job.name}</strong>
                    <span className={job.stale_progress ? "stale" : ""}>{runtimeLabel(job.reason)||job.reason_label}</span>
                  </div>
                  <p>{job.summary}</p>
                  <EvidenceFacts data={job} now={clientNowMs}/>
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

export function CyberWorkspace({ active, onLanguage }: { active: boolean; onLanguage?: (language: string) => void }) {
  const [mode, setMode] = useState<"live" | "demo">(initialMode);
  const [view,setView]=useState<"office"|"projects">(()=>{
    try{return localStorage.getItem("cw-view")==="projects"?"projects":"office"}catch{return "office"}
  });
  const [projectKey,setProjectKey]=useState<string>();
  const [liveProjects,setLiveProjects]=useState<Project[]>([]);
  const [projectError,setProjectError]=useState(false);
  const [boardLoaded,setBoardLoaded]=useState(false);
  const [fetchBoard,setFetchBoard]=useState(0);
  const [projectReset,resetProjects]=useState(0);
  const [supervisor,setSupervisor]=useState<{project?:Project;threads:Process[]}>();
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

  const modeRef=useRef(mode);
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
      if (modeRef.current!==targetMode) return;
      if (res.etag) etagRef.current = res.etag;
      setError("");
      setErrorStatus(null);
      if (!res.notModified && res.data) {
        const sameMode = prevSnapshotRef.current?.sync.mode === targetMode;
        applyIncomingSnapshot(localizeSnapshot(res.data, targetMode === "demo"), sameMode);
      }
    } catch (reason) {
      if (modeRef.current!==targetMode) return;
      const msg = reason instanceof Error ? reason.message : tr("赛博工位数据加载失败", "Unable to load the workspace");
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
    setSelectedKey(null);
    setSupervisor(undefined);
    setProjectKey(undefined);
    setSnapshot(null);
    setProjectError(false);
    setBoardLoaded(false);
    setLiveProjects([]);
    modeRef.current=nextMode;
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

  const projectView=view==="projects";
  const boardVisible=projectView||!!supervisor;
  useEffect(()=>{
    if(!active||mode!=="live"||!boardVisible)return;
    const ac=new AbortController();
    let busy=false;
    async function load(){
      if(busy||document.hidden)return;
      busy=true;
      try{
        const result=await getData<{projects:Project[]}>("/projects",ac.signal);
        if(!ac.signal.aborted){setLiveProjects(result.projects);setBoardLoaded(true);setProjectError(false)}
      }catch{if(!ac.signal.aborted)setProjectError(true)}
      finally{busy=false}
    }
    void load();
    const timer=window.setInterval(load,POLL_MS);
    document.addEventListener("visibilitychange",load);
    return ()=>{ac.abort();window.clearInterval(timer);document.removeEventListener("visibilitychange",load)};
  },[active,mode,boardVisible,fetchBoard]);
  const projectList=useMemo(()=>mode==="live"?liveProjects:
    snapshot?.sync.mode==="demo"?demoProjects(snapshot):[],[snapshot,mode,liveProjects]);
  const selectedProject=projectList.find(p=>p.project_key===projectKey)||projectList[0];
  useEffect(()=>{
    try{localStorage.setItem("cw-view",view)}catch{/* optional */}
    setSelectedKey(null);
  },[view]);
  useEffect(()=>{
    if(!projectView||!projectList.length)return;
    const storageKey="cw-project-"+mode;
    try{
      const last=localStorage.getItem(storageKey);
      if(!projectKey&&projectList.some(p=>p.project_key===last))setProjectKey(last!);
      else if(selectedProject)localStorage.setItem(storageKey,selectedProject.project_key);
    }catch{/* optional */}
  },[projectList,mode,projectKey,projectView,selectedProject]);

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
          <div className="cw-title-row">
            <h2>{tr("赛博工位", "Cyber Workspace")}</h2>
            {mode === "demo" ? (
              <span className="cw-mode-pill demo">{tr("沙盒演练", "Demo")}</span>
            ) : snapshot?.sync.data_delay ? (
              <span className="cw-mode-pill warn">{tr("数据延迟", "Delayed")}</span>
            ) : snapshot?.sync.degraded ? (
              <span className="cw-mode-pill warn">{tr("部分降级", "Limited")}</span>
            ) : snapshot ? (
              <span className="cw-mode-pill live">{tr("实时同步", "Live")}</span>
            ) : (
              <span className="cw-mode-pill muted">{tr("待接入", "Not connected")}</span>
            )}
          </div>
        </div>

        <nav className="pv-nav cw-segmented" aria-label={tr("视图","Views")}>
          <button className={!projectView?"active":""} aria-pressed={!projectView} onClick={()=>setView("office")}><LayoutGrid size={15}/>{tr("实时工位","Office")}</button>
          <button className={projectView?"active":""} aria-pressed={projectView} onClick={()=>setView("projects")}><PanelsTopLeft size={15}/>{tr("项目空间","Projects")}</button>
        </nav>
        <div className="pv-tools">
          <button className="cw-ctrl-btn pv-super-button" onClick={()=>setSupervisor({project:selectedProject,threads:[]})}>
            <Users size={16}/>{tr("主管","Supervisor")}
          </button>
          <a className="cw-ctrl-btn cw-messages" aria-label={tr("工位消息","Messages")} href="/channel.html">
            <MessageCircle size={15} />{tr("工位消息", "Messages")}
          </a>
          <a className="cw-ctrl-btn pv-settings" href="/settings.html" title={tr("连接设置","Settings")} aria-label={tr("连接设置","Settings")}><Settings size={16}/><span>{tr("设置","Settings")}</span></a>
        <label className="cw-language">
          <Languages size={17} aria-hidden="true" />
          <select aria-label={tr("语言", "Language")} value={english ? "en" : "zh"}
            onChange={event => onLanguage?.(event.currentTarget.value)}>
            <option value="zh">中文</option>
            <option value="en">English</option>
          </select>
        </label>
        </div>
      </header>
      <div className="pv-toolbar">
          <div className="cw-segmented" role="group" aria-label={tr("数据源模式", "Data source")}>
            <button type="button" className={mode === "live" ? "active" : ""} aria-pressed={mode === "live"} onClick={() => switchMode("live")}>
              <Radio size={14} />{tr("实时数据", "Live")}
            </button>
            <button type="button" className={mode === "demo" ? "active" : ""} aria-pressed={mode === "demo"} onClick={() => switchMode("demo")}>
              <Sparkles size={14} />{tr("沙盒演练", "Demo")}
            </button>
          </div>

        <div className="cw-header-controls">
          {!projectView&&<>
          <div className="cw-segmented" role="group" aria-label={tr("办公室光影", "Lighting")}>
            <button type="button" className={lighting === "white" ? "active" : ""} aria-pressed={lighting === "white"} onClick={() => setLighting("white")} title={tr("明亮现代白色办公室", "Bright white studio")}>
              <Sun size={14} />{tr("白厅", "Day")}
            </button>
            <button type="button" className={lighting === "evening" ? "active" : ""} aria-pressed={lighting === "evening"} onClick={() => setLighting("evening")} title={tr("夜班暖光办公室", "Warm evening lights")}>
              <Moon size={14} />{tr("夜灯", "Night")}
            </button>
          </div>

          <div className="cw-segmented" role="group" aria-label={tr("2.5D 机位", "Camera")}>
            <button type="button" className={cameraView === "elevated" ? "active" : ""} aria-pressed={cameraView === "elevated"} onClick={() => setCameraView("elevated")}>
              <Eye size={14} />{tr("俯视", "Top view")}
            </button>
            <button type="button" className={cameraView === "iso" ? "active" : ""} aria-pressed={cameraView === "iso"} onClick={() => setCameraView("iso")}>
              <Box size={14} />{tr("轴测", "Isometric")}
            </button>
          </div>

          <button
            type="button"
            className={`cw-ctrl-btn ${motionEnabled ? "active" : ""}`}
            aria-pressed={motionEnabled}
            onClick={() => setMotionEnabled(v => !v)}
            title={tr("开启或关闭走入上工、打字、挥手与离开动效", "Toggle character movement")}
          >
            {motionEnabled ? <Play size={14} /> : <PauseCircle size={14} />}
            <span>{motionEnabled ? tr("动效 开", "Motion on") : tr("动效 关", "Motion off")}</span>
          </button>

          </>}
          <button
            type="button"
            className="cw-ctrl-btn"
            disabled={refreshing}
            onClick={() => {void fetchSnapshot(mode,true);setFetchBoard(v=>v+1)}}
            title={tr("立即刷新工位快照", "Refresh workspace")}
            aria-label={tr("立即刷新工位快照", "Refresh workspace")}
          >
            <RefreshCw size={14} className={refreshing ? "spin" : ""} />
            <span>{snapshot?.sync.state_ok_at ? formatClockStamp(snapshot.sync.state_ok_at) : tr("刷新", "Refresh")}</span>
          </button>
        </div>
      </div>
      {mode==="live" && active && <SupervisorAlerts openProject={key=>{ resetProjects(n=>n+1); setProjectKey(key); setView("projects"); setFetchBoard(n=>n+1); }} />}
      {supervisor&&<Supervisor context={supervisor} demo={mode==="demo"} projects={projectList} close={()=>setSupervisor(undefined)}
        openProjects={()=>{setSupervisor(undefined);switchMode("live");setView("projects")}}/>}
      {projectView ? <ProjectSpace key={mode+projectReset} projects={projectList} selected={selectedProject}
        onSelect={setProjectKey} demo={mode==="demo"} error={projectError||!!error} loading={mode==="demo"?loading:!boardLoaded}
        onAsk={(project,threads)=>setSupervisor({project,threads})}/> : <>


      {/* Degraded / Delay Telemetry Banner */}
      {snapshot && mode === "live" && (snapshot.sync.data_delay || snapshot.sync.degraded) && (
        <div className="cw-telemetry-banner warn" role="status">
          <AlertTriangle size={16} />
          <div>
            <strong>{snapshot.sync.data_delay ? tr("观察链路数据延迟（超过 90 秒未完成状态拉取）", "No update for over 90 seconds") : tr("同步暂时受限", "Sync limited")}</strong>
            <span>
              {tr("当前展示本地归档缓存快照（状态同步：", "Showing cached data (status: ")}{formatClockStamp(snapshot.sync.state_ok_at)} {tr("· 历史截止：", "· history: ")}{formatClockStamp(snapshot.sync.history_ok_at)}）。
            </span>
          </div>
        </div>
      )}

      {/* Sandbox Interactive Animation Bar */}
      {mode === "demo" && snapshot && (
        <section className="cw-sandbox-bar pixel-card" aria-label={tr("动效与状态演练条", "Demo controls")}>
          <div className="cw-sandbox-label">
            <Sparkles size={14} />
            <strong>{tr("演练台", "Demo controls")}</strong>
            <small>{tr("仅使用模拟数据", "Simulated data")}</small>
          </div>
          <div className="cw-sandbox-actions">
            <button type="button" onClick={() => runSandbox("spawn_codex")}>{tr("+ Codex 上工", "+ Codex")}</button>
            <button type="button" onClick={() => runSandbox("spawn_antigravity")}>{tr("+ 反重力上工", "+ Antigravity")}</button>
            <button type="button" onClick={() => runSandbox("spawn_claude")}>{tr("+ Claude Code 上工", "+ Claude Code")}</button>
            <button type="button" onClick={() => runSandbox("spawn_flexible")}>{tr("+ 扩展代理", "+ Agent")}</button>
            <button type="button" onClick={() => runSandbox("trigger_wait")}>{tr("挥手待命", "Request input")}</button>
            <button type="button" onClick={() => runSandbox("complete_checkout")}>{tr("完工离座", "Finish")}</button>
            <select aria-label={tr("长任务演练","Long task demo")} value="" onChange={e=>runSandbox(e.currentTarget.value as SandboxAction)}>
              <option value="" disabled>{tr("长任务演练","Long task demo")}</option>
              <option value="simulate_running">{tr("持续运行一小时","Running for an hour")}</option>
              <option value="schedule_sleep">{tr("计划休眠 30 分钟","Rest for 30 minutes")}</option>
              <option value="wake_late">{tr("唤醒逾期","Wake overdue")}</option>
              <option value="resume_turn">{tr("确认恢复","Confirm wake")}</option>
              <option value="simulate_timeout">{tr("失去运行信号","Observation lost")}</option>
            </select>
            <button type="button" onClick={() => runSandbox("attach_runner")}>{tr("挂载作业", "Add job")}</button>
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
              <RotateCcw size={13} />{tr("重置", "Reset")}
            </button>
          </div>
        </section>
      )}

      {/* Uniform Color Project Legend & Status Legend */}
      {snapshot && (
        <section className="cw-legend-bar" aria-label={tr("工服颜色与项目图例", "Projects and team colors")}>
          <div className="cw-project-strip">
            <span className="cw-uniform-caption"><Shirt size={13} />{tr("项目", "Projects")}</span>
            <button
              type="button"
              className={`cw-proj-filter ${spotlightProject === null ? "active" : ""}`}
              onClick={() => setSpotlightProject(null)}
            >
              {tr("全部", "All")}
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
            <span><LightDot light="red" /> {tr("工作中", "Working")}</span>
            <span><LightDot light="blue" /> {tr("等待与静默", "Waiting or quiet")}</span>
            <span><i className="cw-sleep-key"/>{tr("计划休眠","Sleeping")}</span>
            <span><LightDot light="grey" /> {tr("队列或待核实", "Inactive or unverified")}</span>
          </div>
        </section>
      )}

      {/* Loading / Live Unconfigured 503 State */}
      {!snapshot && loading && (
        <section className="cw-empty-state pixel-card">
          <LoaderCircle size={24} className="spin" />
          <p>{tr("正在拉取赛博工位快照……", "Loading workspace…")}</p>
        </section>
      )}

      {!snapshot && !loading && error && (
        <section className="cw-empty-state pixel-card" role="alert">
          <div className="cw-empty-icon"><WifiOff size={28} /></div>
          <h3>{errorStatus === 503 ? tr("赛博工位实时通道尚未就绪", "Live data is unavailable") : tr("无法读取赛博工位数据", "Cannot load workspace")}</h3>
          <p>{error}</p>
          <p className="cw-empty-hint">
            {tr("请确认本地服务正在运行，也可切换到演示数据。\n            你可以先一键进入沙盒演练，直接体验 2.5D 白色现代办公室模型和小人动画。", "Check the local service or open the interactive demo.")}
          </p>
          <div className="cw-empty-actions">
            <button type="button" className="primary-button" onClick={() => switchMode("demo")}>
              <Sparkles size={16} />{tr("进入沙盒演练预览 2.5D 大屏", "Open interactive demo")}
            </button>
            <button type="button" className="secondary-button" onClick={() => void fetchSnapshot("live", true)}>
              <RefreshCw size={15} />{tr("重试实时连接", "Retry connection")}
            </button>
          </div>
        </section>
      )}

      {/* Main Layout: 2.5D 3D Modeled Office + Lower Queues (Left) & Historical Stats (Right) */}
      {snapshot && (
        <div className="cw-workspace-grid">
          <div className="cw-main-stage">
            <section className="cw-office-3d-shell pixel-card" aria-label={tr("2.5D 现代办公大屏", "3D office")}>
              <Suspense
                fallback={
                  <div className="cw-3d-loading">
                    <LoaderCircle size={22} className="spin" />
                    <span>{tr("正在加载 2.5D 办公室场景……", "Loading office…")}</span>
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
            <section className="cw-queues-panel pixel-card" aria-label={tr("离线与休眠队列", "Inactive sessions")}>
              <div className="cw-queues-header">
                <div>
                  <h3>{tr("结束与签退队列", "Inactive sessions")}</h3>
                </div>
                <small>{tr("按最近活动排序 · 固定成员保留座位", "Recent first · resident seats stay in place")}</small>
              </div>
              <div className="cw-queues-stack">
                <QueueLane
                  title={tr("Codex 队列", "Codex queue")}
                  subtitle={tr("已结束或签退的 Codex 线程", "Ended or signed out")}
                  items={snapshot.queues.codex}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title={tr("Antigravity 队列", "Antigravity queue")}
                  subtitle={tr("已结束或签退的反重力线程", "Ended or signed out")}
                  items={snapshot.queues.antigravity}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title={tr("Claude Code 队列", "Claude Code queue")}
                  subtitle={tr("已结束或签退的 Claude Code 线程", "Ended or signed out")}
                  items={snapshot.queues.claude}
                  enteringIds={queueEnteredIds}
                  spotlightProject={spotlightProject}
                  selectedId={selectedKey}
                  clientNowMs={clientNowMs}
                  onSelect={d => setSelectedKey(workstationStableKey(d))}
                />
                <QueueLane
                  title={tr("Agent 队列", "Agent queue")}
                  subtitle={tr("独立接入的自动化工具和代理", "Other agents and automation")}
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
          <aside className="cw-stats-rail" aria-label={tr("历史统计面板", "Activity and history")}>
            <section className="pixel-card cw-stats-card">
              <div className="cw-stats-head">
                <div>
                  <h3>{tr("历史统计", "Overview")}</h3>
                </div>
                <span className="cw-retention-chip" title={tr("本机 SQLite 事件归档", "Local SQLite archive")}>{tr("本机归档", "Local")}</span>
              </div>

              <div className="cw-kpi-grid">
                <div className={`cw-kpi ${completedPop > 0 ? "cw-kpi-pop" : ""}`}>
                  <span><CheckCircle2 size={14} />{tr("今日完成", "Done today")}</span>
                  <strong>{snapshot.stats.today_completed}</strong>
                  {completedPop > 0 && <em className="cw-kpi-delta">+{completedPop}</em>}
                  <small>{tr("已确认历史结果", "Verified results")}</small>
                </div>
                <div className="cw-kpi">
                  <span><Activity size={14} />{tr("本周完成", "This week")}</span>
                  <strong>{snapshot.stats.week_completed}</strong>
                  <small>{tr("周一 00:00 起计", "Since Monday")}</small>
                </div>
                <div className="cw-kpi">
                  <span><UserCheck size={14} />{tr("当前在岗", "On duty")}</span>
                  <strong>{snapshot.stats.active_threads + snapshot.stats.standby_threads}</strong>
                  <small>
                    {tr("工作", "Active")} {snapshot.stats.active_threads}
                    {(snapshot.stats.waiting_threads ?? 0) > 0 ? (english ? ` · Waiting ${snapshot.stats.waiting_threads}` : ` · 待确认 ${snapshot.stats.waiting_threads}`) : ""}
                    {(snapshot.stats.sleeping_threads ?? 0)>0 && ` · ${tr("休眠","Resting")} ${snapshot.stats.sleeping_threads}`}
                    {(snapshot.stats.unverified_threads ?? 0)>0 && ` · ${tr("待核实","Unverified")} ${snapshot.stats.unverified_threads}`}
                    {snapshot.workstations.some(w=>w.reason==="idle_10m") && ` · ${tr("静默","Quiet")} ${snapshot.workstations.filter(w=>w.reason==="idle_10m").length}`}
                    {snapshot.workstations.some(w=>w.reason==="turn_end") && ` · ${tr("待命","Standby")} ${snapshot.workstations.filter(w=>w.reason==="turn_end").length}`}
                  </small>
                </div>
                <div className="cw-kpi">
                  <span><Clock3 size={14} />{tr("队列归档", "Archived")}</span>
                  <strong>{snapshot.stats.offline_threads}</strong>
                  <small>{tr("仅动态工位", "Dynamic seats only")}</small>
                </div>
              </div>

              {(snapshot.stats.resident_total ?? 0) > 0 && (
                <div className="cw-resident-kpi-strip" aria-label={tr("常驻席位统计", "Residents")}>
                  <span className="cw-resident-strip-title">{tr("常驻", "Resident")} {snapshot.stats.resident_total} {tr("席", "seats")}</span>
                  <span className="cw-resident-strip-nums">
                    <em className="cw-num-red">{tr("忙碌", "Busy")} {snapshot.stats.resident_busy ?? 0}</em>
                    <em className="cw-num-blue">{tr("待确认", "Waiting")} {snapshot.stats.resident_waiting ?? 0}</em>
                    <i>{tr("闲置", "Idle")} {Math.max(0, (snapshot.stats.resident_total ?? 0) - (snapshot.stats.resident_busy ?? 0) - (snapshot.stats.resident_waiting ?? 0))}</i>
                  </span>
                </div>
              )}

              <div className="cw-stat-section">
                <div className="cw-stat-section-head">
                  <h4><FolderGit2 size={14} />{tr("按项目分布", "Projects")}</h4>
                  <small>{tr("点击高亮同工服成员", "Select to highlight")}</small>
                </div>
                <div className="cw-project-stats">
                  {snapshot.stats.by_project.length === 0 ? (
                    <p className="cw-stat-empty">{tr("暂无项目记录", "No projects")}</p>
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
                              <em>{tr("在岗", "On duty")} {activeTotal}</em>
                              <b>{tr("周完", "This week")} {proj.completed_week}</b>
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
                  <h4><Users size={14} />{tr("按组参与与产出", "Teams")}</h4>
                  <small>{tr("忙碌与完成分开统计", "Activity and completed tasks")}</small>
                </div>
                <div className="cw-group-table">
                  <div className="cw-group-row head">
                    <span>{tr("分组", "Group")}</span>
                    <span>{tr("参与 (红/蓝)", "Active / idle")}</span>
                    <span>{tr("产出 (今/周)", "Day / week")}</span>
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
                <h4><Activity size={14} />{tr("工位动态流", "Recent activity")}</h4>
                <small>{tr("点击查看详情", "Select for details")}</small>
              </div>
              <ul className="cw-event-feed">
                {snapshot.recent_events.length === 0 ? (
                  <li className="cw-stat-empty">{tr("暂无最近变更事件", "No recent changes")}</li>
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
                  <span>{tr("状态同步", "Status sync")}</span>
                  <b>{formatClockStamp(snapshot.sync.state_ok_at)}</b>
                </div>
                <div>
                  <span>{tr("历史截止", "History through")}</span>
                  <b>{formatClockStamp(snapshot.sync.history_ok_at)}</b>
                </div>
                {snapshot.sync.issues.length > 0 && (
                  <div className="cw-sync-issues">
                    <ShieldAlert size={13} />
                    <span>{tr("隔离异常", "Flagged")} {snapshot.sync.issues.length} {tr("条", "events")}</span>
                  </div>
                )}
              </div>
            </section>
          </aside>
        </div>
      )}

      </>}
      {/* Ephemeral Alert Stack */}
      {!projectView && alerts.length > 0 && (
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
                aria-label={tr("关闭提醒", "Dismiss")}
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
          demo={mode==="demo"}
          refresh={()=>{setSelectedKey(null);void fetchSnapshot("live",true)}}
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
