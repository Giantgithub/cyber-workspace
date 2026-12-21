"use strict";
const $ = (id) => document.getElementById(id),
  api = "/api/cyber-workspace";
const login = !!$("login");
let en = true;
try {
  en = localStorage.getItem("cw-language") !== "zh";
} catch {}
const t = (enText, zhText) => (en ? enText : zhText);
const title = t(login ? "Sign in" : "Settings", login ? "登录" : "连接设置");
document.documentElement.lang = en ? "en" : "zh-CN";
$("language").value = en ? "en" : "zh";
$("language").onchange = (e) => {
  localStorage.setItem("cw-language", e.target.value);
  location.reload();
};
$("home").textContent = (login ? "" : "← ") + t("Cyber Workspace", "赛博工位");
$("title").textContent = title;
document.title = title + " · " + t("Cyber Workspace", "赛博工位");
const notice = (message) => {
  $("notice").textContent = message;
  $("notice").hidden = !message;
};
const error = (e) => {
  const m = {
    unauthorized: t("Check your owner key.", "请检查管理员密钥。"),
    rate_limited: t("Try again in one minute.", "请在一分钟后再试。"),
    already_paired: t(
      "Already connected. Revoke the old key before replacing it.",
      "已接入。如需更换，请先撤销原密钥。",
    ),
    projects_required: t("Enter at least one project key.", "请填写至少一个项目键。"),
    invalid_device: t("Enter the device ID shown by the collector.", "请输入采集器显示的设备 ID。"),
    distinct_sources: t("Use two different data sources.", "请使用两个不同的数据源。"),
    missing_token: t("A Notion integration token is required.", "需要 Notion 集成令牌。"),
    forbidden: t("Check permissions and the HTTPS origin of the site.", "请核对权限和 HTTPS 站点地址。"),
    busy: t("Wait for the current sync to finish.", "请等当前同步完成。"),
  };
  notice(
    m[e.message] || t("Check the entered values and the server connection.", "请检查输入和服务器连接。"),
  );
};
async function call(path, data) {
  const options = { cache: "no-store", credentials: "same-origin", redirect: "error" };
  if (data !== undefined)
    Object.assign(options, {
      method: "POST",
      headers: { "X-CW-Console": "1", "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
  const r = await fetch(api + path, options);
  if (!login && r.status === 401) {
    location.replace("/login.html?next=settings");
    throw Error("unauthorized");
  }
  const value = await r.json();
  if (!r.ok) throw Error(value.detail);
  return value;
}
const el = (tag, text = "", cls = "") => {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  return n;
};
const add = (root, ...nodes) => {
  root.append(...nodes);
  return root;
};
const action = (text, fn, cls = "") => {
  const btn = el("button", text, cls);
  btn.type = "button";
  btn.onclick = async () => {
    notice("");
    btn.disabled = true;
    try {
      await fn();
    } catch (e) {
      error(e);
    } finally {
      btn.disabled = false;
    }
  };
  return btn;
};
function field(parent, label, name, type = "text", value = "") {
  const l = el("label", label),
    n = el("input");
  n.id = name;
  l.htmlFor = name;
  n.type = type;
  n.spellcheck = false;
  n.autocomplete = "off";
  n.value = value;
  parent.append(l, n);
  return n;
}
function panel(name, intro) {
  const node = add(el("section", "", "panel"), el("h2", name), el("p", intro));
  $("content").append(node);
  return node;
}
const code = (txt) => el("code", txt);
const row = (name, hint, ...buttons) =>
  add(
    el("div", "", "row"),
    add(el("div"), el("h3", name), el("p", hint)),
    add(el("div", "", "actions"), ...buttons),
  );
let cfg, timer;
function showToken(value) {
  $("saveTitle").textContent = t("Save this key now", "请保存这把密钥");
  $("saveHelp").textContent = t(
    "It is shown once. Give it only to the intended connector. If lost, revoke and issue another.",
    "仅显示一次。只交给对应的连接程序。遗失时请撤销并重新生成。",
  );
  $("newKey").value = value;
  $("copy").textContent = t("Copy key", "复制密钥");
  $("close").textContent = t("Done", "完成");
  $("keyDialog").showModal();
}
function connector(box, kind) {
  const items = [...cfg.items, ...cfg.managed.map((i) => ({ ...i, env: true }))].filter(
    (i) => i.kind === kind,
  );
  for (const item of items) {
    const title =
      item.subject ||
      {
        read: t("Read only", "只读"),
        supervisor: t("Supervisor", "主管"),
        ingest: t("Event writer", "事件写入"),
      }[kind];
    const used = item.used
      ? t("Last used ", "最近使用 ") + new Date(item.used * 1000).toLocaleString(en ? "en-US" : "zh-CN")
      : t("Not used yet", "尚未使用");
    const hint = item.env
      ? t("Managed by the server environment", "由服务器环境变量管理")
      : [item.projects, used].filter(Boolean).join(" · ");
    box.append(
      row(
        title,
        hint,
        ...(item.env
          ? []
          : [
              action(
                t("Revoke", "撤销"),
                async () => {
                  if (
                    !confirm(
                      t(
                        "Revoke this connector key? It will stop working.",
                        "确定撤销这把密钥？对应连接将停止。",
                      ),
                    )
                  )
                    return;
                  await call("/settings/revoke", { kind, subject: item.subject });
                  await load();
                },
                "danger",
              ),
            ]),
      ),
    );
  }
  if (kind !== "device" && items.length) return;
  const device =
    kind === "device"
      ? field(box, t("Device ID from your computer", "本机采集器显示的设备 ID"), "device")
      : null;
  const projects =
    kind === "read"
      ? field(box, t("Allowed project keys, comma-separated", "允许读取的项目键，用英文逗号分隔"), "scope")
      : null;
  box.append(
    action(
      t("Create key", "创建密钥"),
      async () => {
        const data = await call("/settings/issue", {
          kind,
          subject: device?.value.trim() || "",
          projects: projects?.value.trim() || "",
        });
        showToken(data.token);
        await load();
      },
      "primary",
    ),
  );
}
function projectControls(box, supervisor) {
  const list = cfg.projects.filter((p) => (supervisor ? p.can_ask : p.scoped));
  if (!list.length) {
    box.append(
      el(
        "p",
        t(
          "Permissions appear after the first project reports in.",
          "收到首个项目的真实上报后即可调整权限。",
        ),
      ),
    );
    return;
  }
  for (const p of list) {
    const on = supervisor ? p.supervisor : p.replies;
    box.append(
      row(
        p.name,
        p.key,
        action(on ? t("Turn off", "关闭") : t("Turn on", "开启"), async () => {
          if (
            on &&
            !confirm(
              supervisor
                ? t("Cancel open questions for this project?", "取消此项目中尚未答复的问题？")
                : t(
                    "Clear all stored final replies for this project and disable capture on the next sync?",
                    "清除该项目的已存回复，并在下次同步时停用采集？",
                  ),
            )
          )
            return;
          await call(supervisor ? "/channel/supervisor/settings" : "/channel/policy", {
            project_key: p.key,
            enabled: !on,
          });
          await load();
        }),
      ),
    );
  }
}
function devices() {
  const p = panel(
    t("Pair a computer", "配对电脑"),
    t(
      "Run this in the downloaded folder on the computer that runs your agents. Enter the printed ID here, then paste the new device key at the terminal prompt.",
      "在运行 Agent 的电脑上进入下载的项目目录，执行以下命令。把显示的设备 ID 填到这里，再将生成的密钥输入终端。",
    ),
  );
  p.append(code("python3 cyberctl connect " + location.origin));
  p.append(
    el(
      "p",
      t(
        "Connect starts uploading pending project status and final replies. Keep it running. Use a new collector directory if you do not want to send an old queue.",
        "连接后开始同步待发送的状态和最终回复。请保持运行。如果不希望上传旧队列，请使用新的采集器目录。",
      ),
    ),
  );
  connector(p, "device");
  const q = panel(
    t("Register your first project", "登记首个项目"),
    t(
      "From the same folder, register an absolute path. Print hook configurations for the tools you use. Review and install them in the native client.",
      "在同一目录中登记项目绝对路径。输出所用工具的钩子配置，回到原客户端审阅并安装。",
    ),
  );
  q.append(
    code(
      'python3 cyberctl register "/absolute/path/to/project" example "Example"\npython3 cyberctl hooks codex\npython3 cyberctl hooks antigravity\npython3 cyberctl hooks claude',
    ),
  );
  const b = el("a", t("Download the v0.4.1 collector and dashboard", "下载 v0.4.1 采集器和工作台"));
  b.href = "https://github.com/Giantgithub/cyber-workspace/archive/refs/tags/v0.4.1.zip";
  b.rel = "noreferrer";
  q.append(b);
  const runtime = panel(
    t("Long runs and scheduled rest", "长任务和计划休眠"),
    t(
      "For read-only checks, use a matching 0.4.1 collector with the optional dependencies and your own CW_CODEX_SOCKET. Run this instead of the regular connection. Only loaded, matching turns are checked.",
      "只读核查需要配套的 0.4.1 采集器、可选依赖及本人受控的 CW_CODEX_SOCKET。下方命令替代普通配对进程，只核查匹配的已加载轮次。",
    ),
  );
  runtime.append(
    code(
      "python3 -m pip install -r requirements-channel.txt\npython3 cyberctl connect " +
        location.origin +
        " --observe-codex",
    ),
    el(
      "p",
      t(
        "Review the clock-specific PreToolUse hook or report wake times from your scheduler. A missing update cannot establish sleep or completion.",
        "请审阅针对 clock.sleep 的 PreToolUse 钩子，或由调度器上报唤醒时间。单凭没有进展无法判断休眠或完成。",
      ),
    ),
  );
}
function supervisor() {
  const p = panel(
    t("External supervisor", "外部主管"),
    t(
      "Bring an external agent or service. It can answer questions you send, but cannot issue instructions. Each project starts disabled.",
      "可接入外部 Agent 或服务。主管只能答复你主动发出的问题，无法下发指令。各项目默认关闭。",
    ),
  );
  connector(p, "supervisor");
  p.append(
    code(
      location.origin +
        api +
        "/channel/supervisor/take\n" +
        location.origin +
        api +
        "/channel/supervisor/answer",
    ),
  );
  const guide = el("a", t("Request and response examples", "请求与答复示例"));
  guide.href = "/supervisor-guide.html";
  p.append(guide);
  const bridgePanel = panel(
    t("Use a compatible model", "接入兼容模型"),
    t(
      "Already have a supervisor? Use the API above. Otherwise run the bundled connector on a trusted computer, replacing the example URL and model ID. Enter the two keys at the prompts. Only questions submitted by the owner reach the provider.",
      "已有主管可直接使用上方接口。也可在可信电脑运行自带连接器，换成你的 Chat Completions 地址和模型名，并按提示分别输入主管密钥和模型密钥。只有你主动提交的问题才会调用模型。",
    ),
  );
  bridgePanel.append(
    code(
      "python3 -m extensions.supervisor --workspace " +
        location.origin +
        " --endpoint https://model.example.org/v1/chat/completions --model your-model",
    ),
  );
  if ([...cfg.items, ...cfg.managed].some((x) => x.kind === "supervisor"))
    projectControls(
      panel(
        t("Project access", "项目权限"),
        t("Turn on only the projects you want to consult on.", "只启用需要咨询的项目。"),
      ),
      true,
    );
}
function systems() {
  const p = panel(
    t("Read selected projects", "读取指定项目"),
    t(
      "For a bot or client that may read session status and final replies. Enter project keys, not display names.",
      "供读取工位状态和最终回复的机器人或客户端使用。填写项目键，不是显示名。",
    ),
  );
  connector(p, "read");
  p.append(code(location.origin + api + "/channel/workers\n" + location.origin + api + "/channel/replies"));
  const q = panel(
    t("Post events", "上报事件"),
    t(
      "For one trusted external writer. It may report status across projects, but cannot read replies, control agents or manage settings.",
      "供可信的外部写入系统使用。可跨项目上报状态，无法查看回复、控制 Agent 或管理设置。",
    ),
  );
  connector(q, "ingest");
  q.append(code(location.origin + api + "/events"));
  const link = el("a", t("Integration guide", "接入指南"));
  link.href = "https://github.com/Giantgithub/cyber-workspace/blob/main/docs/connectors.md";
  link.rel = "noreferrer";
  q.append(link);
}
function notion() {
  const n = cfg.notion;
  const box = panel(
    t("Import from Notion", "从 Notion 导入"),
    t(
      "Optional, read-only. Import two existing CW/1 data sources. The initial import covers seven days. Checks for updates every two minutes.",
      "可选的只读连接。导入两张已有的 CW/1 数据源。首次读取最近七天，之后每两分钟检查更新。",
    ),
  );
  const a = field(box, t("State data source ID", "状态数据源 ID"), "state", "text", n.sources.state);
  const b = field(box, t("History data source ID", "历史数据源 ID"), "history", "text", n.sources.history);
  const key = n.managed ? null : field(box, t("Integration secret", "集成令牌"), "notion-key", "password");
  box.append(
    el(
      "p",
      n.managed
        ? t("The token is supplied by the host.", "服务器已配置令牌。")
        : t(
            "The token stays in server memory until restart. For unattended restarts set CW_NOTION_TOKEN on the host.",
            "令牌仅留在服务端内存，重启后需重新输入。无人值守时可在服务器设置 CW_NOTION_TOKEN。",
          ),
    ),
  );
  const state = el("p");
  box.append(state);
  const save = action(
    t("Connect and sync", "连接并同步"),
    async () => {
      await call("/settings/notion", {
        action: "sync",
        state: a.value.trim(),
        history: b.value.trim(),
        token: key?.value.trim() || "",
      });
      await load();
    },
    "primary",
  );
  const clear = action(t("Disconnect", "断开"), async () => {
    await call("/settings/notion", { action: "disconnect" });
    await load();
  });
  box.append(add(el("div", "", "actions"), save, clear));
  const update = (info) => {
    const labels = {
      off: t("Disconnected", "未连接"),
      ready: t("Ready", "就绪"),
      needs_token: t("Re-enter token", "需重新输入令牌"),
      credentials: t("Check permissions and IDs", "检查授权和 ID"),
      schema: t("Check the CW/1 columns", "检查 CW/1 列结构"),
      ok: t("Connected", "已连接"),
      failed: t("Sync failed", "同步失败"),
    };
    state.textContent = info.busy ? t("Syncing…", "正在同步…") : labels[info.state];
    save.disabled = info.busy;
    clear.disabled = info.busy || info.state === "off";
  };
  update(n);
  timer = setInterval(async () => {
    if (document.hidden) return;
    try {
      update((await call("/settings")).notion);
    } catch (e) {
      error(e);
    }
  }, 5000);
}
async function load() {
  clearInterval(timer);
  notice("");
  const session = await call("/session");
  if (!session.owner) {
    if (session.protected) {
      location.replace("/login.html?next=settings");
      return;
    }
    $("content").replaceChildren();
    const p = panel(
      t("Local preview", "本机预览"),
      t(
        "To manage private connections, stop this local preview and restart it with an owner key. Docker and Render use CW_ADMIN_TOKEN.",
        "要管理连接，请停止本机预览，再用管理员密钥启动。Docker 与 Render 使用 CW_ADMIN_TOKEN。",
      ),
    );
    p.append(code("python3 app.py --manage"));
    return;
  }
  $("logout").hidden = false;
  cfg = await call("/settings");
  const tabs = {
    devices: t("Devices", "设备"),
    supervisor: t("Supervisor", "主管"),
    systems: t("Other systems", "其他系统"),
    projects: t("Replies", "回复"),
    notion: "Notion",
  };
  const id = location.hash.slice(1),
    tab = Object.hasOwn(tabs, id) ? id : "devices";
  $("tabs").replaceChildren();
  $("content").replaceChildren();
  Object.entries(tabs).forEach(([k, label]) => {
    const a = el("a", label);
    a.href = "#" + k;
    if (k === tab) a.setAttribute("aria-current", "page");
    $("tabs").append(a);
  });
  if (tab === "projects")
    projectControls(
      panel(
        t("Final replies", "最终回复"),
        t(
          "Capture is on for identified projects. Disable it locally before the first sync for confidential work.",
          "具体项目默认保存最终回复。私密项目请在首次同步前先在本机关闭。",
        ),
      ),
      false,
    );
  else ({ devices, supervisor, systems, notion })[tab]();
}
if (login) {
  $("loginHelp").textContent = t(
    "Use the CW_ADMIN_TOKEN from your deployment or the owner key you entered at startup.",
    "使用部署环境中的 CW_ADMIN_TOKEN 或启动时输入的管理员密钥。",
  );
  $("adminLabel").textContent = t("Owner key", "管理员密钥");
  $("submit").textContent = title;
  $("login").onsubmit = async (e) => {
    e.preventDefault();
    notice("");
    $("submit").disabled = true;
    try {
      await call("/settings/login", { token: $("password").value.trim() });
      $("password").value = "";
      const next = new URLSearchParams(location.search).get("next");
      location.replace(
        (next === "messages" ? "/channel.html" : next === "settings" ? "/settings.html" : "/") +
          location.hash,
      );
    } catch (err) {
      error(err);
      $("password").value = "";
      $("submit").disabled = false;
    }
  };
} else {
  $("logout").onclick = async () => {
    try {
      await call("/settings/logout", {});
      location.replace("/login.html");
    } catch (e) {
      error(e);
    }
  };
  $("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("newKey").value);
      $("copy").textContent = t("Copied", "已复制");
    } catch {
      $("newKey").select();
    }
  };
  $("close").onclick = () => $("keyDialog").close();
  $("keyDialog").onclose = () => {
    $("newKey").value = "";
  };
  window.onhashchange = () => load().catch(error);
  load().catch(error);
}
window.addEventListener("pagehide", () => {
  if ($("newKey")) $("newKey").value = "";
  if ($("password")) $("password").value = "";
  if ($("notion-key")) $("notion-key").value = "";
});
