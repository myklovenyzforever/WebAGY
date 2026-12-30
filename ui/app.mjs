import {$,$$,esc,btn,ib,icon,choice,pick,empty,pill,select,field,input,area,footer,hint,pad,clock,date,ago,size,opName,status,channel,checkName,table,plot} from "./view.mjs";
import {workbench} from "./studio.mjs";
import {manageHistory} from "./history-bin.mjs";
import {directHistory,route as diskRoute,shelf} from "./disk-history.mjs";
import {trialPrompt,developmentPrompt} from "./connection.mjs";
import {wasiReport,jobLabel,testProgress} from "./view.mjs";
import {callIcon,updateChangeBar,installRail,jumpEnd} from "./activity.mjs";
import {preferencePanel,prefs,initialize} from "./preferences.mjs";
import {closeMenu,menuOpen,openMenu,menuKey,commandPalette} from "./menus.mjs";
import {panes,peer,secondary} from "./duo.mjs";
import {streamTicker} from "./scene.mjs";
import {active as isOpen,scopeText,compose,taskText,templates,readiness,canPair,flowBody,connectionButton} from "./flow.mjs";
import {openLedger,meterHint} from "./ledger.mjs";
import {quotaToolbar,paintQuota,startQuota,setLastCall,usageShortcut,clickQuota,quotaClickAllowed} from "./quota.mjs";
const native = window.chrome?.webview, smoke = location.search==="?smoke=1";
let id=0, pending=new Map(),toastTimer,refreshTick=0;
function rpc(method,args={}) {
  if(peer)return secondary(method,args);
  if(!native)return Promise.reject(Error("请从 WebAGY.exe 打开桌面应用"));
  return new Promise((resolve,reject)=>{
    const key=++id;
    const timer=setTimeout(()=>{pending.delete(key);reject(Error("本机响应超时，请核对时间线后再试"));},method==="preview"?360000:90000);
    pending.set(key,{resolve,reject,timer});
    native.postMessage({id:key,method,args});
  });
}
native?.addEventListener("message", e=>{
  if(e.data?.flushWorkspace&&!peer){
    (async()=>{
      let saved=false;
      try{saved=!!await saveView()&&await split.savePeer()!==false;}
      finally{await rpc("workspaceFlushed",{saved});}
    })().catch(fail);
    return;
  }
  const p=pending.get(e.data?.id);
  if(!p)return;
  pending.delete(e.data.id);clearTimeout(p.timer);
  if(e.data.error)p.reject(Error(e.data.error));else p.resolve(e.data.data);
});
let data={works:[],projects:[],inbox:[]}, wid="",pid="",pane="",item="",base="";
let folded=false,stack=[],forward=[],signature="",visibleCalls=[],stamp=0,preview=null;
const activity=directHistory({rpc,refresh,fail});
let previewPage=null;
const compact=new Set(),expanded=new Set(),collapsed=new Set(),days=new Set(),dialog=$("#dialog");
const work=()=>data.works.find(t=>t.id===wid);
const project=()=>data.projects.find(t=>t.id===pid);

const count=()=>data.works.reduce((n,w)=>n+w.pending,0)+data.inbox.length;
const inScope=()=>data.works.filter(w=>w.project===pid);
const projectName=p=>data.projects.find(x=>x.id===p)?.name||"";
const pendingPlan=()=>data.plans?.find(p=>p.state==="pending");
const isTest=j=>["python_unittest","wasi_unittest","native_unittest"].includes(j.kind);
const planFor=j=>j?.origin!=="local"&&wasiReport(j)&&data.plans.find(p=>p.state==="applied"&&p.applied===j.rev&&p.origin===j.origin);
const info=()=>({work:wid,checkpoint:work()?.checkpoint_ref});
const positions=new Map(),lastPane=new Map();
let navigating=0;
const useOverview=()=>prefs.layout==="engineering"&&prefs.autoOverview&&innerWidth>1030;
function latestMeter(){
  const j=data.jobs?.find(v=>["ok","failed"].includes(v.state));
  if(!j)return "";
  const r=wasiReport(j);
  return '<span class="v optional stat"></span><button data-do="job" class="stat optional '+(j.state==="ok"?"green":"red")+'" data-value="'+esc(j.id)+'" title="最近一次检查">'+(r?r.passed+"/"+r.total:j.state==="ok"?"检查通过":"待修复")+'</button>';
}
function markPane(){
  $('[data-do="toggle-overview"]')?.classList.toggle("pressed",pane==="overview");
  $('[data-do="toggle-right"]')?.classList.toggle("pressed",!!pane&&pane!=="overview");
}
const settings=preferencePanel({rpc,toast,context:()=>({data,w:work()}),redraw:key=>{
  if(key==="layout"||key==="autoOverview")pane=wid&&useOverview()?"overview":"";
  renderChrome();renderFeed();renderPane().catch(fail);
}});
const desk=workbench({rpc,context:()=>({data,w:work(),name:projectName(pid),undo:work()?undoButton(work()):"",planFor}),
  paint:()=>{pane="studio";return renderPane();},action,toast,modal,hide,fail,refresh});

const visit=new Set(),savedViews=new Map(),feedStates=new Map();
function release(id){
  visit.delete(id);savedViews.delete(id);feedStates.delete(id);desk.forget(id);
  positions.delete(id);lastPane.delete(id);compact.delete(id);
}
const split=panes({rpc,ctx:()=>({data,wid}),modal,hide,toast,go,save:saveView,release,smoke});
const tickStream=streamTicker(rpc,()=>wid,entries=>{
  if(!entries.length||peer)return;
  const live=data.works.reduce((n,w)=>n+(w.id===wid?Math.max(w.running,entries.length):w.running),0);
  const badge=$("#bar [data-do=queue]");
  if(badge&&badge.textContent.trim()!==live+" 运行中"){
    badge.querySelector(".dot").classList.add("live");
    badge.lastChild.textContent=live+" 运行中";
  }
  const count=$("#bar [data-do=ledger]");
  if(count&&entries[0].seq>(work()?.seq??0))count.lastChild.textContent=entries[0].seq+" 次操作";
});
let saving=false,watching=false,watchResult=null,watchOwner="";
let splitNew="";
function renderWatch(){
  const b=$("#watch-label");
  if(!b)return;
  const info=watchOwner===wid?watchResult:null;
  const n=info?.files?.length;
  b.classList.toggle("watch-alert",!!n||!!info?.error);
  b.innerHTML=icon(info?"sync":"folder",15)+(info?.error?"追踪暂停":n?n+" 处变化":info?"追踪中":"文件追踪");
  for(const row of $$(".tree-row[data-do=open-file]")){
    const hit=info?.files?.find(x=>x.path===row.dataset.value);
    if(hit)row.setAttribute("data-change-note",hit.status);
    else row.removeAttribute("data-change-note");
  }
}
async function updateWatch(){
  const owner=wid;
  if(!owner||watching||document.hidden)return;
  watching=true;
  try{
    const r=await rpc("watch",{work:owner});
    if(owner!==wid||r?.busy)return;
    if(r?.files?.length&&JSON.stringify(r.files)!==JSON.stringify(watchResult?.files)&&watchOwner===owner)
      toast("磁盘有 "+r.files.length+" 处变化，点击文件追踪核对");
    watchOwner=owner;watchResult=r;renderWatch();
  }catch(err){if(owner===wid){watchOwner=owner;watchResult={error:err.message};renderWatch();}}
  finally{watching=false;}
}
async function watchDialog(){
  const owner=wid;await updateWatch();if(wid!==owner)return;
  const r=watchOwner===wid?watchResult:null,direct=work().mode==="project";
  modal("文件追踪",(r?.error?hint(r.error,true):r?hint("正在核对 "+r.root+" 中已选的 "+r.total+" 个文件。变化仅在本机显示，点击文件可对照内容。"):hint(direct?"当前没有有效的项目开发授权。":"选择原目录后，在此对话打开时核对已选文件。路径保留在本机，可随时停止。"))+
    (r?.files?.length?'<div class="listbox">'+r.files.map(x=>pick("desk-watch-pair","file",x.path,x.path,pill(x.status,"amber"))).join("")+'</div>':r?.files?'<p class="help">当前没有检测到外部改动。</p>':"")+
    '<div class="footer">'+btn("watch-menu","sync","重新检查","","btn")+
    (!direct&&!peer?(r?btn("watch-stop","","停止追踪","","btn")+btn("compare","review","核对并导入","","btn"):btn("watch-choose","folder","选择原目录","","btn primary")):"")+"</div>");
}
function feedState(){return {scroll:$("#scroll").scrollTop,compact:compact.has(wid),expanded:[...expanded],days:[...days]};}
async function saveView(){
  if(!wid||!work()||!visit.has(wid))return true;
  desk.stash();
  const owner=wid,feed=feedState();
  feedStates.set(wid,feed);
  const layout={v:1,pane:["studio","overview",""].includes(pane)?pane:"",feed,studio:desk.snapshot()};
  const value=JSON.stringify(layout);
  if(savedViews.get(owner)===value)return true;
  if(value.length>3400000){toast("工作现场过大，请先保存文件或关闭部分版本对照");return false;}
  try{
    await rpc("desk-session",{work:owner,layout});
    savedViews.set(owner,value);return true;
  }catch(e){if(data.works.some(w=>w.id===owner))toast("现场未保存 · "+e.message);return false;}
}
window.saveWebAGYView=saveView;
if(peer)window.openWebAGYHistoryFile=async(owner,path,rev)=>{
  if(wid!==owner||dialog.open||!data.files?.includes(path)||!Number.isInteger(rev)||rev<0||rev>work().rev)return false;
  await show("file",path,rev);
  return wid===owner;
};
async function restoreView(obj){
  if(!wid||!obj.works.some(w=>w.id===wid))return;
  const owner=wid;
  if(!visit.has(owner)){
    const x=await rpc("desk-session",{work:owner});
    if(owner!==wid)return;
    visit.add(owner);
    if(x?.v===1){
      const ready=desk.restore(owner,x.studio,obj);
      pane=x.pane==="studio"&&!ready?"":x.pane;
      feedStates.set(owner,x.feed);
    }
  }
  const feed=feedStates.get(owner);
  if(feed){
    if(feed.compact)compact.add(owner);else compact.delete(owner);
    for(const k of feed.expanded)expanded.add(k);
    for(const k of feed.days)days.add(k);
    positions.set(owner,feed.scroll);
  }
}
function monitor(){
  setInterval(()=>tickStream().catch(()=>{}),220);
  setInterval(()=>{if(!$("#panel").inert)updateWatch();},1650);
  if(!smoke&&!location.search.includes("fixture")){
    setInterval(async()=>{
      if(saving||$("#panel").inert||document.hidden)return;
      saving=true;try{await saveView();}finally{saving=false;}
    },1000);
    window.addEventListener("pagehide",()=>saveView());
    document.addEventListener("visibilitychange",()=>{if(document.hidden)saveView();});
  }
}

