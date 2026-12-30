// Isolated top frame. No site requests, clicks, tab activation, reload or polling.
(() => {
  "use strict";
  if(window!==window.top)return;
  const api=globalThis.WebAGYQuota;
  const initial=api.slot(location.href);
  if(initial===null)return;
  const prior=globalThis.webagyUsageReader;
  if(prior?.slot===initial&&prior.version===4){prior.check();return;}
  prior?.stop();
  let timer,stopped=false,frozen=false,reading=false,again=false,missingSince=0;
  let last=null,lastTime=0,pending=null,pinned=false,area=null,generation=0,requested=false;
  const inScope=()=>!stopped&&initial===api.slot(location.href)&&!!chrome.runtime?.id;
  const observing=()=>!frozen&&(!document.hidden||pinned);
  const observer=new MutationObserver(entries=>{
    if(!inScope())return stop();
    // An unrelated sidebar mutation must not rescan a hidden usage page.
    if(document.hidden&&area?.isConnected&&!entries.some(e=>area.contains(e.target)))return;
    schedule();
  });
  function suspend(){
    generation++;
    observer.disconnect();clearTimeout(timer);timer=0;
    pending=null;again=false;missingSince=0;
  }
  function stop(){
    if(stopped)return;
    stopped=true;suspend();area=null;last=null;pinned=requested=false;
    window.removeEventListener("pagehide",stop);
    document.removeEventListener("visibilitychange",visible);
    document.removeEventListener("freeze",freeze);
    document.removeEventListener("resume",resume);
    try{chrome.runtime.onMessage.removeListener(control);}catch{}
    if(globalThis.webagyUsageReader?.stop===stop)delete globalThis.webagyUsageReader;
  }
  function control(msg,sender,reply){
    if(sender.id!==chrome.runtime.id)return;
    if(msg==="stop-usage"){stop();return;}
    if(msg==="pin-ended"){pinned=requested=false;visible();return;}
    if(msg==="pin-refresh"){
      if(!inScope()||frozen){reply?.({ok:false});return;}
      pinned=requested=true;
      visible();
      reply?.({ok:true});
      return;
    }
    if(msg!=="pin-ready"&&msg!=="pin-start")return;
    const ok=inScope()&&!document.hidden&&!frozen&&area?.isConnected&&Array.isArray(last)&&
      !last.some(w=>w.reset!==null&&w.reset<=Date.now());
    if(ok&&msg==="pin-start")pinned=true;
    reply?.(ok&&msg==="pin-ready"?{ok:true,windows:last}:{ok:!!ok});
  }
  function freeze(){frozen=true;suspend();}
  function resume(){frozen=false;visible();}
  function visible(){
    if(!inScope())return stop();
    suspend();
    if(!observing())return;
    observer.observe(document.documentElement,{childList:true,subtree:true,characterData:true,
      attributes:true,attributeFilter:["aria-valuetext","aria-label","datetime","aria-hidden","hidden"]});
    // One user-requested load may read a new hidden document. After the initial
    // stable pair only real changes trigger a read. There is no heartbeat.
    if(!document.hidden||requested)schedule();
  }
  function schedule(delay=350){
    if(!inScope())return stop();
    if(observing()&&!timer)timer=setTimeout(check,delay);
  }
  const same=(a,b)=>Array.isArray(a)&&a.every((v,i)=>v.used===b[i].used&&
    (v.reset===b[i].reset||v.reset&&b[i].reset&&Math.abs(v.reset-b[i].reset)<61000));
  async function check(){
    timer=0;
    if(!inScope())return stop();
    if(!observing())return;
    if(reading){again=true;return;}
    reading=true;
    const epoch=generation,bg=document.hidden;
    const current=()=>inScope()&&observing()&&generation===epoch&&document.hidden===bg;
    const send=(action,data={})=>chrome.runtime.sendMessage(bg?{action,background:true,...data}:{action,...data});
    try{
      const ok=await send("check-usage");
      if(!current()||ok?.pause)return;
      if(!ok?.allowed||bg&&!ok.background)return stop();
      const at=Date.now();
      let fixed=[];
      const windows=globalThis.readWebAGYCards(document,at,(root,clocks)=>{area=root;fixed=clocks;});
      if(!windows){
        pending=null;
        // No polling for a missing background card. Wait for the next mutation.
        if(bg&&!requested)return;
        missingSince||=at;
        if(at-missingSince<(requested?12000:5500))return schedule(requested?1500:750);
        if(requested){await send("usage-missing");return stop();}
        if(last!=="missing"){await send("usage-missing");last="missing";}
        return;
      }
      missingSince=0;
      if(bg&&!requested){
        if(!Array.isArray(last))return;
        // Changes to a relative countdown or unrelated text do not renew a stale reading.
        if(windows.every((w,i)=>last[i].used===w.used&&(!fixed[i]||w.reset===last[i].reset))){pending=null;return;}
        for(const [i,w] of windows.entries()){
          const old=last[i];
          if(fixed[i])continue;
          if(old.reset!==null&&old.used===w.used){
            // The native host keeps an expired window hidden if this field is null.
            w.reset=old.reset<=at?null:old.reset;
          }else if(old.reset>at&&(!w.reset||Math.abs(w.reset-old.reset)<61000)){
            w.reset=old.reset;
          }
        }
      }
      if(!same(pending,windows)){pending=windows;return schedule(250);}
      if(same(last,windows))return;
      if(at-lastTime<2200)return schedule(2300-(at-lastTime));
      if(!current())return;
      const result=await send("usage-cards",{windows});
      if(stopped)return;
      if(result?.stop&&current())return stop();
      if(result?.ok){requested=false;last=windows;lastTime=at;}
    }catch{stop();}
    finally{reading=false;if(again){again=false;schedule();}}
  }
  globalThis.webagyUsageReader={version:4,slot:initial,stop,check:()=>{if(!document.hidden)schedule(80);}};
  chrome.runtime.onMessage.addListener(control);
  window.addEventListener("pagehide",stop,{once:true});
  document.addEventListener("visibilitychange",visible);
  document.addEventListener("freeze",freeze);
  document.addEventListener("resume",resume);
  visible();
})();
