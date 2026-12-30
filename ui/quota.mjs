import {icon} from './icons.mjs';
// The only input is the small snapshot returned by the desktop pipe.
// The desktop clock can age a reading, but it cannot predict the next percentage.
const spans=[5*3600000,168*3600000];
const labels=["5 小时","每周"];
const pad=n=>String(n).padStart(2,"0");
const stamp=ms=>{
  const d=new Date(ms);
  return (d.getMonth()+1)+" 月 "+d.getDate()+" 日 "+pad(d.getHours())+":"+pad(d.getMinutes());
};
const percent=bp=>Number((bp/100).toFixed(2))+"%";
const messages={
  empty:"等待 Chrome 同步",waiting:"等待打开官方用量页",blocked:"本机已停止接收",paused:"扩展已关闭用量同步",
  unreadable:"未识别到两张用量卡片",changed:"账号位置已变化，读数已隐藏",error:"暂时无法读取本机用量"
};
let snapshot={status:"empty",host:"unknown"},busy=false,revision=0,lastCall=0;
export function setLastCall(ms){lastCall=Number.isSafeInteger(ms)?ms:0;}
// Only a direct user gesture on the desktop may open the official page.
// There is no timer, tab controller, dedicated window or site request here.
export function usageShortcut(event,isolated=false){
  return !isolated&&event.isTrusted===true&&event.button===0&&event.ctrlKey===true&&
    !event.altKey&&!event.metaKey&&!event.shiftKey;
}
function duration(ms){
  let s=Math.max(0,Math.ceil(ms/1000));
  const days=Math.floor(s/86400),hours=Math.floor(s/3600)%24,minutes=Math.floor(s/60)%60;
  s%=60;
  return {
    clock:(days?days+" 天 ":"")+pad(hours)+":"+pad(minutes)+":"+pad(s),
    short:days?days+"d"+hours+"h":hours?hours+"h"+pad(minutes)+"m":minutes?minutes+"m"+pad(s)+"s":s+"s"
  };
}
export function quotaView(state,now=Date.now()){
  const host=state?.host||"unknown";
  const ready=host==="registered"||host==="isolated";
  const valid=state?.status==="synced"&&Number.isSafeInteger(state.at)&&state.at>0&&state.at<=now+60000&&
    Array.isArray(state.windows)&&state.windows.length===2&&state.windows.every((w,i)=>
      w&&Number.isInteger(w.used)&&w.used>=0&&w.used<=10000&&
      (w.reset===null||Number.isSafeInteger(w.reset)&&w.reset>0&&w.reset<=state.at+spans[i]+120000));
  const synced=ready&&valid;
  const minutes=synced?Math.max(0,Math.floor((now-state.at)/60000)):0;
  const age=minutes<1?"刚刚":minutes<60?minutes+" 分钟前":minutes<1440?Math.floor(minutes/60)+" 小时前":Math.floor(minutes/1440)+" 天前";
  const rows=labels.map((title,i)=>{
    const w=synced?state.windows[i]:null;
    const past=!!w&&now>=(w.reset??(state.at+spans[i]));
    const live=w&&!past,rem=live?10000-w.used:null;
    const left=live&&w.reset?duration(w.reset-now):null;
    const tone=!live?"muted":rem<=1000?"low":rem<=2500?"warn":"good";
    const reset=past?(w.reset?"已到上次重置时间，待同步":"读数已过期，待同步"):!w?"等待读数":!w.reset?"网页未给出可确认的重置时间":stamp(w.reset)+" 重置";
    return {title,past,live:!!live,rem,tone,left,reset,used:live?percent(w.used):"—",remaining:live?percent(rem):"—"};
  });
  const message=synced?"最近同步 · "+age:state?.status==="blocked"?messages.blocked:
    host==="missing"?"未注册 Chrome 本机宿主":host==="conflict"?"本机宿主注册冲突":host==="unavailable"?"无法检查本机宿主":
    messages[state?.status]||messages.error;
  const newer=synced&&lastCall>state.at;
  return {rows,message:message+(newer?" · 之后有新调用":""),host,ready,synced,age,newer,
    stale:newer||minutes>=15,at:synced?stamp(state.at):"",status:state?.status};
}
let pendingClick=0,replyNote=null,immediate=null;
const clickText={
  offline:"未连接 Chrome，请检查 WebAGY 扩展和用量同步",off:"用量同步已关闭",busy:"固定页正在更新，请稍候",
  loading:"正在后台读取用量…",waiting:"正在连接 Chrome…",sampled:"已从官方用量页重新读取",window:"没有可用的普通 Chrome 窗口",
  ambiguous:"有多个固定用量页，请先在扩展里指定一个",unexpected:"固定页或账号位置已变化，请在扩展里核对",
  missing:"未能识别用量卡片，保留上次读数",ended:"固定页已关闭或取消固定",timeout:"未收到新读数，保留上次结果",
  cooldown:"请在上次点击 15 秒后再刷新",failed:"未能刷新，保留上次结果","check-source":"请先在 Chrome 扩展中同步一次官方用量页"
};
export function quotaClickAllowed(event,isolated=false){
  return !isolated&&event.isTrusted===true&&event.button===0&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey;
}
export function refreshButton(top=false){
  return '<button data-do="quota-refresh" id="'+(top?'quota-now':'quota-again')+'" class="quota-refresh '+(top?'ico':'btn')+
    '" aria-label="后台刷新 Gemini Web 用量" title="在 Chrome 后台刷新官方用量页">'+icon("sync",top?14:15)+(top?"":"刷新用量")+"</button>";
}
export async function clickQuota(rpc,notify){
  if(pendingClick)return;
  pendingClick=-1;replyNote=notify;immediate=null;
  paintQuota();
  try{
    const r=await rpc("quota-refresh",{gesture:true});
    if(!["waiting","loading"].includes(r.status)){
      pendingClick=0;replyNote=null;
      const text=clickText[r.status]||clickText.failed;
      immediate={text,until:Date.now()+8000};
      paintQuota();notify(text);return;
    }
    pendingClick=r.at;
    await refreshQuota(rpc,true);
  }catch{
    pendingClick=0;replyNote=null;paintQuota();notify(clickText.failed);
  }
}
function feedback(now){
  const event=snapshot.refresh;
  if(pendingClick>0&&(event?.at===pendingClick&&!["waiting","loading"].includes(event.status)||now-pendingClick>52000)){
    const text=clickText[event?.at===pendingClick?event.status:"timeout"]||clickText.failed;
    pendingClick=0;replyNote?.(text);replyNote=null;
  }
  const busy=!!pendingClick||!!(event&&["waiting","loading"].includes(event.status)&&now-event.at<51000);
  for(const id of ["quota-now","quota-again"]){
    const el=document.getElementById(id);
    if(!el)continue;
    el.disabled=busy;el.setAttribute("aria-busy",String(busy));
    el.title=busy?clickText.loading:"在 Chrome 后台刷新官方用量页";
  }
  return busy?clickText.loading:immediate?.until>now?immediate.text:
    event&&now-event.at<60000?clickText[event.status]||"":"";
}
export function quotaToolbar(){
  return '<div id="quota-anchor" class="stat"><button id="quota-button" data-do="preferences" data-value="usage" aria-describedby="quota-hover" aria-label="Gemini Web 用量设置"></button>'+
    '<div role="tooltip" id="quota-hover"></div></div>'+refreshButton(true);
}
function ring(row){
  return `<svg class="quota-ring" width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
    <circle cx="8" cy="8" r="6.2" fill="none" stroke="#c7c9cc" stroke-width="2.4"></circle>
    <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="2.4" transform="rotate(-90 8 8)" pathLength="100" stroke-dasharray="${(row.rem??0)/100} 100"></circle></svg>`;
}
function replace(el,html){
  if(el&&el._previousHTML!==html){
    el.innerHTML=html;
    el._previousHTML=html;
  }
}
export function paintQuota(state=snapshot,now=Date.now()){
  snapshot=state;
  const view=quotaView(snapshot,now),button=document.getElementById("quota-button");
  view.refreshNote=feedback(now);
  if(button){
    const {rows,message,synced,stale}=view;
    const title=rows.map(r=>r.title+(r.live?"剩余 "+r.remaining:r.past?"待同步":"未同步")).join("，");
    button.setAttribute("aria-label","Gemini Web · "+title+"。"+message+"。点击管理用量，Ctrl 加单击打开官方用量页");
    button.classList.toggle("old-reading",stale);
    replace(button,rows.map((r,i)=>`<span class="quota-indicator ${r.tone}">${ring(r)}<span class="q-name">${i?"G周":"G5h"}</span><strong>${r.remaining}</strong>${r.left?'<span class="q-time">'+r.left.short+'</span>':""}</span>`).join('<span class="v"></span>'));
    replace(document.getElementById("quota-hover"),'<div class="q-hd">Gemini Web<span>剩余额度</span></div>'+
      rows.map(r=>`<div class="q-line ${r.tone}">${ring(r)}<b>${r.title}</b><strong>${r.live?r.remaining:r.past?"待同步":"—"}</strong>
        <small>${r.reset}</small><time>${r.left?.clock||""}</time></div>`).join("")+
      '<div class="q-note">'+message+(synced?" · "+view.at:"")+
      '<br>'+(view.refreshNote||'点击刷新图标或在 Chrome 按 Ctrl+Shift+Y 后台更新。关页后保留快照和倒计时。')+'<br>单击查看设置 · <b>Ctrl + 单击</b> 打开官方用量页 ↗</div>');
  }
  document.getElementById("usage-panel")?.paintLimits?.(view);
  return view;
}
export async function refreshQuota(rpc,force=false){
  if(!force&&busy)return;
  busy=true;
  const request=++revision;
  try{
    const v=await rpc("quota-status");
    if(revision===request)paintQuota(v);
  }catch{if(revision===request)paintQuota({status:"error"});}
  finally{if(revision===request)busy=false;}
}
export function startQuota(rpc,smoke){
  if(smoke)return;
  const poll=()=>{if(!document.hidden)refreshQuota(rpc);};
  poll();
  setInterval(poll,2000);
  setInterval(()=>{if(!document.hidden)paintQuota();},1000);
  document.addEventListener("visibilitychange",poll);
  window.addEventListener("focus",poll);
}
