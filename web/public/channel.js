"use strict";
const $ = id => document.getElementById(id);
let english=false;
const tr=(zh,en)=>english?en:zh;
const labels = () => ( {start:tr("工作中","Working"),activity:tr("工作中","Working"),pulse:tr("工作中","Working"),turn_end:tr("本轮结束","Turn ended"),wait:tr("待确认","Needs input"),
  checkout:tr("已离开","Signed out"),interrupt:tr("已中断","Interrupted"),task_result:tr("已签退","Finished")});
const receipts = () => ( {queued:tr("等待设备领取","Queued for device"),delivered:tr("设备已收到，等待 Agent 领取","Delivered to device, awaiting agent"),claimed:tr("Agent 正在接收","Claimed by agent"),
  accepted:tr("Agent 已接收，执行结果请看后续回复","Accepted by agent. Check later replies for the result."),rejected:tr("Agent 拒绝了指令","Rejected by agent"),uncertain:tr("结果未知，请先核实，避免重复操作","Unconfirmed. Check before sending again."),
  expired:tr("指令已过期","Expired"),stale:tr("工位状态已变，指令未执行","Session changed. Instruction skipped.")});
const errors = () => ( {unauthorized:tr("令牌无效或未配置","Invalid or missing token"), forbidden:tr("当前令牌没有权限","Insufficient permissions"), already_sent:tr("该轮已有指令，请先查看回执","Already sent. Check the latest receipt."),
  stale_target:tr("工位已变化，请刷新后重新核对","Session changed. Refresh and check again."),invalid_request:tr("请求无效，或包含疑似凭据","Invalid request or possible credential detected.")});
