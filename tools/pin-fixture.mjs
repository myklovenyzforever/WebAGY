// Real extension scripts, a synthetic usage surface and simulated Chrome events.
// This module is copied only to a network-denied disposable test WebView.
export async function pinFixture({check,wait,html,layout,first,second,URL_OK,URL_OTHER,byId,readCount,hide}){
  const listeners=new Set(),handlers={},frames=[],memory={},store={usageEnabled:true};
  const event=name=>({addListener(fn){handlers[name]=fn;}});
  const area=data=>({get:async()=>structuredClone(data),set:async x=>Object.assign(data,structuredClone(x)),
    remove:async k=>{delete data[k];},setAccessLevel:async()=>{}});
  const id="fixture";
  let doc="synthetic-document",quick=false,created=0,reloaded=0;
  const base="chrome-extension://"+id+"/";
  const tab={active:true,incognito:false,id:8,pinned:true,url:URL_OK,status:"complete"};
  const sender=()=>({id,url:tab.url,tab:{...tab},origin:"https://gemini.google.com",frameId:0,documentLifecycle:"active",documentId:doc});
  const popup={id,url:base+"popup.html"};
  const request=(msg,from=popup)=>new Promise(resolve=>{if(handlers.message(msg,from,resolve)!==true)resolve(false);});
  const controls=(msg,opts)=>{
    let reply;
    if(!opts?.documentId||opts.documentId===doc)for(const f of listeners)f(msg,{id},r=>reply=r);
    return reply;
  };
  let allowed=true;
  globalThis.fixtureChrome={runtime:{id,onMessage:{addListener:f=>listeners.add(f),removeListener:f=>listeners.delete(f)},
    sendMessage:msg=>request(msg,sender())}};
  globalThis.workerChrome={
    storage:{local:area(store),session:area(memory)},action:{setBadgeText:async()=>{}},
    permissions:{contains:async()=>allowed,onRemoved:event("removed")},
    runtime:{id,getURL:path=>base+path,onMessage:event("message"),onStartup:event("startup"),onInstalled:event("installed"),
      sendNativeMessage:async (name,msg)=>{
        check(name==="local.webagy.companion"&&msg.type==="quota"&&msg.event==="sample",
          "Only a normalized quota sample goes to the host #"+(frames.length+1));
        frames.push(structuredClone(msg));return {status:"synced"};
      }},
    commands:{onCommand:event("command")},
    tabs:{query:async q=>(quick?q.pinned&&tab.pinned&&tab.url===URL_OK:tab.active)?[{...tab}]:[],get:async()=>({...tab}),
      create:async opts=>{
        check(opts.url===URL_OK&&opts.windowId===5&&opts.active===false&&opts.pinned===true,
          "Chrome action creates only a pinned inactive official usage tab");
        created++;
        Object.assign(tab,{id:11,active:false,pinned:true,url:URL_OK,status:"loading"});
        return {...tab};
      },
      reload:async(id,opts)=>{
        check(id===11&&opts.bypassCache===false,"Refresh reuses the same tab without activating it");
        reloaded++;
        tab.status="loading";
      },
      onUpdated:event("update"),onActivated:event("activated"),onRemoved:event("closed"),onReplaced:event("replaced"),
      sendMessage:async(t,msg,opts)=>t===tab.id&&controls(msg,opts)},
    scripting:{executeScript:async()=>{
      if(quick)await import("./usage-reader.mjs?case="+doc);
      return [{frameId:0,documentId:doc}];
    }},
    windows:{onFocusChanged:event("focus"),getLastFocused:async()=>({type:"normal",focused:false,incognito:false,id:5})},
    contextMenus:{onClicked:event("click")}
  };
  await import("./background.mjs");
  const deadline=i=>new Date(Date.now()+i*3600000).toISOString();
  globalThis.fixtureURL=URL_OK;
  hide(false);
  html(layout(first.replace("Resets at 11:35 PM",'<time datetime="'+deadline(3)+'">Resets soon</time>'),
    second.replace("Resets Jan 2 at 3:20 PM",'<time datetime="'+deadline(88)+'">Resets soon</time>')));
  await import("./usage-reader.mjs?case=pinned");
  await wait(950);
  check(frames.length===1&&frames[0].windows.every(w=>w.reset>Date.now()),"Visible baseline has two future reset times");
  check(!memory.usagePin&&!(await request("pin-on:9")).ok,"No implicit permission from pinning or wrong popup target");
  check((await request("pin-on:8")).ok&&memory.usagePin.documentId===doc,"Opt into the confirmed active pinned document");
  tab.active=false;hide(true);
  const count=readCount();
  await wait(850);
  check(readCount()===count&&frames.length===1,"No background timer reads a static page");
  document.body.insertAdjacentHTML("beforeend","<aside>unrelated</aside>");
  await wait(520);
  check(readCount()===count,"An unrelated hidden sidebar does not trigger a rescan");
  document.querySelector("time").textContent="One second later";
  await wait(770);
  check(frames.length===1&&memory.usagePin.changes===0,"Countdown changes never refresh a stale percentage");
  byId("value").textContent="35%";
  document.querySelector("main section:nth-of-type(2) span").textContent="26% used";
  await wait(1150);
  check(frames.length===2&&frames[1].windows[0].used===3500&&frames[1].windows[1].used===2600,
    "Pinned hidden page delivers both changed cards before reactivation");
  check(memory.usagePin.changes===1&&memory.usagePin.when>0&&!memory.usagePin.visibleWhen,
    "Hidden change counted separately from foreground");
  document.dispatchEvent(new Event("freeze"));tab.frozen=true;
  const frozenCount=readCount();
  byId("value").textContent="36%";await wait(950);
  check(frozenCount===readCount()&&frames.length===2,"Freeze stops all observations");
  tab.frozen=false;document.dispatchEvent(new Event("resume"));
  await wait(550);
  check(frames.length===2&&readCount()===frozenCount,"Resume while hidden does not poll the site");
  document.querySelector("main section:nth-of-type(2) span").textContent="27% used";
  await wait(1150);
  check(frames.length===3&&memory.usagePin.changes===2&&frames[2].windows[0].used===3600,
    "Resume observes the next real hidden mutation");
  byId("value").textContent="37%";
  await wait(400);
  tab.active=true;hide(false);
  await wait(1680);
  check(frames.length===4&&memory.usagePin.changes===2&&memory.usagePin.visibleWhen>0&&frames[3].windows[0].used===3700,
    "Returning during debounce attributes the next sample to foreground");
  tab.active=false;hide(true);
  document.querySelector("time").dateTime=deadline(4);
  await wait(2400);
  check(frames.length===5&&memory.usagePin.changes===2&&memory.usagePin.clockWhen>0&&
    frames[4].windows[0].reset>frames[3].windows[0].reset,"A confirmed absolute reset update does not count as a percentage change");
  byId("value").textContent="42%";await wait(420);
  tab.pinned=false;handlers.update(8,{pinned:false},{...tab});
  await wait(700);
  const ended=readCount();
  byId("value").textContent="41%";await wait(700);
  check(!memory.usagePin&&frames.length===5&&ended===readCount(),"Unpin interrupts a pending stable read and detaches hidden observer");
  check(!JSON.stringify(frames).includes("synthetic-document")&&!JSON.stringify(frames).includes("https:")&&
    frames.every((f,i)=>f.seq===i+1&&Object.keys(f).sort().join()==="at,event,profile,seq,slot,type,windows"),
    "Binding IDs, counters, titles, URLs and document text never cross the bridge");
  tab.url=URL_OTHER;globalThis.fixtureURL=URL_OTHER;
  window.dispatchEvent(new Event("pagehide"));
  check(!listeners.size&&!globalThis.webagyUsageReader,"Pinned reader fully detaches on departure");
  quick=true;
  handlers.command("refresh-usage");await wait(100);
  check(created===1&&memory.usageNavigation?.tabId===11&&!memory.usagePin,"Explicit shortcut prepares a single new background page");
  const load=async key=>{
    doc=key;globalThis.fixtureURL=URL_OK;
    handlers.update(11,{status:"loading"},{...tab});
    tab.status="complete";
    handlers.update(11,{status:"complete"},{...tab});
  };
  html(layout(first,""));
  await load("hotkey-first");await wait(510);
  check(frames.length===5&&memory.usagePin?.requested>0,"Partial render in the new background document sends nothing");
  document.querySelector("main").insertAdjacentHTML("beforeend",second);
  await wait(2090);
  check(frames.length===6&&frames[5].windows[0].used===1800&&memory.usageFeedback.code==="sampled"&&
    !memory.usagePin.requested&&!tab.active,"Shortcut reads two stable cards while the chat remains in front");
  const afterRead=readCount();
  await wait(750);
  check(readCount()===afterRead,"Fresh background document has no periodic read loop");
  memory.usageGestureAt=Date.now()-16000;
  check((await request("refresh-usage")).ok&&created===1&&reloaded===1,"Popup uses the same action and reuses a pinned tab");
  window.dispatchEvent(new Event("pagehide"));
  await load("hotkey-reload");await wait(1000);
  check(frames.length===7&&frames[6].windows[0].used===1800&&frames[6].at>frames[5].at&&memory.usagePin.changes===0,
    "Same percentage on a newly loaded document records a read without a false balance change");
  byId("value").textContent="42%";await wait(2460);
  check(frames.length===8&&frames[7].windows[0].used===4200&&memory.usagePin.changes===1&&reloaded===1,
    "Background change observation resumes automatically after the shortcut");
  await request("pin-off");
  window.dispatchEvent(new Event("pagehide"));
  check(!memory.usagePin&&!memory.usageNavigation&&!listeners.size,"Stopping quick sync clears the document grant");
  return frames;
}