function toast(t) {
  if(dialog.open) {
    $(".notice")?.remove();
    const el=document.createElement("div");el.className="notice";el.textContent=t;dialog.appendChild(el);
    if(dialog.classList.contains("settings-window"))setTimeout(()=>el.remove(),3500);
    return;
  }
  clearTimeout(toastTimer);$("#toast").hidden=false;$("#toast").textContent=t;
  toastTimer=setTimeout(()=>$("#toast").hidden=true,3400);
}
function hide() {
  splitNew="";
  settings.stop();closeMenu();
  if(preview){rpc("cancel_import",{token:preview.token}).catch(()=>{});preview=null;}
  if(dialog.open)dialog.close();
  dialog.innerHTML="";
}
function modal(title,body,large=false) {
  settings.stop();closeMenu();
  $("#toast").hidden=true;
  dialog.className=large?"large":"";
  dialog.innerHTML=`<div class="dialog-head"><h3 class="flex">${esc(title)}</h3>${ib("dismiss","close","关闭")}</div><div id="dialog-body">${body}</div>`;
  if(!dialog.open)dialog.showModal();
  const el=dialog.querySelector("input:not([type=checkbox]),textarea");
  if(el)el.focus();
}
function fail(e) {
  if(smoke)rpc("finished",{ok:false,error:String(e),stack:e?.stack||""});
  else toast(e?.message||String(e));
}
function navMark(){return {wid:activity.key?diskRoute(activity.key):wid,pid};}
async function go(to="",projectId="",track=true,side=null) {
  if(peer&&to!==wid)return toast("请使用窗格标题替换对话");
  if(to&&split.id===to){await split.close();if(split.id===to)return;visit.delete(to);savedViews.delete(to);feedStates.delete(to);}
  const nav=++navigating;
  if(wid&&work()&&!await saveView())return;
  if(nav!==navigating)return;
  ++stamp;desk.stash();hide();
  if(wid&&["studio","overview",""].includes(pane))lastPane.set(wid,pane);
  $("#panel").inert=true;
  $("#shell").classList.remove("peek");
  const prev=navMark();
  if(prev.wid)positions.set(prev.wid,$("#scroll").scrollTop);
  if(track && (prev.wid!==to || (!to && pid!==projectId))){stack.push(prev);forward=[];}
  const requested=!peer&&/^disk:(?:all|unlinked|a[0-9a-f]{24}|c[0-9a-f]{32})$/.test(to)?to.slice(5):"";
  activity.select(requested);
  if(requested)to="";
  wid=to;pid=to?data.works.find(t=>t.id===to)?.project||projectId:projectId||pid;
  pane=side??lastPane.get(to)??(wid&&useOverview()?"overview":"");item=base="";
  visibleCalls=[];expanded.clear();days.clear();
  try{await refresh(true);}finally{if(navigating===nav)$("#panel").inert=false;}
  if(navigating!==nav)return;
  $("#scroll").scrollTop=positions.get(navMark().wid)??0;
  if(!smoke&&!peer){localStorage.setItem("work",navMark().wid);localStorage.setItem("project",pid);}
  updateWatch();
}
let routeTick;
async function refresh(force=false) {
  const turn=++refreshTick;
  const obj=await rpc("state",{work:wid,...(peer?{}:{activity:activity.options()})});
  if(turn!==refreshTick)return;
  if(wid&&(!visit.has(wid)||$("#panel").inert))await restoreView(obj);
  if(turn!==refreshTick)return;
  if(split.id&&!obj.works.some(w=>w.id===split.id))split.retire();
  const {now,...values}=obj;
  const next=JSON.stringify(values)+"|"+obj.works.map(w=>scopeText(w)).join("|")+"|"+(Date.now()-obj.browser_seen<300000);
  if(signature===next&&!force)return;
  signature=next;
  const follow=!force&&obj.follow&&obj.route_work&&obj.route_work!==wid&&
    obj.route_tick!==routeTick&&Date.now()-obj.browser_seen<60000&&!dialog.open&&
    !peer&&!split.id&&pane!=="studio";
  if(!dialog.open)routeTick=obj.route_tick;
  const newest=obj.calls?.at(-1),prior=data.calls?.at(-1);
  const scroll=$("#scroll"),atEnd=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<36;
  if(!force&&prior&&newest?.finish&&(!prior.finish||prior.id!==newest.id)&&!dialog.open){
    if(newest.state==="failed"&&prefs.failures)toast("操作未通过，展开调用查看详情");
    else if(prefs.notice&&newest.origin!=="local")toast((opName[newest.op]||"工具操作")+"已完成");
  }
  const mirror=obj.activity?.mirror,priorChat=data.activity?.mirror?.active;
  const chooseChat=mirror?.active||mirror?.chats?.[0]?.key;
  const removedChat=activity.key.startsWith("c")&&mirror&&!mirror.error&&!mirror.chats.some(c=>c.key===activity.key);
  const autoChat=!force&&!peer&&chooseChat&&priorChat!==mirror.active&&
    (!wid&&(!activity.key||activity.key.startsWith("c"))||obj.follow)&&Date.now()-mirror.at<60000&&
    !dialog.open&&!split.id&&pane!=="studio"&&document.activeElement?.id!=="direct-query";
  const selected=obj.works.find(w=>w.id===wid),old=work();
  const unchangedStudio=!force&&pane==="studio"&&selected&&old&&old.rev===selected.rev&&old.epoch===selected.epoch&&
    old.direct_closed===selected.direct_closed&&scopeText(old,data.now)===scopeText(selected,obj.now)&&
    JSON.stringify([data.jobs,data.plans,data.artifacts,data.direct])===JSON.stringify([obj.jobs,obj.plans,obj.artifacts,obj.direct]);
  desk.stash();
  if(pane==="studio"&&old&&selected)desk.completed(wid,data.jobs,obj.jobs);
  data=obj;desk.prune(obj.works);
  if(follow)return go(obj.route_work);
  if(activity.key.length===25&&activity.key.startsWith("a")&&obj.activity?.page&&!obj.activity.page.group&&!obj.activity.loading)return go(diskRoute("all"),"",false);
  if(removedChat||autoChat&&activity.key!==chooseChat)return go(diskRoute(chooseChat||'all'),'',!removedChat);
  if(wid&&!work()){wid="";pane="";visibleCalls=[];}
  if(work())pid=work().project;
  if(!project())pid=data.projects[0]?.id||"";
  if(wid){
    const first=obj.calls[0]?.seq||1;
    visibleCalls=[...visibleCalls.filter(t=>t.seq<first),...obj.calls];
  }
  renderChrome();
  renderFeed();
  if(!unchangedStudio)await renderPane();
  renderWatch();
  if(!force&&atEnd&&newest&&prior&&newest.id!==prior.id)scroll.scrollTop=scroll.scrollHeight;
}
function renderChrome(){
  const w=work(), live=data.works.reduce((a,v)=>a+v.running,0)+(data.activity?.live||0);
  $("#shell").classList.toggle("fold",folded);
  $("#bar").innerHTML=`<div class="navgroup">
    <button data-do="menu" aria-haspopup="menu" aria-label="WebAGY 菜单" title="WebAGY">${icon("gemini",18)}${icon("down",10)}</button>
    ${ib("fold","panel","切换侧栏  Ctrl+B")}${ib("back","left","后退")}${ib("forward","right","前进")}${ib("find","search","查找项目和对话  Ctrl+K")}</div>
    ${activity.key?`<div class="crumb row"><button data-do="disk-open" data-value="all">${data.activity?.page?.chat?"Gemini Web":"直接调用"}</button>${data.activity?.page?.chat?`<span class="muted">/</span><span class="ell">${esc(data.activity.page.chat.title)}</span>`:data.activity?.page?.group?`<span class="muted">/</span><span class="ell">${esc(data.activity.page.group.title)}</span>`:""}</div>`:w?`<div class="crumb row"><button class="ell" data-do="project" data-value="${pid}">${esc(projectName(pid))}</button><span class="muted">/</span><button class="ell" data-do="rename">${esc(w.title)}</button></div>`:""}
    <div class="drag" title="双击最大化"></div>
    <div class="row telemetry">
     <button class="collapse-small stat" data-do="${data.activity?.live?"disk-live":"queue"}"><span class="dot ${live?"live":""}"></span>${live} 运行中</button>
     <button class="optional stat" data-do="ledger" title="检索调用记录 · 含本机与 MCP 操作"><i class="meter blue-meter"></i>${activity.key?(data.activity?.page?.count||0)+" 条记录":w?w.seq+" 次操作":"调用记录"}</button>
     ${latestMeter()}
      ${peer?"":quotaToolbar()+connectionButton(data.bridge)}
     ${activity.key?"":`<span class="v"></span><button data-do="relation" title="对话关联"><i class="meter ${w?.linked?"connected":""}"></i><span class="collapse-small">${w?.linked?"已关联":"对话关联"}</span></button>
     <span class="v optional"></span><button data-do="access" title="管理授权"><i class="meter ${w&&isOpen(w)?"connected":"idle"}"></i><span class="optional">${w&&isOpen(w)?esc(scopeText(w)):"本地就绪"}</span></button>`}
     ${ib("more","dots","更多选项")}${w?ib("toggle-overview","overview","概览","","round-icon",16):""}${ib("toggle-right","split","切换右侧面板 · Ctrl+Shift+B")}
    </div><div class="row win">${ib("window","min","最小化","min")}${ib("window","restore","最大化 / 还原","max","",16)}${ib("window","close","关闭","close","quit")}</div>`;
  if(peer&&w)$("#bar").insertAdjacentHTML("beforeend",'<div class="peer-actions row">'+btn("duo-replace","note",w.title,"","ell flex")+ib("toggle-overview","overview","概览")+ib("toggle-right","split","工作面板")+ib("duo-close","close","从拆分中移除")+'</div>');
  if(!peer){setLastCall(data.bridge?.last_http);paintQuota();}
  markPane();
  $('[data-do="back"]').disabled=!stack.length;$('[data-do="forward"]').disabled=!forward.length;
  const y=$("#projects")?.scrollTop||0;
  const localProjects=data.projects.filter(p=>{
    if(peer||!data.activity?.total&&!data.activity?.mirror?.at)return true;
    const works=data.works.filter(t=>t.project===p.id);
    return !works.length||works.some(t=>t.id===wid||t.pending||t.running||isOpen(t)||![data.loop_example,data.mcp_trial].includes(t.id));
  });
  $("#sidebar").innerHTML=`${btn("new","add","新建对话","","navbutton top")}
    ${btn("automation","time","自动化","","navbutton")}
    ${btn("plugins","plugins","插件","","navbutton")}
    ${peer?"":`<button class="navbutton" data-do="preferences" data-value="computer">${icon("laptop")}这台电脑${data.bridge?.drives?`<span class="right">${pill(data.bridge.drives.unknown?"请核对":data.bridge.drives.writable?"可读写":"只读","amber")}</span>`:""}</button>`}
    ${count()?`<button data-do="queue" class="navbutton">${icon("inbox")}待核对<span class="right">${pill(count(),"amber")}</span></button>`:""}
    <div class="row spread" id="listhead">${data.activity?.mirror?.at||data.activity?.total?"工作记录":"项目"}<div>${ib("import","add","导入项目")}${ib("projects","filter","管理项目")}</div></div>
    <div id="projects">${peer?"":shelf(data.activity,activity.key,collapsed)}${localProjects.length?localProjects.map(p=>`<div class="group"><button class="project" data-do="group" data-value="${p.id}" title="${esc(p.name)}">${icon(collapsed.has(p.id)?"folder":"open")}<span class="ell">${esc(p.name)} · ${p.id===data.demo_project?"本机示例":"这台电脑"}</span></button>
    ${collapsed.has(p.id)?"":(data.works.filter(t=>t.project===p.id).map(t=>`<button class="thread ${t.id===wid?"active":""}" data-do="work" data-value="${t.id}" title="${esc(t.title)}"><span class="ell">${esc(t.title)}</span>${t.pending?pill(t.pending,"amber"):`<span class="when">${t.running?"运行中":ago(t.updated)}</span>`}</button>`).join("")||btn("new-in","add","新建对话",p.id,"thread muted"))}</div>`).join("")
      :data.projects.length?btn("projects","folder","管理本机项目","","navbutton muted"):btn("import","open","导入项目","","navbutton first")+btn("example","play","体验示例","","navbutton first")}</div>
    ${btn("settings","settings","设置","","navbutton")}`;
  $("#projects").scrollTop=y;
  $("#monitor").innerHTML=w?`<div class="row footer-tools">
    ${ib("quick-menu","add","工具与任务模板")}<button data-do="model" class="row">${icon("gemini",15)} Gemini Web ${icon("down",11)}</button>
    <span class="flex"></span><button data-do="watch-menu" id="watch-label" class="row">${icon("folder",15)} 文件追踪</button>
    <button class="row" data-do="access">${icon("shield",15)}${esc(scopeText(w))}</button>
    ${btn("copy-task","copy","复制续接语","","btn")}</div>`:"";
  renderWatch();
}
function callRow(c) {
  const open=expanded.has(c.id);
  const job=data.jobs.find(j=>j.call_id===c.id),tested=c.op==="propose_patch"&&wasiReport(job);
  const named=["read_file","analyze_file","code_outline"].includes(c.op);
  const tip=pad(c.seq)+" · "+clock(c.start)+" · "+(opName[c.op]||c.op);
  return `<button class="trow" data-tip="${esc(tip)}" data-do="expand" data-value="${c.id}" aria-expanded="${open}">
    <span class="mono">${pad(c.seq)}</span><span class="call-time">${clock(c.start)}</span>
    <span class="ell action-label">${callIcon(c)}${esc(opName[c.op]||c.op)} ${named?`<span class="blue">${esc(c.detail)}</span>`:""}</span>
    <span class="ell outcome-text ${c.state==="failed"||job?.state==="failed"?"red":(job||c.op==="run_check")&&c.state==="ok"?"green":""}" title="${esc(c.outcome)}">${esc(c.state==="running"?"运行中":tested?"v"+job.rev+" · "+jobLabel(job):c.outcome)}</span>${icon(open?"down":"next",14)}</button>
    ${open?`<div class="call-detail"><span>${esc(channel(c.origin))} · v${c.rev}</span><span>${c.finish?clock(c.finish)+" 完成 · "+Math.max(0,c.finish-c.start)+" ms":"等待结果"}</span>
    <span class="span">${esc(c.detail||opName[c.op])}　${esc(c.outcome)}</span><span class="span muted mono">${esc(c.op)} · ${esc(c.id)}</span>
    ${meterHint(c)}
    ${named&&c.state==="ok"?btn("file-at","file","查看当时版本",c.id,"link"):""}
    ${job?btn("job","terminal","检查输出",job.id,"link"):""}
    ${wasiReport(job)?.log?`<pre class="span inline-log">${esc(wasiReport(job).log.slice(-1600))}</pre>`:""}
    ${planFor(job)?btn("review","review","本次修改",planFor(job).id,"link"):""}
    </div>`:""}`;
}
function renderFeed() {
  const w=work(), feed=$("#feed");
  $("#panel").classList.toggle("home",!w&&!activity.key);
  if(activity.key){activity.render(feed,data.activity);installRail();return;}
  if(!w){
    feed.innerHTML=`<div class="greeting"><img alt="Gemini" src="gemini.svg"><h1>${esc(data.nickname)}，很高兴见到您。</h1><div class="row wrap home-choices">${btn("oauth","gemini","连接 Gemini Web","","btn")}${pid?btn("new","add","新建工作","","btn primary"):btn("import","folder","导入项目","","btn primary")}</div></div>`;
    installRail();return;
  }
  const groups=[];
  for(const c of visibleCalls) {
    const key=date(c.start);
    if(groups.at(-1)?.key!==key)groups.push({key,items:[]});
    groups.at(-1).items.push(c);
  }
  const jobs=data.jobs||[], latest=jobs.filter(j=>j.rev===w.rev&&["ok","failed"].includes(j.state)).slice(0,3);
  const plan=pendingPlan(), current=latest.find(j=>wasiReport(j));
  const activeLoop=isOpen(w)&&w.mode==="loop", progress=testProgress(jobs);
  const timeline=groups.map(({key,items},i)=> {
    const open=days.has(key)!==(i===groups.length-1);
    return `<section>${groups.length>1?btn("day",open?"down":"next",ago(items[0].start,false)+"  ·  "+items.length+" 次操作",key,"date-heading muted"):""}
     ${open?`<div class="day"><div class="trow thead"><span>序号</span><span>时间</span><span>操作</span><span>结果</span></div>${items.map(callRow).join("")}</div>`:""}</section>`;
  }).join("");
  const isCompact=compact.has(w.id);
  feed.innerHTML=`<div class="intro">${ago(w.created,false)}　${clock(w.created).slice(0,5)}<span>·</span>${pid===data.demo_project?"本机示例 · 合成数据":"本地工作记录"} ${pill("v"+w.rev)}
    ${ib("rename","edit","重命名对话","","right muted",15)}</div>
    <h1 class="title">${esc(w.title)}</h1>
    ${activeLoop?`<div class="row wrap development-bar">${icon("shield",16)}<b>连续开发</b><span>独立副本 · 剩余 ${w.auto_left} 次 · ${clock(w.expires)} 自动收回</span>
      ${w.id===data.loop_example&&w.rev===0&&w.epoch===1&&w.auto_left===12?btn("copy-development","copy","复制开发验证任务",w.id,"link"):""}
      ${btn("revoke","lock","收回权限","","link right")}</div>`:""}
    ${directBar(w)}
    ${w.pending?`<div class="row callout warn">${icon("alert")} ${w.pending} 项操作待本机核对 ${btn("queue","","查看","","link right")}</div>`:""}
    ${visibleCalls.length?`<div class="activity-heading"><button class="compact-action" data-do="compact" aria-expanded="${!isCompact}">${icon(isCompact?"next":"down",13)}${isCompact?"展开":"收起"} ${w.seq} 次操作</button><span class="muted">${clock(visibleCalls[0].start)} – ${clock(visibleCalls.at(-1).finish||visibleCalls.at(-1).start)}</span></div>
    <div class="timeline" ${isCompact?"hidden":""}>${visibleCalls[0].seq>1?btn("older","history","加载更早记录","","link"):""}${timeline}</div>`:
     `<div class="stack space"><p class="summary">已创建独立副本。可以在这里阅读、搜索和检查，也可以将任务连同工作引用复制到 Gemini Web。</p>
        <div class="row wrap">${btn("files","folder","浏览文件","","btn")}${btn("search","search","搜索项目","","btn")}${btn("access","shield","管理 MCP 授权","","btn")}</div></div>`}
    ${w.summary?`<p class="summary">${esc(w.summary)}</p>`:""}
    ${latest.length||progress?`<div class="verify"><h2>验证结果</h2>${progress}${latest.filter(j=>!progress||!wasiReport(j)).map(j=>`<p class="row wrap"><span>•</span>${btn("job","",checkName(j.kind),j.id,"link")}<span class="${j.state==="ok"?"green":"red"}">${esc(isTest(j)?jobLabel(j):visibleCalls.find(c=>c.id===j.call_id)?.outcome||status(j.state))}</span></p>`).join("")}
      ${progress&&!current?`<p class="help">当前 v${w.rev} 尚无隔离单测记录</p>`:""}
      ${current?.state==="failed"?`<p class="help">${w.rev?"副本已修改，测试尚未全部通过。":"基线存在未通过的测试。"} ${btn("job","terminal","查看失败详情",current.id,"link")}</p>`:""}</div>`:""}
    ${w.rev||w.parent||plan?`<div class="row changes"><button class="ell" data-do="review" data-value="${esc(plan?.id||"")}" ${!plan?'id="change-total"':""}>${plan?"待审查 · "+esc(plan.reason):(w.mode==="project"?"工作版本 v":"独立副本 v")+w.rev+" · "+esc(data.versions?.[0]?.note||"")}</button>
    ${btn("review","review","审查",plan?.id||"","right btn")}</div>`:""}
    <div class="row trail muted">${ib("copy-task","copy","复制续接语")}${ib("versions","history","历史版本")}${ib("save-note","note","更新工作进度")}<small>${ago(w.updated)}</small></div>`;
  installRail();
  if(!plan)updateChangeBar(rpc,w).catch(fail);
}

