import {btn,ib,icon,esc,clock,date,ago,empty,size,opName} from "./view.mjs";
import {labels} from "./computer.mjs";
import {exchange} from "./chat-turn.mjs";

const number=n=>Number(n).toLocaleString("zh-CN");
export const route=key=>"disk:"+key;
const shortName=path=>String(path).replaceAll("\\","/").replace(/\/$/,"").split("/").at(-1);
const useIcon=r=>r.kind==="change"?"edit":r.kind==="run"?"terminal":
    r.op.includes("directory")?"folder":r.op.includes("find")||r.op.includes("search")?"search":
    r.op.startsWith("inspect")?"tools":r.op==="git_diff"?"review":"file";
const label=r=>labels[r.op]||opName[r.op]||r.op;
const operation=r=>!r.request&&r.op==="read_file"?"read_disk_file":r.op;
const tone=r=>r.problem?"red":r.live?"blue":r.state==="undone"?"muted":r.kind==="read"?"":"green";
function outcome(r){
  const d=r.details||{};
  if(d.request)return ({replay:"重复请求 · 未再次执行",rejected:"参数未通过",error:"已拒绝",failed:"未通过",ok:"已完成"})[d.request]||"";
  if(r.interrupted)return "运行中断";
  if(r.live)return "运行中";
  if(r.state==="blocked")return d.error==="CHANGED"?"版本已变化":"已拦截";
  if(r.state==="pending"||r.state==="uncertain")return "待核对";
  if(r.state==="undone")return "已撤销";
  if(d.error)return "读取异常";
  const score=d.total!=null&&d.passed!=null?d.passed+"/"+d.total:"";
  if(r.problem)return score?score+" 未通过":d.exit_code!=null?"退出码 "+d.exit_code:"未通过";
  if(d.state==="written")return "已写回 "+r.paths.length+" 个文件";
  if(score)return score+" 通过";
  if(d.exit_code===0)return r.op==="run_npm_build"?"构建通过":"退出码 0";
  return r.kind==="change"?"已完成":"";
}
export function shelf(s,key,closed){
  if(s?.error)return btn("disk-open","alert","重试加载本机调用","all","navbutton");
  const m=s?.mirror,chats=m?.chats||[];
  const expanded=closed.has("local-folders")||!closed.has("local-closed")&&(key==="all"||key.startsWith("a"));
  const list=`<div class="disk-shelf web-chat-shelf">
    <button class="disk-heading" data-do="mirror-info" title="${m?.verified?"上次 Chrome 同步于 "+date(m.at)+" "+clock(m.at):"核对同步状态"}">
    ${icon("gemini",16)}<span>Gemini 对话</span><span class="right">${m?.error?"读取异常":m?.imported?"本机补录":m?.verified?(m.partial?"仅当前 · ":"")+clock(m.at).slice(0,5):"待同步"}</span>${icon("next",12)}</button>
    ${chats.map(c=>`<button class="thread web-thread ${key===c.key?"active":""}" data-do="disk-open" data-value="${c.key}" title="${esc(c.title)} · ${c.turns} 组记录 · ${c.count} 次调用">
      <span class="ell">${esc(c.title)}</span><span class="when">${c.restored?"已恢复":c.turns?number(c.turns)+(c.taskGroups||c.localGroups?" 组":" 轮"):c.count?"待分轮":""}</span></button>`).join("")}
    ${m?.at&&!chats.length?'<span class="mirror-empty">侧栏暂无对话</span>':""}</div>`;
  const bin=s?.retired?`<button class="disk-heading history-bin-link" data-do="history-bin" title="恢复或彻底删除本机记录">${icon("trash",15)}<span>最近删除</span><span class="right">${number(s.retired)}</span></button>`:"";
  if(!s?.total)return list+bin;
  return list+`<div class="disk-shelf">
    ${s.unlinked?`<button class="disk-heading ${key==="unlinked"?"active":""}" data-do="disk-open" data-value="unlinked" title="没有足够证据确定所属对话">
       ${icon("inbox",15)}<span>未归属</span><span class="right">${number(s.unlinked)}</span></button>`:""}
    <div class="local-summary">
      <button class="disk-heading ${key==="all"?"active":""}" data-do="disk-open" data-value="all" title="查看完整的本机记录">
        ${icon("history",15)}<span>本机记录</span><span class="right">${s.loading?"载入中":number(s.total)}</span></button>
      ${ib("disk-fold",expanded?"down":"next",expanded?"收起目录":"按目录浏览","","",13)}</div>
    ${expanded?s.groups.map(g=>`<button class="thread direct-thread ${key===g.key?"active":""}" data-do="disk-open" data-value="${esc(g.key)}" title="${esc(g.folder||g.title)} · ${ago(g.at)}">
      ${icon(g.folder?"folder":"laptop",14)}<span class="ell">${esc(g.title)}</span><span class="when">${g.live?"运行中":number(g.count)}</span></button>`).join(""):""}
    </div>${bin}<div class="disk-divider">本机项目</div>`;
}
function heading(rows){
  if(rows.length&&rows.every(r=>r.kind==="reuse"))return "重复请求 · 已复用";
  const run=rows.filter(r=>r.kind==="run"),edit=rows.filter(r=>r.kind==="change");
  if(edit.length&&run.length)return "修改与验证";
  if(edit.length)return edit.some(r=>r.op==="apply_tested_patch")?"验证并写回":"文件修改";
  if(run.length){
    const build=run.some(r=>r.op==="run_npm_build");
    if(!build&&rows.some(r=>r.op.startsWith("inspect_")))return "环境检查与测试";
    return build&&run.length>1?"测试与构建":build?"工程构建":run.some(r=>r.op.endsWith("_file"))?"运行与调试":"测试验证";
  }
  return rows.every(r=>r.op==="get_development_result")?"查询任务进度":
    rows.every(r=>r.op.startsWith("inspect_"))?"环境检查":"阅读与检查";
}
function steps(rows,selected,picking,filtering){
  if(filtering||rows.length<8)return rows.map(r=>item(r,selected,picking)).join("");
  const clusters=[];
  for(const r of rows){
    const last=clusters.at(-1);
    if(r.kind==="read"&&!r.problem&&!r.live&&last?.[0].kind==="read"&&!last[0].problem&&!last[0].live&&last[0].group===r.group)last.push(r);
    else clusters.push([r]);
  }
  return clusters.map(group=>{
    const content=group.map(r=>item(r,selected,picking)).join("");
    if(group.length<4)return content;
    const paths=[...new Set(group.flatMap(r=>r.paths).map(shortName).filter(Boolean))];
    const hint=paths.slice(0,3).join("、")+(paths.length>3?" 等":"");
    return `<details class="trace-reads" data-reads="${group[0].seq}"><summary>${icon("next",13)}${icon("folder",15)}连续读取 ${group.length} 次<span class="ell">${esc(hint)}</span></summary>${content}</details>`;
  }).join("");
}
function turn(rows,chat,selected,opened,filtering,questions,picking){
  const first=rows[0],last=rows.at(-1),id=first.round;
  const question=questions?.[id]||"";
  const kind=!chat?"本机第 "+id+" 段":!id?"轮次待核对":
    first.roundSource==="activity"?"第 "+id+" 轮":first.roundSource==="local"?"本机归档 "+id:first.roundSource==="task"?"任务组 "+id:
    chat.taskGroups||chat.localGroups?"回复组 "+id:"第 "+id+" 轮";
  const time=clock(first.at)+(first.at!==last.at?" – "+(date(first.at)!==date(last.at)?date(last.at)+" ":"")+clock(last.at):"");
  const changed=rows.filter(r=>r.kind==="change"&&!r.problem&&!r.live&&r.state==="done");
  const names=[...new Set(rows.map(r=>r.directory).filter(Boolean))];
  const context=chat&&names.length?`<small class="turn-directory" title="${esc(names.join("、"))}">${icon("folder",13)}<span class="ell">${esc(names[0])}</span>${names.length>1?" +"+(names.length-1):""}</small>`:"";
  const shown=first.roundCount>rows.length?first.roundCount+" 次调用 · 显示 "+rows.length+" 次":rows.length+" 次调用";
  const files=new Set(changed.flatMap(r=>r.paths));
  const tests=new Map();
  for(const r of rows){
    if(r.kind==="run"&&!r.request)tests.set(r.op,r);
  }
  const progress=[["read","读取"],["change","修改"],["run","执行"],["reuse","复用"]].map(([k,l])=>{
    const n=rows.filter(r=>r.kind===k).length;
    return n?l+" "+n:"";
  }).filter(Boolean).join(" · ");
  const live=rows.some(r=>r.live),bad=rows.filter(r=>r.problem).length;
  if(chat)return exchange({rows,id,question,kind,time,context,shown,progress,live,
    open:opened.has(String(id))||filtering&&!opened.has("-"+id),
    content:steps(rows,selected,picking,filtering),details:{label,outcome,tone}});
  const proof=[...tests.values()].map(r=>`<span class="turn-test">${esc(label(r))} <b class="${tone(r)}">${esc(outcome(r))}</b></span>`).join("");
  const identity=String(id);
  return `<details class="turn-block" data-round="${identity}" ${opened.has(identity)||filtering&&!opened.has("-"+identity)?"open":""}>
    <summary class="turn-head">
      <span class="turn-bullet">${chat&&id?icon("gemini",18):icon(chat?"time":"history",16)}</span>
      <span class="turn-group"><span class="turn-title"><b>${kind}</b><span>${heading(rows)}</span>${context}<time>${time}</time></span>
        ${question?`<span class="turn-question"><small>我</small><span>${esc(question)}</span></span>`:""}
        <span class="turn-stats">${icon("next",13)}<span>${live?"正在执行 · ":""}${shown}</span><span>${progress}</span>${bad?'<span class="turn-issues">'+bad+' 次异常</span>':""}</span>
        ${proof||files.size?`<span class="turn-summary">${files.size?`<span>已更改 <b>${files.size}</b> 个文件</span>`:""}${proof}</span>`:""}
      </span>
    </summary>
    <div class="turn-content">${rows.map(r=>item(r,selected,picking)).join("")}</div>
  </details>`;
}
const matchReasons={
  path:"提问中的完整路径和操作目标一致",file:"文件名与所属目录同时符合提问",target:"操作目标符合本轮指定的文件或目录",
  tool:"本轮明确提到了这项工具或操作",job:"查询的是本轮发起的同一个任务",chain:"请求明确关联了本轮的上一次调用"
};
function item(r,selected,picking){
  const d=r.details;
  const targets=r.paths.map(shortName).filter(Boolean);
  const filename=selected&&r.paths.length===1&&r.paths[0].replaceAll("/","\\").toLowerCase()===selected.folder.toLowerCase()?
    "":targets.join("、");
  const meta=[operation(r),date(r.at)+" "+clock(r.at),d.suite,d.runtime,
    d.elapsed!=null?(d.elapsed/1000).toFixed(2)+" 秒":"",
    d.total!=null?d.passed+"/"+d.total+" 通过":"",d.exit_code!=null?"退出码 "+d.exit_code:"",
    d.outputs?.files!=null?"临时产物 "+d.outputs.files+" 个 · "+size(d.outputs.bytes):"",
    d.error].filter(Boolean).map(esc).join(" · ");
  return `<details class="direct-item" data-seq="${r.seq}">
    <summary>
      <span class="direct-seq">${picking?`<input type="checkbox" data-pick="${r.seq}" aria-label="选择记录 ${r.seq}" ${picking.has(r.seq)?"checked":""}>`:""}${r.request?"R"+r.request:"#"+r.seq}</span><time>${clock(r.at)}</time>
      <span class="direct-action">${icon(useIcon(r),15)}<span class="ell">${r.estimate?'<small class="local-tag estimate" title="依照新提问中明确的文件目标、工具或关联请求推断，可右键取消">自动匹配</small>':r.taskPath?'<small class="local-tag">任务路径</small>':r.manual?'<small class="local-tag">本机归档</small>':""}${esc(label(r))}${filename?`　<span class="blue">${esc(filename)}</span>`:""}</span></span>
      <span class="ell direct-result ${tone(r)}">${esc(outcome(r))}</span>${icon("next",13)}
    </summary>
    <div class="direct-detail"><span>${meta}</span>
      ${r.estimate?`<div class="estimate-reason">${esc(matchReasons[r.estimate]||"本轮提问与操作目标相关")}。这是本机推断，未获网页编号核实。${selected?"":"可在对话内右键取消。"}</div>`:""}
      ${r.launches?`<div>实际启动 ${r.launches} 次隔离进程（不含工具自身的子进程）</div>`:""}
      ${typeof d.rpcMatch==="boolean"?`<div>与 30 秒内上次同参数请求相比，RPC 编号${d.rpcMatch?"相同":"不同"}，前驱回执和操作键${d.keyMatch?"相同":"有变化"}。仅用于排查，不据此判断对话来源。</div>`:""}
      ${r.paths.map(p=>`<div class="mono">${esc(p)}</div>`).join("")}
      ${d.stages?.length?`<div>${d.stages.map(esc).join(" → ")}</div>`:""}
      ${d.hasLog?'<pre class="direct-log">正在读取本机输出…</pre>':""}
      ${!selected?btn("disk-open","folder","所在分组",r.group,"link"):""}</div>
    </details>`;
}
export function directHistory({rpc,refresh,fail}){
  let key="",query="",filter="all",pages=1,oldest=false,tail=false,delay,currentPage,picking=null;
  const cache=new Map(),expansion=new Map();
  const longQuestions=new Set();
  let resizeObserver;
  const redraw=()=>refresh(true).catch(fail);
  function select(value){
    clearTimeout(delay);
    if(key===value)return;
    key=value;query="";filter="all";pages=1;tail=false;picking=null;oldest=key.startsWith("c");
    cache.clear();resizeObserver?.disconnect();
  }
  const options=()=>({group:key,query,filter,pages,oldest,tail});
  async function jump(where){
    const scroll=document.querySelector("#scroll"),bottom=where==="last",here=key;
    if(!currentPage||currentPage.key!==key)return;
    if(currentPage.rows.length<currentPage.matches&&tail!==bottom){
      tail=bottom;pages=1;await refresh(true);
    }
    if(here===key)scroll.scrollTo({top:bottom?scroll.scrollHeight:0,behavior:"instant"});
  }
  async function output(row,r){
    const el=row.querySelector(".direct-log");
    if(!el||!row.open)return;
    const id=r.seq+"."+r.at;
    try{
      const text=cache.get(id)??await rpc("disk-log",{seq:r.seq,at:r.at});
      if(!el.isConnected||!row.open)return;
      el.textContent=text||"没有可显示的输出";
      if(!r.live&&cache.size<32)cache.set(id,text);
    }catch{el.textContent="无法读取此条输出。";}
  }
  function render(feed,s){
    const p=s?.page;
    if(!p||p.key!==key){
      feed.innerHTML=empty("history",s?.error?"本机记录暂时不可用":"正在读取直接调用","",btn("disk-open","sync","重新加载",key,"btn"));return;
    }
    const selected=p.group,chat=p.chat;currentPage=p;
    let root=feed.querySelector(".direct-journal");
    if(!root||root.dataset.key!==key){
      resizeObserver?.disconnect();
      feed.innerHTML=`<section class="direct-journal ${chat?"chat-journal":""}" data-key="${esc(key)}">
        ${chat?`<div class="thread-controls row"><h1 class="title ell"></h1><span class="flex"></span>
          <button type="button" class="chat-search ico" aria-label="搜索本对话" title="搜索本对话">${icon("search",16)}</button>
          <button type="button" class="chat-options ico" title="查看同步、目录和筛选" aria-label="查看同步、目录和筛选" aria-expanded="false">${icon("filter",16)}</button></div><div class="chat-tools" hidden>`:""}

        <div class="direct-intro row"><span>${chat?"Gemini Web":"这台电脑"}</span> / ${chat?"对话调用":"直接调用"}<span class="flex"></span>${key==="unlinked"?btn("task-new","folder","复制任务路径…","","link"):""}${btn("preferences","settings","权限与恢复","computer","link")}</div>
        ${chat?"":'<h1 class="title"></h1>'}<div class="direct-location"></div><div class="direct-related row wrap"></div><div class="direct-last"></div>
        <div class="direct-tools"><div class="direct-filters"></div>
          <div class="row direct-search">${icon("search",15)}<input id="direct-query" type="search" placeholder="提问、文件名、工具或编号" aria-label="检索直接调用" autocomplete="off" maxlength="120">
            <button class="ico direct-order" aria-label="切换时间顺序"></button>${ib("disk-refresh","sync","刷新记录")}</div>
        </div>${chat?"</div>":""}<div class="row tally-wrap"><div class="direct-tally flex"></div><div class="filing-tools row"></div><button class="link toggle-turns" type="button">全部展开</button></div><button class="link direct-earlier">加载上方记录</button><div class="direct-rows"></div>
        <button class="link direct-older">加载更多</button>
        <p class="direct-help">按本机目录和时间归档。未取得 Gemini 网页对话 ID，同一目录可能包含不同对话。按每次请求记录，复用项不重复执行。</p></section>`;
      root=feed.querySelector(".direct-journal");
      if(chat){
        const bar=root.querySelector(".chat-tools"),options=root.querySelector(".chat-options");
        const show=on=>{bar.hidden=!on;options.setAttribute("aria-expanded",String(on));};
        options.onclick=()=>show(bar.hidden);
        root.querySelector(".chat-search").onclick=()=>{show(true);root.querySelector("#direct-query").select();};
        root.querySelector("#direct-query").onkeydown=e=>{
          if(e.key==="Escape"&&!e.target.value){show(false);options.focus();e.stopPropagation();}
        };
        const fit=()=>{
          if(!root.isConnected)return;
          const list=[...root.querySelectorAll(".turn-question")].map(el=>[el.querySelector(".ask-more"),el.classList.contains("unclamped")||
            el.firstElementChild.scrollHeight>el.firstElementChild.clientHeight+2]);
          list.forEach(([b,show])=>{if(b.hidden===show)b.hidden=!show;});
        };
        // Showing the control changes journal height. Mutate outside the
        // observer callback so long prompts cannot trigger a resize loop.
        let sizing=0;
        resizeObserver=new ResizeObserver(()=>{
          if(!sizing)sizing=requestAnimationFrame(()=>{sizing=0;fit();});
        });
        resizeObserver.observe(root);
        root.addEventListener("click",e=>{
          const hit=e.target.closest("button[data-inspect],.ask-more");
          if(!hit)return;
          const card=hit.closest(".work-exchange");
          if(hit.matches(".ask-more")){
            const full=hit.parentElement.classList.toggle("unclamped");
            const id=key+"|"+card.dataset.exchange;
            if(full)longQuestions.add(id);else longQuestions.delete(id);
            hit.setAttribute("aria-expanded",String(full));
            hit.innerHTML=full?"收起 "+icon("arrowUp",13):"展开全文 "+icon("down",13);
            if(!full&&hit.getBoundingClientRect().top<0)card.scrollIntoView({block:"start"});
            return;
          }
          const row=card.querySelector('.direct-item[data-seq="'+Number(hit.dataset.inspect)+'"]');
          if(!row)return;
          const tray=row.closest(".turn-block");
          tray.open=true;const cluster=row.closest(".trace-reads");if(cluster)cluster.open=true;row.open=true;
          row.querySelector("summary").focus({preventScroll:true});
          requestAnimationFrame(()=>row.scrollIntoView({block:"center",behavior:"instant"}));
        });
        show(Boolean(query||filter!=="all"));
      }
      root.querySelector(".toggle-turns").onclick=()=>{
        const groups=[...root.querySelectorAll(".turn-block")];
        const expand=groups.some(g=>!g.open);
        for(const g of groups)g.open=expand;
        root.querySelectorAll(".trace-reads").forEach(el=>{el.open=expand;});
      };
      const input=root.querySelector("input");
      input.value=query;
      input.oninput=()=>{
        clearTimeout(delay);
        delay=setTimeout(()=>{if(input.isConnected){query=input.value.trim();pages=1;tail=false;picking=null;redraw();}},200);
      };
      root.querySelector(".direct-order").onclick=()=>{oldest=!oldest;pages=1;tail=false;picking=null;redraw();};
      root.querySelector(".direct-older").onclick=()=>{pages++;redraw();};
      root.querySelector(".direct-earlier").onclick=async()=>{
        const sc=feed.closest("#scroll"),before=sc.scrollHeight,at=sc.scrollTop;
        pages++;await redraw();sc.scrollTop=at+sc.scrollHeight-before;
      };
      root.querySelector(".direct-filters").onclick=e=>{
        const b=e.target.closest("[data-filter]");if(!b)return;
        filter=b.dataset.filter;pages=1;tail=false;picking=null;redraw();
      };
    }
    const get=selector=>root.querySelector(selector);
    get("h1").textContent=chat?.title||selected?.title||(key==="all"?"本机记录":key==="unlinked"?"未归属的调用":"历史目录");
    get(".direct-location").textContent=chat?(chat.restored?"从本机恢复 · 待网页重新核对":s.mirror.imported?"本机补录":(s.mirror.partial?"Chrome · 仅当前对话":"Chrome 侧栏已核对")+" · "+date(s.mirror.at)+" "+clock(s.mirror.at)):
      selected?.folder||(key==="unlinked"?"现有信息不足，或多个对话同时符合。这里不按前台标签页或项目目录强行归档。":"本机历史 · 包括所有目录和对话");
    get(".direct-related").innerHTML=chat?p.related.map(g=>
      `<button class="link history-related" data-do="disk-open" data-value="${esc(g.key)}" title="查看${esc(g.folder||g.title)}的全部记录">${icon(g.folder?"folder":"history",15)}<span class="ell">${esc(g.title)}</span><span>本对话 ${number(g.inChat)} 次</span><small>${g.folder?"目录":"分组"}共 ${number(g.count)} 次</small></button>`
    ).join(""):"";
    get(".direct-help").textContent=chat?"自动匹配依据本机可见的 WebAGY 提问、操作和目标，可能有误，右键可取消。网页编号优先，缺少证据的调用保留在未归属。":
      "本机按连续操作折叠，间隔超过 3 分钟时分段。每段可能涉及多个对话，只用来浏览本机记录。";
    get(".direct-last").innerHTML=(p.latest.length?'<small class="muted">最近单独检查</small>':"")+p.latest.map(r=>`<span title="${date(r.at)} ${clock(r.at)} · #${r.seq}">${esc(label(r))} <b class="${tone(r)}">${esc(outcome(r))}</b></span>`).join("");
    get(".direct-filters").innerHTML=[["all","全部",p.count],["read","读取",p.kinds.read],["run","执行",p.kinds.run],
      ["change","修改",p.kinds.change],...(p.kinds.reuse?[["reuse","复用",p.kinds.reuse]]:[]),["problem","异常",p.problems],...(p.running?[["live","运行中",p.running]]:[])].map(([id,text,count])=>
      `<button type="button" data-filter="${id}" aria-pressed="${filter===id}">${text}<small>${number(count||0)}</small></button>`).join("");
    get(".direct-order").innerHTML=icon(oldest?"arrowUp":"arrowDown",16);
    get(".direct-order").title=(oldest?"最早在前":"最新在前")+" · 切换时间顺序";
    const tasks=chat?.taskGroups||0,local=chat?.localGroups||0,guesses=chat?.estimatedGroups||0,replies=(chat?.turns||0)-tasks-local-guesses;
    const tally=!chat?"":tasks||local?[[tasks,"任务组"],[local,"本机归档组"],[guesses,"自动匹配组"],[replies,"回复组"]]
      .filter(([n])=>n>0).map(([n,name])=>n+" 个"+name+" · ").join(""):chat.turns+" 轮 · ";
    const note=(s.loading?"正在载入旧记录 · ":"")+tally+number(p.matches)+" 次调用"+
      (p.reuseCount?" · "+p.journalCount+" 次本机操作 · "+p.reuseCount+" 次复用，未重复执行":"")+(chat&&p.local?" · "+p.local+" 次本机归档":"")+(chat?.estimated?" · "+chat.estimated+" 次自动匹配，待核对":"")+
      (selected?.changes?" · "+selected.changes+" 次成功修改":"")+
      (chat&&chat.count>chat.placed?" · "+(chat.count-chat.placed)+" 次轮次待核对":"")+
      (!chat&&key!=="unlinked"&&p.unlinked?" · "+p.unlinked+" 次未归属":"");
    get(".direct-tally").textContent=note;
    if(chat){
      get("h1").title=chat.title;
      const active=!!query||filter!=="all";
      get(".chat-options").classList.toggle("active",active);
      get(".direct-tally").title=note;
    }
    const host=get(".direct-rows"),toggle=get(".toggle-turns");
    if(picking){
      const visible=new Set(p.rows.map(r=>r.seq));
      const hadSelection=picking.size>0;
      for(const seq of picking)if(!visible.has(seq))picking.delete(seq);
      if(hadSelection&&!picking.size)picking=null;
    }
    const filing=get(".filing-tools");
    const tools=()=>{
      filing.innerHTML=key!=="unlinked"||!p.matches?"":picking?
        '<button type="button" class="link file-cancel">取消</button>'+btn("history-pick","folder","归档 "+picking.size+" 条…",JSON.stringify(p.rows.filter(r=>picking.has(r.seq)).map(r=>[r.seq,r.at])),"link"):
        '<button type="button" class="link file-start">选择归档</button>';
      if(filing.querySelector(".file-cancel")){
        filing.querySelector(".file-cancel").onclick=()=>{picking=null;redraw();};
        filing.querySelector("[data-do=history-pick]").disabled=!picking.size||picking.size>320;
      }
      if(filing.querySelector(".file-start"))filing.querySelector(".file-start").onclick=()=>{picking=new Set();redraw();};
    };
    tools();
    const contentKey=JSON.stringify([key,filter,query,oldest,p.rows,p.questions,tasks,local,picking?[...picking]:null]);
    const visibleTail=tail||p.rows.length>=p.matches||pages>=200;
    get(".direct-older").hidden=visibleTail;
    get(".direct-earlier").hidden=!tail||p.rows.length>=p.matches||pages>=200;
    if(host._view===contentKey&&!picking){
      host.querySelectorAll(".work-exchange").forEach(card=>{
        const first=card.querySelector(".direct-item"),time=card.querySelector(".ask-footer time");
        if(time&&first){
          const row=p.rows.find(r=>String(r.seq)===first.dataset.seq),relative=row&&ago(row.at);
          if(relative&&relative!==time.textContent)time.textContent=relative;
        }
      });
      return;
    }
    host._view=contentKey;
    const openReads=new Set(Array.from(host.querySelectorAll(".trace-reads[open]"),el=>el.dataset.reads));
    const open=new Set(Array.from(host.querySelectorAll(".direct-item[open]"),el=>el.dataset.seq));
    const groups=new Map(),bySeq=new Map();
    const visibleLogs=new Set(p.rows.filter(r=>r.details.hasLog).map(r=>r.seq+"."+r.at));
    for(const id of cache.keys())if(!visibleLogs.has(id))cache.delete(id);
    for(const r of p.rows){
      bySeq.set(String(r.seq),r);
      if(!groups.has(r.round))groups.set(r.round,[]);
      groups.get(r.round).push(r);
    }
    let day="";
    const order=[...groups.values()].map(group=>group.sort((a,b)=>a.at-b.at||a.seq-b.seq));
    order.sort((a,b)=>(oldest?1:-1)*(a[0].at-b[0].at||a[0].seq-b[0].seq));
    const remember=key+"|"+filter+"|"+!!query;
    if(!expansion.has(remember)){
      if(expansion.size>50)expansion.delete(expansion.keys().next().value);
      expansion.set(remember,new Set());
    }
    const opened=expansion.get(remember);
    const prev=document.activeElement?.closest(".turn-block")?.dataset.round;
    const selectedSeq=document.activeElement?.closest(".direct-item")?.dataset.seq;
    const filtering=filter!=="all"||!!query;
    host.innerHTML=order.map(rows=>{
      const next=date(rows[0].at),stamp=next!==day?'<div class="direct-day">'+ago(rows[0].at,false)+'</div>':"";
      day=next;
      return stamp+turn(rows,chat,selected,opened,filtering,p.questions,picking);
    }).join("")||empty("history",chat&&!p.count?"这个对话还没有匹配的调用":"没有匹配的记录",chat&&!p.count?"像平常一样在 Gemini 里选 WebAGY 并说明任务。扩展可自动匹配新提问和调用，已有编号会直接核对。":"试试其他范围或关键词。",chat&&!p.count?btn("disk-open","history","查看未归属","unlinked","btn"):"");
    if(chat){
      for(const card of host.querySelectorAll(".work-exchange")){
        const q=card.querySelector(".turn-question");if(!q)continue;
        if(longQuestions.has(key+"|"+card.dataset.exchange)){
          q.classList.add("unclamped");
          q.lastElementChild.setAttribute("aria-expanded","true");
          q.lastElementChild.innerHTML="收起 "+icon("arrowUp",13);
        }
      }
      resizeObserver?.unobserve(root);resizeObserver?.observe(root);
    }
    host.querySelectorAll(".trace-reads").forEach(el=>{if(openReads.has(el.dataset.reads))el.open=true;});
    host.classList.toggle("selecting",!!picking);
    host.querySelectorAll("[data-pick]").forEach(el=>{
      el.onclick=e=>e.stopPropagation();
      el.onchange=()=>{const n=Number(el.dataset.pick);if(el.checked)picking.add(n);else picking.delete(n);tools();};
    });
    toggle.hidden=!order.length;
    const syncToggle=()=>{toggle.textContent=host.querySelector(".turn-block:not([open])")?"全部展开":"全部收起";};
    host.querySelectorAll(".turn-block").forEach(el=>{
      const id=el.dataset.round;
      if(picking)el.open=true;
      el.ontoggle=()=>{
        if(!el.isConnected)return;
        opened.delete(el.open?"-"+id:id);
        opened.add(el.open?id:"-"+id);
        syncToggle();
      };
    });
    host.querySelectorAll(".direct-item").forEach(el=>{
      el.ontoggle=()=>{if(el.open)output(el,bySeq.get(el.dataset.seq));};
      if(open.has(el.dataset.seq))el.open=true;
    });
    syncToggle();
    if(prev){
      const selector=selectedSeq?'.direct-item[data-seq="'+selectedSeq+'"]':'.turn-block[data-round="'+prev+'"]';
      host.querySelector(selector+">summary")?.focus({preventScroll:true});
    }
  }
  return {select,options,render,jump,get key(){return key;}};
}