let token="", owner=false, selected=null, version=0, poll=0, before=null, draftEvent=null;
const target = w => ({stream_id:w.stream_id,project_key:w.project_key});
const time = at => new Date(at*1000).toLocaleString(tr("zh-CN","en-US"),{hour12:false});
function error(msg="") { $("error").textContent=msg; $("error").hidden=!msg; }
function report(e) { error(errors()[e.message] || tr("连接失败，请检查网络和配置。","Cannot connect. Check network and settings.")); }
async function request(op, data={}) {
  const res=await fetch("/api/cyber-workspace/channel/"+op, {method:"POST",credentials:"same-origin",cache:"no-store",
    redirect:"error",headers:token==="@owner"?{"X-CW-Console":"1","Content-Type":"application/json"}:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify(data)});
  const result=await res.json();
  if(!res.ok) throw Error(result.detail);
  return result;
}
function el(tag, text, cls="") {
  const node=document.createElement(tag); node.textContent=text; node.className=cls; return node;
}
function clearReply() {
  $("body").textContent=""; $("reply").hidden=$("past").hidden=true; before=null;
  $("show").textContent=tr("查看最近回复","Latest reply");
}
function phaseInfo(w){
  const special={
    confirmed_running:[tr("持续运行","Still running"),"working"],
    observed_running:[tr("工作中","Working"),"working"],
    scheduled_sleep:[tr("计划休眠","Sleeping"),"sleeping"],
    wake_pending:[tr("等待恢复信号","Awaiting wake"),"sleeping"],
    wake_unverified:[tr("唤醒待核实","Wake unverified"),"check"],
    progress_unverified:[tr("状态待核实","Unverified"),"check"],
    idle_10m:[tr("暂无进度上报","No recent update"),"check"],
    timeout:[tr("状态待核实","Unverified"),"check"]
  };
  return special[w.reason]||[labels()[w.event],w.explicit_wait?"wait":w.effective||w.status];
}
function display(w) {
  const changed=selected?.event_id!==w?.event_id || selected?.replies_enabled!==w?.replies_enabled ||
    selected?.latest_reply_id!==w?.latest_reply_id;
  if(changed) {
    version++; clearReply(); $("receipt").textContent="";
    if(selected?.stream_id!==w?.stream_id || selected?.project_key!==w?.project_key) {
      $("prompt").value=""; draftEvent=null;
    }
  }
  selected=w;
  $("empty").hidden=!!w; $("card").hidden=!w;
  if(!w) return;
  $("project").textContent=w.project_key;
  $("identity").textContent=w.actor+" · "+w.device+" · "+new Date(w.at).toLocaleString(tr("zh-CN","en-US"));
  const systemText = {
    "本轮已停止，等待下一步。":"Turn ended. Ready for the next step.",
    "等待确认下一步操作。":"Waiting for confirmation.",
    "会话已结束。":"Session ended.",
    "本轮已中断。":"Turn interrupted.",
    "后台步骤仍在运行。":"A background step is still running.",
  };
  $("summary").textContent=english && w.summary_kind!=="explicit"?
    (systemText[w.summary]||w.summary):w.summary;
  if(w.wake_at||w.reason==="progress_unverified"||w.reason==="idle_10m"){
    $("summary").textContent=tr("上次上报 · ","Last report · ")+$("summary").textContent;
  }
  const date=at=>new Date(at).toLocaleString(tr("zh-CN","en-US"),{hour12:false});
  const evidence=[phaseInfo(w)[0],w.last_progress_at&&tr("最近进展 · ","Last progress · ")+date(w.last_progress_at),
    w.last_observed_at&&tr("最近观测 · ","Observed · ")+date(w.last_observed_at),
    w.wake_at&&tr("计划唤醒 · ","Scheduled wake · ")+date(w.wake_at)];
  const jobs=rows.filter(j=>j.source==="runner"&&j.parent_stream===w.stream_id&&j.project_key===w.project_key);
  for(const job of jobs)evidence.push(tr("后台作业 · ","Background job · ")+job.actor+" · "+phaseInfo(job)[0]);
  $("evidence").textContent=evidence.filter(Boolean).join("\n");
  const unsupported=["unassigned","temporary","multi-project"].includes(w.project_key);
  $("policy").hidden=!owner||unsupported;
  $("policy").textContent=w.server_enabled?tr("关闭项目回复","Disable replies"):tr("开启项目回复","Enable replies");
  $("show").disabled=!w.replies_enabled||!w.latest_reply_id;
  if($("show").disabled) $("show").textContent=w.replies_enabled?tr("暂无可查看的回复","No replies yet"):tr("该项目未开放回复","Replies disabled");
  $("send").hidden=!owner;
  const valid=!unsupported&&w.source!=="runner"&&!w.wake_at&&(w.status==="working"||w.event==="turn_end");
  $("submit").disabled=$("prompt").disabled=!valid;
  $("mode").textContent=w.status==="working"?tr("补充当前任务","Guide this turn"):tr("下一步指令","Next instruction");
  $("tip").textContent=!valid?tr("该状态暂不接收指令","Cannot send at this stage"):(draftEvent && draftEvent!==w.event_id)?
    tr("状态已变，编辑后重新核对","State changed. Review your message."):tr("10 分钟有效，保留原审批","Valid for 10 min \u00b7 approvals apply");
  if(owner) refreshReceipt(w,version);
}
async function refreshReceipt(w,n) {
  try {
    const {items}=await request("receipts",target(w));
    if(n===version && items.length) $("receipt").textContent=tr("最近指令 · ","Last instruction \u00b7 ")+receipts()[items[0].state]+" · "+time(items[0].created);
  } catch(e) { if(n===version) report(e); }
}
const requested = new URLSearchParams(location.hash.slice(1));
let focus = requested.has("stream") && requested.has("project") ? requested : null;
let rows=[];
function list() {
  const box=$("workers"), x=box.scrollLeft,y=box.scrollTop;
  box.replaceChildren();
  for (const w of rows) {
    const b=el("button","","worker"), row=el("span","","row");
    b.setAttribute("aria-pressed",String(selected?.stream_id===w.stream_id));
    const [label,tone]=phaseInfo(w);
    row.append(el("b",w.project_key),el("span",label,"badge "+tone));
    const online=Date.now()/1000-w.last_seen<15;
    b.append(row,el("span",w.actor,"meta"),el("span",w.device+(online?tr(" · 设备在线"," \u00b7 Online"):tr(" · 设备未连接"," \u00b7 Offline")),"meta"));
    b.onclick=()=>{focus=null;history.replaceState(null,"",location.pathname);error();display(w);list();};
    box.append(b);
  }
  box.scrollLeft=x;box.scrollTop=y;
}
async function refresh() {
  if(!token) return;
  const n=++poll;
  try {
    const result=await request("workers");
    if(n!==poll) return;
    owner=result.can_control; rows=result.items;
    $("login").hidden=true; $("desk").hidden=$("exit").hidden=false;
    $("count").textContent=tr("工位 · ","Sessions \u00b7 ")+rows.length;
    $("sync").textContent=(owner?tr("控制","Control"):tr("只读","Read only"))+" · "+new Date().toLocaleTimeString(tr("zh-CN","en-US"));
    if (focus) {
      const match=rows.find(w=>w.stream_id===focus.get("stream")&&w.project_key===focus.get("project"));
      display(match||null);
      error(match?"":tr("原工位未连接或项目已变化。请核对后手动选择。","Linked session unavailable or moved. Check before selecting a session."));
    } else display(rows.find(w=>w.stream_id===selected?.stream_id)||rows[0]||null);
    list();
  } catch(e) {
    if(n===poll) { $("sync").textContent=tr("更新中断","Disconnected"); report(e); if(e.message==="unauthorized") disconnect(); }
  }
}
function disconnect() {
  token=""; owner=false; rows=[]; version++;poll++;display(null);clearReply();list();
  $("desk").hidden=$("exit").hidden=true; $("login").hidden=false; $("sync").textContent="";
  $("prompt").value=""; $("receipt").textContent="";
}
async function show(older) {
  const n=version, w=selected;
  if(!older && !$("reply").hidden) { clearReply();return; }
  try {
    const {items}=await request("replies",{...target(w),...(older?{before_seq:before}:{})});
    if(n!==version)return;
    if(!items.length){ $("past").hidden=true;error(tr("没有更多可查看的回复。","No older replies."));return; }
    error();const r=items[0];before=r.seq;
    $("stamp").textContent=time(r.created)+(r.event_id===w.event_id?tr(" · 本轮回复"," \u00b7 Current reply"):tr(" · 历史回复"," \u00b7 Earlier reply"));
    $("body").textContent=r.text; $("reply").hidden=$("past").hidden=false; $("show").textContent=tr("收起回复","Hide reply");
  } catch(e){report(e);}
}
function setLanguage(value){
  english=value==="en";
  $("language").value=english?"en":"zh";
  document.documentElement.lang=tr("zh-CN","en");
  document.title=tr("工位消息","Messages");
  document.querySelectorAll("[data-en]").forEach(node=>{
    node.dataset.zh ??= node.textContent;
    node.textContent=tr(node.dataset.zh,node.dataset.en);
  });
  $("language").setAttribute("aria-label",tr("语言","Language"));
  document.querySelector(".brand").setAttribute("aria-label",tr("返回赛博工位","Back to workspace"));
  $("prompt").placeholder=tr("只会发给所选工位","Sent only to this session");
  version++; clearReply(); error();
  if(selected){display(selected);list();refresh();}
}
try { setLanguage(localStorage.getItem("cw-language")||"en"); } catch { setLanguage("zh"); }
$("language").onchange=e=>{
  const value=e.target.value;
  try { localStorage.setItem("cw-language",value); } catch { /* session only */ }
  setLanguage(value);
};
window.addEventListener("storage",e=>{if(e.key==="cw-language")setLanguage(e.newValue);});
$("login").onsubmit=e=>{e.preventDefault();error();token=$("token").value.trim();$("token").value="";refresh();};
$("exit").onclick=()=>{const hosted=token==="@owner";disconnect();error();if(hosted)location.assign("/")};
fetch("/api/cyber-workspace/session",{cache:"no-store"}).then(r=>r.json()).then(s=>{
  if(s.owner){token="@owner";refresh()}else if(s.protected){location.assign("/login.html?next=messages")}
}).catch(()=>{});
$("show").onclick=()=>show(false);
$("past").onclick=()=>show(true);
$("refresh").onclick=()=>{error();refresh();};
$("policy").onclick=async()=>{
  const w=selected, enabled=!w.server_enabled;
  if(!enabled&&!confirm(tr("关闭 ","Disable replies for ")+w.project_key+tr(" 所有工位的回复读取，并清除此项目已同步的回复？"," and clear all synced replies for this project?")))return;
  try{await request("policy",{project_key:w.project_key,enabled});error();await refresh();}catch(e){report(e);}
};
$("prompt").oninput=()=>{draftEvent=selected?.event_id;};
$("send").onsubmit=async e=>{
  e.preventDefault();
  const w=selected, text=$("prompt").value.trim();
  if(!w||!text||draftEvent!==w.event_id){error(tr("工位已变化，请核对并重新编辑指令。","Session changed. Review and edit your message."));return;}
  if(!confirm(tr("发给 ","Send to ")+w.project_key+" · "+w.actor+tr("（"," (")+w.device+tr("）？\n\n",")?\n\n")+text))return;
  const id=crypto.randomUUID().replaceAll("-","");
  try{
    await request("send",{...target(w),expected_event_id:w.event_id,id,text,mode:w.status==="working"?"steer":"next"});
    if(selected?.stream_id===w.stream_id && $("prompt").value.trim()===text) $("prompt").value="";
    error();await refresh();
  }catch(ex){report(ex);}
};
window.addEventListener("pagehide",disconnect);
setInterval(()=>{ if(!$("desk").hidden && !document.hidden)refresh(); },5000);

document.addEventListener("visibilitychange",()=>{ if(!$("desk").hidden && !document.hidden)refresh() });
