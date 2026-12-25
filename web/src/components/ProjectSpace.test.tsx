import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ProjectSpace } from "./ProjectSpace";
import { Supervisor } from "./Supervisor";
import { groupRoles, phase, counts, stateText, type Project, type Process } from "../projects";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const base: Process = {
  stream_id: "c1",
  event_id: "c1:1",
  project_key: "lab",
  actor: "Codex 01",
  source: "codex",
  seq: 1,
  event: "activity",
  at: new Date().toISOString(),
  summary: "计算中",
  effective: "working",
  reason: "activity",
  current: true,
  verified: false,
  changes: 1,
  completions: 0,
};
const project: Project = {
  project_key: "lab",
  display_name: "实验项目",
  color: "#237455",
  threads: [
    base,
    {
      ...base,
      stream_id: "c2",
      actor: "Codex 02",
      event_id: "c2:1",
      event: "turn_end",
      summary: "本轮停止",
      effective: "standby",
    },
    {
      ...base,
      stream_id: "a",
      actor: "Review",
      role_id: "review",
      role_name: "复核",
      event_id: "a:1",
      event: "wait",
      summary: "等确认",
      effective: "standby",
    },
  ],
};
const props = {
  demo: true,
  projects: [project],
  selected: project,
  error: false,
  loading: false,
  onSelect: vi.fn(),
  onAsk: vi.fn(),
};

test("group roles and keep past sessions without inventing task completions", () => {
  expect(groupRoles(project.threads)).toHaveLength(2);
  expect(counts(project.threads)).toMatchObject({ ended: 1, done: 0, running: 1, wait: 1 });
  expect(phase({ ...base, current: false })).toBe("paused");
  expect(phase({ ...base, event: "task_result", result: "completed" })).toBe("unverified");
  expect(phase({ ...base, event: "task_result", result: "completed", verified: true })).toBe("done");
});
test("portrait and status filters keep the selected project's sessions", () => {
  render(<ProjectSpace {...props} />);
  const codex = screen.getByRole("button", { name: /Codex · 进行中 1/ });
  expect(codex.querySelectorAll("i")).toHaveLength(2);
  fireEvent.click(codex);
  expect(screen.queryByText("等确认")).toBeNull();
  expect(screen.getByText("计算中")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /过往 1/ }));
  expect(screen.getByText("本轮停止")).toBeInTheDocument();
  expect(screen.queryByText("计算中")).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
});
test("asking passes only the explicitly selected version, never a newer one", () => {
  const ask = vi.fn();
  const { rerender } = render(<ProjectSpace {...props} demo={false} onAsk={ask} />);
  fireEvent.click(screen.getByRole("checkbox", { name: /Codex 01/ }));
  fireEvent.click(screen.getByRole("button", { name: /问主管/ }));
  expect(ask).toHaveBeenLastCalledWith(project, [base]);
  rerender(
    <ProjectSpace
      {...props}
      demo={false}
      onAsk={ask}
      selected={{ ...project, threads: [{ ...base, event_id: "c1:2" }] }}
    />,
  );
  expect(screen.getByRole("checkbox")).not.toBeChecked();
});
test("unconfigured supervisor explains external setup in the sandbox without posting", async () => {
  const fetcher = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ configured: false, enabled: false, online: false, allowed: true }),
  });
  vi.stubGlobal("fetch", fetcher);
  render(
    <Supervisor
      demo
      context={{ project, threads: [] }}
      projects={[project]}
      close={() => {}}
      openProjects={() => {}}
    />,
  );
  const modal = within(screen.getByRole("dialog"));
  expect(await modal.findByText("未接入 · 可选")).toBeInTheDocument();
  expect(modal.getByText(/主管由你从外部接入/)).toBeVisible();
  expect(modal.queryByRole("textbox")).toBeNull();
  expect(fetcher.mock.calls.every((call) => !call[1]?.method)).toBe(true);
});

test("silence, approval, sleep and completed turns cannot be mistaken for each other", () => {
  const waiting = { ...base, event: "wait", effective: "standby", reason: "wait" };
  const quiet = { ...base, effective: "standby", reason: "idle_10m" };
  const resting = { ...quiet, reason: "scheduled_sleep", wake_at: "2030-02-01T12:00:00Z" };
  const overdue = { ...resting, reason: "wake_unverified" };
  expect(phase(quiet)).toBe("quiet");
  expect(phase({ ...quiet, reason: "progress_unverified" })).toBe("unverified");
  expect(phase(resting)).toBe("sleep");
  expect(phase(overdue)).toBe("unverified");
  expect(stateText(quiet)).not.toContain("本轮结束");
  expect(stateText(overdue)).toContain("唤醒待核实");
  expect(counts([waiting, quiet, resting, overdue])).toMatchObject({
    wait: 1,
    quiet: 1,
    sleep: 1,
    unverified: 1,
    done: 0,
  });
  expect(phase({ ...base, event: "turn_end" })).toBe("ended");
});

test("timeline preview stays in demo and opens a project", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  const choose = vi.fn();
  render(<ProjectSpace {...props} onSelect={choose} />);
  fireEvent.click(screen.getByRole("button", { name: "今日时间轴" }));
  const panel = within(screen.getByRole("region", { name: "工作时间轴" }));
  expect(panel.getByText("计算中", { selector: "p" })).toBeVisible();
  fireEvent.click(panel.getAllByRole("button", { name: "实验项目" })[0]);
  expect(choose).toHaveBeenCalledWith("lab");
  expect(fetcher).not.toHaveBeenCalled();
});

test("live timeline loads progress separately from a requested reply excerpt", async () => {
  const entry = {
    ...base,
    updated_at: base.at,
    current_action: "Run test suite",
    methods: ["Check diff", "Run test suite"],
    reply_event_id: "c1:1",
    event: "turn_end",
  };
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => ({
    ok: true,
    json: async () =>
      url.includes("/journal?")
        ? { entries: [entry], date: "2026-01-01", timezone: "UTC", owner: true }
        : { digest: { outcome_summary: "27 tests passed", next_blocker: "Review layout" } },
  }));
  vi.stubGlobal("fetch", fetcher);
  render(<ProjectSpace {...props} demo={false} />);
  fireEvent.click(screen.getByRole("button", { name: "今日时间轴" }));
  await screen.findByText("Run test suite", { selector: "p" });
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("link", { name: "MD" })).toHaveAttribute(
    "href",
    expect.stringContaining("format=md"),
  );
  fireEvent.click(screen.getByText("进程详情"));
  fireEvent.click(screen.getByText("查看回复摘录"));
  expect(await screen.findByText("27 tests passed")).toBeVisible();
  expect(screen.getByText("Review layout")).toBeVisible();
  expect(fetcher.mock.calls[1][0]).toMatch(/channel\/digest$/);
  expect(JSON.parse(String(fetcher.mock.calls[1][1]?.body))).toEqual({
    stream_id: "c1",
    project_key: "lab",
    event_id: "c1:1",
  });
});
