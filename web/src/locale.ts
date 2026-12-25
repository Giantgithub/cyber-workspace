import type { CyberWorkspaceSnapshot } from "./types";

const key = "cw-language";
function selectedLanguage() {
  try { return localStorage.getItem(key) === "en"; }
  catch { return false; }
}

export let english = selectedLanguage();
export function tr(zh: string, en: string) { return english ? en : zh; }
export function selectLanguage(language: string) {
  english = language === "en";
  try { localStorage.setItem(key, english ? "en" : "zh"); } catch { /* session only */ }
  if (typeof document !== "undefined") {
    document.documentElement.lang = tr("zh-CN", "en");
    document.title = tr("赛博工位", "Cyber Workspace");
  }
}

const common: Record<string,string> = {
  "Codex 组":"Codex", "反重力组":"Antigravity", "常驻团队":"Residents", "扩展工位":"Agents",
  "工作中":"Working", "待命":"Standby", "等你确认":"Needs input","已签退":"Signed out",
  "本轮结束 · 待命":"Turn ended · Standby", "提交结论并签退":"Result submitted",
  "30 分钟无新证据（超时离线）":"Timed out after 30 minutes", "时间无效":"Invalid time",
  "暂无新进展":"No recent activity", "上次中断":"Interrupted", "暂停服务":"Paused",
  "进度待核实":"Unverified", "未接入":"Disconnected", "进度未知":"Unknown progress",
  "近期无新活动（≥10 分钟）":"Inactive for 10 minutes", "未登记 Bot（灰色占位）":"Unregistered agent",
  "未归类":"Unassigned", "临时工位":"Temporary", "本轮已停止，等待下一步。":"Turn ended. Ready for the next step.",
  "等待确认下一步操作。":"Waiting for confirmation.", "会话已结束。":"Session ended.",
};
const sample: Record<string,string> = {
  "已整理命令行帮助示例":"Prepared CLI help examples","完成配置校验测试":"Completed configuration checks",
  "设计系统":"Design system", "开发工具":"Dev tools", "地图引擎":"Maps", "协调":"Lead",
  "设计":"Design","文档":"Guide","测试":"QA","巡检":"Ops","协调发布流程":"Release coordination",
  "质量保障":"Quality assurance","开发文档":"Documentation","界面设计":"Interface design","运行监测":"Monitoring",
  "渲染作业":"Render job","上次处理接口延迟检查":"Last task · API latency check",
  "优化缩放时的标注位置":"Adjusting labels at different zoom levels",
  "完成地图渲染基准测试":"Map rendering benchmark complete", "完成安装向导":"Setup wizard complete",
  "完成接口延迟检查":"API latency check complete", "完成键盘导航测试":"Keyboard navigation tests complete",
  "已结束本轮样式检查":"Style checks finished", "接口延迟检查":"API latency check",
  "整理版本发布清单":"Preparing the release checklist", "更新移动端的布局规范":"Updating mobile layout guidelines",
  "检查地图切片缓存命中率":"Checking map tile cache hits", "检查搜索索引的回归测试":"Checking search index regressions",
  "正在渲染示例区域":"Rendering a sample area", "添加组件交互测试":"Adding interaction tests",
  "生成接口文档索引":"Indexing API documentation", "等待确认命令行参数":"Waiting for CLI parameter review",
  "等待确认教程的演示代码":"Waiting for tutorial code review", "等待确认测试范围":"Waiting for test scope approval",
  "调整侧栏的明暗配色":"Adjusting sidebar contrast", "运行浏览器兼容性测试":"Testing browser compatibility",
};

// Live data is user-authored. Translate only structured system labels and the bundled demo.
export function localizeSnapshot(snapshot: CyberWorkspaceSnapshot, demo: boolean) {
  if (!english) return snapshot;
  const fields = new Set(["reason_label","group_label","label"]);
  return JSON.parse(JSON.stringify(snapshot, (field,value) => {
    if (typeof value !== "string" || !/[\u4e00-\u9fff]/.test(value)) return value;
    if (demo || fields.has(field)) {
      if (common[value]) return common[value];
      if (demo) return sample[value.replace(/。$/, "")] ?? value;
    }
    return value;
  })) as CyberWorkspaceSnapshot;
}

const actions: Record<string, string> = {
  查阅文件: "Read file",
  修改文件: "Edit file",
  写入文件: "Write file",
  查看目录: "Browse directory",
  查找文件: "Find files",
  检索代码: "Search code",
  检查图像: "Inspect image",
  查阅资料: "Research",
  修改笔记本: "Edit notebook",
  "运行 Python 测试": "Run Python tests",
  "运行 Python 脚本": "Run Python script",
  "检查 Python 代码": "Check Python code",
  运行前端测试: "Run frontend tests",
  构建前端: "Build frontend",
  检查代码规范: "Lint code",
  检查类型: "Check types",
  "检查 Git 差异": "Review Git diff",
  "检查 Git 状态": "Check Git status",
  查看提交记录: "Read commit history",
  提交代码: "Commit changes",
  推送代码: "Push changes",
  获取远端更新: "Fetch updates",
  请求网络接口: "Request API",
  执行远程操作: "Remote operation",
  "等待确认下一步操作。": "Waiting for confirmation.",
  "本轮已停止，等待下一步。": "Turn ended. Ready for the next step.",
};
export function stepText(s: string) {
  const [label, ...tail] = s.split(" · ");
  return [tr(label, actions[label] ?? label), ...tail].join(" · ");
}