function overview(){
  const w=work(),arts=data.artifacts||[];
  return `<div class="sect"><div class="over-title">概览 ${ib("overview-menu","dots","概览选项","","right",14)}</div>
    ${btn("review","review","审查","","navbutton")}${btn("files","file","文件","","navbutton")}${btn("terminal","terminal","终端","","navbutton")}
    ${btn("relation","globe","浏览器","","navbutton")}<button class="navbutton" data-do="plugin-list" aria-haspopup="menu">${icon("puzzle")}插件<span class="right">${icon("next",13)}</span></button></div>
    <div class="sect"><button class="over-title" data-do="calls">工具调用 ${pill(w?.seq||0)}</button></div>
    <div class="sect"><button class="over-title" data-do="jobs">后台任务 ${pill(data.jobs?.filter(isTest).length||0)}</button></div>
    <div class="sect"><button class="over-title" data-do="artifacts">产物 ${pill(arts.length)}</button>
    ${arts.slice(0,4).map(a=>pick("artifact","code",a.title,a.id,"",false)).join("")}
    ${arts.length>4?btn("artifacts","","查看全部","","see-all"):""}</div>`;
}
const headings={review:"审查",file:"文件",files:"文件",terminal:"终端",jobs:"后台任务",job:"测试记录",relation:"对话关联",artifacts:"产物",artifact:"产物",versions:"工作版本",search:"搜索项目"};
function side(content,wide="",title=""){
  const n=$("#right");
  const previous=n.scrollTop;
  n.hidden=false;n.className=wide;
  n.innerHTML=pane==="overview"?content:`<div class="heading">${ib("overview","left","返回概览")}<h3 class="flex ell">${esc(title||headings[pane])}</h3>${ib("hide-right","close","关闭面板")}</div><div class="content stack">${content}</div>`;
  n.scrollTop=previous;
}
async function show(name,value="",extra="") {
  const job=name==="job"&&data.jobs?.find(j=>j.id===value);
  if(work()&&(["files","file","terminal","review","artifact"].includes(name)||job&&["ok","failed"].includes(job.state)))
    return desk.open(name,value,extra);
  desk.stash();
  if(pane!==name||item!==value)$("#right").scrollTop=0;
  hide();pane=name;item=value;base=extra;
  await renderPane();
}
async function jump(path,line,rev=""){
  return desk.open("file",path,rev,Math.max(1,Number(line)||1));
}
async function renderPane(){
  markPane();
  const run=++stamp,w=work();
  if(pane==="studio"&&w)return desk.render(()=>run===stamp);
  if(!pane){$("#right").hidden=true;$("#right").replaceChildren();$("#right").className="";return;}
  if(pane==="relation"){
    const target=data.works.find(t=>t.id===data.route_work);
    const recent=data.route&&Date.now()-data.browser_seen<300000;
    side(`<div class="row spread"><b>跟随当前网页</b><button aria-label="跟随当前网页" role="switch" aria-checked="${data.follow}" data-do="follow" class="toggle ${data.follow?"on":""}"></button></div>
      <p class="help">只切换视图，不改变任务归属。</p><div class="hr"></div>
      <small>最近识别的页面</small><b class="row">${esc(!recent?"等待插件报告":target?.title||"尚未关联")}${recent&&target?icon("check"):""}</b>
      ${target&&recent?choice("work","folder",projectName(target.project),target.title,target.id):""}
      ${w?`<div class="box stack"><span class="row spread">当前对话 ${pill(w.linked?"已关联":"独立工作",w.linked?"green":"")}</span><b>${esc(w.title)}</b>
       ${w.linked?btn("detach","link","解除显示关联","","btn"):recent&&!target?btn("pair","link","关联最近识别的页面",data.route,"btn"):""}
       ${btn("copy-task","copy","复制续接语","","btn")}${canPair(w)?btn("pair-prompt","link","复制回执请求","","btn"):""}</div>`:""}
      <p class="help">已保存的 Gemini 对话可通过一次性回执关联。没有回执时，请先确认浏览器和本机均是你要关联的那条对话。</p>
      ${btn("plugins","puzzle","查看插件说明","","link")}<small>${icon("lock",14)} 只在本机保存关联</small>`,"medium");return;
  }
  if(!w){side(empty("folder","尚未选择对话","打开已有对话，或从项目创建",btn("new","add","新建对话","","btn")));return;}
  if(pane==="overview"){side(overview());return;}
  if(pane==="artifacts"){
    side(data.artifacts.map(a=>pick("artifact","code",a.title,a.id,pill("v"+a.rev))).join("")||empty("note","暂无产物","可由检查、分析或报告工具生成"),"medium");return;
  }
  if(pane==="versions"){
    side(`<p class="help">分支会新建独立对话。恢复会在原对话增加一个版本，旧版本仍可查看。</p>${data.versions.map(v=>`<div class="box stack"><b>v${v.rev}　${esc(v.note)}</b><small>${date(v.created)} ${clock(v.created)}</small>
      <div class="row wrap">${btn("branch","branch","从此处分支",v.id,"btn")}${v.rev!==w.rev?btn("restore","history","恢复",v.id,"btn"):""}</div></div>`).join("")}`,"medium");return;
  }
  if(pane==="jobs"){
    const jobs=data.jobs.filter(isTest);
    side(`${w.mode==="project"?hint("本机 "+data.direct.engine+" · Windows AppContainer。补丁会自动测试，点击下方版本查看日志。"): ""}<div class="row wrap">${data.wasi?btn("wasi-check","play","运行隔离单测","","btn primary"):""}${btn("checks","code","固定检查","","btn")}${btn("request-test","terminal","容器测试","","btn")}</div>
      <p class="help">${data.wasi?"WASI 只读挂载当前副本，运行纯 Python unittest。":"未配置 WASI，仍可检查语法和换算。"}${data.runner?"容器测试需单独批准。":"未配置容器。"}</p>
      ${jobs.map(j=>choice("job","terminal",checkName(j.kind),`v${j.rev} · ${jobLabel(j)} · ${clock(j.created)}`,j.id)).join("")||empty("time","暂无任务")}`,"medium");return;
  }
  if(pane==="job"){
    const j=data.jobs.find(t=>t.id===item);
    if(!j){side(empty("terminal","当前记录不在最近列表中"));return;}
    let body=j.report;
    try{body=JSON.stringify(JSON.parse(body),null,2);}catch{}
    side(`<div class="row spread"><b>${esc(checkName(j.kind))} · v${j.rev}</b>${pill(status(j.state),j.state==="ok"?"green":j.state==="failed"?"red":"")}</div>
      <pre class="term">${esc(body||status(j.state))}</pre>${j.state==="pending"?hint("只在本机 Docker Desktop 运行已审查快照中的 unittest。容器没有外网和宿主目录挂载。请先核对代码及镜像。",true)
      +`<div class="row wrap">${btn("deny-job","close","拒绝",j.id,"btn")}${data.runner?btn("approve-job","play","批准本次测试",j.id,"btn primary"):pill("未配置运行器","amber")}</div>`:""}
      ${btn("terminal","terminal","所有测试记录","","btn")}`,"wide");return;
  }
  if(pane==="search"){
    side(`<div class="row">${input("query",item,"搜索代码和文献")}${ib("do-search","search","查找")}</div><div id="matches" class="stack"></div>`,"medium");
    $("#query").focus();return;
  }
}

