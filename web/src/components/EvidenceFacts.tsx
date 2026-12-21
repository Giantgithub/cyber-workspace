import { formatLocalDateTime, formatRelativeTimeFromIso } from "../cyberWorkspace";
import { tr } from "../locale";
import { wakeLine, type Evidence } from "../presence";

export function EvidenceFacts({ data, now = Date.now() }: { data: Evidence; now?: number }) {
  const lines = [
    [tr("最近进展", "Last progress"), data.last_progress_at],
    [tr("最近观测", "Execution observed"), data.last_observed_at],
    [tr("设备连接", "Device contact"), data.device_seen_at],
    [tr("休眠开始", "Rest started"), data.sleep_since],
  ];
  return (
    <div className="cw-evidence">
      {data.wake_at && <strong>{wakeLine(data, now)}</strong>}
      {lines.map(
        ([name, at]) =>
          at && (
            <div key={name} title={formatLocalDateTime(at)}>
              <span>{name}</span>
              <span>
                {new Date(at).toLocaleTimeString(undefined, { hour12: false })} ·{" "}
                {formatRelativeTimeFromIso(at, now)}
              </span>
            </div>
          ),
      )}
    </div>
  );
}
