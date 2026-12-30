import {$,$$,esc,btn,ib,icon,empty,input,pick,artifact,field,footer} from "./view.mjs";
import {serialize,hydrate} from "./scene.mjs";
import {editorUI,startEdit,mountEditor,editorCommand,editorLine} from "./editor.mjs";
import {contextMenu,closeMenu} from "./menus.mjs";
import {grip,installSizing,resetSizes} from "./sizing.mjs";
import {basename,fileIcon,treeRows,filesPage,source,findLines,code} from "./reader.mjs";
import {reviewPage} from "./review.mjs";
import {terminal,termKey,session,execute,attachCompleted} from "./terminal.mjs";

const title={editor:"编辑",files:"打开文件",review:"审查",terminal:"终端",new:"新标签页",artifact:"产物"};
const images={editor:"edit",files:"folder",review:"review",terminal:"terminal",new:"add",artifact:"code"};
const here=t=>t?.focus?t.peer:t?.doc;
const name=t=>t.doc?basename(t.doc.path)+(t.peer?" ↔ "+basename(t.peer.path):""):t.label||title[t.kind];
const actButton=(id,im,tip,value="",on=false)=>ib(id,im,tip,value,on?"chosen":"",16);

export function workbench({rpc,context,paint,action,toast,modal,hide,fail,refresh}){
  installSizing();
  const right=$("#right"),workspaces=new Map();
  const current=()=>context().w?.id;
  let sequence=0,dragging,menuText="",lastClick;
  function state(){
    const key=current();
    if(!workspaces.has(key))workspaces.set(key,{tabs:[],active:null,closed:[],collapsed:new Set(),filter:"",filteredClosed:new Set(),
      tree:true,full:false,dock:null,seen:new Map(),orientation:false,reviewSplit:true});
    return workspaces.get(key);
  }
  const active=()=>state().active;
  function stash(){
    if(!right.classList.contains("studio")||right.hidden)return;
    const s=workspaces.get(right.dataset.owner),t=s?.tabs.find(a=>a.id===right.dataset.tab);
    if(!t)return;
    for(const el of $$(".reader")){
      const d=el.dataset.reader==="1"?t.peer:t.doc;
      const area=el.querySelector(".source");
      if(!d||!area||d!==el.doc)continue;
      d.scroll=area.scrollTop;d.x=area.scrollLeft;
    }
    if($("#file-list"))s.treeScroll=$("#file-list").scrollTop;
    if($(".diff"))t.reviewY=$(".diff").scrollTop;
    if($(".review-list"))t.listY=$(".review-list").scrollTop;
    if($(".desk-art"))t.artY=$(".desk-art").scrollTop;
    const term=$(".console");
    if(term?.session)term.session.scroll=term.querySelector(".console-screen").scrollTop;
  }
  function tab(kind,value=""){
    const s=state(),t={kind,id:"tab-"+(++sequence),value,focus:0,split:s.reviewSplit};
    if(kind==="terminal"){t.term=session();s.termCount=(s.termCount||0)+1;t.label=s.termCount===1?"终端":"终端 "+s.termCount;}
    s.tabs.push(t);return t;
  }
  function activate(t){
    const s=state();s.active=t;
    if(s.dock&&innerHeight<550&&t.kind==="review")s.dock=null;
    if(t.kind==="file"&&here(t)?.path)reveal(here(t).path);
    return paint();
  }
  function reveal(path){
    const s=state(),parts=path.split("/");
    while(parts.length>1){parts.pop();s.collapsed.delete(parts.join("/"));}
  }
  function closeTabs(id,how="one"){
    stash();
    const s=state(),n=s.tabs.findIndex(t=>t.id===id);
    if(n<0)return;
    const old=s.tabs[n];
    const remove=s.tabs.filter((t,i)=>how==="all"||how==="one"&&i===n||how==="left"&&i<n||how==="right"&&i>n||how==="others"&&n!==i);
    if(remove.some(t=>t.edit?.saving))return toast("请等当前保存完成");
    if(remove.some(t=>t.edit?.dirty))return modal("放弃未保存的修改？",'<p>关闭将放弃所选标签中的未保存内容。</p>'+footer("desk-discard","放弃修改并关闭",JSON.stringify([id,how]),"red"));
    for(const t of remove.slice().reverse()){
      const i=s.tabs.indexOf(t);s.closed.push({t,i});s.tabs.splice(i,1);
    }
    s.closed=s.closed.slice(-15);
    if(!s.tabs.length){s.active=null;s.full=false;return action("hide-right","");}
    return activate(s.tabs.includes(s.active)?s.active:s.tabs.includes(old)?old:s.tabs[Math.min(n,s.tabs.length-1)]);
  }
  async function open(kind,value="",rev="",line=0,mode=""){
    stash();hide();closeMenu();
    const ctx=context(),s=state(),prev=s.active;
    if(!ctx.w)return;
    let t;
    if(kind==="file"){
      if(!value)return;
      if((right.clientWidth||innerWidth)<440)s.tree=false;
      const doc=source(value,rev,+line||0);
      if(mode==="peer"&&prev?.doc){
        prev.preview=false;prev.peer=doc;prev.focus=1;prev.down=s.orientation;s.tree=false;
        return activate(prev);
      }
      t=s.tabs.find(x=>x.doc&&!x.peer&&!x.doc.tag&&x.doc.path===value&&x.doc.rev===rev);
      if(t){
        if(line){t.doc.line=+line;t.doc.jump=true;}
        if(mode==="keep")t.preview=false;
      }else{
        const preview=mode!=="keep"&&rev==="";
        t=preview&&s.tabs.find(x=>x.preview);
        if(!t)t=tab(kind);
        Object.assign(t,{doc,peer:null,focus:0,preview});
        doc.jump=!!line;
      }
      s.reveal=true;
    }else if(kind==="job"){
      t=s.tabs.find(x=>x.kind==="terminal")||tab("terminal");
      t.term.job=value;t.term.scroll=0;
    }else if(kind==="terminal"){
      t=tab(kind);
    }else{
      if(kind==="files")s.tree=true;
      t=kind!=="new"&&s.tabs.find(x=>x.kind===kind&&(kind!=="artifact"||x.value===value));
      if(!t)t=tab(kind,value);
      if(kind==="review"&&(t.value!==value||rev)){
        t.value=value;t.path=rev;t.diff=null;t.index=0;t.reviewY=0;
      }
    }
    await activate(t);
    if(current()!==ctx.w.id||s.active!==t)return;
    if(kind==="terminal")$("#term-input")?.focus();
    if(kind==="new")$("#tab-search")?.focus();
  }

  function launcher(ctx,s,q=""){
    const line=(a,img,label,val="",tail="")=>pick(a,img,label,val,tail);
    const query=q.toLowerCase().trim();
    const hits=items=>items.filter(x=>x[2].toLowerCase().includes(query));
    const group=(t,list,max)=>list.length?"<h4>"+esc(t)+"</h4>"+list.slice(0,max).map(a=>line(...a)).join(""):"";
    const files=ctx.data.files.map(p=>["open-file","file",p,p]);
    const tabs=s.tabs.filter(t=>t!==s.active).map(t=>["desk-tab",images[t.kind]||"file",name(t),t.id]);
    const arts=ctx.data.artifacts.map(a=>["artifact","code",a.title,a.id]);
    return (query?"":line("review","review","审查")+line("desk-quick","folder","打开文件","","<kbd>Ctrl+P</kbd>")+
      line("desk-new-terminal","terminal","终端")+line("search","search","搜索项目正文"))+
      (group("已打开",hits(tabs),25)+group("产物",hits(arts),10)+group("文件",hits(files),100)||"<small>没有匹配的项目</small>");
  }
  function tabs(s){
    return s.tabs.map(t=>`<div class="desk-tab${t===s.active?" selected":""}${t.preview?" preview":""}${t.edit?.dirty?" dirty":""}" data-tab="${t.id}" draggable="true" title="${esc(t.doc?.path||name(t))}">
      <button data-do="desk-tab" data-value="${t.id}" role="tab" aria-selected="${t===s.active}">${t.doc?fileIcon(t.doc.path):icon(images[t.kind],15)}<span class="ell">${esc(name(t))}</span></button>
      ${ib("desk-close","close","关闭标签页 · Ctrl+W",t.id,"",13)}</div>`).join("");
  }
  function bar(s,t){
    return `<div class="studio-bar row">
      <div class="row tool-strip">${ib("overview","overview","返回概览 · Ctrl+Alt+O")}
      ${actButton("desk-tree","folder","文件树","",t.kind==="files"||t.doc&&s.tree)}
      ${actButton("desk-review","review","审查","",t.kind==="review")}
      ${actButton("desk-new-terminal","terminal","新终端","",t.kind==="terminal")}</div>
      <div class="tab-strip" role="tablist">${tabs(s)}</div>
      <div class="row tab-actions">${ib("desk-new","add","新标签页 · Ctrl+T")}
      ${t.kind!=="terminal"?actButton("desk-dock","bottom","停靠终端 · Ctrl+反引号","",!!s.dock):""}
      ${ib("desk-full",s.full?"restore":"maximize",s.full?"还原窗格":"最大化窗格 · Ctrl+Shift+M")}
      ${ib("hide-right","split","隐藏侧边面板 · Ctrl+Shift+B")}</div></div>`;
  }

  async function render(valid){
    const ctx=context(),{w,data}=ctx,s=state(),t=s.active;
    if(!t||!w){right.hidden=true;return;}
    if(t.edit&&right.dataset.tab===t.id&&$(".CodeMirror")?.contains(document.activeElement))t.edit.focus=true;
    const prevId=right.dataset.tab,priorFocus=right.contains(document.activeElement)?document.activeElement.id:"";
    const caret=priorFocus?document.activeElement.selectionStart:null;
    const live=()=>valid()&&s.active===t&&current()===w.id;
    const rev=w.rev;
    let body="";
    try{
      if(t.edit){
        if(t.edit.text==null){
          t.edit.text=await rpc("file",{work:w.id,path:t.edit.path,rev:t.edit.rev});
          if(!live())return;
        }
        body=editorUI(t.edit,w);
      }
      else if(t.kind==="files"||t.doc){
        for(const doc of [t.doc,t.peer].filter(Boolean)){
          const version=doc.rev===""?rev:doc.rev;
          if(!doc.tag&&doc.loaded!==version){
            const text=await rpc("file",{work:w.id,path:doc.path,rev:version});
            if(!live())return;
            doc.text=text;doc.loaded=version;doc.lines=null;
          }
          if(!doc.lines){
            doc.lines=doc.text.split(/\r\n|\r|\n/);
            if(doc.lines.length>1&&!doc.lines.at(-1))doc.lines.pop();
            findLines(doc,doc.query);
          }
        }
        body=filesPage(t,s,ctx);
      }else if(t.kind==="review"){
        const k=t.value||w.checkpoint_ref;
        if(!t.diff||t.key!==k){
          const diff=await rpc("diff",{work:w.id,checkpoint:w.checkpoint_ref,plan:t.value,path:t.path||""});
          if(!live())return;
          t.diff=diff;t.key=k;
          if(!s.seen.has(k))s.seen.set(k,new Set());
          t.seen=s.seen.get(k);if(!t.restored){t.index=0;t.reviewY=0;}t.restored=false;
        }
        body=reviewPage(t,ctx);
      }else if(t.kind==="terminal")body=terminal(t.term,ctx);
      else if(t.kind==="artifact"){
        if(!t.art)t.art=await rpc("artifact",{work:w.id,id:t.value});
        if(!live())return;
        t.label=t.art.title;
        body=`<div class="desk-art stack"><div class="row"><b class="flex">${esc(t.label)}</b><small>v${t.art.rev}</small>${ib("export-report","download","导出报告",t.value)}</div>${artifact(t.art)}${btn("artifacts","list","所有产物","","link")}</div>`;
      }else body=`<div class="launcher">${input("tab-search",t.query||"","搜索标签页、文件和产物")}<div class="launch-list">${launcher(ctx,s,t.query)}</div></div>`;
    }catch(e){
      if(!live())return;
      body=empty("alert","无法打开此版本",e.message,btn("desk-refresh","sync","重新加载","","btn"));
    }
    if(!live())return;
    right.hidden=false;right.className="wide studio"+(s.full?" maximized":"");
    right.dataset.owner=w.id;right.dataset.tab=t.id;right.dataset.page=t.kind;
    const dock=s.dock&&t.kind!=="terminal";
    right.innerHTML=bar(s,t)+`<div class="studio-body">${body}</div>`+(dock?grip("bottom",true)+terminal(s.dock,ctx,true):"");
    if(t.edit&&$(".editor-host"))mountEditor($(".studio-body"),t,ctx,send,toast,s.tabs);
    const strip=$(".tab-strip");strip.onwheel=e=>{if(e.deltaY){strip.scrollLeft+=e.deltaY;e.preventDefault();}};
    $(".desk-tab.selected")?.scrollIntoView({block:"nearest",inline:"nearest"});
    if($("#file-list")){
      $("#file-list").scrollTop=s.treeScroll||0;
      if(s.reveal)$("#file-list .selected")?.scrollIntoView({block:"nearest"});s.reveal=false;
    }
    for(const el of $$(".reader")){
      const d=el.doc=el.dataset.reader==="1"?t.peer:t.doc;
      const area=el.querySelector(".source");
      area.scrollTop=d.scroll;area.scrollLeft=d.x;
      if(d.jump){area.querySelector(".focus")?.scrollIntoView({block:"center"});d.jump=false;}
    }
    if($(".diff")){
      $(".diff").scrollTop=t.reviewY||0;
      if($(".review-list"))$(".review-list").scrollTop=t.listY||0;
      changeIndex(t,0);
    }
    if($(".desk-art"))$(".desk-art").scrollTop=t.artY||0;
    if($(".console")){
      const term=$(".console").session=dock?s.dock:t.term,screen=$(".console-screen");
      screen.scrollTop=term.scroll??screen.scrollHeight;
      if(term.target){
        const trace=$$(".trace-inline").find(b=>b.dataset.value===term.target);
        trace?.classList.add("trace-selected");
        trace?.scrollIntoView({block:"center"});
        term.target=null;
      }
    }
    if(prevId===t.id&&priorFocus){
      const field=document.getElementById(priorFocus);
      field?.focus({preventScroll:true});if(caret!=null)field?.setSelectionRange(caret,caret);
    }
  }

  function changeIndex(t,step){
    const blocks=$$(".diff [data-change]");if(!blocks.length)return;
    t.index=((t.index||0)+step+blocks.length)%blocks.length;
    $("#change-index").textContent=(t.index+1)+"/"+blocks.length;
    blocks.forEach((node,i)=>node.classList.toggle("target",i===t.index));
    if(step)blocks[t.index].scrollIntoView({block:"center"});
  }
  function activeReader(){
    return $(".reader.active")||$(".reader");
  }
  function jumpLine(doc,n){
    doc.line=Math.max(1,Math.min(n,doc.lines.length));
    const area=activeReader().querySelector(".code-area");
    area.innerHTML=code(doc);
    area.querySelector(".focus")?.scrollIntoView({block:"center"});
    const count=activeReader().querySelector(".hit-count");
    if(count)count.textContent=(doc.index+1)+"/"+doc.hits.length;
  }
  function nextHit(d,step){
    d.index=d.hits.length?(d.index+step+d.hits.length)%d.hits.length:-1;
    jumpLine(d,d.hits[d.index]||d.line||1);
  }
  function copy(text){
    if(!text)return toast("没有可复制的内容");
    return rpc("copy",{text}).then(()=>toast("已复制"));
  }
  function quickFile(ctx){
    modal("打开文件",'<div class="cmd-input">'+icon("search",16)+input("command-input","","输入文件名或路径，可追加 :行号",430)+'</div><div class="command-items file-quick"></div>');
    const field=$("#command-input"),box=$(".file-quick");
    let index=0;
    function select(i){
      if(!box.querySelector("button"))return;
      index=(i+box.children.length)%box.children.length;
      box.querySelector(".selected")?.classList.remove("selected");
      box.children[index].classList.add("selected");
      box.children[index].scrollIntoView({block:"nearest"});
    }
    function filter(){
      const raw=field.value.trim().toLowerCase().replaceAll("\\","/");
      const suffix=raw.match(/:(\d+)$/);
      const parts=(suffix?raw.slice(0,-suffix[0].length):raw).split(/\s+/);
      const line=suffix?Math.min(1000000,Number(suffix[1])):0;
      const results=ctx.data.files.filter(p=>parts.every(q=>p.toLowerCase().includes(q)));
      if(parts[0])results.sort((a,b)=>Number(basename(b).toLowerCase().startsWith(parts[0]))-Number(basename(a).toLowerCase().startsWith(parts[0])));
      box.innerHTML=results.slice(0,90).map(p=>'<button data-do="desk-quick-open" data-value="'+esc(JSON.stringify([p,line]))+'">'+fileIcon(p)+'<span class="ell">'+esc(p)+'</span>'+(line?'<kbd>第 '+line+' 行</kbd>':"")+'</button>').join("")||'<small>未找到文件</small>';
      select(0);
    }
    field.oninput=filter;
    field.onkeydown=e=>{
      if(e.isComposing||!["Enter","ArrowUp","ArrowDown"].includes(e.key))return;
      e.preventDefault();e.stopPropagation();
      if(e.key==="Enter")box.querySelector(".selected")?.click();
      else select(index+(e.key==="ArrowDown"?1:-1));
    };
    filter();field.focus();
  }
  function fileMenu(d,ctx){
    const path=d.path,now=d.rev===""&&!d.tag;
    return [...(now?[["重新读取工作版本","desk-refresh"],...(!path.endsWith(".pdf.txt")?[["编辑文件","desk-edit","",path]]:[]),null]:[]),["复制相对路径","desk-copy-path","",path],["复制文件内容","desk-copy"],["复制文件引用","mention","",path],null,
      ["查找","desk-find","Ctrl+F"],["转到行","desk-goto","Ctrl+G"],["在文件树中显示","desk-reveal"],
      ...(now?[["提取声明","outline","",path],["科研分析","analysis","",path],...(ctx.w.mode==="project"||path.endsWith(".pdf.txt")?[]:[["提议修改","edit","",path]])]:[])];
  }
  async function run(raw){
    const node=$(".console"),term=node?.session;
    if(!term||term.busy)return;
    const ctx=context(),t=active(),own=()=>current()===ctx.w.id&&active()===t&&$(".console")?.session===term;
    const result=execute(term,raw,ctx,rpc);
    if(term.busy)await paint();
    await result;
    if(current()===ctx.w.id)await refresh();
    if(!own())return;
    term.scroll=null;
    await paint();
    if(own()&&!$("#dialog").open)$("#term-input")?.focus();
  }
  async function handle(act,v,el){
    if(act==="desk-reset"){resetSizes();return toast("已还原面板尺寸");}
    if(!current())return;
    const s=state(),ctx=context(),t=s.active,d=here(t),term=$(".console")?.session;
    const index=s.tabs.findIndex(x=>x.id===v);
    stash();
    const w=ctx.w,owner=w.id,ours=()=>current()===owner&&active()===t;
    const read=path=>rpc("file",{work:owner,path,rev:w.rev});
    if(act.startsWith("ed-")&&t?.edit){
      const e=t.edit;
      if(act==="ed-goto")return modal("转到行",field("行号",input("ed-row",e.cursor.line+1))+footer("ed-line","跳转"));
      if(act==="ed-line"){const n=Number($("#ed-row").value);hide();if(n>0&&Number.isInteger(n))editorLine(t,n);return;}
      if(act==="ed-rebase"){
        if(e.epoch!==w.epoch)return toast("授权已改变，请复制编辑内容后重新载入");
        const [old,latest]=await Promise.all([e.created?null:rpc("file",{work:owner,path:e.path,rev:e.rev}),ctx.data.files.includes(e.path)?read(e.path):null]);
        if(!ours())return;
        if(old!==latest)return toast("同一文件已有其他修改，请先对照和合并，不能直接更新基线");
        e.base=w.checkpoint_ref;e.rev=w.rev;e.message="已核对基线";return paint();
      }
      if(act==="ed-compare"){
        const latest=ctx.data.files.includes(e.path)?await read(e.path):"";
        if(!ours())return;
        const pair=tab("file");pair.doc=source(e.path,"",1,"工作 v"+w.rev,latest);
        pair.peer=source(e.path,"",1,"编辑缓冲区",e.text);s.tree=false;return activate(pair);
      }
      if(act==="ed-reload")return modal("重新载入工作版本",'<p>这会放弃当前编辑器内尚未保存的内容。</p>'+footer("ed-revert","放弃并载入"));
      if(act==="ed-revert"){
        hide();const text=ctx.data.files.includes(e.path)?await read(e.path):"";
        if(!ours()||e.saving)return;
        t.edit=startEdit(e.path,text,w);t.edit.created=!ctx.data.files.includes(e.path);return paint();
      }
      if(act==="ed-save"||act==="ed-save-all"){
        if(s.tabs.some(x=>x.edit?.saving))return;
        const dirty=s.tabs.filter(x=>x.edit?.dirty&&(act==="ed-save-all"||x===t));
        if(!dirty.length)return;
        const stale=dirty.find(x=>x.edit.base!==w.checkpoint_ref||x.edit.epoch!==w.epoch||x.edit.project!==(w.mode==="project"));
        if(stale){
          if(stale!==t)await activate(stale);
          return toast("已保留编辑内容，请先对照最新版本");
        }
        const documents=dirty.map(({edit})=>({path:edit.path,text:edit.text}));
        const params={work:owner,epoch:w.epoch,checkpoint:w.checkpoint_ref,documents,publish:w.mode==="project"};
        if(new TextEncoder().encode(JSON.stringify(params)).length>4000000)return toast("本次修改过大，请分批保存");
        dirty.forEach(x=>x.edit.saving=true);
        try{
          await paint();
          const r=await rpc("editor-save",params);
          const msg=r.state==="staged"?"测试未通过 · 仅暂存":r.state==="written"?"测试通过 · 已写回项目":
            r.state==="unchanged"?"文件内容未变化":"已保存到工作副本";
          for(const [i,x] of dirty.entries()){
            const doc=x.edit;
            doc.created=false;doc.dirty=documents[i].text!==doc.text;doc.message=msg;
          }
          // This one transaction changed only the submitted paths. An unchanged
          // sibling on the exact same base can advance without discarding its edits.
          for(const {edit:doc} of s.tabs){
            if(doc&&doc.base===params.checkpoint&&doc.epoch===params.epoch){
              doc.base=r.checkpoint_ref;doc.rev=r.rev;
            }
          }
          if(current()===owner)toast((dirty.length>1?dirty.length+" 个文件 · ":"")+msg);
        }catch(err){if(current()===owner)toast(err.message);}
        finally{dirty.forEach(x=>x.edit.saving=false);if(current()===owner)await refresh(true);}
        return;
      }
      return editorCommand(act,t,$(".studio-body"),toast);
    }
    switch(act){
      case "desk-discard":{
        hide();const [id,how]=JSON.parse(v),i=s.tabs.findIndex(tab=>tab.id===id);
        if(i<0)return;
        for(const [j,tab] of s.tabs.entries())if(tab.edit&&(how==="all"||how==="others"&&j!==i||how==="left"&&j<i||how==="right"&&j>i||how==="one"&&j===i)){
          tab.edit.dirty=false;tab.discarded=true;
        }
        const done=closeTabs(id,how);s.closed=s.closed.filter(x=>!x.t.discarded);return done;
      }
      case "desk-create":return modal("新建源码文件",field("项目相对路径",input("ed-path","","例如 src/model.py"))+footer("desk-create-file","新建"));
      case "desk-create-file":case "desk-edit":{
        const create=act==="desk-create-file",p=create?$("#ed-path").value.trim():v;
        if(!p||p.toLowerCase().endsWith(".pdf.txt"))return toast("请选择可编辑的源码文件");
        if(create&&ctx.data.files.includes(p))return toast("已有同名文件");
        if(create)await rpc("editor-path",{work:owner,path:p});
        if(!ours())return;
        hide();
        const known=s.tabs.find(x=>x.edit?.path===p);
        if(known)return activate(known);
        const text=create?"":await read(p);if(!ours())return;
        const ed=tab("editor");ed.edit=startEdit(p,text,w);ed.edit.created=create;ed.label=basename(p);ed.edit.focus=true;
        return activate(ed);
      }
      case "desk-watch-pair":{
        const x=await rpc("watch",{work:owner,path:v});
        if(!ours())return;
        hide();const pair=tab("file");
        pair.doc=source(v,"",1,"工作 v"+w.rev,x.old??"");pair.peer=source(v,"",1,"本机磁盘",x.new);s.tree=false;
        const a=pair.doc.text.split("\n"),b=pair.peer.text.split("\n");
        const line=a.findIndex((l,i)=>l!==b[i]);
        for(const d of [pair.doc,pair.peer]){d.line=line<0?a.length:line+1;d.jump=true;}
        return activate(pair);
      }
      case "desk-new":return open("new");
      case "desk-new-terminal":return open("terminal");
      case "desk-quick":return quickFile(ctx);
      case "desk-quick-open":{
        const [path,line]=JSON.parse(v);return open("file",path,"",line);
      }
      case "desk-resume":return t?activate(t):open("files");
      case "desk-tab":
        if(index<0||s.tabs[index]===t)return;
        return activate(s.tabs[index]);
      case "desk-rotate":{
        const i=s.tabs.indexOf(t);
        return activate(s.tabs[(i+Number(v)+s.tabs.length)%s.tabs.length]);
      }
      case "desk-reopen":{
        const record=s.closed.pop();if(!record)return toast("暂无已关闭的标签页");
        if(record.t.preview)record.t.preview=false;
        s.tabs.splice(record.i,0,record.t);return activate(record.t);
      }
      case "desk-full":s.full=!s.full;return paint();
      case "desk-close":return closeTabs(v||t.id);
      case "desk-many":return closeTabs(...JSON.parse(v));
      case "desk-keep":s.tabs[index].preview=false;return paint();
      case "desk-refresh":
        if(t.doc&&!d.tag)d.loaded=null;
        t.diff=null;t.art=null;await refresh();return paint();
      case "desk-tree":
        if(!t?.doc)return open("files");
        s.tree=!s.tree;s.reveal=s.tree;return paint();
      case "desk-review":{
        const found=s.tabs.find(t=>t.kind==="review");
        return found?activate(found):open("review",ctx.data.plans.find(p=>p.state==="pending")?.id||"");
      }
      case "desk-dir":{
        const set=s.filter?s.filteredClosed:s.collapsed;
        if(set.has(v))set.delete(v);else set.add(v);
        repaintTree();
        $$("#file-list button").find(b=>b.dataset.value===v)?.focus({preventScroll:true});return;
      }
      case "desk-fold":{
        const set=s.filter?s.filteredClosed:s.collapsed;
        if(set.size)set.clear();else for(const path of ctx.data.files){
          const parts=path.split("/");while(parts.length>1){parts.pop();set.add(parts.join("/"));}
        }
        repaintTree();return;
      }
      case "desk-clear-filter":s.filter="";s.filteredClosed.clear();await paint();$("#file-filter")?.focus();return;
      case "desk-reveal":s.filter="";s.tree=true;s.reveal=true;reveal(d.path);return paint();
      case "desk-file-keep":return open("file",v,"",0,"keep");
      case "desk-file-peer":return open("file",v,"",0,"peer");
      case "desk-copy-path":return copy(v);
      case "desk-copy-selection":return copy(menuText);
      case "desk-split":{
        if(!d)return open("files");
        s.orientation=t.down=v==="down";s.tree=false;t.preview=false;
        if(!t.peer){t.peer={...t.doc};t.focus=1;}
        return paint();
      }
      case "desk-unsplit":if(!+v)t.doc=t.peer;t.peer=null;t.focus=0;return paint();
      case "desk-wrap":d.wrap=!d.wrap;return paint();
      case "desk-copy":return copy(d.text);
      case "desk-read-menu":{
        const b=el.getBoundingClientRect();
        contextMenu(el,fileMenu(d,ctx),b.right-200,b.bottom+3);return;
      }
      case "desk-find":
        d.find=!d.find;
        if(!d.find)findLines(d,"");
        await paint();
        if(d.find)activeReader().querySelector("input").focus();else activeReader().querySelector("pre").focus();
        return;
      case "desk-hit":return nextHit(d,+v);
      case "desk-line":return jumpLine(d,+v);
      case "desk-goto":return modal("转到行",field("行号 · 1 到 "+d.lines.length,input("goto-line",d.line||1))+footer("desk-go","跳转"));
      case "desk-go":{
        const n=Number($("#goto-line").value);if(!Number.isInteger(n)||n<1||n>d.lines.length)return toast("行号超出文件范围");
        hide();return jumpLine(d,n);
      }
      case "desk-list":t.hideList=!t.hideList;return paint();
      case "desk-reviewed":{
        const p=t.diff.selection.path;
        if(t.seen.has(p))t.seen.delete(p);else t.seen.add(p);
        return paint();
      }
      case "desk-next-diff":{
        const {files,selection}=t.diff;
        return open("review",t.value,files[(files.findIndex(f=>f.path===selection.path)+1)%files.length].path);
      }
      case "desk-pick":return open("review",t.value,v);
      case "desk-scope":return open("review",v);
      case "desk-unified":t.split=s.reviewSplit=v==="1";return paint();
      case "desk-change":return changeIndex(t,+v);
      case "desk-copy-patch":return copy(t.diff.selection.diff);
      case "desk-pair":{
        const {path,old,new:after}=t.diff.selection;
        const lines=v?JSON.parse(v):[$(".diff .target .delta")?.dataset.n,$(".diff .target .delta:last-child")?.dataset.n];
        const pair=tab("file");
        pair.doc=source(path,"",+lines[0]||1,old==null?"原无文件":"修改前",old??"");
        pair.peer=source(path,"",+lines[1]||1,after==null?"已移除":"修改后",after??"");
        pair.doc.jump=pair.peer.jump=true;s.tree=false;
        return activate(pair);
      }
      case "desk-dock":
        if(!t||!right.classList.contains("studio")||right.hidden)return open("terminal");
        if(t.kind==="terminal"){
          s.parked=s.dock=t.term;
          const file=s.tabs.findLast(tab=>tab.kind==="file"||tab.kind==="review");
          return file?activate(file):open("files");
        }
        s.dock=s.dock?null:(s.parked||session());if(s.dock)s.parked=s.dock;
        await paint();if(s.dock)$("#term-input")?.focus();return;
      case "desk-trace":{
        const [id,path,line]=JSON.parse(v),job=ctx.data.jobs.find(j=>j.id===id);
        if(!job||!ctx.data.files.includes(path))return;
        if(term){s.dock=s.parked=term;term.target=v;}
        return open("file",path,job.rev,line,"keep");
      }
      case "term-clear":return run("clear");
      case "term-copy":return copy($(".console-screen").innerText);
      case "term-submit":return run($("#term-input").value);
      case "term-run":return run(v);
      case "term-job":term.job=v;term.scroll=0;await paint();$(".console-screen").scrollTop=0;return;
    }
  }
  function repaintTree(){
    const s=state(),el=$("#file-list");
    el.innerHTML=treeRows(s,context().data.files,here(active())?.path);
  }
  function send(a,v="",el){action(a,v,el).catch(fail);}
  function diffLines(node){
    const row=node.closest(".delta-row");
    if(!row)return "";
    const cells=[...row.children],first=cells[0];
    if(cells.length===2)return JSON.stringify(cells.map(el=>el.dataset.n));
    const n=first.dataset.n;
    return JSON.stringify(first.classList.contains("added")?[null,n]:first.classList.contains("removed")?[n,null]:n.split(" · "));
  }
  function focusReader(el){
    if(!el)return;
    const t=active();if(!t?.doc)return;
    t.focus=+el.dataset.reader;
    for(const r of $$(".reader"))r.classList.toggle("active",r===el);
    for(const n of $$(".tree-row"))n.classList.toggle("selected",n.dataset.value===here(t).path);
  }
  right.addEventListener("pointerdown",e=>focusReader(e.target.closest(".reader")));
  right.addEventListener("focusin",e=>focusReader(e.target.closest(".reader")));
  right.addEventListener("input",e=>{
    if(!right.classList.contains("studio"))return;
    const el=e.target,t=active(),s=state();
    if(el.id==="file-filter"){
      s.filter=el.value;s.filteredClosed.clear();repaintTree();
      if(!el.value)$('[data-do="desk-clear-filter"]')?.remove();
      else if(!$('[data-do="desk-clear-filter"]'))el.insertAdjacentHTML("afterend",ib("desk-clear-filter","close","清空筛选"));
    }
    if(el.id.startsWith("reader-q")){
      const d=here(t);findLines(d,el.value);nextHit(d,1);
    }
    if(el.id==="tab-search")$(".launch-list").innerHTML=launcher(context(),s,t.query=el.value);
    if(el.id==="term-input")$(".console").session.draft=el.value;
  });
  right.addEventListener("change",e=>{
    const id=e.target.id;
    const op={"review-check":"desk-reviewed","review-scope":"desk-scope","term-jobs":"term-job"}[id];
    if(op)send(op,e.target.value);
  });

  right.addEventListener("dblclick",e=>{
    const tab=e.target.closest("[data-tab]"),file=e.target.closest(".tree-row[data-do=open-file]");
    if(tab)send("desk-keep",tab.dataset.tab);
    else if(file)send("desk-file-keep",file.dataset.value);
    else if(e.target.matches(".tab-strip"))send("desk-full");
    else if(e.target.closest(".delta")&&active()?.diff)send("desk-pair",diffLines(e.target));
  });
  right.addEventListener("click",e=>{
    const file=e.target.closest(".tree-row[data-do=open-file]");
    const twice=file&&lastClick?.owner===current()&&lastClick.path===file.dataset.value&&performance.now()-lastClick.at<480;
    lastClick=file?{owner:current(),path:file.dataset.value,at:performance.now()}:null;
    if(file&&(e.altKey||e.ctrlKey||twice||e.detail>=2)){
      e.stopPropagation();send(e.altKey?"desk-file-peer":"desk-file-keep",file.dataset.value);
    }
  });
  right.addEventListener("auxclick",e=>{
    const tab=e.target.closest("[data-tab]"),file=e.target.closest(".tree-row[data-do=open-file]");
    if(e.button!==1)return;
    if(tab){e.preventDefault();send("desk-close",tab.dataset.tab);}
    if(file)send("desk-file-keep",file.dataset.value);
  });
  right.addEventListener("dragstart",e=>{
    const el=e.target.closest("[draggable=true]");if(!el)return;
    dragging={work:current(),id:el.dataset.tab,path:el.dataset.value};
    e.dataTransfer.setData("text/plain","WebAGY");e.dataTransfer.effectAllowed="move";
  });
  function cleared(){
    $$(".drop-before,.drop-after,.drop-zone").forEach(e=>e.classList.remove("drop-before","drop-after","drop-zone"));
  }
  right.addEventListener("dragover",e=>{
    if(!dragging||dragging.work!==current())return;
    const tab=e.target.closest("[data-tab]"),r=e.target.closest(".reader");
    e.preventDefault();cleared();
    if(tab){
      const b=tab.getBoundingClientRect();
      tab.classList.add(e.clientX<b.left+b.width/2?"drop-before":"drop-after");
    }else if(r)r.classList.add("drop-zone");
  });
  right.addEventListener("dragend",()=>{dragging=null;cleared();});
  right.addEventListener("drop",e=>{
    e.preventDefault();
    const drag=dragging,after=!!$(".drop-after"),target=e.target.closest("[data-tab]"),r=e.target.closest(".reader");
    dragging=null;cleared();if(!drag||drag.work!==current())return;
    const s=state(),t=s.tabs.find(x=>x.id===drag.id);
    if(r&&t?.doc&&t!==active()){
      stash();const a=active();a.preview=false;a.peer={...t.doc};a.focus=1;s.tree=false;paint().catch(fail);return;
    }
    if(drag.path)return send(r?"desk-file-peer":"desk-file-keep",drag.path);
    if(!t||target?.dataset.tab===t.id||!e.target.closest(".tab-strip"))return;
    s.tabs.splice(s.tabs.indexOf(t),1);
    s.tabs.splice(target?s.tabs.findIndex(x=>x.id===target.dataset.tab)+(after?1:0):s.tabs.length,0,t);
    paint().catch(fail);
  });
  document.addEventListener("contextmenu",e=>{
    if($("#dialog").open)return;
    const el=e.target.closest(".tree-row,[data-tab],.review-file,.reader,.thread,.project,.console-screen,.diff,.tab-strip,.trow[data-do=expand],.turn-head,.turn-question,.direct-item>summary");
    if(!el)return;
    const ctx=context(),s=state(),t=s.active,p=el.dataset.value;
    const b=el.getBoundingClientRect();
    let list;
    if(el.matches(".turn-head,.turn-question,.direct-item>summary")){
      const page=ctx.data.activity?.page;
      const single=el.matches(".direct-item>summary");
      const owner=el.matches(".turn-question")?el.closest(".work-exchange").querySelector(".turn-block"):el.parentElement;
      const node=single?owner:owner.querySelector(".direct-item");
      const hit=page?.rows.find(r=>String(r.seq)===node?.dataset.seq);
      if(!hit||(!single&&(!page.chat||!hit.round)))return;
      const target={group:page.key,seq:hit.seq,at:hit.at,kind:single?"call":"turn"};
      const guess=single?(hit.estimate?hit:null):page.rows.find(r=>r.round===hit.round&&r.estimate);
      list=[...(el.matches(".turn-question")?[["复制发起问题","journal-prompt","",String(hit.seq)]]:[]),[owner.open?"收起详情":"展开详情","disk-toggle","",JSON.stringify(target)],null,
        ...(page.chat&&guess?[[single?"取消此条自动匹配":"取消这组自动匹配","history-dismiss","",JSON.stringify({key:page.key,seq:guess.seq,at:guess.at,whole:!single})]]:[]),
        ...(hit.canFileTask&&!hit.manual?[["按任务拆分归档…","history-pick-task","",JSON.stringify({seq:hit.seq,at:hit.at})]]:[]),
        ...(single&&page.key==="unlinked"?[["归入对话轮次…","history-pick","",JSON.stringify([[hit.seq,hit.at]])]]:[]),
        ...(single&&hit.manual&&page.chat?[["撤销本机归档","history-unfile","",JSON.stringify({key:page.key,refs:[[hit.seq,hit.at]]})]]:[]),
        ...(single&&hit.reRunnable?[["允许下次重新运行…","history-ask-next","",JSON.stringify({seq:hit.seq,at:hit.at})],null]:[]),
        ...(page.chat&&guess?
          [["查看全部本机记录","disk-open","","all"]]:[[single?"删除这条调用记录…":"删除这一轮记录…","history-delete","",JSON.stringify(target)],
          ["彻底删除…","history-ask-permanent","",JSON.stringify(target)]])];
    }else if(el.matches(".web-thread[data-do=disk-open]")){
      list=[["打开对话","disk-open","",p],["同步状态","mirror-info"],null,["删除本机对话和记录…","history-delete","",p],["彻底删除…","history-ask-permanent","",p]];
    }else if(el.matches(".direct-thread[data-do=disk-open]")){
      const folder=ctx.data.activity?.groups?.find(item=>item.key===p)?.folder;
      list=[["打开记录","disk-open","",p],...(folder?[["复制新任务路径","task-new","",p]]:[]),null,["删除这组调用记录…","history-delete","",p],["彻底删除…","history-ask-permanent","",p]];
    }else if(el.matches(".thread[data-do=work]")){
      list=[["打开对话","work","",p],...(ctx.w&&p!==ctx.w.id?[["向右拆分","duo-right","",p],["向下拆分","duo-down","",p],null]:[]),["重命名","thread-rename","",p],["从当前版本创建分支","thread-branch","",p],null,["查看工作权限","thread-access","",p]];
    }else if(el.matches(".thread"))return;
    else if(el.matches(".project")){
      list=[["新建对话","new-in","",p],["管理项目","project","",p],["项目设置","preferences","","project-"+p]];
    }else if(el.matches("[data-tab]")){
      const id=el.dataset.tab,t=s.tabs.find(t=>t.id===id);
      list=[...(t.preview?[["保留标签页","desk-keep","",id],null]:[]),["关闭","desk-close","Ctrl+W",id],
        ...[["关闭其他标签页","others"],["关闭左侧标签页","left"],["关闭右侧标签页","right"],["关闭全部","all"]].map(([label,op])=>[label,"desk-many","",JSON.stringify([id,op])]),null,
        ["重新打开关闭的标签页","desk-reopen","Ctrl+Shift+T"]];
    }else if(el.matches(".tab-strip"))list=[["新标签页","desk-new","Ctrl+T"],["恢复已关闭的标签页","desk-reopen","Ctrl+Shift+T"],["重置面板尺寸","desk-reset"]];
    else if(el.matches(".tree-row[data-do=desk-dir]"))list=[[el.ariaExpanded==="true"?"折叠":"展开","desk-dir","",p],["复制相对路径","desk-copy-path","",p]];
    else if(el.matches(".tree-row,.review-file")){
      list=[["打开","desk-file-keep","",p],...(!p.endsWith(".pdf.txt")?[["编辑文件","desk-edit","",p]]:[]),...(t?.doc?[["在另一侧打开","desk-file-peer","Alt+单击",p]]:[]),["复制相对路径","desk-copy-path","",p],["复制文件引用","mention","",p],null,
        ["科研分析","analysis","",p],...(/\.py$/i.test(p)?[["运行检查","checks","",p]]:[])];
      if(el.matches(".review-file"))list=[["查看差异","diff-file","",p],["复制相对路径","desk-copy-path","",p]];
    }else if(el.matches(".trow")){
      const job=ctx.data.jobs.find(j=>j.call_id===p);
      list=[[el.ariaExpanded==="true"?"收起操作":"展开操作","expand","",p],...(job?[["检查输出","job","",job.id]]:[]),["复制操作摘要","desk-copy-selection"]];
      menuText=el.innerText;
    }else{
      focusReader(el.closest(".reader"));
      menuText=el.contains(getSelection().anchorNode)?getSelection().toString():"";
      list=el.matches(".reader")?fileMenu(here(t),ctx):el.matches(".diff")?[["复制补丁","desk-copy-patch"],["打开完整对照","desk-pair"]]:
        [["复制输出","term-copy"],["清屏","term-clear","Ctrl+L"],["新终端","desk-new-terminal"]];
      if(el.matches(".diff")&&e.target.closest(".delta-row")){
        const lines=diffLines(e.target),[left,right]=JSON.parse(lines);
        const version=left&&(!right||e.target.closest(".delta")?.classList.contains("removed"))?"修改前第 "+left:"修改后第 "+right;
        list[1][3]=lines;
        list.unshift(["对此行提出意见","line-comment","",t.diff.selection.path+"（"+version+" 行）"],null);
      }
      const sourceLine=e.target.closest(".code-line")?.dataset.line;
      if(sourceLine)list.unshift(["复制此行引用","line-comment","",here(t).path+"（"+(here(t).tag||"v"+(here(t).rev===""?ctx.w.rev:here(t).rev))+" 第 "+sourceLine+" 行）"],null);
      if(menuText)list.unshift(["复制所选文本","desk-copy-selection","Ctrl+C"],null);
    }
    e.preventDefault();contextMenu(el,list,e.clientX||b.left+8,e.clientY||b.bottom);
  });
  function key(e){
    const ctrl=e.ctrlKey&&!e.altKey,k=e.key.toLowerCase(),el=e.target;
    if(!current()||!(el instanceof Element))return false;
    const t=active(),visible=!right.hidden&&right.classList.contains("studio");
    let op=ctrl?({p:!e.shiftKey?"desk-quick":null,t:e.shiftKey?"desk-reopen":"desk-new",b:e.shiftKey?"toggle-right":null,
      m:e.shiftKey?"desk-full":null,"\x60":"desk-dock"})[k]:e.ctrlKey&&e.altKey&&k==="o"?"toggle-overview":null,v="";
    if(op==="desk-full"&&!visible)op="desk-resume";
    if(!op&&visible){
      if(ctrl&&k==="w")op="desk-close";
      if(ctrl&&k==="tab"){op="desk-rotate";v=e.shiftKey?"-1":"1";}
      if(el.id==="term-input"){
        if(termKey(e,$(".console").session,context()))return true;
        if(k==="enter")op="term-submit";
        if(ctrl&&k==="l")op="term-clear";
      }else if(el.id==="file-filter"&&["arrowdown","enter"].includes(k)){
        if(k==="enter")$("#file-list [data-do=open-file]")?.click();else $("#file-list button")?.focus();return true;
      }else if(el.matches(".tree-row")&&["arrowup","arrowdown","arrowright","arrowleft"].includes(k)){
        const rows=$$(".tree-row"),i=rows.indexOf(el),dir=el.dataset.do==="desk-dir";
        if((k==="arrowright"&&dir&&el.ariaExpanded==="false")||(k==="arrowleft"&&dir&&el.ariaExpanded==="true"))el.click();
        else if(k==="arrowleft")rows.slice(0,i).reverse().find(b=>+b.ariaLevel<+el.ariaLevel)?.focus();
        else rows[i+(k==="arrowup"?-1:1)]?.focus();
        return true;
      }else if(el.id==="tab-search"&&k==="enter"){$(".launch-list button")?.click();return true;}
      else if(el.id?.startsWith("reader-q")&&["escape","enter"].includes(k)){
        op=k==="escape"?"desk-find":"desk-hit";v=e.shiftKey?"-1":"1";
      }else if(t?.doc&&ctrl){
        if(k==="f")op="desk-find";
        if(k==="g")op="desk-goto";
        if(k==="d"){op="desk-split";v=e.shiftKey?"down":"";}
      }else if(t?.kind==="review"&&k==="f7"&&$(".diff")){op="desk-change";v=e.shiftKey?"-1":"1";}
    }
    if(!op)return false;
    if(!e.repeat)send(op,v);return true;
  }
  return {open,render,handle,key,stash,
    completed:(owner,previous,jobs)=>{
      if(!owner||!right.classList.contains("studio")||right.dataset.owner!==owner)return;
      const node=right.querySelector(".console"),screen=node?.querySelector(".console-screen");
      if(!screen||!node.session)return;
      const session=node.session,atEnd=screen.scrollHeight-screen.scrollTop-screen.clientHeight<45;
      const last=session.log.at(-1);
      attachCompleted(session,previous,jobs,owner);
      if(!session.job&&atEnd&&last!==session.log.at(-1))session.scroll=null;
    },
    forget:id=>workspaces.delete(id),
    snapshot:()=>serialize(workspaces.get(current())),
    restore:(id,x,data)=>{const s=hydrate(x,data,()=>"tab-"+(++sequence));if(s)workspaces.set(id,s);return !!s;},
    prune:works=>{
    for(const id of workspaces.keys())if(!works.some(w=>w.id===id))workspaces.delete(id);
  }};
}
