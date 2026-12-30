import {$,$$,icon,ib,esc} from "./view.mjs";

const ledgerIcons={
  resume_work:"history",workspace_snapshot:"folder",read_file:"file",batch_read:"file",search_code:"search",
  analyze_file:"chart",code_outline:"code",workspace_diff:"review",run_check:"terminal",wasi_check:"terminal",
  project_retest:"terminal",run_project_tests:"terminal",project_baseline:"terminal",request_test:"terminal",access:"shield",
  apply:"edit",apply_project_patch:"edit",propose_patch:"edit",restore:"history",save_report:"code",
  save_checkpoint:"check",undo_disk:"history",reject:"close"
};
export function callIcon(call){
  return '<span class="call-symbol">'+icon(ledgerIcons[call.op]||"note",15)+'</span>';
}
const stats=new Map();
export async function updateChangeBar(rpc,w){
  const node=$("#change-total");
  if(!node||!w.rev)return;
  const k=w.checkpoint_ref;
  if(!stats.has(k)){
    if(stats.size>=40)stats.delete(stats.keys().next().value);
    stats.set(k,rpc("change-stats",{work:w.id,checkpoint:k}).catch(()=>{stats.delete(k);return null;}));
  }
  const r=await stats.get(k);
  if(!node.isConnected||!r)return;
  node.innerHTML=(r.files?"已更改 "+r.files+" 个文件":"与导入基线一致")+
    (r.files&&r.exact?' <span class="plus-lines">+'+r.added+'</span><span class="minus-lines">−'+r.removed+'</span>':'')+
    icon("next",12);
}

const scroll=$("#scroll");
let markers=[],nav,frame;
function activeMarker(){
  frame=0;
  if(!nav?.isConnected)return;
  const t=scroll.getBoundingClientRect().top+scroll.clientHeight*.42;
  let current=0;
  if(scroll.scrollHeight>scroll.clientHeight+2&&scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<4)current=markers.length-1;
  else for(let i=0;i<markers.length;i++)if(markers[i].getBoundingClientRect().top<t)current=i;
  nav.querySelectorAll(".rail-point").forEach((b,i)=>b.classList.toggle("current",i===current));
  const arrow=$(".jump-scroll");
  if(arrow){
    const bottom=scroll.scrollTop+scroll.clientHeight>=scroll.scrollHeight-8;
    arrow.hidden=scroll.scrollHeight<=scroll.clientHeight+54;
    arrow.classList.toggle("at-end",bottom);
    arrow.setAttribute("aria-label",bottom?"回到顶部":"跳到最新记录");
    arrow.title=arrow.getAttribute("aria-label");
  }
}
function schedule(){if(!frame)frame=requestAnimationFrame(activeMarker);}
scroll.addEventListener("scroll",schedule,{passive:true});
new ResizeObserver(schedule).observe(scroll);
export function installRail(){
  const journal=$(".direct-journal");
  // Keep keyboard focus and pending clicks when the journal did not change.
  if(journal&&$(".direct-jumps")?.ownerJournal===journal&&
     (markers.length===0||markers.every(m=>m.isConnected&&journal.contains(m)))){
    if(markers.length>0||journal.querySelectorAll(".work-exchange").length<2){schedule();return;}
  }
  $("#call-rail")?.remove();$(".jump-scroll")?.remove();$(".direct-jumps")?.remove();
  markers=[];nav=null;
  if(journal){
    $("#center").insertAdjacentHTML("beforeend",'<nav class="direct-jumps" aria-label="定位调用记录">'+
      ib("disk-jump","arrowUp","一键到顶","first","",16)+ib("disk-jump","arrowDown","一键到底","last","",16)+'</nav>');
    $(".direct-jumps").ownerJournal=journal;
    if(!journal.classList.contains("chat-journal"))return;
  }
  const all=journal?$$(".work-exchange"): $$('.timeline:not([hidden]) .trow[data-do="expand"]');
  markers=all.length>20?Array.from({length:20},(_,i)=>all[Math.round(i*(all.length-1)/19)]):all;
  if(!markers.length||(journal&&markers.length<2))return;
  const center=$("#center");
  nav=document.createElement("div");nav.id="call-rail";nav.setAttribute("aria-label","定位操作");
  const title=m=>journal?m.querySelector(".turn-title b").textContent+" · "+(m.querySelector(".turn-question>span")?.textContent.slice(0,48)||m.querySelector(".turn-stats span").textContent):m.dataset.tip;
  nav.innerHTML=markers.map((m,i)=>'<button aria-label="'+esc(title(m))+'" title="'+esc(title(m))+'" class="rail-point" data-jump="'+i+'"></button>').join("");
  center.append(nav);
  nav.onclick=e=>{
    const b=e.target.closest("[data-jump]");if(!b)return;
    const target=markers[Number(b.dataset.jump)];
    target.scrollIntoView({block:journal?"start":"center",behavior:matchMedia("(prefers-reduced-motion:reduce)").matches?"instant":"smooth"});
    (journal?target.querySelector(".turn-head"):target).focus({preventScroll:true});
  };
  if(!journal)center.insertAdjacentHTML("beforeend",ib("jump-scroll","arrowDown","跳到最新记录","","jump-scroll",16));
  schedule();
}
export function jumpEnd(){
  scroll.scrollTo({top:$(".jump-scroll").classList.contains("at-end")?0:scroll.scrollHeight,behavior:matchMedia("(prefers-reduced-motion:reduce)").matches?"instant":"smooth"});
}
