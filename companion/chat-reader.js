// Passive, top-level visible Gemini chat only. The worker addresses this document by ID.
(() => {
  "use strict";
  const api=globalThis.WebAGYSidebar;
  if(window.top!==window||!api?.page(location.href)||!chrome.runtime?.id)return;
  const prior=globalThis.webagyChatReader;
  if(prior?.rev===6)return;
  prior?.stop();
  const tracker=api.watchTurns();
  let questions=false,tasks=false,automatic=false,stopped=false,timer=0,pending=null,busy=false,retry=0,last="",stable="",stamp=0,previousURL="",epoch=0;
  let lastScan=0,pulse=0;
  const observer=new MutationObserver(()=>{
    const t=Date.now();
    if(automatic&&!document.hidden&&!stopped&&t-lastScan>=100){
      lastScan=t;tracker.sample(document,location.href,t);
    }
    schedule(automatic?150:400);
  });
  function settle(data){
    const ack=pending;pending=null;
    if(ack){clearTimeout(ack.expire);try{ack.reply(data);}catch{}}
  }
  function stop(){
    if(stopped)return;
    clearTimeout(pulse);tracker.reset();stopped=true;epoch++;observer.disconnect();clearTimeout(timer);
    settle({error:"waiting"});
    window.removeEventListener("pagehide",stop);
    document.removeEventListener("visibilitychange",visibility);
    try{chrome.runtime.onMessage.removeListener(trigger);}catch{}
    if(globalThis.webagyChatReader?.stop===stop)delete globalThis.webagyChatReader;
  }
  function visibility(){
    epoch++;observer.disconnect();clearTimeout(pulse);clearTimeout(timer);timer=0;last="";retry=0;
    if(document.hidden||stopped){tracker.suspend();stable="";settle({error:"waiting"});return;}
    if(!api.page(location.href))return stop();
    if(automatic)tracker.sample(document,location.href);
    observer.observe(document.documentElement,{childList:true,subtree:true,characterData:true,attributes:true,
      attributeFilter:["href","routerlink","hidden","aria-current","aria-selected","aria-hidden","aria-busy","aria-label","data-is-streaming","class"]});
    schedule(60);
  }
  function schedule(delay=400){
    if(!stopped&&!document.hidden&&!timer)timer=setTimeout(check,delay);
  }
  function trigger(msg,sender,reply){
    if(sender.id!==chrome.runtime.id)return;
    if(msg?.action==="sidebar-read"){
      const here=api.page(location.href);
      if(document.hidden||!here||here.id!==msg.active||here.slot!==msg.slot){reply({error:"switching"});return;}
      settle({error:"superseded"});
      if(questions!==msg.questions||tasks!==msg.tasks||automatic!==msg.automatic)stable="";
      questions=msg.questions===true;tasks=msg.tasks===true;
      automatic=questions&&msg.automatic===true;
      if(!automatic)tracker.reset();
      pending={reply,href:location.href,expire:setTimeout(()=>settle({error:"unstable"}),5500)};
      visibility();
      return true;
    }
    if(msg==="sync-auto-off"||msg==="sync-tasks-on"||msg==="sync-tasks-off"||msg==="sync-questions-on"||msg==="sync-questions-off"){
      if(msg.startsWith("sync-tasks"))tasks=msg.endsWith("-on");else if(msg.startsWith("sync-questions"))questions=msg.endsWith("-on");
      if(!questions||msg==="sync-auto-off"){automatic=false;tracker.reset();}
      settle({error:"superseded"});stable="";visibility();reply?.({ok:true});return;
    }
    if(msg==="end-mirror"){stop();reply?.({ok:true});}
  }
  async function check(){
    timer=0;
    if(stopped||document.hidden)return;
    if(busy)return schedule(150);
    const here=location.href,attempt=epoch;
    if(!chrome.runtime?.id||!api.page(here))return stop();
    if(pending&&pending.href!==here)settle({error:"switching"});
    if(previousURL!==here){last=stable="";retry=0;previousURL=here;}
    busy=true;
    try{
      const signal=automatic?tracker.sample(document,here):null;
      // No page reloads, focus changes or network requests. A stationary,
      // visible in-progress response may run for minutes with no DOM updates.
      clearTimeout(pulse);
      if(signal&&!signal.end)pulse=setTimeout(()=>schedule(0),6000);
      const data=api.read(document,here,questions,tasks,!!signal);
      if(signal)tracker.attach(data,signal);
      const state=data?JSON.stringify(data):api.reason();
      if(state===last&&!pending)return;
      const t=Date.now();
      if(state!==stable){stable=state;stamp=t;retry=0;}
      const hold=!data?1250:data.observation?250:data.items===null?2200:data.items.length?700:2750;
      if(t-stamp<hold)return schedule(hold-(t-stamp)+25);
      if(document.hidden||location.href!==here||stopped||attempt!==epoch)return;
      const packet=data?{action:"mirror",...data}:{action:"mirror-missing",reason:api.reason()};
      // Reply on the worker's document-bound channel. It remains valid across
      // SPA route changes even when runtime sender metadata still names /app.
      if(pending){last=state;settle({packet});return;}
      const reply=await chrome.runtime.sendMessage(packet);
      if(stopped||attempt!==epoch||document.hidden||here!==location.href)return;
      if(reply?.stop)return stop();
      if(reply?.ok){last=state;retry=0;}
      else if(retry<3)schedule([350,800,1600][retry++]);
    }catch{
      if(pending)settle({error:"cannot-read"});
      else if(!document.hidden&&!stopped&&here===location.href)try{
        await chrome.runtime.sendMessage({action:"mirror-missing",reason:"cannot-read"});
      }catch{return stop();}
      if(retry<2)schedule(++retry*850);
    }finally{busy=false;}
  }
  globalThis.webagyChatReader={rev:6,stop};
  chrome.runtime.onMessage.addListener(trigger);
  window.addEventListener("pagehide",stop,{once:true});
  document.addEventListener("visibilitychange",visibility);
  visibility();
})();