async function action(act,v,el) {
  if(act.startsWith("history-"))return manageHistory(act,v,{rpc,modal,hide,toast,refresh});
  if(act.startsWith("ed-")||act.startsWith("desk-")||act.startsWith("term-"))return desk.handle(act,v,el);
  switch(act){
    case "disk-fold":{
      const shown=!!document.querySelector("#projects .direct-thread");
      collapsed.delete(shown?"local-folders":"local-closed");
      collapsed.add(shown?"local-closed":"local-folders");
      return renderChrome();
    }
    case "disk-open":return go(diskRoute(v||"all"));
    case "journal-prompt":case "journal-report":{
      const card=$('.direct-item[data-seq="'+Number(v)+'"]')?.closest(".work-exchange");
      const report=act==="journal-report";
      const el=card?.querySelector(report?".report-body":".turn-question>span");
      if(!el)return toast("记录已变化，请重新选择");
      const text=report?el.innerText:el.textContent;
      await rpc("copy",{text});return toast(report?"已复制本机执行摘要":"已复制发起问题");
    }
    case "disk-toggle":{
      const target=JSON.parse(v);
      if(activity.key!==target.group)return;
      const node=$('.direct-item[data-seq="'+Number(target.seq)+'"]');
      const box=target.kind==="turn"?node?.closest(".turn-block"):node;
      if(box)box.open=!box.open;
      return;
    }
    case "task-new":{
      const folder=v?data.activity?.groups?.find(x=>x.key===v)?.folder:await rpc("choose");
      if(!folder)return v?toast("目录已变化，请重新选择"):undefined;
      const out=await rpc("files-task-path",{folder});
      const text="本次 WebAGY 任务以 "+out.path+" 为项目根。这是本机任务路径，文件工具的 path、destination 和开发工具的 directory 沿用这个前缀，子路径直接拼接。补丁文件名、Git 文件名和脚本入口用相对路径。运行中只查原任务，回复只汇报业务结果。";
      await rpc("copy",{text});
      return modal("任务路径已复制",'<div class="stack">'+hint("在 Gemini 的任务开头粘贴一次，再写任务内容。另一个对话请重新复制，两个路径可以指向同一目录。")+
        '<p class="mono">'+esc(folder)+'</p><p class="mono">'+esc(out.path)+'</p>'+
        hint("有效至 "+date(out.expires)+" "+clock(out.expires)+"，撤销磁盘权限后立即失效。Chrome 扩展需开启「按任务路径归类」。")+
        btn("task-copy-only","copy","只复制路径",out.path,"btn")+btn("mirror-info","settings","同步设置","","btn")+'</div>');
    }
    case "task-copy-only":await rpc("copy",{text:v});return toast("已复制任务路径");
    case "task-stop":return modal("停用全部任务路径？",hint("所有已复制的任务路径将停止接受新请求，旧记录仍然保留。此操作不会撤销原磁盘权限或中断正在运行的任务。",true)+footer("task-stop-confirm","停用全部路径","","red"));
    case "task-stop-confirm":{const n=await rpc("files-close-task-paths",{confirm:true});hide();return toast("已停用 "+n+" 条任务路径");}
    case "mirror-info":{
      const m=data.activity?.mirror;
      return modal("Gemini 对话列表",'<div class="stack">'+
        hint(m?.error?"本机镜像不可用。":m?.at?(m.imported?"来自你提供的截图与操作编号":"最近从 Chrome 同步 · "+date(m.at)+" "+clock(m.at))+" · "+m.chats.length+" 条":"在 Chrome 的 WebAGY 扩展中开启「同步对话列表」。")+
        '<p><b>日常使用</b>　在 Gemini 里选 WebAGY，直接说出任务。扩展启用「显示发起问题」和「自动匹配新提问」时，可在本机按提问里明确的文件或工具匹配本次调用。新提问片段最多 1600 字，仅在本机加密保存。自动匹配可能有误，右键可取消。完整列表里缺少的对话和已核对的调用会移入「最近删除」，重新出现时自动恢复。侧栏折叠、加载中或只读到当前对话时保留其他记录。</p>'+
        '<p><b>同一项目，多条对话</b>　真实编号优先。并发操作无法区分时保留在「未归属」。需要强区分时可在扩展启用「兼容任务路径」，为各任务分别生成一条路径。沿用同一路径的追问可能合并成一组。</p>'+
        (m?.partial?hint("只核对到当前对话，其他条目保留。"): "")+
        btn("task-new","folder","选择目录并复制任务路径…","","btn")+
        btn("task-stop","close","停用全部任务路径…","","btn")+
        btn("copy-history-rule","copy","复制回执说明（可选）","","btn")+
        btn("history-bin","trash","最近删除","","btn")+
        btn("questions-confirm","close","清除本机问题文本","","btn")+
        (m?.conflicts?hint(m.conflicts+" 个编号出现在多条对话中，已单列在未归属。",true):"")+
        (m?.at||m?.error?btn("mirror-clear","close","清除本机对话列表","","btn red"):"")+'</div>');
    }
    case "copy-history-rule":
      await rpc("copy",{text:"本对话每次使用 WebAGY 时，请从本轮首次调用开始新的记录。若工具参数支持 after_receipt，后续调用传入本轮上一次结果中的 webagy_receipt。回复末尾用行内代码原样列出本轮每条独立链的最后一个 wa_ 回执。若不支持此参数或 linked_previous 为 false，请保留各条独立回执。勿引用历史轮次、文件或日志里的回执，无需为此重复调用工具。"});
      return toast("已复制说明，可在需要时随任务发给 Gemini");
    case "mirror-clear":return modal("清除本机对话列表",hint("删除本机同步的标题、问题文本和编号关联。不会删除网页对话、文件、调用或恢复记录。扩展开着时，下次同步会重新创建列表。",true)+footer("mirror-forget","确认清除","","red"));
    case "mirror-forget":await rpc("forget-sidebar",{confirmed:true});return go(diskRoute("all"));

    case "disk-jump":return activity.jump(v);
    case "questions-confirm":return modal("清除本机问题文本？",hint("所有对话及最近删除中的问题文本都将清除。保留调用和对话标题。扩展仍开启时，下次同步会重新接收网页中显示的问题。",true)+footer("questions-forget","清除问题文本","","red"));
    case "questions-forget":await rpc("forget-questions",{confirmed:true});hide();return refresh(true);
    case "disk-refresh":return refresh(true);
    case "disk-live":await go(diskRoute("all"));$("#feed [data-filter=live]")?.click();return;
    case "window":
      return rpc("window",{action:v});
    case "duo-close":return peer?secondary("close"):split.close();
    case "duo-replace":return peer?secondary("replace"):split.open("",split.direction);
    case "duo-right":case "duo-down":return peer?secondary("replace"):split.open(v,act.slice(4));
    case "duo-new":newModal(pid);splitNew=v;return;
    case "watch-menu":return watchDialog();
    case "watch-stop":case "watch-choose":{
      const owner=wid,folder=act==="watch-choose"?await rpc("choose"):"";
      if(owner!==wid||!folder&&act==="watch-choose")return;
      await rpc("watch-set",{work:owner,folder});hide();return updateWatch();
    }
    case "fold":
      if(innerWidth<=760){$("#shell").classList.toggle("peek");return;}
      folded=!folded;renderChrome();return;
    case "back":if(stack.length){forward.push(navMark());const to=stack.pop();return go(to.wid,to.pid,false);}return;
    case "forward":if(forward.length){stack.push(navMark());const to=forward.pop();return go(to.wid,to.pid,false);}return;
    case "dismiss":hide();return;
    case "group":if(collapsed.has(v))collapsed.delete(v);else collapsed.add(v);renderChrome();return;
    case "thread-branch":case "thread-rename":case "thread-access":{
      if(wid!==v)await go(v);
      if(wid!==v||!work())return;
      return action(act==="thread-branch"?"branch":act.slice(7),act==="thread-branch"?work().checkpoint_ref:"");
    }
    case "work":if(split.id===v){$("#other-pane").focus();return;}return go(v);
    case "example":return go(await rpc("example"));
    case "toggle-overview":return show(pane==="overview"?"":"overview");
    case "toggle-right":return !wid?show("relation"):pane&&pane!=="overview"?show(""):desk.handle("desk-resume");
    case "hide-right":return show("");
    case "overview":case "files":case "relation":case "review":case "job":case "jobs":case "terminal":case "versions":case "artifact":case "artifacts":case "search":return show(act,v);
    case "open-file":return show("file",v);
    case "test-at":return desk.handle("desk-trace",v);
    case "file-at":{const call=visibleCalls.find(c=>c.id===v);return show("file",call.detail,call.rev);}
    case "expand":if(expanded.has(v))expanded.delete(v);else expanded.add(v);renderFeed();return;
    case "day":if(days.has(v))days.delete(v);else days.add(v);renderFeed();return;
    case "older":{
      const owner=wid,first=visibleCalls[0]?.seq;
      if(!owner||!first)return;
      const list=await rpc("history",{work:owner,before:first});
      if(owner===wid&&visibleCalls[0]?.seq===first){visibleCalls=[...list,...visibleCalls];renderFeed();}return;
    }
    case "compact":if(compact.has(wid))compact.delete(wid);else compact.add(wid);renderFeed();return;
    case "jump-scroll":return jumpEnd();
    case "flow":return workflow();
    case "ledger":if(activity.key&&!dialog.open){$("#direct-query")?.focus();return;}return openLedger({rpc,modal,w:work(),directCount:data.activity?.total||0,peer,go,show,hide,current:()=>wid,toast,split,period:v||"all",source:v?"http":"all"});
    case "calls":if(!wid)return toast("先打开一条对话");if(!visibleCalls.length)return toast("本对话还没有工具调用");
      compact.delete(wid);renderFeed();$(".timeline")?.scrollIntoView({block:"start"});return;
    case "diff-file":return desk.handle("desk-pick",v);
    case "split":return desk.handle("desk-unified",v);
    default:return extra(act,v,el);
  }
}
document.addEventListener("click",e=>{
  const el=e.target.closest("[data-do]");
  if(!el || el.disabled || el.dataset.busy)return;
  if(el.dataset.do==="quota-refresh"){
    if(quotaClickAllowed(e,smoke||peer))clickQuota(rpc,toast).catch(fail);
    return;
  }
  if(el.id==="quota-button"&&e.ctrlKey){
    if(!usageShortcut(e,smoke||peer))return;
    e.preventDefault();el.dataset.busy="1";
    rpc("open-usage",{gesture:true})
      .then(()=>toast("已请求系统打开官方用量页，请在装有扩展的 Chrome 中查看"))
      .catch(()=>toast("请在装有 WebAGY 扩展的 Chrome 中打开 Gemini 用量限额"))
      .finally(()=>delete el.dataset.busy);
    return;
  }
  if(el.closest(".command-items"))hide();
  el.dataset.busy="1";action(el.dataset.do,el.dataset.value||"",el).catch(fail).finally(()=>delete el.dataset.busy);
});
document.addEventListener("mousedown",e=>{
  if(e.button!==0)return;
  if(!e.target.closest("#sidebar,[data-do=fold]"))$("#shell").classList.remove("peek");
  const edge=e.target.closest("[data-edge]");
  if(edge)rpc("window",{action:"resize",edge:+edge.dataset.edge}).catch(fail);
  if(e.target.closest("#bar")&&!e.target.closest("button")){
    if(e.detail===2)rpc("window",{action:"max"}).catch(fail);
    else rpc("window",{action:"drag"}).catch(fail);
  }
});
$("#edges").innerHTML=Array.from({length:8},(_,i)=>`<div class="e${i+10}" data-edge="${i+10}"></div>`).join("");
dialog.addEventListener("cancel",e=>{e.preventDefault();hide();});
dialog.addEventListener("click",e=>{if(e.target===dialog && !e.target.contains(document.elementFromPoint(e.clientX,e.clientY)?.closest("button"))) {
  const b=dialog.getBoundingClientRect();
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)hide();
}});
async function start(){
  if(!peer&&!native){$("#feed").innerHTML=empty("laptop","请双击 WebAGY.exe","此页面通过桌面宿主连接本地工作区。");return;}
  if(peer)document.body.classList.add("peer");
  wid=peer?secondary("identify"):smoke?"":localStorage.getItem("work")||"";
  if(!peer&&/^disk:(?:all|unlinked|a[0-9a-f]{24}|c[0-9a-f]{32})$/.test(wid)){activity.select(wid.slice(5));wid="";}
  pid=smoke||peer?"":localStorage.getItem("project")||"";
  if(!peer)await initialize(rpc,toast);
  pane=wid&&useOverview()?"overview":"";
  await refresh(true);
  $("#scroll").scrollTop=positions.get(navMark().wid)??0;
  if(!peer)startQuota(rpc,smoke);
  await split.restore();
  monitor();updateWatch();
  if(!peer&&!smoke)await rpc("workspaceReady");
  if(smoke) {
    const {exercise}=await import("./smoke.mjs");
    return exercise({rpc,go,show,action,refresh,projectDialog,compose,ctx:()=>({data,wid,pid,pane}),hide});
  }
  if(!peer&&location.search==="?connect=1"){
    if(!data.bridge?.running&&data.bridge?.available&&data.bridge?.grants){
      try{
        const result=await rpc("network-resume",{shortcut:true});
        if(result==="started"){toast("正在恢复上次的 MCP 连接");await refresh(true);}
        else if(result==="paused")toast("隧道已手动停止，在连接设置中可以重新启动");
        else if(result==="manual")toast("隧道已离线，请在连接设置中启动");
      }catch{toast("连接未恢复，请在连接设置中检查隧道状态");}
    }
    const m=data.activity?.mirror;
    const wasTrial=wid&&[data.mcp_trial,data.loop_example].includes(wid)&&!isOpen(work())&&!work()?.pending&&!work()?.running;
    if(!activity.key&&(!wid||wasTrial)&&!split.id&&pane!=="studio"){
      const target=m?.active||m?.chats?.[0]?.key||data.activity?.groups?.[0]?.key;
      if(target)await go(diskRoute(target));
    }
  }
  if(location.search==="?connect=1"&&!activity.key&&!peer) {
    const s=await rpc("oauth-status");
    const active=data.works.find(t=>t.mode==="project"&&isOpen(t));
    if(!wid&&data.activity?.groups?.length&&s.grants)await go(diskRoute(data.activity.groups[0].key));
    else if(!wid&&active)await go(active.id);
    else if(!wid&&s.development?.expires>Date.now())await go(s.development.id);
    if(!s.configured&&!active)await settings.open("setup");
    else if(s.legacy&&!s.grants&&!active)await settings.open("computer");
    else if(!work()&&!activity.key)await connectionModal();
  }
  if(!peer&&!smoke&&!data.bridge?.configured&&!dialog.open)await settings.open("setup");
  let updating=false;
  setInterval(async()=>{
    if(updating||$("#panel").inert||dialog.open||menuOpen()||document.documentElement.dataset.drag||document.hidden||["query","file-filter"].includes(document.activeElement?.id))return;
    try{updating=true;await refresh();}catch(e){fail(e);}finally{updating=false;}
  },2100);
}
window.addEventListener("unhandledrejection",e=>fail(e.reason));
window.addEventListener("error",e=>fail(e.error||e.message));
window.addEventListener("webagy-setup-page",e=>{settings.open(e.detail).catch(fail);});
window.addEventListener("webagy-setup-connection",e=>{hide();action(e.detail.act,e.detail.value).catch(fail);});
start().catch(fail);


