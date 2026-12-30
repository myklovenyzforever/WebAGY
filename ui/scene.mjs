import {session} from "./terminal.mjs";
import {opName} from "./view.mjs";
import {source} from "./reader.mjs";

// Rebuild content from versioned records. Only unsaved buffers and transient
// before/after comparisons need text. Never restore a running command.
function terminalState(t){
  if(!t)return null;
  return {job:t.job,history:t.history.slice(-60),scroll:t.scroll,
    log:t.log.filter(x=>x.job).slice(-12).map(x=>({cmd:x.cmd,rev:x.rev,id:x.job.id}))};
}
function docState(d){
  if(!d)return null;
  const {path,rev,line,tag,scroll,x,query,wrap,find}=d;
  return {path,rev,line,tag,scroll,x,query,wrap,find,text:tag?d.text:null};
}
export function serialize(s){
  if(!s)return null;
  const tabs=s.tabs.map(t=>{
    const {kind,label,value,path,focus,down,preview,split,reviewY,listY,index,hideList,artY,query}=t;
    const edit=t.edit?{...t.edit,text:t.edit.dirty||t.edit.created?t.edit.text:null,saving:false,focus:false}:null;
    return {kind,label,value,path,focus,down,preview,split,reviewY,listY,index,hideList,artY,query,
      term:terminalState(t.term),edit,doc:docState(t.doc),peer:docState(t.peer)};
  });
  return {tabs,active:s.tabs.indexOf(s.active),tree:s.tree,treeScroll:s.treeScroll,filter:s.filter,collapsed:[...s.collapsed],
    seen:[...s.seen].map(([k,a])=>[k,[...a]]),full:s.full,orientation:s.orientation,reviewSplit:s.reviewSplit,
    dock:!!s.dock,parked:terminalState(s.dock||s.parked),termCount:s.termCount};
}
export function hydrate(x,data,id){
  if(!x?.tabs?.length)return null;
  function term(a){
    if(!a)return null;
    return {...session(),history:a.history,index:a.history.length,scroll:a.scroll,job:a.job,
      log:a.log.map(l=>({...l,job:data.jobs?.find(j=>j.id===l.id)})).filter(l=>l.job)};
  }
  function doc(d){return d?{...source(d.path,d.rev),...d}:null;}
  const tabs=x.tabs.map(t=>({...t,id:id(),term:term(t.term),doc:doc(t.doc),peer:doc(t.peer),restored:true}));
  const parked=term(x.parked);
  return {...x,tabs,active:tabs[x.active]||tabs[0],collapsed:new Set(x.collapsed),closed:[],
    filteredClosed:new Set(),seen:new Map(x.seen.map(([k,a])=>[k,new Set(a)])),parked,dock:x.dock?parked:null};
}
export function streamTicker(rpc,owner,onFrame){
  let polling=false;
  return async()=>{
    const consoleNode=document.querySelector("#right .console"),node=consoleNode?.querySelector(".console-screen"),wid=owner();
    if(!node||!wid||polling||document.hidden||consoleNode.session?.job)return;
    polling=true;
    try{
      const entries=await rpc("stream",{work:wid});
      if(wid!==owner()||!node.isConnected||consoleNode.session?.job)return;
      onFrame(entries);
      let pre=node.querySelector(".live-test");
      if(!entries.length){pre?.remove();return;}
      const atEnd=node.scrollHeight-node.scrollTop-node.clientHeight<40;
      if(!pre){
        pre=document.createElement("pre");pre.className="term live-test";node.append(pre);
      }
      const text=entries.map(x=>"● 实时输出　#"+x.seq+" · "+(opName[x.op]||x.op)+"\n"+x.body).join("\n");
      if(text!==pre.textContent){pre.textContent=text;if(atEnd)node.scrollTop=node.scrollHeight;}
    }finally{polling=false;}
  };
}
