import type { Evidence } from "./presence";
export type CyberLight = "red" | "blue" | "grey";
export type CyberGroupId = "codex" | "antigravity" | "claude" | "residents" | "independent";

export type CyberJob = Evidence & {
  job_id: string;
  name: string;
  parent_stream?: string | null;
  project_key: string;
  status: "working" | "standby" | "offline";
  reported_status: string;
  light: CyberLight;
  reason: string;
  reason_label: string;
  stale_progress: boolean;
  summary: string;
  task_id?: string | null;
  result?: string | null;
  last_active_at: string;
  age_seconds?: number | null;
};

export type CyberResidentTaskDetail = {
  task_id?: string | null;
  stream_id?: string | null;
  project_key: string;
  project_name: string;
  project_color: string;
  summary: string;
  concrete_summary?: string;
  event?: string | null;
  status: "working" | "standby";
  light: CyberLight;
  bucket: "working" | "waiting" | "silent_10m" | "unverified";
  at?: string | null;
  wait_since?: string | null;
  stale_wait?: boolean;
  age_seconds?: number | null;
};

export type CyberLastTask = {
  task_id?: string | null;
  project_key: string;
  project_name?: string;
  summary: string;
  result?: string | null;
  outcome_kind?: "verified_result" | "interrupt" | "handled";
  verified_result?: boolean;
  at?: string | null;
  stream_id?: string | null;
  event_id?: string | null;
};

export type CyberWorkstation = Evidence & {
  progress?: import("./components/TurnProgress").Progress | null;
  can_park?: boolean;
  parked?: boolean;
  thread_id: string;
  role_id?: string | null;
  resident?: boolean;
  connected?: boolean;
  seat_order?: number;
  position?: string | null;
  streams?: string[];
  role_desc?: string;
  seq: number;
  event_id: string;
  name: string;
  group: CyberGroupId;
  group_label: string;
  source: "codex" | "antigravity" | "claude" | "team" | "agent" | "work" | "runner";
  seat_id?: string | null;
  registered: boolean;
  project_key: string;
  project_name: string;
  project_color: string;
  spotlight_project_key?: string | null;
  status: "working" | "standby" | "offline";
  reported_status: string;
  event: string;
  light: CyberLight;
  reason: string;
  reason_label: string;
  explicit_wait: boolean;
  stale_wait?: boolean;
  active_task_count?: number;
  current_task?: CyberResidentTaskDetail | null;
  last_task?: CyberLastTask | null;
  active_tasks?: CyberResidentTaskDetail[];
  card_primary?: string;
  card_secondary_prefix?: string;
  card_time_at?: string | null;
  card_time_mode?: "updated" | "waiting" | "ago" | "none";
  task_summary: string;
  summary_kind: "explicit" | "rule" | "fallback";
  turn_id?: string | null;
  task_id?: string | null;
  result?: string | null;
  last_active_at: string | null;
  age_seconds?: number | null;
  arrival_id?: string | null;
  project_path?: string | null;
  resume_note?: string | null;
  jobs: CyberJob[];
  has_active_job: boolean;
};

export type CyberProjectStat = {
  project_key: string;
  display_name: string;
  color: string;
  active: number;
  standby: number;
  offline: number;
  completed_today: number;
  completed_week: number;
  unassigned: boolean;
};

export type CyberGroupStat = {
  group: CyberGroupId;
  label: string;
  active: number;
  standby: number;
  offline: number;
  completed_today: number;
  completed_week: number;
};

export type CyberRosterSeat = {
  role_id?: string;
  seat_id: string;
  name: string;
  role: string;
  avatar?: string;
  position: string;
  seat_order?: number;
  resident?: boolean;
  enabled?: boolean;
  streams?: string[];
};

export type CyberSyncIssue = {
  fingerprint: string;
  page_id?: string | null;
  category: string;
  error_code: string;
  stream_id?: string | null;
  event_id?: string | null;
  first_seen_at: string;
  last_seen_at: string;
  occurrences: number;
  status: string;
};

export type CyberRecentEvent = {
  event_id: string;
  thread_id: string;
  actor: string;
  source: string;
  group: CyberGroupId;
  project_key: string;
  project_name: string;
  project_color: string;
  event: string;
  status: string;
  at: string;
  summary: string;
  result?: string | null;
};

export type CyberWorkspaceSnapshot = {
  schema_version: string;
  server_time: string;
  workstations: CyberWorkstation[];
  queues: {
    codex: CyberWorkstation[];
    antigravity: CyberWorkstation[];
    claude: CyberWorkstation[];
    agent: CyberWorkstation[];
  };
  orphan_runners?: CyberJob[];
  stats: {
    today_completed: number;
    week_completed: number;
    active_threads: number;
    standby_threads: number;
    waiting_threads?: number;
    sleeping_threads?: number;
    unverified_threads?: number;
    resident_total?: number;
    resident_busy?: number;
    resident_waiting?: number;
    offline_threads: number;
    retention_days: number;
    by_project: CyberProjectStat[];
    by_group: CyberGroupStat[];
  };
  sync: {
    mode: "live" | "demo";
    configured: boolean;
    enabled: boolean;
    state_ok_at?: string | null;
    history_ok_at?: string | null;
    state_age_seconds?: number | null;
    stale: boolean;
    degraded: boolean;
    data_delay: boolean;
    state_error?: string | null;
    history_error?: string | null;
    duplicate_count: number;
    conflict_count: number;
    issues: CyberSyncIssue[];
  };
  projects: { project_key: string; display_name: string; color: string; enabled: boolean }[];
  roster: {
    team: CyberRosterSeat[];
    independent: CyberRosterSeat[];
  };
  recent_events: CyberRecentEvent[];
};
