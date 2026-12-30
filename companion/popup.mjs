import "./quota-core.js";
import {pattern} from "./route.mjs";
const $=id=>document.getElementById(id);
const rights={origins:[pattern]},quotaRights={...rights,permissions:["scripting"]};
const captions={
  waiting:"等待打开官方用量页",synced:"上次已同步至 WebAGY",paused:"已关闭",
  unreadable:"未识别两张卡片，请核对用量页后重新识别",
  changed:"账号位置变化，请在桌面用量设置中清除来源",
  "other-profile":"已绑定其他 Chrome 资料，请先在桌面清除来源",
  blocked:"本机已停止接收，请在桌面用量设置中恢复",
  "cannot-read":"未能读取，请检查站点权限并重新识别",
  stale:"已忽略旧读数，请重试",unavailable:"未连接本机宿主，请在桌面用量设置中检查",
  invalid:"本机拒绝了这条用量记录，请更新 WebAGY"
};
const followText={
  unavailable:"无法连接本机宿主",invalid:"回执无效或已使用",stale:"页面已切换，请重试",
  conflict:"关联冲突，已保留旧关联",paired:"已关联本机对话",seen:"已识别页面",clear:"等待打开已保存的对话"
};
const mirrorText={
  "bad-shape":"页面数据格式变化，未替换记录",unstable:"对话还在变化，已保留上次记录",
  "need-sidebar":"未匹配本机任务，请展开左侧栏",timeout:"本次核对已超时，请回到对话后重新同步",
  waiting:"等待已保存的 Gemini 对话处于前台",checking:"正在核对当前侧栏…",missing:"没有识别到可见对话行，已保留本机列表",
  switching:"地址和选中行不一致，请等页面切换完成",loading:"侧栏仍在加载，正在等待稳定列表",
  "no-title":"已找到链接，未读到可见标题","no-link":"已看到对话行，但没有可核对的链接或选中标记",
  "too-many":"侧栏超过 160 条，未替换本机列表","wrong-slot":"侧栏和页面的账号位置不一致",
  "other-profile":"同步来源不同，请在桌面核对来源",unavailable:"无法连接本机宿主",
  stale:"上一份数据已过时，请重新同步",invalid:"本机未接收，请检查工作台版本","cannot-read":"暂时无法识别侧栏",
  unconfirmed:"本机尚未接收到当前扩展的数据，请重新同步"
};
async function mirrorFeedback(state,active,generation){
  if(!active)return;
  let data;
  try{data=(await chrome.runtime.sendMessage("mirror-status"))?.ok;}catch{}
  if(generation!==token)return;
  const el=$("mirror-status"),note=mirrorText[state.chatState];
  if(data?.status!=="verified"){
    el.textContent=note||mirrorText[data?.status]||mirrorText.unavailable;
    el.dataset.level="alert";return;
  }
  const when=new Date(data.at).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
  const current=data.seq===state.chatSeq&&["mirrored","partial","task-only","observed"].includes(state.chatState);
  const count=(data.tasks?(data.turns-data.tasks?data.turns-data.tasks+" 轮 + ":"")+data.tasks+" 个任务":data.turns+" 轮")+" / "+data.calls+" 次";
  const prefix=state.chatState==="observed"?"已观察 WebAGY 提问":state.chatState==="task-only"?"已按任务路径核对，标题待同步":data.partial?"仅核对当前对话":"本机已核对";
  el.textContent=current?prefix+" · "+data.count+" 条对话 · 已核对 "+count+(data.estimated?" · 自动匹配 "+data.estimated+" 次":"")+" · "+when:
    (note||"等待当前对话同步")+"。上次成功 "+when+"，共 "+data.count+" 条对话";
  el.dataset.level=current?"ok":state.chatState==="checking"?"":"alert";
}
let busy=false,token=0,pinTarget=null,expireTimer,mirrorTimer;
const shortcut=chrome.commands?.getAll().then(all=>all.find(c=>c.name==="refresh-usage")?.shortcut||"").catch(()=>"");
const hints={
  loading:"后台读取中，聊天页保持原位…",ended:"已停止后台观察。按快捷键可再次打开。",
  missing:"页面没有显示两张可识别的额度卡，已停止。请检查这个固定页。",
  timeout:"页面没有及时返回，已停止。可按快捷键再试一次。",
  cooldown:"两次更新至少间隔 15 秒。",failed:"更新失败，请检查权限、本机宿主或用量页。",
  ambiguous:"存在多个固定用量页。请在目标页开启下方开关再试。",
  unexpected:"页面或账号位置已变化。请核对固定页后重试。",
  "check-source":"请先检查本机接收状态及账号位置，再在用量页点「重新识别」。",
  window:"请在普通 Chrome 窗口内操作。"
};
const clock=at=>new Date(at).toLocaleTimeString("zh-CN",{hour12:false});
async function pinStatus(usage){
  if(!usage||!chrome.storage.session)return {};
  const {usagePin:p,usageNavigation:job}=await chrome.storage.session.get(["usagePin","usageNavigation"]);
  const loading=job?.at||p?.requested;
  if(loading&&Date.now()-loading<45000)return {on:true,text:"正在连接固定页，可随时关闭。"};
  if(loading)return {text:"后台读取已超时。"};
  if(p){
    const t=await chrome.tabs.get(p.tabId).catch(()=>null);
    const prefix=t?.frozen?"页面已冻结，观察暂停":!t||t.discarded||!t.pinned?"页面不可用，请关闭此开关":
      t.active?"用量页在前台":"正在后台观察";
    const changed=p.changes?"后台变化 "+p.changes+" 次，最近 "+clock(p.when):"尚未收到后台百分比变化";
    const visible=p.visibleWhen?"。前台变化 "+clock(p.visibleWhen):"";
    const reset=p.clockWhen?"。重置时间更新于 "+clock(p.clockWhen):"";
    return {on:true,text:prefix+"。"+changed+visible+reset+"。"};
  }
  const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true,pinned:true,url:pattern});
  const can=tab?.pinned&&tab.active&&!tab.incognito&&!tab.discarded&&!tab.frozen&&!tab.pendingUrl&&
    tab.status==="complete"&&globalThis.WebAGYQuota?.slot(tab.url)!=null;
  return can?{id:tab.id,text:"可开启 · 只授权当前固定页，关闭后可再次选择。"}:
    {text:"开启后会在后台固定用量页，不切走当前对话。"};
}
function tell(msg=""){
  $("error").textContent=msg;
  $("error").hidden=!msg;
}
async function render(){
  const generation=++token;
  const [state,site,script]=await Promise.all([
    chrome.storage.local.get(["enabled","status","usageEnabled","usageStatus","chatEnabled","chatState","chatStateAt","chatSeq","chatQuestions","chatTasks","chatAuto","restorePin","usageSlot"]),
    chrome.permissions.contains(rights),chrome.permissions.contains({permissions:["scripting"]})
  ]);
  const usage=!!(state.usageEnabled&&site&&script),follow=!!(state.enabled&&site);
  const pin=await pinStatus(usage).catch(()=>({text:"暂时无法检查固定标签。"}));
  const feedback=usage?(await chrome.storage.session?.get("usageFeedback"))?.usageFeedback:null;
  const key=await shortcut;
  if(generation!==token)return;
  const code=state.usageStatus||"waiting";
  $("usage-state").textContent=usage?(captions[code]||captions.waiting):"未启用";
  $("usage-state").dataset.level=!usage||code==="waiting"?"":code==="synced"?"ok":"alert";
  const mirror=!!(state.chatEnabled&&site&&script);
  clearTimeout(mirrorTimer);
  if(mirror&&state.chatState==="checking"){
    const left=10500-(Date.now()-(state.chatStateAt||0));
    if(left>0&&left<=10500)mirrorTimer=setTimeout(render,left+10);
    else state.chatState="timeout";
  }
  $("mirror-status").textContent=mirror?(mirrorText[state.chatState]||"正在向本机核对…"):"未启用";
  $("mirror-status").dataset.level="";
  void mirrorFeedback(state,mirror,generation);
  $("mirror").setAttribute("aria-checked",String(mirror));
  $("mirror-retry").hidden=!mirror;
  $("auto-row").hidden=!mirror||!state.chatQuestions;
  $("auto").disabled=busy||!mirror||!state.chatQuestions;
  $("auto").checked=mirror&&!!state.chatQuestions&&state.chatAuto!==false;
  $("tasks-row").hidden=!mirror;
  $("tasks").disabled=busy||!mirror;
  $("tasks").checked=mirror&&state.chatTasks===true;
  $("questions-row").hidden=!mirror;
  $("questions").disabled=busy||!mirror;
  $("questions").checked=mirror&&state.chatQuestions===true;
  $("status").textContent=follow?(followText[state.status]||"等待本机响应"):"未启用";
  $("usage").setAttribute("aria-checked",String(usage));
  $("toggle").setAttribute("aria-checked",String(follow));
  $("retry").hidden=!usage;
  $("sync").hidden=!follow;
  $("revoke").hidden=!(site||script||state.enabled||state.usageEnabled||state.chatEnabled);
  document.querySelectorAll("button").forEach(el=>el.disabled=busy);
  $("pin-panel").hidden=!usage;
  const note=$("quick-note");
  clearTimeout(expireTimer);
  let result=feedback?.code;
  const age=Date.now()-(feedback?.at||0);
  if(result==="loading"&&age>=45000)result="timeout";
  if(result==="cooldown"&&age>=15000)result="";
  if(result==="loading"||result==="cooldown")
    expireTimer=setTimeout(render,Math.max(100,(result==="loading"?45000:15000)-age+50));
  $("quick").disabled=busy||!usage||result==="loading";
  $("shortcut").textContent=key||"快捷键未分配";
  $("shortcut").title="可在 chrome://extensions/shortcuts 修改";
  note.textContent=result==="sampled"?"已于 "+clock(feedback.at)+" 读取固定页。再次按键可刷新。":
    hints[result]||"不切走当前标签。首次在后台固定一页，以后按一次刷新一次。";
  note.dataset.level=!result||result==="ended"||result==="loading"?"":result==="sampled"?"ok":"alert";
  $("pin").setAttribute("aria-checked",String(!!pin.on));
  pinTarget=pin.id;
  $("pin").disabled=busy||!usage;
  $("remember").checked=!!state.restorePin;
  $("remember").disabled=busy||!usage||(!state.restorePin&&(!Number.isInteger(state.usageSlot)||code!=="synced"));
  $("remember-row").title=$("remember").disabled?"请先按一次后台更新用量":"只接回 Chrome 自己恢复的唯一固定用量页，不会自动新建或刷新";
  $("pin-state").textContent=pin.text||"";
  $("pin-state").dataset.level=pin.on?"ok":"";
}
async function apply(msg,request){
  if(busy)return;
  busy=true;tell();
  document.querySelectorAll("button").forEach(el=>el.disabled=true);
  try{
    // permissions.request must be the first asynchronous operation of a click.
    if(request&&!await chrome.permissions.request(request))return tell("未获得权限，功能保持关闭。");
    const r=await chrome.runtime.sendMessage(msg);
    if(!r?.ok&&msg!=="refresh-usage")tell(msg.startsWith("pin-on:")?"请在已固定的用量页等两档读数同步完成，再开启后台同步。":"操作未完成，请检查扩展和站点权限。");
    if(msg==="revoke"&&await chrome.permissions.contains(rights))tell("请在 Chrome 的扩展详情中核对网站访问权限。");
  }catch{tell("暂时无法完成操作，请重试或在 Chrome 管理扩展。");}
  finally{busy=false;await render();}
}
function toggle(id,name,access){
  $(id).onclick=()=>$(id).getAttribute("aria-checked")==="true"
    ?apply(name+"-off"):apply(name+"-on",access);
}
toggle("usage","usage",quotaRights);
toggle("toggle","follow",rights);
toggle("mirror","mirror",quotaRights);
$("auto").onchange=()=>apply($("auto").checked?"auto-on":"auto-off");
$("tasks").onchange=()=>apply($("tasks").checked?"tasks-on":"tasks-off");
$("questions").onchange=()=>apply($("questions").checked?"questions-on":"questions-off");
$("mirror-retry").onclick=()=>apply("mirror-refresh");
$("pin").onclick=()=>{
  if($("pin").getAttribute("aria-checked")==="true")return apply("pin-off");
  return apply(Number.isInteger(pinTarget)?"pin-on:"+pinTarget:"refresh-usage");
};
$("remember").onchange=()=>apply($("remember").checked?"remember-on":"remember-off");
$("retry").onclick=()=>apply("usage-retry");
$("quick").onclick=()=>apply("refresh-usage");
$("sync").onclick=()=>apply("refresh");
$("revoke").onclick=()=>apply("revoke");
chrome.storage.onChanged.addListener(render);
chrome.permissions.onRemoved.addListener(render);
render().catch(()=>tell("无法读取扩展状态，请重新打开。"));
