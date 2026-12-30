import "./codemirror.mjs";
import {esc,ib,btn} from "./view.mjs";
const syntax={py:"python",pyi:"python",js:"javascript",cjs:"javascript",mjs:"javascript",ts:"text/typescript",json:"application/json",css:"css",xml:"xml",html:"htmlmixed",md:"markdown",rs:"rust",sh:"shell",cpp:"text/x-c++src",c:"text/x-csrc",h:"text/x-csrc",sql:"sql",yaml:"yaml",yml:"yaml",tex:"stex",java:"text/x-java",cs:"text/x-csharp"};
const instances=new WeakMap();
function addCursor(cm,step){
  const p=cm.getCursor(),line=p.line+step;
  if(line>=0&&line<=cm.lastLine())cm.addSelection({line,ch:p.ch});
}
export function startEdit(path,text,w){
  return {path,text,base:w.checkpoint_ref,rev:w.rev,epoch:w.epoch,project:w.mode==="project",dirty:false,
    eol:text.includes("\r\n")?"\r\n":"\n",cursor:{line:0,ch:0},wrap:false};
}
export function editorUI(e,w){
  return `<div class="editor-head row"><span class="ell flex" title="${esc(e.path)}">${esc(e.path)}</span><small>v${e.rev}</small>
   ${ib("ed-undo","left","撤销 · Ctrl+Z")}${ib("ed-redo","right","重做 · Ctrl+Y")}${ib("ed-find","search","查找和替换 · Ctrl+H")}${ib("ed-wrap","overview","自动换行")}
   ${btn("ed-save-all","",e.project?"全部测试并写回":"全部保存","","btn")}${btn("ed-save","",e.project?"测试并写回":"保存副本","","btn primary")}</div>
   <div class="edit-alert row wrap" hidden></div>
   <div class="editor-search row wrap" hidden>
   <input class="ed-query" placeholder="查找"><input class="ed-replace" placeholder="替换为">
   <label><input type="checkbox" class="ed-case">区分大小写</label>
   ${ib("ed-prev","arrowUp","上一个")}${ib("ed-next","down","下一个")}
   ${btn("ed-once","","替换","","link")}${btn("ed-all","","全部替换","","link")}${ib("ed-dismiss","close","关闭查找")}</div>
   <div class="editor-host"></div><div class="editor-status row"><span class="ed-state flex"></span><span class="ed-pos"></span><span>${e.eol==="\n"?"LF":"CRLF"}</span><span>UTF-8</span></div>`;
}
export function mountEditor(host,t,ctx,send,toast,tabs){
  const e=t.edit,find=q=>host.querySelector(q),zone=find(".editor-host");
  let cm=instances.get(e);
  function sync(){
    if(!zone.isConnected)return;
    const cursor=cm.getCursor();
    e.cursor=cursor;
    find(".ed-pos").textContent="行 "+(cursor.line+1)+"，列 "+(cursor.ch+1);
    find(".ed-state").textContent=e.saving?"正在保存…":e.dirty?"● 未保存":e.message||"已载入";
    const b=find("[data-do=ed-save]");
    b.disabled=!e.dirty||!!e.saving;
    b.title=(e.project?"自动测试通过后写回授权目录":"保存到当前对话副本")+" · Ctrl+S";
    const all=find("[data-do=ed-save-all]"),others=tabs.filter(a=>a.edit?.dirty);
    all.hidden=others.length<=1;
    all.disabled=tabs.some(a=>a.edit?.saving);
    all.title="保存当前对话的 "+others.length+" 个修改 · Ctrl+Shift+S";
    const tab=host.parentElement.querySelector(".desk-tab.selected");
    tab?.classList.toggle("dirty",e.dirty);
    const stale=ctx.w.checkpoint_ref!==e.base||ctx.w.epoch!==e.epoch;
    find(".edit-alert").hidden=!stale;
    if(stale)find(".edit-alert").innerHTML='<span class="flex">工作已更新，编辑缓冲区仍保留原内容。</span>'+btn("ed-compare","","对照最新","","link")+btn("ed-rebase","","更新基线","","link")+btn("ed-reload","","重新载入","","link");
  }
  if(!cm){
    const mode=syntax[e.path.split(".").pop().toLowerCase()]||null;
    cm=CodeMirror(zone,{mode,value:e.text,lineNumbers:true,indentUnit:mode==="python"?4:2,tabSize:4,indentWithTabs:false,
      lineWrapping:e.wrap,styleActiveLine:true,foldGutter:true,matchBrackets:true,autoCloseBrackets:true,
      gutters:["CodeMirror-linenumbers","CodeMirror-foldgutter"],highlightSelectionMatches:{showToken:/\w/,minChars:2},
      extraKeys:{"Ctrl-S":()=>send("ed-save"),"Shift-Ctrl-S":()=>send("ed-save-all"),"Ctrl-F":()=>send("ed-find"),"Ctrl-H":()=>send("ed-find"),
        "Ctrl-/":"toggleComment","Ctrl-G":()=>send("ed-goto"),"Ctrl-Space":c=>c.showHint({hint:CodeMirror.hint.anyword,completeSingle:false}),
        "Tab":c=>c.somethingSelected()?c.indentSelection("add"):c.execCommand("insertSoftTab"),"Shift-Tab":"indentLess",
        "Ctrl-Alt-Up":c=>addCursor(c,-1),"Ctrl-Alt-Down":c=>addCursor(c,1)}});
    instances.set(e,cm);
    cm.setCursor(e.cursor);
    cm.on("change",()=>{e.text=cm.getValue(e.eol);e.dirty=true;e.message="";cm.updateUI();});
    cm.on("cursorActivity",()=>cm.updateUI?.());
    cm.on("scroll",()=>{if(cm.getWrapperElement().isConnected)e.scroll=cm.getScrollInfo().top;});
  }else zone.append(cm.getWrapperElement());
  cm.updateUI=sync;sync();
  cm.refresh();cm.scrollTo(null,e.scroll||0);
  const ro=new ResizeObserver(()=>{if(!zone.isConnected)return ro.disconnect();cm.refresh();});
  ro.observe(zone);
  const q=find(".ed-query");
  q.value=e.query||"";find(".ed-replace").value=e.replacement||"";
  q.oninput=()=>e.query=q.value;
  find(".ed-replace").oninput=ev=>e.replacement=ev.target.value;
  find(".editor-search").hidden=!e.find;
  find(".editor-search").onkeydown=ev=>{
    if(ev.key==="Enter"||ev.key==="Escape"){
      ev.preventDefault();ev.stopPropagation();send(ev.key==="Escape"?"ed-dismiss":ev.shiftKey?"ed-prev":"ed-next");
    }
  };
  if(e.focus){e.focus=false;cm.focus();}
}
export function editorCommand(op,t,host,toast){
  const e=t.edit,cm=instances.get(e),find=q=>host.querySelector(q);
  const q=find(".ed-query"),r=find(".ed-replace");
  if(!cm||!q)return;
  switch(op){
    case "ed-undo":cm.undo();break;
    case "ed-redo":cm.redo();break;
    case "ed-wrap":cm.setOption("lineWrapping",e.wrap=!e.wrap);break;
    case "ed-find":
      e.find=true;find(".editor-search").hidden=false;
      if(cm.somethingSelected())q.value=e.query=cm.getSelection().slice(0,300);
      q.focus();q.select();return;
    case "ed-dismiss":e.find=false;find(".editor-search").hidden=true;break;
    case "ed-next":case "ed-prev":case "ed-once":case "ed-all":{
      if(!q.value)return q.focus();
      const prev=op==="ed-prev",all=op==="ed-all",fold=!find(".ed-case").checked;
      const cursor=pos=>cm.getSearchCursor(q.value,pos,{caseFold:fold});
      if(all){
        const c=cursor({line:0,ch:0}),matches=[];
        let length=cm.getValue().length;
        while(c.findNext()){
          matches.push([c.from(),c.to()]);
          length+=r.value.length-q.value.length;
          if(matches.length>30000||length>786432)return toast("替换结果过大，请缩小查找范围");
        }
        cm.operation(()=>{for(const [from,to] of matches.reverse())cm.replaceRange(r.value,from,to);});
        return toast("已替换 "+matches.length+" 处");
      }
      const equal=s=>fold?s.toLowerCase():s;
      if(op==="ed-once"&&equal(cm.getSelection())===equal(q.value))cm.replaceSelection(r.value);
      let c=cursor(cm.getCursor(prev?"from":"to"));
      if(!c.find(prev)){
        c=cursor(prev?{line:cm.lastLine(),ch:cm.getLine(cm.lastLine()).length}:{line:0,ch:0});
        if(!c.find(prev))return toast("未找到匹配内容");
      }
      cm.setSelection(c.from(),c.to());cm.scrollIntoView(c.from(),60);return;
    }
  }
  cm.focus();
}
export function editorLine(t,line){
  const cm=instances.get(t.edit);
  cm.setCursor({line:line-1,ch:0});cm.focus();cm.scrollIntoView(cm.getCursor(),65);
}
