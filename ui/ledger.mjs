import {btn,channel,checkName,clock,date,empty,esc,icon,opName,select,status} from "./view.mjs";
import {report} from "./terminal.mjs";
const fmt=v=>Number(v).toLocaleString("zh-CN");
export function amounts(r){
  return r.sent!=null&&r.received!=null?"参数 "+fmt(r.sent)+" B · 结果 "+fmt(r.received)+" B":"";
}
export function meterHint(r){
  return amounts(r)?'<span class="span local-amount" title="本次 MCP 数据大小">'+amounts(r)+'</span>':"";
}
const labels={ok:"已完成",failed:"失败",running:"运行中",unknown:"待核对"};
function entry(r,project){
  const testFailed=r.test_state==="failed";
  const outcome=testFailed?"测试未通过":labels[r.state]||status(r.state);
  const file=r.state==="ok"&&["code_outline","read_file","analyze_file"].includes(r.op)&&r.detail;
  return `<details class="ledger-item" data-call="${esc(r.id)}">
    <summary><span>${icon("next",14)}</span><time>${clock(r.start)}</time>
      <div class="ledger-what"><b>${esc(opName[r.op]||r.op)}</b><small class="ell">${esc((project?r.project+" / ":"")+r.title)} · #${r.seq} · v${r.rev}</small></div>
      <span class="ledger-channel">${esc(channel(r.origin))}</span>
      <span class="ledger-state ${r.state==="failed"||testFailed?"red":r.state==="running"?"blue":""}">${esc(outcome)}</span></summary>
    <div class="ledger-detail">
      <div>${esc(r.detail||opName[r.op]||r.op)}　${esc(r.outcome||"")}</div>
      <div class="muted">${esc(r.op)} · ${esc(channel(r.origin))} · ${r.finish?Math.max(0,r.finish-r.start)+" ms":"等待结果"}</div>
      ${meterHint(r)}
      <div class="row wrap">${btn("record-work","note","打开对话",r.id,"link")}
      ${file?btn("record-file","file","当时的文件",r.id,"link"):""}
      ${r.job?btn("record-job","terminal","检查输出",r.id,"link"):""}</div>
      <div class="ledger-output"></div>
    </div></details>`;
}
export function openLedger({rpc,modal,w,directCount=0,peer,go,show,hide,current,toast,split,period="all",source="all"}){
  const scopes=peer?[["work","当前对话"]]:[...(w?[["work","当前对话"],["project","当前项目"]]:[]),["all","全部对话"]];
  const field=(name,title,options,def)=>'<label><span>'+title+'</span>'+select("log-"+name,options,def)+'</label>';
  modal("调用记录",`<div id="ledger">
    ${!peer&&directCount?`<div class="row spread log-direct"><span>已导入项目</span>${btn("disk-open","history","这台电脑 · "+directCount+" 条直接调用","all","link")}</div>`:""}
    <div class="log-filters">
      ${field("scope","范围",scopes,scopes[0][0])}
      ${field("source","来源",[["all","全部来源"],["http","HTTP MCP"],["stdio","本机 stdio"],["local","本机操作"]],source)}
      ${field("state","结果",[["all","全部结果"],["failed","失败或测试未通过"],["running","运行中"],["ok","已完成"]],"all")}
      ${field("period","时间",[["all","全部时间"],["5h","近 5 小时"],["24h","近 24 小时"],["7d","近 7 天"]],period)}
    </div>
    <div class="row log-find">${icon("search",16)}<input id="log-query" maxlength="120" autocomplete="off" type="search" aria-label="搜索记录" placeholder="搜索项目、对话、工具名、路径或结果摘要"><button id="log-refresh" title="刷新记录" aria-label="刷新记录">${icon("sync",16)}</button></div>
    <div class="row log-note"><span class="flex" role="status"></span></div>
    <div class="log-list" tabindex="0"></div>
    <button id="log-more" class="link" hidden>加载更早记录</button></div>`,true);
  const root=document.getElementById("ledger"),$=s=>root.querySelector(s),list=$(".log-list"),more=$("#log-more");
  root.closest("dialog").classList.add("ledger-window");
  let index=new Map(),cursor=null,day="",serial=0,debounce;
  const valid=()=>root.isConnected&&current()===(w?.id||"");
  async function load(next=false,auto=false){
    if(!valid())return;
    const turn=++serial;
    clearTimeout(debounce);
    const args={work:w?.id||"",query:$("#log-query").value.trim(),before:next?cursor:null};
    for(const key of ["scope","source","state","period"])args[key]=$("#log-"+key).value;
    more.disabled=true;
    try{
      const data=await rpc("ledger",args);
      if(!valid()||turn!==serial)return;
      if(auto&&(list.scrollTop>0||list.querySelector("[open]")||index.size>50||list.matches(":focus-within")))return;
      const same=auto&&JSON.stringify([...index.values()])===JSON.stringify(data.rows);
      if(same)return;
      if(!next){index.clear();list.replaceChildren();day="";list.scrollTop=0;}
      const parts=[];
      for(const r of data.rows){
        if(index.has(r.id))continue;
        if(day!==date(r.start)){
          day=date(r.start);parts.push('<div class="log-day">'+esc(day)+'</div>');
        }
        index.set(r.id,r);parts.push(entry(r,args.scope!=="work"));
      }
      if(!index.size)parts.push(empty("history","没有匹配的调用","试试调整范围、时间或关键词。"));
      list.insertAdjacentHTML("beforeend",parts.join(""));
      cursor=data.before;more.hidden=!cursor;
      $(".log-note span").textContent=(cursor?"已加载 ":"共 ")+index.size+" 条";
    }catch(e){if(valid()&&turn===serial)$(".log-note span").textContent=e.message;}
    finally{if(turn===serial)more.disabled=false;}
  }
  for(const sel of root.querySelectorAll("select"))sel.onchange=()=>load();
  $("#log-refresh").onclick=()=>load();
  more.onclick=()=>load(true);
  $("#log-query").oninput=()=>{serial++;clearTimeout(debounce);more.disabled=true;debounce=setTimeout(load,220);};
  $("#log-query").onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing)load();};
  root.addEventListener("click",async e=>{
    const b=e.target.closest("[data-do^='record-']");
    if(!b)return;
    e.stopPropagation();
    const r=index.get(b.dataset.value);
    if(!r||!valid()||b.disabled)return;
    b.disabled=true;
    try{
      if(b.dataset.do==="record-job"){
        const out=b.closest(".ledger-detail").querySelector(".ledger-output");
        if(out.childElementCount){out.replaceChildren();b.innerText="检查输出";return;}
        const j=await rpc("ledger-job",{work:r.work,job:r.job,call:r.id});
        if(!valid()||!out.isConnected)return;
        out.innerHTML=`<div class="console-screen">${j.report?report(j,{files:[]}):esc(checkName(j.kind)+" · "+status(j.state))}</div>`;
        b.innerText="收起输出";
        return;
      }
      if(split.id===r.work){
        const frame=document.getElementById("other-pane");
        if(b.dataset.do==="record-file"&&!await frame.contentWindow?.openWebAGYHistoryFile?.(r.work,r.detail,r.rev)){
          toast("请先在另一窗格确认文件状态或关闭对话框");return;
        }
        if(valid()&&split.id===r.work){hide();frame.focus();}
        return;
      }
      if(current()!==r.work)await go(r.work);
      if(current()!==r.work)return;
      hide();
      if(b.dataset.do==="record-file")await show("file",r.detail,r.rev);
    }catch(err){toast(err.message);}
    finally{b.disabled=false;}
  });
  const timer=setInterval(()=>{
    if(!valid())return clearInterval(timer);
    if(!document.hidden&&!more.disabled&&list.scrollTop===0&&index.size<=50&&!list.querySelector("[open]"))load(false,true);
  },4000);
  return load();
}
