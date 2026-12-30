import {$,esc,btn,ib,pick,icon} from "./view.mjs";
export const peer=window!==window.top;
export const secondary=peer?parent.WebAGYPane.bind(window):null;

export function panes({rpc,ctx,modal,hide,toast,go,save,release,smoke}){
  const container=$("#panes"),grip=$("#duo-grip");
  let frame=$("#other-pane");
  function resetFrame(){
    // Replacing the browsing context synchronously retires the old RPC owner.
    const old=frame;
    frame=old.cloneNode(false);
    frame.removeAttribute("src");frame.style.pointerEvents="";
    old.replaceWith(frame);
  }
  const key="webagy.duo.1";
  const split={id:"",direction:"right",ratio:50};
  const persist=()=>{if(!smoke&&!peer)localStorage.setItem(key,JSON.stringify({id:split.id,direction:split.direction,ratio:split.ratio}));};
  const apply=()=>{
    const down=split.direction==="down";
    container.dataset.duo=split.id?split.direction:"";
    container.style.setProperty("--pane-split",split.ratio+"%");
    grip.ariaOrientation=down?"horizontal":"vertical";
    grip.ariaValueNow=String(split.ratio);
    frame.hidden=grip.hidden=!split.id;
  };
  function savePeer(){
    if(!split.id)return;
    return frame.contentWindow?.saveWebAGYView?.();
  }
  async function close(){
    if(await savePeer()===false)return;
    retire();
  }
  function retire(){
    if(split.id)release(split.id);
    split.id="";resetFrame();apply();persist();
  }
  function choose(direction){
    const {data,wid}=ctx();
    const list=data.works.filter(w=>w.id!==wid);
    modal(direction==="down"?"向下拆分":"向右拆分",btn("duo-new","add","新建对话",direction,"navbutton")+
      '<div class="listbox">'+list.map(w=>pick("duo-"+direction,"note",(data.projects.find(p=>p.id===w.project)?.name||"")+" / "+w.title,w.id,"",w.id===split.id)).join("")+'</div>');
  }
  async function open(id,direction){
    if(peer)return;
    if(!id)return choose(direction);
    if(id===ctx().wid||!ctx().data.works.some(w=>w.id===id))return toast("请选择另一条工作对话");
    hide();
    if(id!==split.id){
      if(await savePeer()===false||!await save())return;
      if(split.id){release(split.id);resetFrame();}
      if(id===ctx().wid)return;
      split.id=id;
      frame.src="./index.html?second=1"+(smoke?"&fixture=1":"");
    }
    split.direction=direction;apply();persist();
  }
  async function restore(){
    if(peer||smoke)return;
    let last;
    try{last=JSON.parse(localStorage.getItem(key));}catch{}
    if(last?.id&&last.id!==ctx().wid&&ctx().data.works.some(w=>w.id===last.id)){
      if(last.ratio>=25&&last.ratio<=75)split.ratio=last.ratio;
      await open(last.id,last.direction==="down"?"down":"right");
    }
  }
  if(!peer){
    // Only this packaged local frame can request an operation, scoped to the
    // work selected in the parent. The remote MCP server has no such route.
    window.WebAGYPane=function(method,args={}){
      if(this!==frame.contentWindow||!split.id)return Promise.reject(Error("分屏已关闭"));
      if(method==="identify")return split.id;
      if(method==="close")return close();
      if(method==="replace")return choose(split.direction);
      if(method==="main")return toast("请在主窗格管理项目与连接");
      if(method==="copy")return rpc(method,args);
      if(method==="ledger"&&args.scope!=="work")return Promise.reject(Error("此窗格仅展示当前工作"));
      if(args.work!==split.id||!["ledger","ledger-job","work-status","state","desk-session","watch","stream","history","file","artifact","diff","change-stats","invoke","editor-path","editor-save","project-retest","wasi-check","decide","decide_job","export","rename","restore","access","detach","project-undo"].includes(method))
        return Promise.reject(Error("此操作请在主窗格中处理"));
      return rpc(method,method==="state"?{work:split.id}:args);
    };
  }
  const adjust=value=>{split.ratio=Math.min(75,Math.max(25,value));apply();};
  grip.onpointerdown=e=>{
    if(e.button!==0)return;
    grip.setPointerCapture(e.pointerId);frame.style.pointerEvents="none";
    grip.onpointermove=ev=>{
      const r=container.getBoundingClientRect();
      adjust(100*(split.direction==="down"?(ev.clientY-r.top)/r.height:(ev.clientX-r.left)/r.width));
    };
    grip.onlostpointercapture=()=>{frame.style.pointerEvents="";grip.onpointermove=null;persist();};
  };
  grip.ondblclick=()=>{adjust(50);persist();};
  grip.onkeydown=e=>{if(e.key.startsWith("Arrow")){adjust(split.ratio+(/Up|Left/.test(e.key)?-2:2));persist();}};
  return Object.assign(split,{open,close,restore,savePeer,retire});
}
