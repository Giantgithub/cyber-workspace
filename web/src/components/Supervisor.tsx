import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUpRight, CircleHelp, Link2, Pause, Send, Users, X } from "lucide-react";
import { tr, english } from "../locale";
import { getData, projectApi, type Process, type Project } from "../projects";

type Status = {
  monitor?: boolean;
  read_replies?: boolean;
  last_scan?: number;
  owner?: boolean;
  configured: boolean;
  enabled: boolean;
  allowed: boolean;
  online: boolean;
};
type Note = { id: string; state: string; created: number; question: string; answer?: string };
type Ask = { project?: Project; threads: Process[] };

async function post<T>(op: string, token: string, doc: object): Promise<T> {
  const resp = await fetch(projectApi + "/channel/supervisor/" + op, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers:
      token === "@owner"
        ? { "X-CW-Console": "1", "Content-Type": "application/json" }
        : { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify(doc),
  });
  const result = await resp.json();
  if (!resp.ok) throw new Error(result.detail || "unavailable");
  return result;
}

function connectionError(reason: unknown) {
  const messages: Record<string, string> = {
    unauthorized: tr("控制令牌无效。", "Invalid control token."),
    forbidden: tr("此操作需要所有者的控制令牌。", "Owner control token required."),
    selection_changed: tr(
      "所选进程有更新。请返回项目重新选择。",
      "Session updated. Select it again in Projects.",
    ),
    question_pending: tr("此项目还有一个待答问题。", "This project already has an open question."),
    invalid_request: tr("问题过长或含疑似凭据，请检查。", "Check message length and possible credentials."),
    project_disabled: tr("此项目尚未启用主管。", "Supervisor is not enabled for this project."),
  };
  return (
    messages[(reason as Error).message] ||
    tr("无法连接主管接口，请检查服务器配置。", "Could not reach the supervisor API.")
  );
}

