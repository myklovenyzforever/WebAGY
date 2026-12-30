import {$,esc,icon,input} from "./view.mjs";

const pop=$("#popup");
let anchor,timer,submenus,owner;
const file=[["新建对话","new","Ctrl+N"],["创建项目","import"],["这台电脑","computer"],["打开命令面板","commands","Ctrl+Shift+P"]];
const zoom=[["放大","zoom-in"],["缩小","zoom-out"],["重置缩放","zoom-reset"]];
const plugins=[["连接 Gemini Web","oauth"],["对话关联","relation"],["插件和接入","plugins"]];
function rows(list){
  return list.map(r=>!r?'<hr>':r.info?'<div class="menu-info">'+esc(r.info)+'</div>':
    '<button type="button" role="menuitem" tabindex="-1" '+(Array.isArray(r[1])?'aria-haspopup="menu" aria-expanded="false" data-sub="'+submenus.push(r[1])+'"':'data-do="'+r[1]+'"')+
    (r[3]?' data-value="'+esc(r[3])+'"':'')+'><span>'+esc(r[0])+'</span>'+(r[2]?'<kbd>'+esc(r[2])+'</kbd>':Array.isArray(r[1])?icon("next",14):'')+'</button>').join("");
}
export const menuOpen=()=>!pop.hidden;
export function closeMenu(refocus=false){
  clearTimeout(timer);
  if(!menuOpen())return;
  if(anchor?.hasAttribute("aria-haspopup")||anchor?.dataset.do==="menu"){anchor.setAttribute("aria-expanded","false");delete anchor.dataset.menuExpanded;}
  else if(anchor?.dataset.menuExpanded){anchor.removeAttribute("aria-expanded");delete anchor.dataset.menuExpanded;}
  if(refocus&&anchor?.isConnected)anchor.focus({preventScroll:true});
  pop.hidden=true;pop.replaceChildren();anchor=owner=null;
}
export function contextMenu(el,list,x,y){
  closeMenu();anchor=el;submenus=[];pop.hidden=false;
  pop.innerHTML='<div class="flyout contextual" role="menu">'+rows(list)+'</div>';
  position(pop.firstElementChild,x,y);
  pop.querySelector("button")?.focus({preventScroll:true});
}
function position(menu,left,top){
  const b=menu.getBoundingClientRect();
  menu.style.left=Math.max(5,Math.min(innerWidth-b.width-5,left))+"px";
  menu.style.top=Math.max(5,Math.min(innerHeight-b.height-5,top))+"px";
}
function sub(target,focus=false){
  clearTimeout(timer);
  if(target!==owner){
    owner?.setAttribute("aria-expanded","false");
    owner=target;$("#cascade")?.remove();
    if(target){
      const list=submenus[+target.dataset.sub-1];
      const m=document.createElement("div");
      m.id="cascade";m.role="menu";m.className="flyout"+(list===file?" files-menu":"");
      m.innerHTML=rows(list);
      pop.append(m);
      const b=target.getBoundingClientRect(),p=target.parentElement.getBoundingClientRect();
      const x=p.right+m.offsetWidth>innerWidth-4?p.left-m.offsetWidth+1:p.right-1;
      position(m,x,b.top-5);
      target.setAttribute("aria-expanded","true");
    }
  }
  if(focus)$("#cascade button")?.focus();
}
export function openMenu(type,el,data,w){
  if(el===anchor)return closeMenu(true);
  closeMenu();submenus=[];anchor=el;
  if(!el)return;
  const actions={
    menu:[["文件",file],["缩放",zoom],null,{info:"版本 "+data.version},["检查更新","updates"]],
    more:[["Gemini 工作状态","flow"],["调用记录","ledger"],null,["打开命令面板","commands","Ctrl+Shift+P"],["查找项目和对话","find","Ctrl+K"],
      ...(w?[["拆分",[["向右拆分","duo-right","Ctrl+D"],["向下拆分","duo-down","Ctrl+Shift+D"]]],["重命名对话","rename"],["版本与分支","versions"],["导出副本","export","","copy"]]:[]),
      null,["项目管理","projects"],["待核对","queue"],["设置","settings","Ctrl+,"]],
    "overview-menu":[["查看工具调用","ledger"],["查看全部产物","artifacts"],["管理工作授权","access"],null,["隐藏概览","hide-right"]],
    "plugin-list":plugins,
    "quick-menu":[["复制文件引用","mention-list"],["任务模板","templates"],...(w?[["搜索项目","search"],["提议新建文件","edit"],["科研分析","analysis"],["运行检查","checks"],["更新进度","save-note"],["保存本机报告","save-report"]]:[]),null,["导入新项目","import"]],
    model:[{info:"Gemini Web"},["工作状态","flow"],["调用记录","ledger"],["模型与连接","preferences","","models"],["查看用量","preferences","","usage"],["工作权限","preferences","","permissions"]]
  };
  const b=anchor.getBoundingClientRect();
  anchor.dataset.menuExpanded="1";anchor.setAttribute("aria-expanded","true");
  pop.hidden=false;
  pop.innerHTML='<div role="menu" class="flyout '+type+'">'+rows(actions[type])+'</div>';
  const m=pop.firstElementChild;
  let x=type==="menu"?b.left:type==="quick-menu"||type==="model"?b.left-6:b.right-m.offsetWidth;
  let y=b.bottom+4;
  if(type==="plugin-list"){
    x=b.left-m.offsetWidth+2;y=b.top-4;
  }else if(y+m.offsetHeight>innerHeight-5)y=b.top-m.offsetHeight-5;
  position(m,x,y);
  if(!el.matches(":hover"))m.querySelector("button")?.focus();
}
pop.addEventListener("pointerover",e=>{
  const node=e.target.closest(".flyout");
  if(!node)return;
  clearTimeout(timer);
  if(node.id==="cascade")return;
  const t=e.target.closest("button");
  if(t===owner)return;
  timer=setTimeout(()=>sub(t?.dataset.sub?t:null),t?.dataset.sub?70:190);
});
pop.addEventListener("click",e=>{
  const t=e.target.closest("button");
  if(t?.dataset.sub)sub(t,true);
  else if(t?.dataset.do)closeMenu();
});
document.addEventListener("pointerdown",e=>{
  if(menuOpen()&&!pop.contains(e.target)&&!anchor?.contains(e.target))closeMenu();
},true);
addEventListener("resize",()=>closeMenu());
addEventListener("blur",()=>closeMenu());
export function menuKey(e){
  if(!menuOpen())return false;
  const k=e.key;
  const t=document.activeElement;
  const m=t.closest(".flyout")||pop.firstElementChild;
  const buttons=[...m.querySelectorAll("button")],i=buttons.indexOf(t);
  if(k==="Escape"||k==="ArrowLeft"){
    if($("#cascade")){owner.focus();sub(null);}else closeMenu(true);
  }else if(k==="ArrowRight"&&t.dataset.sub)sub(t,true);
  else if(["ArrowDown","ArrowUp","Home","End"].includes(k)){
    const step=k==="ArrowDown"?1:-1;
    const b=buttons[k==="Home"?0:k==="End"?buttons.length-1:i<0?(step===1?0:buttons.length-1):(i+step+buttons.length)%buttons.length];
    if(m.id!=="cascade")sub(null);
    b.focus();
  }else if(["Enter"," "].includes(k)&&i>=0)t.click();
  else {closeMenu();return false;}
  return true;
}

