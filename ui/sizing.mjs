import {$} from "./view.mjs";
const key="webagy.panels.v1",smoke=location.search==="?smoke=1"||location.search.includes("fixture");
const root=document.documentElement, clamp=(v,a,b)=>Math.max(a,Math.min(v,b));
const names={left:"项目侧栏",right:"侧边面板",tree:"文件树",reader:"阅读分屏",bottom:"终端高度",overview:"概览"};
let sizes={},moving;
try{if(!smoke)sizes=JSON.parse(localStorage.getItem(key))||{};}catch{}
const save=()=>{if(!smoke)localStorage.setItem(key,JSON.stringify(sizes));};
function apply(){
  for(const k of Object.keys(names)){
    const v=sizes[k];
    if(Number.isFinite(v))root.style.setProperty("--desk-"+k,clamp(v,0,1600)+(k==="reader"?"%":"px"));
    else root.style.removeProperty("--desk-"+k);
  }
}
const horizontalGrip=el=>el.classList.contains("horizontal")||el.dataset.resize==="reader"&&getComputedStyle(el.parentNode).flexDirection==="column";
export function grip(k,horizontal=false){
  return `<div class="grip${horizontal?" horizontal":""}" data-resize="${k}" role="separator" aria-orientation="${horizontal?"horizontal":"vertical"}" aria-label="调整${names[k]}" title="拖动调整${names[k]} · 双击复原" tabindex="0"></div>`;
}
export function resetSizes(){
  sizes={};apply();save();
}
function metric(el){
  const k=el.dataset.resize, vertical=horizontalGrip(el);
  const dim=vertical?"height":"width";
  const panel=$("#panel"),r=$("#right");
  const target={left:$("#sidebar"),right:r,overview:r,tree:$(".explorer"),reader:$(".reader"),bottom:$(".dock-terminal")}[k];
  const px=target.getBoundingClientRect()[dim];
  const low={left:175,right:340,overview:245,tree:126,reader:23,bottom:125}[k];
  const high={left:Math.min(innerWidth*.34,470),right:panel.clientWidth-(innerWidth>1120?335:22),
    overview:Math.min(panel.clientWidth*.52,580),tree:r.clientWidth*.45,reader:77,bottom:r.clientHeight*.66}[k];
  const factor=k==="reader"?100/Math.max(1,target.parentElement.getBoundingClientRect()[dim]):1;
  return delta=>{sizes[k]=clamp(Math.round((px+delta*(["right","overview","bottom"].includes(k)?-1:1))*factor),low,high);apply();};
}
export function installSizing(){
  apply();
  $("#shell").insertAdjacentHTML("beforeend",grip("left"));
  $("#right").insertAdjacentHTML("beforebegin",grip("right")+grip("overview"));
  document.addEventListener("pointerdown",e=>{
    const el=e.target.closest?.("[data-resize]");
    if(!el||e.button!==0)return;
    e.preventDefault();
    const axis=horizontalGrip(el)?"clientY":"clientX";
    if(el.isConnected&&e.isTrusted)el.setPointerCapture(e.pointerId);
    moving={id:e.pointerId,axis,resize:metric(el),start:e[axis]};
    root.dataset.drag=axis;
  });
  document.addEventListener("pointermove",e=>{
    if(moving?.id===e.pointerId)moving.resize(e[moving.axis]-moving.start);
  });
  function finish(){if(moving){moving=null;delete root.dataset.drag;save();}}
  for(const name of ["pointerup","pointercancel","lostpointercapture"])document.addEventListener(name,finish);
  addEventListener("blur",finish);
  function reset(el){delete sizes[el.dataset.resize];apply();save();}
  document.addEventListener("dblclick",e=>{const el=e.target.closest?.("[data-resize]");if(el)reset(el);});
  document.addEventListener("keydown",e=>{
    const el=e.target.closest?.("[data-resize]");if(!el)return;
    if(e.key==="Enter")reset(el);
    else if(e.key.startsWith("Arrow"))metric(el)((["ArrowLeft","ArrowUp"].includes(e.key)?-1:1)*(e.shiftKey?40:10));
    else return;
    e.preventDefault();
  });
}