function undoButton(w){
  const g=data.direct;
  return g&&g.previous!=null&&g.disk_rev===w.rev&&w.rev>g.initial&&(w.mode==="project"||w.access==="local")?
    btn("undo-disk","history","撤销上次写入","","link red"):"";
}
function directBar(w){
  const g=data.direct;
  if(!g||w.mode!=="project")return "";
  const state=!isOpen(w)?"授权结束":g.closed?"写入已结束":"项目开发 · 不限轮次";
  return '<div class="development-bar stack"><div class="row wrap">'+icon("shield",16)+"<b>"+state+'</b><span>'+esc(g.engine)+(g.entry?' · '+esc(g.entry):'')+
    ' · 磁盘 v'+g.disk_rev+' · 工作 v'+w.rev+(g.disk_rev===w.rev?"":"（含未写入修改）")+'</span>'+
    btn("access","folder","查看范围","","link right")+(isOpen(w)?btn("revoke","lock","立即收回","","link red"):"")+
    '</div><small class="path">'+esc(g.root)+'</small></div>';
}
async function previewProject(folder){
  const w=work(), args={...info(),epoch:w.epoch,folder};
  modal("核对项目目录",hint("正在核对导入范围、磁盘内容和当前连接。尚未授权。"));
  const panel=$("#dialog-body");
  try{
    const p=await rpc("project-preview",args);
    if(panel===$("#dialog-body")&&dialog.open&&wid===p.work)projectDialog(p);
  }catch(e){
    if(panel!==$("#dialog-body")||!dialog.open||wid!==w.id)return;
    modal("尚未授权项目",hint(e.message,true)+hint("本地快照仍可阅读。核对连接或目录后可再次授权。")+
      '<div class="row wrap">'+btn("oauth","link","查看连接","","btn")+btn("preview-project","folder","重新选择目录","","btn")+btn("files","file","先浏览快照","","link")+'</div>');
  }
}
function projectDialog(p){
  if(!p.engines.length)return modal("无法启动本机测试",hint("未找到受支持的 Python 3.12 或已注册的 Node.js 运行时。"));
  if(!p.folders.length)return modal("没有可写源码目录",hint("请导入包含 Python 或 JavaScript 源码、测试的项目。"));
  const engines=p.engines.map(k=>[k,k==="python"?"Python 3.12 · unittest":"Node.js · node --test"]);
  const initial=p.engines.find(k=>p.editable[k]?.length)||p.engines[0];
  modal("授权项目开发",'<div class="box stack"><b class="path">'+esc(p.root)+'</b><small>'+esc(projectName(pid))+" / "+esc(work()?.title)+
    " · 可读取 "+p.files+" 个已选文件和本工作记录</small></div>"+
    field("固定测试命令 · Windows AppContainer",select("project-engine",engines,initial))+
    '<div id="entry-picker"></div><div id="direct-paths"></div>'+
    field("授权时长",select("project-time",[["480","8 小时"],["1440","24 小时"],["0","至任务收权或连接到期"]],"0"))+
    '<p class="help">不限提交轮数。最终测试成功且工具明确请求结束时自动收权。关闭网页不会收权，可在时间线立即停止。最晚至 '+date(p.hard)+" "+clock(p.hard)+"。</p>"+
    hint("这会运行已选项目的测试，并允许 Gemini 在测试全过后写入真实目录。只授权你信任、已有备份的代码。测试不保证代码安全。请勿并行编辑。Google 的确认仍由你处理。",true)+
    footer("grant-project","授权并运行基线测试",p.token));
  const update=()=>{
    const engine=$("#project-engine").value;
    const list=p.editable[engine];
    const names=list.filter(n=>engine==="python"?/\.py$/i.test(n):/\.(js|cjs|mjs)$/i.test(n));
    $("#entry-picker").innerHTML=field("附加试跑 · 每轮独立运行，非零退出阻止写入",
      select("project-entry",[["","不附加，只运行测试"],...names.map(n=>[n,n])],""));
    const showPaths=names=>'<pre class="source">'+esc(names.join("\n")||"无")+'</pre>';
    $("#direct-paths").innerHTML='<details class="connection-settings"><summary>可修改 '+list.length+' 个文件 · 可在 '+p.folders.length+' 个目录新增源码或测试</summary>'+
      '<p class="help">已有测试锁定。只允许 '+(engine==="python"?"py / pyi":"js / mjs / cjs / ts / jsx / tsx / css / html")+'。不开放任意命令、虚拟环境或第三方依赖。</p><b>可修改</b>'+showPaths(list)+'<b>可新增的目录（. 表示项目根）</b>'+showPaths(p.folders)+'</details>';
  };
  $("#project-engine").addEventListener("change",update);update();
}
function accessModal() {
  const w=work();if(!w)return modal("本机权限",hint("先创建工作对话，才能为它单独授权。项目导入后默认仅本机可见。")+choice("new","add","新建对话","每个工作都有独立的版本和工具权限"));
  if(w.mode==="project"&&data.direct)return modal("项目开发授权",directBar(w)+
    hint("本机隔离测试通过后写入真实项目。已选文件发生外部变化会停止写入。"+(isOpen(w)?"本工作最晚于 "+date(w.expires)+" "+clock(w.expires)+" 到期。":"已到期，可先退出项目模式再重新授权。"))+
    '<div class="row wrap">'+btn("files","file","查看工作文件","","btn")+undoButton(w)+
    (!isOpen(w)?btn("revoke","lock","退出项目模式","","btn right"):"")+'</div>');
  modal("工作授权",`<div><b>${esc(projectName(pid))} / ${esc(w.title)}</b><p class="help">${isOpen(w)?esc(channel(w.access)+" · "+scopeText(w)+" · "+date(w.expires)+" "+clock(w.expires)+" 到期"):"仅供本机使用，MCP 无权读取"}</p></div>
  ${!isOpen(w)?choice("preview-project","folder","项目开发 · 写入真实目录","选择原目录，一次授权，隔离测试通过后写入"):hint("如需授权真实目录，请先收回当前副本授权。")}
  ${field("指定入口",select("channel",[["http","Gemini Web · HTTPS MCP"],["stdio","本机 stdio MCP"]],isOpen(w)?w.access:"http"))}
  ${field("允许的操作",select("mode",[["read","只读 · 浏览、搜索、分析"],["review","提交修改 · 每次在本机审查"],["auto","限时自动应用 · 只改当前工作副本"],["loop","连续开发 · 修改 Python 副本并自动运行单测"]],isOpen(w)?w.mode:"read"))}
  ${field("授权时长",select("minutes",[["15","15 分钟"],["30","30 分钟"],["60","1 小时"],["240","4 小时"],["1440","24 小时"]],"60"))}
  <div id="grant-info"></div>
  <p class="help">获准的客户端能读取本工作副本、产物与进度。Google 要求的写入确认仍在网页进行。更改或收回授权会使待处理的远程请求失效。</p>
  <div class="row wrap">${isOpen(w)?btn("revoke","lock","立即收回","","btn red"):""}${btn("dismiss","","取消","","btn right")}${btn("grant","shield","确认本机授权","","btn primary")}</div>`);
  const mode=$("#mode"),minutes=$("#minutes"),grant=$('#dialog [data-do="grant"]');
  grant.permission={...info(),epoch:w.epoch};
  const update=()=>{
    const loop=mode.value==="loop";
    for(const opt of minutes.options)opt.disabled=loop&&Number(opt.value)>30;
    if(loop&&Number(minutes.value)>30)minutes.value="30";
    grant.disabled=loop&&!data.wasi;
    $("#grant-info").innerHTML=loop?
      hint(data.wasi?"授权前先跑基线。最多 12 次提交，每次自动在 WASI 运行纯 Python 单测。已有测试锁定，可新增测试。测试未全过也会保留可回退的副本版本。无网络、无宿主命令、不改原目录。":"未检测到已校验的 WASI 运行时。请参阅《连续开发与测试》，不会自动安装或降级到主机执行。",true):
      hint(mode.value==="auto"?"仅改当前副本。最多自动应用 30 分钟或 12 次，之后转逐项审查。容器测试需另行确认。":"授权不会启动服务或自动向 Gemini 发送内容。默认只读，逐项审查时可提交修改或测试请求。");
  };
  mode.addEventListener("change",update);update();
}
function newModal(projectId="",parent="",title=""){
  if(!data.projects.length)return importMenu();
  modal(parent?"从检查点创建分支":"新建对话",
    (parent?hint("新对话从此版本开始，拥有独立的副本和权限。"):field("项目",select("new-project",data.projects.map(p=>[p.id,p.name]),projectId||pid)))+
    field("对话名称",input("work-title",title,"例如，审查吸附量单位",80))+
    '<p class="help">同一个项目可开多条对话。每条对话有独立的工作引用和检查点。</p>'+footer("create","创建对话",parent));
}
function importMenu(){
  modal("导入项目",choice("choose","folder","选择项目目录","仅筛选支持的 UTF-8 文本，不运行脚本，不上传")
    +choice("choose","file","目录中包含 PDF 文献","额外按页提取文本，限可信 PDF，不做 OCR","pdf")
    +choice("preferences","laptop","访问这台电脑的所有盘","用同一个 WebAGY 连接设置各盘的只读或读写权限","computer")
    +choice("example","play","体验 MOF 示例","本机执行单位检查、修复、复测和数据分析")
    +hint("请选具体的项目子目录。导入为本机快照，原文件保持不变。敏感内容筛选可能漏检，授权前请自行复核。"));
}
async function choose(pdf,direct=false) {
  const folder=await rpc("choose");
  if(!folder)return;
  if(/^[a-z]:[\\/]*$/i.test(folder))return settings.open("computer");
  modal("正在筛选项目",hint("正在本机提取文本并检查敏感内容。尚未保存快照。"));
  const token=$("#dialog-body");
  const p=await rpc("preview",{folder,pdf});
  if(token!==$("#dialog-body")){await rpc("cancel_import",{token:p.token});return;}
  preview=direct?{...p,folder}:p;
  const counts={PATH:"隐藏或敏感路径",SENSITIVE:"疑似凭据",LINK:"链接",SIZE:"过大",UNREADABLE:"不可读",TYPE:"非白名单类型",EXTRACTION:"无法提取",BINARY:"二进制",DUPLICATE:"重名"};
  modal("核对导入范围",field("项目名称",input("project-name",p.name))+
    `<div class="row wrap"><label><input type="checkbox" id="pick-all" checked> 全选</label><span id="picked">${p.files.length} 个文件</span><small>${size(p.size)}</small>
     <span class="flex"></span>${input("preview-filter","","筛选路径")}</div>
     <div class="previewfiles"><div class="listbox">${p.files.map(([n,b],i)=>`<div class="row"><input class="pick-file" type="checkbox" data-index="${i}" checked><button class="pick flex" data-do="preview-file" data-value="${i}" title="${esc(n)}"><span class="ell">${esc(n)}</span><small>${size(b)}</small></button></div>`).join("")}</div>
     <div class="preview-block"><pre class="source" id="preview-content">点击文件名预览内容，取消勾选即可排除。</pre><div class="row" id="preview-page"></div></div></div>
     <p class="help">${esc(Object.entries(p.skipped).map(([k,v])=>(counts[k]||k)+" "+v).join(" · ")||"没有跳过的文件")}。被跳过的目录以目录项计数。只有勾选的文本会保存到本机。</p>`+footer("confirm-import",direct?"保存快照并核对授权":"保存本机快照"),true);
}
function projectModal(id) {
  const p=data.projects.find(t=>t.id===id);
  if(!p)return importMenu();
  modal(p.name,`<div class="row wrap">${pill(p.stats.files+" 个文件")}${pill(size(p.stats.size))}${pill("导入于 "+date(p.created))}</div>
  ${choice("new-in","add","新建独立对话","以这个项目的导入快照为基线",p.id)}
  ${choice("select-id","folder","设为当前项目","回到首页，保留已有对话",p.id)}
  <div class="stack">${data.works.filter(t=>t.project===id).map(t=>pick("work","note",t.title,t.id,pill("v"+t.rev))).join("")}</div>
  ${btn("delete-project","trash","删除本机项目",p.id,"red")}`);
}
function queueModal() {
  const groups=data.works.filter(t=>t.pending||t.running);
  const entries=groups.map(t=>choice("pending-work","inbox",projectName(t.project)+" / "+t.title,t.pending+" 待处理 · "+t.running+" 运行中",t.id)).join("");
  modal("待核对与运行中的任务",entries+data.inbox.map(i=>`<div class="box"><p>${esc(i.reason)}</p><div class="row spread"><small>${date(i.created)} ${clock(i.created)}</small>${btn("resolve","check","知道了",i.id,"link")}</div></div>`).join("")||empty("check","没有待处理事项","未能归属的调用不会自动补执行。"));
}
function askWork(){return modal("选择对话",hint("请先打开一条对话。")+data.works.map(t=>pick("work","note",projectName(t.project)+" / "+t.title,t.id)).join("")+btn("new","add","新建对话","","btn"));}
async function workflow(task=null){
  const owner=wid,host=$("#dialog-body");
  await refresh();
  if(wid!==owner||host!==$("#dialog-body"))return;
  const w=work();
  const html=flowBody({data,w,project:projectName(pid),watch:watchOwner===wid?watchResult:null,peer,
    offline:!!task,quota:peer?null:paintQuota()});
  modal("Gemini 工作状态",html);
  if(task&&$("#dialog [data-do=offline-copy]"))$("#dialog [data-do=offline-copy]").task=task;
}
async function prepare(text="",{receipt=false,offline=false,template=null}={}) {
  const w=work();
  if(!w)return askWork();
  const token={...info(),epoch:w.epoch},origin=$("#dialog-body");
  const result=await rpc("work-status",token);
  if(wid!==w.id||origin!==$("#dialog-body"))return;
  const selected=result.work,s=readiness(selected,result.bridge);
  if(!s.ok&&(!offline||selected.mode==="project"))return workflow(receipt?null:{text,template,owner:w.id,epoch:w.epoch});
  if(receipt&&!canPair({...selected,linked:w.linked}))return workflow();
  const task=template===null?text:taskText(template,selected);
  const contents=compose(selected,task,Date.now(),receipt);
  if(!contents)return workflow();
  await rpc("copy",{text:contents});
  hide();
  toast(receipt?"已复制。请在对应的 Gemini 对话发送，并右键关联回执链接":
    !s.ok?"已复制离线草案，联网后请先核对工作权限":task?"已复制任务和工作引用":"已复制本对话续接语，请在 Gemini Web 中发送");
}
function checks(path) {
  if(!wid)return askWork();
  const names=data.files.filter(n=>/\.py$/i.test(n));
  if(!names.length)return modal("运行检查",hint("这个快照中没有 Python 文件。数据文件可在文件面板选择分析。"));
  modal("运行固定检查",field("类型",select("check-kind",[["syntax","Python 语法"],["pressure","Pa → bar 换算表达式"]],path==="units.py"?"pressure":"syntax"))
    +field("文件",select("check-path",[["","全部 Python 文件"],...names],path))
    +hint("在受限子进程解析 Python AST，不导入项目。换算检查仅识别单参数、单条四则运算返回式的 pa_to_bar 函数。")
    +footer("check-now","运行检查"));
}
async function invoke(op,fields) {
  const args={...info(),op,fields};
  const r=await rpc("invoke",args);
  if(wid!==args.work)throw Error("已记录到原对话");
  hide();await refresh(true);return r;
}
function editModal(path) {
  modal(path?"提议精确修改":"提议创建文件",
    field("项目相对路径",path?`<code id="edit-path">${esc(path)}</code>`:input("new-path","","src/example.py",420))
    +field("变更说明",input("reason","","说明修改动机",200))+
    (path?field("原文 · 需要唯一匹配",area("before","",4)):"")+
    field(path?"替换为":"新文件内容",area("after","",6))+footer("propose","预览差异",path),true);
}
async function analyzeModal(path){
  if(!wid)return askWork();
  const selected=path||data.files.find(n=>/\.(csv|tsv)$/i.test(n))||data.files[0];
  modal("科研分析",field("文件",select("analyze-path",data.files,selected))+
    field("分析类型",select("analyze-kind",[["table","CSV / TSV 数值统计"],["raspa","RASPA 输出提取"],["paper","文献结构与 DOI"],["lammps","LAMMPS 热力学输出"],["xvg","GROMACS XVG 序列"],["errors","MLFF / 模型预测误差"]],/\.(csv|tsv)$/i.test(selected)?"table":/\.pdf\.txt$|\.md$/i.test(selected)?"paper":/\.xvg$/i.test(selected)?"xvg":/lammps|\.lmp$/i.test(selected)?"lammps":"raspa"))+
    `<div class="row">${field("横轴 / 参考值列名",input("x-col","","原始列名"))}${field("纵轴 / 预测值列名",input("y-col","","原始列名"))}</div>`+
    hint("表格可选两列绘制散点图。预测误差需要指定参考列及预测列，确认单位一致。模拟序列只分析最后一个有数据的区段。")+
    footer("analyze-now","分析并保存产物"));
}
async function afterUpdate(method,params,message) {
  await rpc(method,params);hide();await refresh(true);if(message)toast(message);
}