export function Supervisor({
  context,
  demo,
  projects,
  close,
  openProjects,
}: {
  context: Ask;
  demo: boolean;
  projects: Project[];
  close: () => void;
  openProjects: () => void;
}) {
  const modal = useRef<HTMLDialogElement>(null);
  const [project, setProject] = useState(context.project?.project_key || projects[0]?.project_key || "");
  const [status, setStatus] = useState<Status>();
  const [input, setInput] = useState("");
  const [token, setToken] = useState("");
  const [question, setQuestion] = useState("");
  const [notes, setNotes] = useState<Note[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState(context.threads);
  const [refresh, setRefresh] = useState(0);
  const pending = notes.some((n) => n.state === "pending" || n.state === "claimed");
  const scope = projects.find((p) => p.project_key === project);
  useEffect(() => {
    if (!project && projects[0]) setProject(projects[0].project_key);
  }, [projects, project]);
  const query = useCallback(
    async (signal: AbortSignal) => {
      try {
        const info = await getData<Status>(
          "/supervisor?project_key=" + encodeURIComponent(project),
          signal,
        );
        if (signal.aborted) return;
        setStatus(info);
        if (info.owner && !token) setToken("@owner");
        if (!demo && token && project && info.configured && info.allowed) {
          const r = await post<{ items: Note[] }>("history", token, { project_key: project });
          if (!signal.aborted) setNotes(r.items);
        }
      } catch (e) {
        if (!signal.aborted) setError(connectionError(e));
      }
    },
    [demo, project, token],
  );
  useEffect(() => {
    const node = modal.current;
    if (!node) return;
    if (typeof node.showModal === "function") node.showModal();
    else node.setAttribute("open", "");
    return () => node.close?.();
  }, []);
  useEffect(() => {
    const ac = new AbortController();
    void query(ac.signal);
    const timer = window.setInterval(() => {
      if (!document.hidden) void query(ac.signal);
    }, 5000);
    return () => {
      ac.abort();
      window.clearInterval(timer);
    };
  }, [query, refresh]);
  async function act(action: "login" | "pause" | "enable" | "ask") {
    setBusy(true);
    setError("");
    try {
      const base = { project_key: project };
      if (action === "login") {
        const r = await post<{ items: Note[] }>("history", input.trim(), base);
        setToken(input.trim());
        setInput("");
        setNotes(r.items);
      } else if (action === "ask") {
        await post("ask", token, {
          ...base,
          question: question.trim(),
          event_ids: selected.map((t) => t.event_id),
        });
        setQuestion("");
        setSelected([]);
        const r = await post<{ items: Note[] }>("history", token, base);
        setNotes(r.items);
      } else {
        if (
          action === "pause" &&
          pending &&
          !confirm(
            tr(
              "暂停会取消待答问题，停止巡检并清除提醒。已读取的内容无法收回。继续吗？",
              "Pausing cancels open questions and clears monitoring and alerts. Already shared data cannot be recalled. Continue?",
            ),
          )
        )
          return;
        const info = await post<Status>("settings", token, { ...base, enabled: action === "enable" });
        setStatus(info);
      }
      setRefresh((v) => v + 1);
    } catch (e) {
      setError(connectionError(e));
    } finally {
      setBusy(false);
    }
  }
  const noteLabels: Record<string, string> = {
    pending: tr("等待外部主管领取", "Awaiting pickup"),
    claimed: tr("主管已收到", "Received"),
    answered: tr("已答复", "Answered"),
    expired: tr("已过期", "Expired"),
    cancelled: tr("已取消", "Cancelled"),
  };
  return (
    <dialog
      ref={modal}
      className="pv-modal"
      aria-label={tr("主管", "Supervisor")}
      onCancel={close}
      onClick={(e) => {
        if (e.target === modal.current) close();
      }}
    >
      <section>
        <header>
          <h2>
            <Users size={21} />
            {tr("主管", "Supervisor")}
          </h2>
          <button onClick={close} aria-label={tr("关闭", "Close")}>
            <X size={18} />
          </button>
        </header>
        <p>
          {tr(
            "主管由你从外部接入。可只接受你的提问，也可按项目托管巡检。主管不会替你下发指令或审批。",
            "Connect an optional external supervisor for questions or project monitoring. It cannot send instructions or approve actions.",
          )}
        </p>
        <div className="pv-connection">
          <Link2 size={17} />
          {!status
            ? tr("正在检查连接", "Checking connection")
            : !status.configured
              ? tr("未接入 · 可选", "Not configured · Optional")
              : status.online
                ? tr("咨询连接在线", "Questions connected")
                : tr("等待咨询连接", "Waiting for question connector")}
        </div>
        {status?.configured && !demo && (
          <div className="pv-current">
            <strong>
              {status.monitor ? tr("已托管巡检", "Monitoring enabled") : tr("未托管", "Monitoring off")}
            </strong>
            <p>
              {status.read_replies
                ? tr("允许按需读取最新最终回复", "Latest replies allowed on demand")
                : tr("主管无法读取回复正文", "Final replies are private")}
            </p>
            {status.last_scan && (
              <p>
                {tr("最近巡检 · ", "Last check · ")}
                {new Date(status.last_scan * 1000).toLocaleString(english ? "en-US" : "zh-CN")}
              </p>
            )}
            <a href="/settings.html#supervisor">
              {tr("管理托管与正文权限", "Manage monitoring & replies")}
            </a>
          </div>
        )}
        <details open={!status?.configured}>
          <summary>
            <CircleHelp size={15} />
            {tr("如何接入外部主管", "Connect an external supervisor")}
          </summary>
          <ol>
            <li>
              {tr(
                "前往连接设置，创建独立的主管密钥。",
                "Open Settings to issue a dedicated supervisor key.",
              )}
              <a href="/settings.html#supervisor">{tr("主管设置", "Supervisor settings")}</a>
            </li>
            <li>
              {tr(
                "仅把主管令牌交给你的外部程序。由它领取问题、返回建议。",
                "Give only the supervisor token to your external program. It polls for questions and replies.",
              )}
              <code>POST /api/cyber-workspace/channel/supervisor/take</code>
              <code>POST /api/cyber-workspace/channel/supervisor/answer</code>
            </li>
            <li>
              {tr(
                "按项目启用咨询。托管巡检和最新回复正文需要另外授权。",
                "Enable questions per project. Monitoring and reading replies require separate permissions.",
              )}
            </li>
          </ol>
          <a href="/supervisor-guide.html" rel="noreferrer" target="_blank">
            {tr("接口示例和权限说明", "API examples and permissions")} <ArrowUpRight size={13} />
          </a>
        </details>
        {demo ? (
          <>
            <p className="pv-muted">
              {tr("沙盒不会向外部发送内容。", "The demo never sends data externally.")}
            </p>
            <button className="pv-btn primary" onClick={openProjects}>
              {tr("查看实时项目", "Open live projects")}
            </button>
          </>
        ) : (
          status?.configured && (
            <>
              {!projects.length ? (
                <p>{tr("请先接入一个有进程的项目。", "Connect a project with activity first.")}</p>
              ) : (
                <label>
                  {tr("项目", "Project")}
                  <select
                    value={project}
                    disabled={busy || selected.length > 0}
                    onChange={(e) => {
                      setProject(e.target.value);
                      setStatus(undefined);
                      setError("");
                      setNotes([]);
                      setQuestion("");
                    }}
                  >
                    {projects.map((p) => (
                      <option key={p.project_key} value={p.project_key}>
                        {p.display_name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {project && !status.allowed && (
                <p>{tr("该项目未在允许范围内。", "Outside the allowed project scope.")}</p>
              )}
              {project &&
                status.allowed &&
                !!scope &&
                (!token ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void act("login");
                    }}
                  >
                    <label>
                      {tr("所有者控制令牌", "Owner control token")}
                      <input
                        type="password"
                        autoComplete="off"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        required
                        minLength={32}
                      />
                    </label>
                    <button className="pv-btn primary" disabled={busy}>
                      {tr("验证身份", "Verify access")}
                    </button>
                  </form>
                ) : (
                  <>
                    <div className="pv-row">
                      <span>
                        {status.enabled
                          ? tr("本项目已启用", "Enabled here")
                          : tr("本项目未启用", "Off for this project")}
                      </span>
                      <button
                        className="pv-btn"
                        disabled={busy}
                        onClick={() => act(status.enabled ? "pause" : "enable")}
                      >
                        {status.enabled ? <Pause size={14} /> : <Link2 size={14} />}
                        {status.enabled ? tr("暂停", "Pause") : tr("启用主管", "Enable")}
                      </button>
                    </div>
                    {status.enabled && (
                      <>
                        <p className="pv-muted">
                          {tr(
                            "只发送项目键、问题和下方摘要，不附完整对话。",
                            "Only the project key, question and summaries below will be sent.",
                          )}
                        </p>
                        {selected.map((t) => (
                          <div key={t.event_id} className="pv-scope">
                            <span>
                              {t.actor} · {t.summary}
                            </span>
                            <button
                              aria-label={tr("移除", "Remove") + " " + t.actor}
                              onClick={() => setSelected(selected.filter((r) => r !== t))}
                            >
                              <X size={16} />
                            </button>
                          </div>
                        ))}
                        {!selected.length && (
                          <p className="pv-muted">
                            {tr(
                              "未选择摘要。可以回项目页勾选进程，或只问一个问题。",
                              "No summaries selected. Choose sessions in Projects or ask without attachments.",
                            )}
                          </p>
                        )}
                        <textarea
                          aria-label={tr("向主管提问", "Question")}
                          placeholder={tr("哪些地方需要我决定？", "What needs my decision?")}
                          maxLength={650}
                          rows={3}
                          value={question}
                          onChange={(e) => setQuestion(e.target.value)}
                        />
                        <button
                          className="pv-btn primary"
                          disabled={!question.trim() || busy || pending}
                          onClick={() => act("ask")}
                        >
                          <Send size={14} />
                          {tr("发送给主管", "Ask supervisor")}
                        </button>
                        {!status.online && (
                          <p className="pv-muted">
                            {tr(
                              "尚未检测到咨询连接，问题最多等待 15 分钟。",
                              "No consultation connection yet. Questions expire after 15 minutes.",
                            )}
                          </p>
                        )}
                      </>
                    )}
                    {notes.map((n) => (
                      <div key={n.id} className="pv-current">
                        <small>
                          {new Date(n.created * 1000).toLocaleString(english ? "en-US" : "zh-CN")} ·{" "}
                          {noteLabels[n.state]}
                        </small>
                        <p>{n.question}</p>
                        {n.answer && <p className="pv-answer">{n.answer}</p>}
                      </div>
                    ))}
                  </>
                ))}
            </>
          )
        )}
        {error && (
          <p role="alert" className="pv-warning">
            {error}
          </p>
        )}
      </section>
    </dialog>
  );
}
