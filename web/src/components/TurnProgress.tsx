import { useEffect, useState } from "react";
import { ChevronDown, FileText, ListChecks } from "lucide-react";
import { stepText, tr } from "../locale";
import { getData, projectApi } from "../projects";

export interface Progress {
  event_id: string;
  event: string;
  started_at: string;
  updated_at: string;
  current_action: string;
  goal: string;
  methods: string[];
  artifacts: string[];
  reply_event_id?: string | null;
}

type Digest = { outcome_summary: string; next_blocker: string };

export async function ownerAction(path: string, data: object) {
  const r = await fetch(projectApi + path, {
    method: "POST",
    cache: "no-store",
    redirect: "error",
    headers: { "X-CW-Console": "1", "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!r.ok) throw Error();
  return r.json();
}

function ReplyExcerpt({ stream, project, eventId }: { stream: string; project: string; eventId: string }) {
  const [state, setState] = useState<"ready" | "loading" | "failed" | "empty" | Digest>("ready");
  async function load() {
    setState("loading");
    try {
      const r = await ownerAction("/channel/digest", {
        stream_id: stream,
        project_key: project,
        event_id: eventId,
      });
      setState(r.digest || "empty");
    } catch {
      setState("failed");
    }
  }
  if (typeof state === "object")
    return (
      <div className="tp-result">
        {state.outcome_summary && (
          <p>
            <strong>{tr("回复摘录", "Reply excerpt")}</strong>
            {state.outcome_summary}
          </p>
        )}
        {state.next_blocker && (
          <p>
            <strong>{tr("待跟进", "Follow-up")}</strong>
            {state.next_blocker}
          </p>
        )}
        <button onClick={() => setState("ready")}>{tr("收起摘录", "Hide excerpt")}</button>
      </div>
    );
  if (state === "empty")
    return <small>{tr("这轮没有可用的回复摘录。", "No reply excerpt is available for this turn.")}</small>;
  return (
    <button className="tp-reply" disabled={state === "loading"} onClick={() => void load()}>
      <FileText size={14} />
      {state === "loading"
        ? tr("读取中…", "Loading…")
        : state === "failed"
          ? tr("无法读取，重试", "Retry excerpt")
          : tr("查看回复摘录", "View reply excerpt")}
      <ChevronDown size={13} />
    </button>
  );
}

export function TurnProgress({
  data,
  stream,
  project,
  owner,
}: {
  data?: Progress | null;
  stream: string;
  project: string;
  owner?: boolean;
}) {
  const [permitted, setPermitted] = useState(false);
  const target = data?.reply_event_id;
  useEffect(() => {
    if (!target || owner !== undefined) return;
    const ac = new AbortController();
    getData<{ owner: boolean }>("/session", ac.signal)
      .then((x) => {
        if (!ac.signal.aborted) setPermitted(x.owner);
      })
      .catch(() => {});
    return () => ac.abort();
  }, [owner, target]);
  if (!data) return null;
  const reply = (owner ?? permitted) && data.reply_event_id;
  if (!data.methods.length && !reply) return null;
  return (
    <section className="tp-detail">
      {data.methods.length > 0 && (
        <>
          <h4>
            <ListChecks size={16} />
            {tr("本轮步骤", "Turn activity")}
          </h4>
          <ol>
            {data.methods.map((s, i) => (
              <li key={i}>{stepText(s)}</li>
            ))}
          </ol>
        </>
      )}
      {reply && <ReplyExcerpt key={reply} eventId={reply} project={project} stream={stream} />}
    </section>
  );
}

export function ParkSeat({ stream, eid, refresh }: { stream: string; eid: string; refresh: () => void }) {
  const [permitted, setPermitted] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const ac = new AbortController();
    getData<{ owner: boolean }>("/session", ac.signal)
      .then((x) => {
        if (!ac.signal.aborted) setPermitted(x.owner);
      })
      .catch(() => {});
    return () => ac.abort();
  }, []);
  if (!permitted) return null;
  return (
    <div className="tp-park">
      <button
        onClick={async () => {
          try {
            await ownerAction("/settings/park", { stream_id: stream, event_id: eid });
            refresh();
          } catch {
            setFailed(true);
          }
        }}
      >
        {tr("移入休眠队列", "Move to queue")}
      </button>
      <small>
        {failed
          ? tr("状态已变化或登录已过期，请刷新。", "Refresh to check the current state or sign in again.")
          : tr("仅调整显示，新进展会让工位重新出现。", "Display only. New activity restores the desk.")}
      </small>
    </div>
  );
}
