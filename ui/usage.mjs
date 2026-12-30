import {labels} from "./computer.mjs";
import {paintQuota,refreshQuota,setLastCall,refreshButton} from "./quota.mjs";
import {esc,opName} from "./view.mjs";
const key="webagy.limits.1";
const n=v=>Number(v).toLocaleString("zh-CN");
export function limits(raw){
  const text=raw.replaceAll("％","%").replace(/\s+/g," ");
  const a=[...text.matchAll(/(?:(?<!\d)5[\s-]*(?:小时|h(?:ours?)?)|five[- ]hour|current usage|当前用量|weekly|每周|本周|周限)/ig)];
  if(a.length!==2)return null;
  const pair=[];
  for(const [i,match] of a.entries()){
    const part=text.slice(match.index,a[i+1]?.index);
    const nums=[...part.matchAll(/(-?\d+(?:\.\d+)?)\s*%/g)];
    if(nums.length!==1||+nums[0][1]>100||+nums[0][1]<0)return null;
    const pos=/week|周/i.test(match[0])?1:0;
    const remaining=/剩余|remaining|left/i.test(part);
    if(remaining&&/已用|已使用|used/i.test(part))return null;
    pair[pos]=remaining?Number((100-nums[0][1]).toFixed(6)):+nums[0][1];
  }
  return pair[0]!=null&&pair[1]!=null?pair:null;
}
export async function mountUsage(el,rpc,w,smoke){
  let rec;
  try{if(!smoke)rec=JSON.parse(localStorage.getItem(key));}catch{}
  el.innerHTML=`<section class="pref-group" id="quota-settings">
    <div class="row usage-head"><h3>Gemini Web</h3><span class="flex" id="quota-message"></span>
    ${refreshButton()}<button id="open-usage" class="link">打开官方用量页 ↗</button></div>
    <div id="refresh-note" role="status"></div>
    <div id="limits" class="pref-box"></div>
    <p id="limit-caption" class="usage-explain"></p>
    <details id="quota-setup">
      <summary>Chrome 扩展与同步设置</summary>
      <div class="pref-box">
        <div class="pref-row"><div class="pref-label"><div id="quota-host"></div><p>仅连接当前 Windows 用户，供用量、对话列表和对话跟随共用。</p></div>
          <button class="btn" id="quota-reg" disabled>检查中</button></div>
        <div class="pref-row"><div class="pref-label"><div>加载 WebAGY 扩展</div><p>在 Chrome 扩展管理页加载已解压的目录。若已安装，重新加载即可。开启「用量同步」。在普通 Chrome 窗口按 Ctrl+Shift+Y 即可后台固定或刷新用量页。</p></div>
          <button id="quota-path" class="btn">复制扩展目录</button></div>
        <div class="pref-row"><div class="pref-label"><div>接收额度读数</div><p>停止接收会清除自动读数。换账号后请先清除来源，再在目标用量页点扩展的「重新识别」。</p></div>
          <div class="row wrap"><button class="btn" id="quota-block">停止接收</button><button class="btn" id="quota-forget">清除来源</button></div></div>
      </div>
      <div id="quota-confirm" hidden><p></p><div class="row"><button class="btn primary" id="quota-yes">确认</button><button class="btn" id="quota-cancel">取消</button></div></div>
      <p class="usage-explain">Chrome 按整个 Gemini 站点授权。用量同步仅读取官方用量页的两档数字和重置时间。对话列表和对话跟随需另开，不读取账号身份。同一位置换账号无法自动辨别。要收回网站权限，请在扩展中点击「全部关闭并撤销网站权限」。</p>
    </details>
    <p id="quota-note" class="usage-explain" role="status" hidden></p>
    <div class="manual-row"><button id="update-limit" class="link">离线备用记录</button><span id="manual-indicator"></span></div>
    <div id="limit-edit" hidden><p>可单独保存已用百分比供离线参考。备用记录不会更新顶栏，也不会覆盖 Chrome 读数。</p>
    <input id="limit-paste" class="text" placeholder="粘贴包含 5 小时、每周及百分比的文字" maxlength="2000">
    <div class="row wrap">${["5 小时","每周"].map((t,i)=>`<label>${t}已用 <input type="number" min="0" max="100" step="any" id="limit-${i}"> %</label>`).join("")}
    <button id="save-limit" class="btn primary">保存</button><button id="clear-limit" class="link">清除</button></div><small id="limit-info">保存前请核对已用与剩余。仅保留数字和记录时间。</small></div>
    </section><section class="pref-group"><div class="row wrap meter-toolbar"><h3 class="flex">本机操作次数</h3>
      <select aria-label="本机统计时段" id="meter-period"><option value="all">全部时间</option><option value="5h">近 5 小时</option><option value="24h">近 24 小时</option><option value="7d">近 7 天</option></select>
      <button id="meter-ledger" data-do="ledger" data-value="all" class="link">调用记录</button><button id="meter-refresh" class="link">更新统计</button></div><div id="meter-results"></div></section>`;
  const $=q=>el.querySelector(q);
  function note(msg){
    $("#quota-note").hidden=!msg;
    $("#quota-note").textContent=msg;
  }
  let view,decision="";
  const actions={
    register:["注册本机宿主","将在当前 Windows 用户下登记本安装目录的 Chrome 本机通信宿主，不会安装扩展。"],
    unregister:["撤销本机注册","将断开这份安装的 Chrome 本机通信，包括对话跟随。不会改变网站权限、现有 MCP 连接或工作授权。"],
    block:["停止接收","将阻止这个工作台接收用量，并清除自动读数。还可在 Chrome 扩展中关闭读取。"],
    allow:["恢复接收","允许本机重新接收读数。请在用量页点击扩展的「重新识别」。"],
    forget:["清除来源","清除自动读数和来源限制。下一组读数将重新确定同步来源。"]
  };
  function ask(action){
    decision=action;
    $("#quota-confirm").hidden=!action;
    if(!action)return;
    $("#quota-confirm p").textContent=actions[action][1];
    $("#quota-yes").textContent=actions[action][0];
    $("#quota-cancel").focus();
    $("#quota-confirm").scrollIntoView({block:"nearest"});
  }
  $("#quota-cancel").onclick=()=>ask("");
  $("#quota-yes").onclick=async e=>{
    if(!decision||!e.isTrusted&&!smoke)return;
    const action=decision,button=e.currentTarget;
    button.disabled=true;
    try{
      await rpc("quota-control",{action,confirm:true});
      if(!el.isConnected)return;
      await refreshQuota(rpc,true);
      ask("");
      note(["forget","allow","register"].includes(action)?"已完成。请在 Chrome 用量页点击扩展的「重新识别」。":"已完成。Chrome 的扩展开关和网站权限仍由你管理。");
    }catch(err){if(el.isConnected)note(err.message);}
    finally{button.disabled=false;}
  };
  $("#quota-reg").onclick=()=>ask(view.host==="registered"?"unregister":"register");
  $("#quota-block").onclick=()=>ask(view.status==="blocked"?"allow":"block");
  $("#quota-forget").onclick=()=>ask("forget");
  $("#quota-path").onclick=async e=>{
    if(!e.isTrusted||smoke)return;
    try{await rpc("copy",{text:await rpc("companion-path")});note("已复制。到 Chrome 扩展管理页选择「加载已解压的扩展程序」。");}
    catch(err){note(err.message);}
  };
  $("#open-usage").onclick=async e=>{
    if(!e.isTrusted||smoke)return;
    try{await rpc("open-usage",{gesture:true});}
    catch{note("请在装有 WebAGY 扩展的 Chrome 中打开 Gemini 设置里的「用量限额」。");}
  };
  function text(q,v){const node=$(q);if(node.textContent!==v)node.textContent=v;}
  let lastLimits="";
  el.paintLimits=next=>{
    view=next;
    const {rows,ready,synced,host,message,status,stale}=view;
    const fallback=!!rec&&!synced&&status==="empty";
    const values=rows.map((r,i)=>{
      const manual=fallback?rec?.values?.[i]:null;
      const useManual=Number.isFinite(manual)&&manual>=0&&manual<=100;
      const ok=useManual||r.live;
      const used=useManual?n(manual)+"%":r.used,rem=useManual?n(100-manual)+"%":r.remaining;
      const detail=useManual?"离线参考 · "+used+" 已用":r.live?used+" 已用":r.past?"待同步":"等待同步";
      const subtitle=useManual?"无重置时间":r.live?r.reset:r.past?"上次记录已过期":"";
      return `<div class="pref-row quota ${r.tone}"><div class="pref-label"><div>${r.title}限额</div><p>${detail}</p></div>
        <div class="quota-detail"><div><b>${ok?"剩余 "+rem:"—"}</b><time>${r.left?r.left.clock+" 后重置":""}</time></div>
        <progress value="${useManual?100-manual:r.live?r.rem/100:0}" max="100" aria-label="${r.title}剩余"></progress>
        ${subtitle?"<p>"+subtitle+"</p>":""}</div></div>`;
    }).join("");
    if(lastLimits!==values){$("#limits").innerHTML=values;lastLimits=values;}
    $("#quota-message").className="flex "+(synced&&!stale?"ok-txt":"muted");
    text("#refresh-note",view.refreshNote||"");
    text("#quota-message",fallback?"离线备用 · 未同步":message);
    const caption=synced?"上次同步 "+view.at+"。关页后仅保留快照，倒计时在本机继续。点「刷新用量」即可在 Chrome 后台固定或刷新官方用量页，无需切换标签。到点未获得新值时显示「待同步」。":
      status==="blocked"?"在下方恢复本机接收后，请在扩展中重新识别。":
      status==="changed"?"为避免混用不同账号，已隐藏之前的读数。请核对 Chrome 用量页并清除来源。":
      status==="unreadable"?"请确认同一页的两档用量都已显示，点扩展的「重新识别」。无法判断的数字不会显示。":
      !ready?"请展开下方设置，检查本机宿主并在 Chrome 中启用 WebAGY。":
      "开启 Chrome 扩展的「用量同步」，按 Ctrl+Shift+Y 即可获取当前读数。";
    text("#limit-caption",caption+(synced?" 后台只接收卡片变化，不定时重载。与 MCP 隧道独立运行。":""));
    text("#quota-host","本机宿主 · "+({registered:"已注册",missing:"未注册",isolated:"隔离验收",conflict:"存在其他注册",unavailable:"不可用"}[host]||"正在检查"));
    $("#quota-reg").disabled=!["registered","missing"].includes(host);
    text("#quota-reg",host==="registered"?"撤销注册":"注册宿主");
    text("#quota-block",status==="blocked"?"恢复接收":"停止接收");
    $("#quota-forget").disabled=status==="blocked";
    text("#manual-indicator",rec?"已用 "+rec.values.map(v=>n(v)+"%").join(" / ")+" · "+new Date(rec.time).toLocaleString("zh-CN"):"");
  };
  const draw=()=>paintQuota();
  if(!Array.isArray(rec?.values)||rec.values.length!==2||!rec.values.every(v=>Number.isFinite(v)&&v>=0&&v<=100)||!Number.isSafeInteger(rec.time))rec=null;
  if(rec)rec.values.forEach((v,i)=>$("#limit-"+i).value=v);
  draw();$("#update-limit").onclick=()=>{$("#limit-edit").hidden=!$("#limit-edit").hidden;$("#limit-paste").focus();};
  $("#limit-paste").oninput=e=>{
    const values=limits(e.target.value);e.target.value="";
    [0,1].forEach(i=>$("#limit-"+i).value=values?.[i]??"");
    $("#limit-info").textContent=values?"已识别两项，请核对已用比例后保存。":"无法唯一识别，请填写两项已用百分比。";
  };
  $("#save-limit").onclick=()=>{
    const values=[0,1].map(i=>$("#limit-"+i).valueAsNumber);
    if(!values.every(v=>Number.isFinite(v)&&v>=0&&v<=100))return $("#limit-info").textContent="请填写两个 0 到 100 之间的数。";
    rec={values,time:Date.now()};if(!smoke)localStorage.setItem(key,JSON.stringify(rec));
    $("#limit-edit").hidden=true;draw();
  };
  $("#clear-limit").onclick=()=>{rec=null;if(!smoke)localStorage.removeItem(key);[0,1].forEach(i=>$("#limit-"+i).value="");draw();};
  let busy=false,last="";
  async function load(){
    if(busy||!el.isConnected)return;
    busy=true;
    try{
      const period=$("#meter-period").value;
      const {rows,recent,tools=[],direct=[]}=await rpc("meter",{work:w?.id||"",period});
      if(!el.isConnected||period!==$("#meter-period").value)return;
      const value=JSON.stringify([period,rows,recent,tools,direct]);
      if(!smoke&&(rows.length||direct.length)){setLastCall([...rows,...direct].reduce((n,r)=>Math.max(n,r.latest||0),0));paintQuota();}
      if(last===value)return;
      const toolsOpen=$(".meter-tools")?.open;
      function line(title,items){
        return '<div class="pref-row"><div class="pref-label"><div>'+title+'</div></div><strong>'+n(items.reduce((a,t)=>a+t.calls,0))+' 次</strong></div>';
      }
      const byTool=[...direct.map(t=>({...t,disk:true})),...tools].sort((a,b)=>b.calls-a.calls);
      $("#meter-results").innerHTML='<div class="pref-box">'+line("全部对话",[...rows,...direct])+
        (direct.length?line('<button class="link" data-do="disk-open" data-value="all">直接调用 ↗</button>',direct)+line("已导入项目",rows):"")+
        (w&&rows.some(r=>r.project===w.project)?line("当前项目",rows.filter(r=>r.project===w.project)):"")+
        (w?line(esc(w.title),rows.filter(r=>r.work===w.id)):"")+'</div>'+
        '<p class="usage-explain">按本机记录的操作时间统计。重试和进度查询可能没有独立的文件操作，统计时段与 Google 的重置窗口分别计算。</p>'+
        (byTool.length?'<details class="meter-tools" '+(toolsOpen?"open":"")+'><summary>按工具汇总</summary>'+byTool.map(t=>
          '<div class="row"><span class="flex">'+esc(t.disk?"直接 · "+(labels[t.op]||t.op):opName[t.op]||t.op)+'</span><strong>'+n(t.calls)+' 次</strong></div>').join("")+'</details>':"");
      last=value;
    }catch{last="";if(el.isConnected)$("#meter-results").textContent="暂时无法读取操作记录。";}
    finally{busy=false;if(queued&&el.isConnected){queued=false;load();}}
  }
  let queued=false;
  $("#meter-period").onchange=()=>{
    $("#meter-ledger").dataset.value=$("#meter-period").value;
    if(busy)queued=true;else load();
  };
  $("#meter-refresh").onclick=load;
  await load();
  if(!smoke){
    const timer=setInterval(()=>{
      if(!el.isConnected||!el.closest("dialog[open]"))return clearInterval(timer);
      if(!document.hidden)load();
    },4000);
  }
}