export function commandPalette(modal,w) {
  const groups=[
    ["新建对话","new","Ctrl+N","add"],["创建项目","import","","folder"],["选择项目开发","choose-project","","tools"],["这台电脑 · 管理所有盘","computer","","laptop"],
    ["查找项目和对话","find","Ctrl+K","search"],["Gemini 工作状态","flow","","gemini"],["调用记录","ledger","","history"],["连接 Gemini Web","oauth","","gemini"],
    ...(w?[["管理工作授权","access","","shield"],["浏览项目文件","files","Ctrl+P","folder"],["搜索项目","search","","search"],
    ["审查变更","review","","review"],["查看终端","terminal","Ctrl+`","terminal"],["恢复关闭的标签页","desk-reopen","Ctrl+Shift+T","history"],["重置面板尺寸","desk-reset","","restore"],["查看产物","artifacts","","code"],
    ["复制任务和工作引用","copy-task","","copy"],["版本与分支","versions","","branch"]]:[]),
    ["切换侧栏","fold","Ctrl+B","side"],["放大","zoom-in","Ctrl++","search"],["缩小","zoom-out","Ctrl+-","search"],
    ["重置缩放","zoom-reset","Ctrl+0","sync"],["设置","settings","Ctrl+,","settings"]];
  modal("命令面板",'<div class="cmd-input">'+icon("search",16)+input("command-input","","搜索命令")+'</div><div class="command-items"></div>');
  const box=$(".command-items"),query=$("#command-input");
  let index=0,shown;
  function select(n){
    if(!shown.length)return;
    index=(n+shown.length)%shown.length;
    [...box.children].forEach((b,i)=>b.classList.toggle("selected",i===index));
    box.children[index].scrollIntoView({block:"nearest"});
  }
  function filter(){
    const q=query.value.toLowerCase().trim();
    shown=groups.filter(([t,a,k])=>(t+" "+a+" "+k).toLowerCase().includes(q));
    box.innerHTML=shown.map(([t,a,k,im])=>'<button data-do="'+a+'">'+icon(im,16)+esc(t)+'<kbd>'+esc(k)+'</kbd></button>').join("")||'<small>没有匹配的命令</small>';
    select(0);
  }
  query.addEventListener("input",filter);
  query.addEventListener("keydown",e=>{
    if(!["Enter","ArrowUp","ArrowDown"].includes(e.key)||e.isComposing)return;
    e.preventDefault();e.stopPropagation();
    if(e.key==="Enter"){if(shown.length)box.children[index].click();}
    else select(index+(e.key==="ArrowUp"?-1:1));
  });
  filter();query.focus();
}