function connectionModal(proof=null) {
  closeMenu();
  return settings.open("models",proof);
}
async function extra(act,v,el){
  const value=id=>$("#"+id)?.value||"";
  const w=work();
  switch(act){
    case "new":{
      if(!pid)return importMenu();
      return newModal(pid);
    }
    case "new-in":return newModal(v);
    case "branch":return newModal(pid,v,w.title+" · 分支");
    case "create":{
      const project=v?pid:value("new-project");
      const to=await rpc("new",{project,title:value("work-title"),parent:v||null});
      collapsed.delete(project);
      if(splitNew){const dir=splitNew;splitNew="";hide();await refresh(true);return split.open(to,dir);}
      return go(to,project);
    }
    case "rename":return modal("重命名对话",field("仅影响本地显示",input("rename-value",w.title,"",80))+footer("renamed","保存"));
    case "renamed":return afterUpdate("rename",{work:wid,title:value("rename-value")},"名称已更新");
    case "import":return importMenu();
    case "choose":return choose(v==="pdf");
    case "compare":return modal("与本机目录核对",hint("适合核对其他工具刚完成的修改。仅比较当前副本中已有的同路径文本。不会添加未授权文件、删除缺失文件，也不会修改原目录。")+
      footer("compare-folder","选择新版目录"));
    case "compare-folder":{
      const folder=await rpc("choose");if(!folder)return;
      modal("正在核对",hint("正在本机比较已导入文件。"));
      const token=$("#dialog-body");
      const meta=await rpc("compare",{...info(),folder});
      if(token!==$("#dialog-body")){await rpc("cancel_import",{token:meta.token});return;}
      preview=meta;
      return modal("核对目录 · "+meta.name,
        hint(`匹配 ${meta.matched} 个文件，${meta.unseen} 个未获取，${meta.outside} 个不在当前副本内。副本已有修改的文件默认不选。`)+
        (meta.changed.length?`<div class="listbox">${meta.changed.map((f,i)=>`<label class="row space"><input class="cmp-file" type="checkbox" data-index="${i}" ${f.conflict?"":"checked"}><span class="ell flex">${esc(f.path)}</span>${f.conflict?pill(f.same_as_import?"将回到基线":"副本已改","amber"):""}<small>${size(f.size)}</small></label>`).join("")}</div>`+footer("compare-submit","预览提案"):empty("check","已匹配的文本没有变化")));
    }
    case "compare-submit":{
      const selected=$$(".cmp-file:checked").map(t=>preview.changed[+t.dataset.index].path);
      const plan=await rpc("submit-compare",{work:wid,token:preview.token,selected});
      preview=null;hide();await refresh(true);return show("review",plan);
    }
    case "preview-file":case "preview-next":{
      if(act==="preview-file")previewPage={index:+v,start:1,column:0};
      const page=previewPage;
      const path=preview.files[page.index][0],p=await rpc("preview_text",{token:preview.token,path,start:page.start,column:page.column});
      if($("#preview-content")&&previewPage===page){
        $("#preview-content").textContent=p.text;
        $("#preview-content").scrollTop=0;
        $("#preview-page").innerHTML=`<small>第 ${p.start_line} 行起 · 共 ${p.total_lines} 行</small>${p.start_line>1||p.column?btn("preview-file","back","回到开头",page.index,"link right"):""}${p.next_line?btn("preview-next","right","继续阅读","","link"):""}`;
        previewPage={index:page.index,start:p.next_line,column:p.next_column};
      }
      return;
    }
    case "confirm-import":{
      const selected=$$(".pick-file:checked").map(t=>preview.files[+t.dataset.index][0]);
      const id=await rpc("import",{token:preview.token,title:value("project-name"),selected});
      const folder=preview.folder;
      preview=null;
      if(folder){
        const to=await rpc("new",{project:id,title:"项目开发"});
        await go(to,id);
        return previewProject(folder);
      }
      await go("",id);return newModal(id);
    }
    case "project":return projectModal(v);
    case "projects":case "select-project":return modal(act==="projects"?"项目管理":"选择项目",
      data.projects.map(p=>pick(act==="projects"?"project":"select-id","folder",p.name,p.id,pill(p.stats.files+" 个文件"),p.id===pid)).join("")+
      btn("import","add","导入新项目","","btn")+btn("example","play","体验 MOF 示例","","btn"));
    case "select-id":return go("",v);
    case "delete-project":{
      const p=data.projects.find(t=>t.id===v);
      return modal("删除本机快照",hint("此操作会永久删除这个快照的全部对话、未保存的草稿、修改版本、报告和关联，关闭对应窗格。原目录和已导出文件保留。",true)+field("输入项目名称确认 · "+p.name,input("delete-name"))+footer("deleted","删除本机项目",v,"red"));
    }
    case "deleted":{
      const ids=new Set(data.works.filter(t=>t.project===v).map(t=>t.id));
      if(ids.has(split.id)&&await split.savePeer()===false||ids.has(wid)&&!await saveView())return;
      await rpc("delete",{project:v,name:value("delete-name")});
      if(ids.has(split.id))split.retire();
      for(const i of ids)release(i);
      stack=stack.filter(x=>x.pid!==v&&!ids.has(x.wid));forward=forward.filter(x=>x.pid!==v&&!ids.has(x.wid));
      if(ids.has(wid)||pid===v){
        wid=pid=pane="";visibleCalls=[];await go("","",false);
      }else{hide();await refresh(true);}
      toast("已删除本机快照");return;
    }
    case "computer":return peer?secondary("main"):settings.open("computer");
    case "settings":case "preferences":closeMenu();return peer?secondary("main"):settings.open(v||"general");
    case "nickname":return modal("个人资料",field("本机称呼",input("nickname",data.nickname,"",40))+hint("仅用于工作台的欢迎语，不会读取你的 Google 账户信息。")+footer("settings-save","保存"));
    case "copy-diagnostics":{
      const s=await rpc("oauth-status");
      await rpc("copy",{text:"WebAGY "+data.version+" · "+data.engines.join(" / ")+" · WASI "+(data.wasi?"就绪":"未配置")+" · 隧道"+(s.service.connected?"已连接":"离线")});
      toast("已复制版本摘要");return;
    }
    case "settings-save":return afterUpdate("config",{nickname:value("nickname")},"本机称呼已保存");
    case "automation":return modal("自动化",
      choice("checks","play","运行固定检查","语法和压力表达式检查，无需执行仓库脚本")+
      choice("analysis","chart","科研分析","表格、吸附量与文献结构")+
      choice("access","shield","连续开发与授权","指定目录开发、自动测试与副本权限")+
      choice("queue","inbox","待处理任务","本机审查提案和容器测试")+
      hint("这里提供可重复执行的操作。不会自动触发 Gemini 网页，也不会在后台发送提示词。"));
    case "plugins":{
      const s=await rpc("oauth-status");
      return modal("插件与接入",
      `<div class="stack box"><div class="row">${icon("gemini",22)}<b class="flex">Gemini Web</b>${pill(s.service.connected?"隧道在线":"隧道未连接")}${pill(s.grants?"OAuth 已授权":s.legacy?"旧版已连接":"待授权")}</div>
        <p>通过官方自定义应用连接 HTTPS MCP。普通聊天、工具确认和模型选择仍在 Gemini 网页进行。</p>
        <p class="help">项目和磁盘共用 WebAGY。磁盘范围在「这台电脑」单独设置，网页上的工具确认由 Google 决定。</p>
        <div class="row wrap">${btn("oauth","gemini","连接 Gemini Web","","btn primary")}${btn("preferences","laptop","这台电脑","computer","btn")}${btn("access","shield","查看工作权限","","link")}</div></div>
       <div class="stack box"><div class="row">${icon("puzzle")}<b class="flex">Chrome 扩展</b>${pill(data.browser_seen?"已收到对话事件":"对话跟随可选")}</div>
       <p>「用量同步」读取官方用量卡片，可从顶栏刷新。「同步对话列表」核对可见标题、链接摘要和回复中的操作编号。「对话跟随」用地址摘要切换已关联工作。三个开关可单独关闭。</p>
       <div class="row wrap">${btn("preferences","usage","用量与接入","usage","btn")}${btn("relation","link","对话关联","","link")}</div></div>
       <p class="help">MCP 工具调用无需安装浏览器插件。</p>`);
    }
    case "oauth":case "refresh-live":return connectionModal();
    case "oauth-arm":return connectionModal(await rpc("oauth-arm"));
    case "start-live":case "stop-live":
      if(el)el.disabled=true;
      try{await rpc(act==="start-live"?"network-open":"network-close");return await connectionModal();}
      finally{if(el)el.disabled=false;}
    case "copy-endpoint":await rpc("copy",{text:(await rpc("oauth-status")).url});toast("MCP 地址已复制");return;
    case "new-trial":await go(await rpc("network-trial"));return connectionModal();
    case "new-development":{
      if(el){el.disabled=true;el.textContent="正在运行基线单测…";}
      try{
        const to=await rpc("development-example");
        await go(to);return connectionModal();
      }finally{if(el){el.disabled=false;el.textContent="新建隔离开发示例";}}
    }
    case "copy-development":{
      const d=(await rpc("oauth-status")).development;
      if(!el?.isConnected)return;
      if(!d?.original||d.id!==v||d.expires<=Date.now()||d.remaining!==12)return connectionModal();
      const text=developmentPrompt(d.id);
      if(dialog.open&&$("#development-prompt")?.textContent!==text)return connectionModal();
      await rpc("copy",{text});
      const msg="已复制。请在 Gemini 新对话输入 @，选择 WebAGY 后粘贴发送。";
      const feedback=$("#development-feedback");
      if(feedback){feedback.hidden=false;feedback.textContent=msg;}else toast(msg);
      return;
    }
    case "copy-trial":{
      const trial=(await rpc("oauth-status")).trial;
      if(!el?.isConnected)return;
      if(!trial||trial.id!==v||trial.expires<=Date.now())return connectionModal();
      const text=trialPrompt(trial.id);
      if($("#trial-prompt")?.textContent!==text)return connectionModal();
      await rpc("copy",{text});
      const message=$("#trial-feedback");
      if(message&&el.isConnected){
        message.hidden=false;
        message.textContent="已复制。到 Gemini 输入 @，选中 WebAGY，再粘贴并发送。";
      }
      return;
    }
    case "oauth-revoke":return modal("撤销所有 HTTP 授权",hint("将删除 WebAGY 的新旧 OAuth 注册与令牌，同时收回项目和所有盘的 HTTP 访问权限。后续需要重新连接。",true)+footer("oauth-revoked","确认撤销","","red"));
    case "oauth-revoked":return afterUpdate("oauth-clear",{},"已撤销所有内置连接和 HTTP 工作授权");
    case "menu":case "more":case "model":case "plugin-list":case "quick-menu":case "overview-menu":return openMenu(act,el,data,w);
    case "commands":return commandPalette(modal,w);
    case "zoom-in":case "zoom-out":case "zoom-reset":return settings.zoom(act);
    case "updates":{
      const r=await rpc("updates");
      return modal("检查更新",'<div class="row">'+icon("gemini",25)+'<b>WebAGY '+esc(r.current)+'</b></div>'+hint(r.local===r.current?"本机发布目录中未发现更新版本。":"本机发布目录中找到版本 "+r.local+"，请先核对来源和校验值。")+'<p class="help">仅检查本地 out 目录，不联网下载或安装。</p>'+footer("preferences","更新设置","general"));
    }
    case "find":return modal("查找项目和对话",input("find-value","","按名称搜索")+
      `<div class="listbox" id="found">${(data.activity?.mirror?.chats||[]).map(c=>pick("disk-open","gemini",c.title,c.key,pill(c.count+" 次"))).join("")}
      ${(data.activity?.groups||[]).map(g=>pick("disk-open","folder",g.folder||g.title,g.key,pill(g.count+" 次"))).join("")}
      ${data.works.map(t=>pick("work","note",projectName(t.project)+" / "+t.title,t.id,pill("v"+t.rev))).join("")}
      ${data.projects.map(p=>pick("project","folder",p.name,p.id)).join("")}</div>`+
      (wid?btn("search","search","在当前项目全文中搜索","","link"):""));
    case "choose-project":return choose(false,true);
    case "stop-work-check":{
      const list=data.works.filter(t=>t.access==="http");
      if(!list.length)return;
      modal("收回全部 HTTP 工作权限",hint("下列工作将切换为仅本机，并暂停跨盘访问。待审批的远程提案和测试请求会失效。不会断开 Chrome、隧道、OAuth 或本机 stdio。已执行的操作不会撤销。",true)+
        '<div class="listbox">'+list.map(t=>'<div class="row access-summary"><span class="flex ell">'+esc(projectName(t.project)+" / "+t.title)+'</span>'+pill(scopeText(t))+'</div>').join("")+'</div>'+
        footer("stop-work-now","确认收回 "+list.length+" 条工作权限","","red"));
      $('#dialog [data-do="stop-work-now"]').expected=Object.fromEntries(list.map(t=>[t.id,t.epoch]));
      return;
    }
    case "stop-work-now":{
      if(!el?.expected)return;
      return afterUpdate("revoke-http-work",{confirm:true,expected:el.expected},"已收回全部 HTTP 工作权限，连接保持不变");
    }
    case "open-authorizations":{
      await refresh();
      const list=data.works.slice().sort((a,b)=>Number(isOpen(b))-Number(isOpen(a)));
      return modal("管理已有工作授权",hint("按对话管理。打开详情不会改变授权。")+
          (data.bridge?.drives?choice("preferences","laptop","这台电脑",data.bridge.drives.unknown?"请检查跨盘连接状态":"跨盘访问已授权 · 管理和暂停","computer"):"")+
        (list.length?'<div class="listbox">'+list.map(t=>pick("thread-access","shield",projectName(t.project)+" / "+t.title,t.id,pill(scopeText(t),isOpen(t)?"green":""),t.id===wid)).join("")+'</div>':
          empty("folder","尚未创建工作对话","导入项目后即可按需授权"))+
          '<div class="row wrap">'+btn("oauth","left","模型设置","","link")+
          (list.some(t=>t.access==="http")?btn("stop-work-check","lock","收回全部 HTTP 工作权限","","link red right"):"")+'</div>');
    }
    case "preview-project":{
      const folder=await rpc("choose");
      if(folder)return previewProject(folder);
      return;
    }
    case "grant-project":{
      const args={work:wid,token:v,confirm:true,entry:value("project-entry"),minutes:+value("project-time"),engine:value("project-engine")};
      if(el)el.disabled=true;
      modal("项目开发",hint("正在运行基线测试。完成后将开启项目权限，可在时间线收回。"));
      try{
        await rpc("project-grant",args);
        await go(args.work);
        toast("项目开发已授权。复制续接语后，在 Gemini Web 补上任务并发送");
      }catch(e){hide();await refresh(true);fail(e);}
      return;
    }
    case "undo-disk":return modal("撤销项目写入",hint(data.direct.root)+
      hint("将写回前一版本 v"+data.direct.previous+"，移除本次新增的文件并收回权限。如果磁盘已变化，将停止操作。",true)+
      footer("undo-disk-now","确认撤销并收权",JSON.stringify({...info(),disk:data.direct.disk_rev}),"red"));
    case "undo-disk-now":return afterUpdate("project-undo",JSON.parse(v),"已撤销上次项目写入并收回权限");
    case "access":return accessModal();
    case "grant":{
      const owner=el?.permission||$('#dialog [data-do="grant"]')?.permission;
      if(!owner||owner.work!==wid)return toast("对话已切换，请重新核对工作权限");
      const args={...owner,channel:value("channel"),mode:value("mode"),minutes:+value("minutes")};
      if(el&&args.mode==="loop"){el.disabled=true;el.textContent="正在运行基线单测…";}
      try{
        await rpc("access",args);
        if(wid===args.work){hide();await refresh(true);toast(args.mode==="loop"?"连续开发已开启，仅限当前副本":"工作权限已更新，网络连接状态不变");}
      }finally{if(el){el.disabled=false;el.textContent="确认本机授权";}}
      return;
    }
    case "revoke":return afterUpdate("access",{work:wid,channel:"local",mode:"read",minutes:15},"已收回本工作 MCP 权限");
    case "queue":return queueModal();
    case "pending-work":{
      await go(v);
      if(pendingPlan())return show("review",pendingPlan().id);
      const job=data.jobs.find(t=>["pending","running"].includes(t.state));
      if(job)return show("job",job.id);
      return;
    }
    case "resolve":await afterUpdate("config",{dismiss:v});return queueModal();
    case "follow":return afterUpdate("config",{follow:!data.follow},data.follow?"已暂停页面跟随":"已启用页面跟随");
    case "pair-prompt":return prepare("请调用 pair_receipt，使用新请求编号 "+crypto.randomUUID()+"。把返回的 receipt_link 原样显示为可右键点击的链接，不访问它。此步骤只做本机页面关联。",{receipt:true});
    case "offline-copy":{
      const t=el?.task;
      if(!t||t.owner!==wid||t.epoch!==w?.epoch)return workflow();
      return prepare(t.text,{offline:true,template:t.template});
    }
    case "pair":return modal("确认显示关联",hint("将插件最近报告的对话与当前本机工作关联。请核对两边的对话。此操作不会授予工具权限。",true)
      +`<b>${esc(w.title)}</b><small>页面摘要 ${esc(v.slice(0,10))}… · ${clock(data.browser_seen)}</small>`+footer("pair-now","确认关联",v));
    case "pair-now":{
      const result=await rpc("pair",{work:wid,route:v});hide();await refresh(true);
      toast(result==="paired"?"已关联本机视图":"关联存在冲突，已保留原记录");return;
    }
    case "detach":return afterUpdate("detach",{work:wid},"已解除显示关联，工作权限未改变");
    case "quick":return modal("工作工具",btn("mention-list","file","复制文件引用","","navbutton")+
      btn("templates","note","复制任务模板","","navbutton")+
      (w?btn("search","search","搜索项目","","navbutton")+btn("edit","add","提议新建文件","","navbutton")+btn("analysis","chart","科研分析","","navbutton")+
      btn("checks","play","运行检查","","navbutton")+btn("save-note","history","更新进度","","navbutton")+btn("save-report","note","保存本机报告","","navbutton"):"")+
      btn("import","folder","导入新项目","","navbutton"));
    case "templates":return modal("任务模板",templates.map(([t,d],i)=>choice("template","note",i===1&&taskText(i,w)!==d?"修复方案与测试设计":t,taskText(i,w),i)).join(""));
    case "template":return prepare("",{template:+v});
    case "mention-list":if(!w)return askWork();return modal("复制文件引用",input("mention-filter","","筛选路径")+`<div id="mentions" class="listbox">${data.files.map(n=>pick("mention","file",n,n)).join("")}</div>`);
    case "mention":case "line-comment":{
      const ref="@"+v+(act==="line-comment"?"，请核对":"");
      if(w&&readiness(w,data.bridge).ok)return prepare(ref);
      await rpc("copy",{text:ref});hide();toast("已复制相对文件引用，未包含 MCP 工作授权");return;
    }
    case "copy-task":return prepare();
    case "hit":{const [path,line]=JSON.parse(v);return jump(path,line);}
    case "outline-next":case "outline":{
      const [path,offset]=act==="outline-next"?JSON.parse(v):[v,0];
      const owner=wid,r=await rpc("invoke",{...info(),op:"code_outline",fields:{path,offset}});
      if(wid!==owner)return;
      return modal("声明与标题",hint("按常见语言的声明和文档标题匹配。结果可能不完整。")+
        `<div class="listbox">${r.symbols.map(s=>pick("hit","code",s.line+"　"+s.declaration,JSON.stringify([path,s.line]))).join("")||empty("search","没有提取到标题")}</div>`+
        (r.next_offset?btn("outline-next","right","下一页",JSON.stringify([path,r.next_offset]),"btn"):""));
    }
    case "save-note":return modal("工作进度",field("已完成、证据和下一步",area("progress",w.summary,7))+footer("note-saved","保存进度"));
    case "note-saved":await invoke("save_checkpoint",{summary:value("progress")});toast("工作进度已保存");return;
    case "save-report":return modal("保存本地报告",field("标题",input("report-title","","报告标题",100))+field("正文",area("report","",10))+footer("report-saved","保存产物"),true);
    case "report-saved":{const r=await invoke("save_report",{title:value("report-title"),body:value("report")});return show("artifact",r.artifact_id);}
    case "restore":return modal("恢复较早版本",hint("会为当前工作创建一个新版本，未处理的旧提案失效。不会覆盖原文件。",true)+footer("restore-now","恢复至该版本",v));
    case "restore-now":await afterUpdate("restore",{work:wid,current:w.checkpoint_ref,target:v},"已新建恢复版本");return show("versions");
    case "edit":return editModal(v);
    case "propose":{
      const r=await invoke("propose_patch",{reason:value("reason"),edits:[{path:v||value("new-path"),old:value("before"),new:value("after")}]});
      return show("review",r.plan_id);
    }
    case "confirm-bad":return modal("语法预检未通过",hint("这个副本将包含未通过语法预检的 Python 文件。请核实后决定是否仍要应用。",true)+footer("accept","仍然应用到副本",v,"red"));
    case "accept":case "reject":
      hide();
      await rpc("decide",{work:wid,plan:v,accept:act==="accept"});
      pane="overview";await refresh(true);toast(act==="accept"?"已应用到独立副本":"已拒绝提案");return;
    case "wasi-check":{
      if(el?.closest(".console"))return desk.handle("term-run","test");
      if(el)el.disabled=true;
      const args=info();
      try{
        toast("正在离线运行隔离单测…");
        const r=await rpc("wasi-check",args);
        if(wid!==args.work)return;
        await refresh(true);return show("job",r.job_id);
      }finally{if(el)el.disabled=false;}
    }
    case "request-test":
      if(!data.runner)return modal("容器测试未启用",hint("未检测到已配置的本机 Docker Desktop 与固定镜像。不会安装、拉取镜像或在宿主机运行项目。")+btn("checks","play","使用固定检查","","btn"));
      return modal("申请容器测试",hint("会加入本机审批队列。批准后使用固定镜像运行独立副本中的 Python unittest。",true)+footer("queue-test","加入待审批"));
    case "queue-test":{const r=await invoke("request_test",{kind:"python_unittest"});return show("job",r.job_id);}
    case "approve-job":case "deny-job":return afterUpdate("decide_job",{work:wid,job:v,accept:act==="approve-job"},"测试请求已处理");
    case "checks":return checks(v);
    case "check-now":{const r=await invoke("run_check",{path:value("check-path"),kind:value("check-kind")});return show("artifact",r.artifact_id);}
    case "analysis":return analyzeModal(v);
    case "analyze-now":{
      const r=await invoke("analyze_file",{path:value("analyze-path"),kind:value("analyze-kind"),x:value("x-col"),y:value("y-col")});
      return show("artifact",r.artifact_id);
    }
    case "export":case "export-report":{
      const res=await rpc("export",{...info(),kind:act==="export-report"?"report":v,id:v});
      return modal("已导出到本机",hint(res.relative)+btn("show-exports","folder","打开导出目录","","btn"));
    }
    case "show-exports":return rpc("showExports");
    case "do-search":{
      const q=value("query").trim();if(!q)return;
      const r=await rpc("invoke",{...info(),op:"search_code",fields:{query:q,offset:Number(v)||0}});
      item=q;
      if(!$("#matches"))return;
      $("#matches").innerHTML=r.hits.map(h=>choice("hit","file",h.path+" · "+h.line,h.snippet,JSON.stringify([h.path,h.line]))).join("")||empty("search","没有匹配");
      if(r.next_offset)$("#matches").insertAdjacentHTML("beforeend",btn("do-search","right","下一页",r.next_offset,"btn"));return;
    }
    default:throw Error("未识别的界面操作");
  }
}
document.addEventListener("input",e=>{
  const node=e.target,q=(node.value||"").toLocaleLowerCase();
  const target=({"find-value":"#found .pick","mention-filter":"#mentions .pick","preview-filter":".previewfiles .row"})[node.id];
  if(target)$$(target).forEach(v=>v.hidden=!v.textContent.toLocaleLowerCase().includes(q));
  if(node.id==="pick-all")$$(".pick-file").forEach(v=>v.checked=node.checked);
  if(node.classList.contains("pick-file")||node.id==="pick-all"){
    const a=$$(".pick-file:checked").length,b=$$(".pick-file").length;
    $("#picked").textContent=a+" / "+b+" 个文件";
    $("#pick-all").checked=a===b;$("#pick-all").indeterminate=a>0&&a<b;
  }
});
document.addEventListener("keydown",e=>{
  if(e.defaultPrevented||e.isComposing||e.keyCode===229)return;
  if(menuKey(e)){e.preventDefault();return;}
  if(e.key==="Escape"&&!dialog.open&&$("#shell").classList.contains("peek")){$("#shell").classList.remove("peek");return;}
  const key=e.key.toLocaleLowerCase(), id=e.target.id;
  const ctrl=e.ctrlKey&&!e.altKey;
  const scale=ctrl?({"+":"zoom-in","=":"zoom-in","-":"zoom-out","0":"zoom-reset"})[key]:null;
  if(scale&&!e.repeat){e.preventDefault();settings.zoom(scale).catch(fail);return;}
  if(ctrl&&key===","&&dialog.classList.contains("settings-window")&&dialog.open){e.preventDefault();hide();return;}
  if(dialog.open){
    if(key==="enter"&&e.target.tagName==="INPUT"&&e.target.type==="text"){
      e.preventDefault();(dialog.querySelector(".footer .primary")||dialog.querySelector(".listbox .pick:not([hidden])"))?.click();
    }
    return;
  }
  if($("#panel").inert)return;
  if(ctrl&&key==="d"&&wid&&!e.target.closest?.(".CodeMirror,.reader")){
    e.preventDefault();action(e.shiftKey?"duo-down":"duo-right","").catch(fail);return;
  }
  if(e.target.closest?.(".CodeMirror")&&!(ctrl&&["w","tab","p"].includes(key)))return;
  if(desk.key(e)){e.preventDefault();return;}
  const actionName=ctrl?({k:"find",n:"new",p:e.shiftKey?"commands":null,b:"fold",",":"settings"})[key]:key==="escape"?"hide-right":id==="query"&&key==="enter"?"do-search":null;
  if(actionName){e.preventDefault();if(!e.repeat)action(actionName,"").catch(fail);}
});

