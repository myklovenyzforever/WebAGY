import "./quota-core.js";
import "./quota-dom.js";
// popupHTML is supplied by verify_quota_dom from the packaged extension page.
const wait=ms=>new Promise(r=>setTimeout(r,ms)),checks=[];
let syntheticFrames=[];
const done=extra=>window.chrome.webview.postMessage({method:"finished",id:1,args:{checks,syntheticFrames,...extra}});
function check(v,k){if(!v)throw Error(k);checks.push(k);}
const byId=id=>document.getElementById(id);
const URL_OK="https://gemini.google.com/usage",URL_OTHER="https://gemini.google.com/app/synthetic";
const at=+new Date(2026,11,30,22,50);
const html=body=>{document.body.innerHTML=body;};
const first='<section><div><h2>Current usage</h2><span id="value">18%</span><span>used</span></div>'+
  '<div>Resets at 11:35 PM</div></section>';
const second='<section><h2>Weekly limit</h2><span>24% used</span><p>Resets Jan 2 at 3:20 PM</p></section>';
const layout=(one=first,two=second)=>'<main><h1>Usage limits</h1>'+one+two+'</main>';
const pair=(body)=>{html(body);return readWebAGYCards(document,at);};
const exact=p=>p?.[0].used===1800&&p[1].used===2400;
async function run(){
  const en=pair(layout());
  check(exact(en),"English label, percent and direction split into child nodes");
  check(en[0].reset===+new Date(2026,11,30,23,35)&&en[1].reset===+new Date(2027,0,2,15,20),"Separate rows plus cross-year reset");
  const cn=pair('<div role="main"><section><div>每周限额</div><p>剩余 76%</p><p>1月2日 下午3:20重置</p></section>'+
    '<section><span>当前用量</span><p>已用 １８％</p><p>23:35 重置</p></section></div>');
  check(exact(cn)&&cn[1].reset===en[1].reset,"Chinese reversed cards and remaining percentage");
  check(exact(pair(layout().replaceAll("main","usage-page"))),"Scoped page without main");
  check(exact(pair(layout().replaceAll("main","div"))),"Unique usage heading fallback");
  check(exact(pair(layout('<section><h3>Current usage</h3><div role="progressbar" aria-valuetext="18% used">18%</div></section>'))),"Explicit accessible progress direction");
  check(exact(pair(layout('<section><span>Current usage 18% used</span></section>'))),"One-line card");
  check(!pair(layout(first.replace("used",""))),"Bare percentage alone is ambiguous");
  check(!pair(layout(first.replace("18%","18% 20%"))),"Reject ambiguous pair");
  check(!pair(layout(first+first)),"Reject duplicate visible headings");
  check(!pair(layout(first.replace("18%","110%"))),"Reject impossible number");
  check(!pair(layout("",second)),"Reject incomplete pair");
  check(!pair(layout(first.replace("18%","AI credits 18%"))),"Never substitute credits");
  check(!pair(layout(first.replace("18%","<b hidden>18%</b>"))),"Ignore hidden amount");
  check(!pair(layout(first.replace("18%","<span aria-hidden='true'>18%</span>"))),"Ignore accessibility-hidden amount");
  check(!pair(layout("<model-response>"+first+"</model-response>")),"Ignore conversation subtrees");
  check(!pair(layout('<aside>'+first+'</aside>')),"Ignore sidebar");
  check(!pair(layout('<form>'+first+'</form>')),"Ignore input and form");
  check(exact(pair(layout('<nav>'+first+'</nav><div hidden>'+second+'</div>'+first))),"Unrelated hidden controls do not affect cards");
  const unknown=pair(layout(first.replace("11:35 PM","11:35 PM UTC"),second.replace("Jan 2","")));
  check(exact(unknown)&&unknown.every(w=>w.reset===null),"Preserve percentage without guessing unknown reset");
  const iso=new Date(at+120000).toISOString();
  const time=pair(layout(first.replace("Resets at 11:35 PM",'<time datetime="'+iso+'">Resets soon</time>')));
  check(time[0].reset===at+120000,"Explicit time element");
  globalThis.fixtureURL=URL_OTHER;
  const sent=[],listeners=new Set();
  let permitted=true,readCount=0,hidden=false;
  Object.defineProperty(document,"hidden",{configurable:true,get:()=>hidden});
  const original=globalThis.readWebAGYCards;
  globalThis.readWebAGYCards=(...args)=>{readCount++;return original(...args);};
  const runtime={id:"test",sendMessage:async msg=>{
    if(msg.action==="check-usage")return {allowed:permitted};
    sent.push(msg);return {ok:true};
  },onMessage:{addListener:f=>listeners.add(f),removeListener:f=>listeners.delete(f)}};
  globalThis.fixtureChrome={runtime};
  await import("./usage-reader.mjs?case=chat");
  check(!globalThis.webagyUsageReader&&!readCount&&!sent.length,"Reader refuses chat path before inspecting any DOM");
  globalThis.fixtureURL=URL_OK;
  html(layout(first,""));
  await import("./usage-reader.mjs?case=visible");
  await wait(520);check(!sent.length,"No publication during partial rendering");
  document.querySelector("main").insertAdjacentHTML("beforeend",second);
  await wait(1450);
  check(sent.length===1&&exact(sent[0]?.windows),"Single publication once both cards stabilize");
  check(Object.keys(sent[0]).length===2&&sent[0].windows.every(x=>Object.keys(x).sort().join()==="reset,used"),
    "Only normalized numeric fields");
  await import("./usage-reader.mjs?case=same");
  document.querySelector("main").insertAdjacentHTML("beforeend","<aside>synthetic</aside>");
  await wait(610);
  check(listeners.size===1&&sent.length===1,"Repeated injection and non-card mutations deduplicated");
  hidden=true;document.dispatchEvent(new Event("visibilitychange"));
  const before=readCount;
  byId("value").textContent="35%";
  await wait(520);check(sent.length===1&&readCount===before,"Hidden page suspends all DOM reads");
  hidden=false;document.dispatchEvent(new Event("visibilitychange"));
  await wait(1250);
  check(sent.length===2&&sent[1].windows[0].used===3500,"Visible page resumes changed card");
  const finalCount=readCount;
  globalThis.fixtureURL=URL_OTHER;
  html(layout());await wait(460);
  check(!globalThis.webagyUsageReader&&readCount===finalCount,"SPA departure tears the reader down before inspecting new content");
  globalThis.fixtureURL=URL_OK;permitted=false;
  await import("./usage-reader.mjs?case=revoked");
  await wait(510);
  check(!globalThis.webagyUsageReader&&readCount===finalCount,"Revoked permission before reading");
  permitted=true;
  await import("./usage-reader.mjs?case=halt");
  for(const fn of listeners)fn("stop-usage",{id:"test"});
  check(!globalThis.webagyUsageReader&&!listeners.size,"Explicit stop detaches listeners");
  await import("./usage-reader.mjs?case=closed");
  await wait(850);
  check(sent.length===3&&exact(sent[2]?.windows),"Reopened usage page supplies a fresh pair");
  window.dispatchEvent(new Event("pagehide"));
  const afterClose=readCount;
  byId("value").textContent="61%";
  await wait(620);
  check(!globalThis.webagyUsageReader&&!listeners.size&&readCount===afterClose&&sent.length===3,
    "Closing usage page stops observations and sends no new reading");
  const {pinFixture}=await import("./pin-fixture.mjs");
  syntheticFrames=await pinFixture({check,wait,html,layout,first,second,URL_OK,URL_OTHER,byId,
    readCount:()=>readCount,hide:value=>{hidden=value;document.dispatchEvent(new Event("visibilitychange"));}});
  const {chatFixture}=await import("./chat-fixture.mjs");
  await chatFixture({check,wait,html,hide:value=>{hidden=value;document.dispatchEvent(new Event("visibilitychange"));}});
  html(popupHTML);
  const flags={},commands=[],requested=[],pinMemory={};
  let granted=false,deny=true,onUsage=true;
  globalThis.popupChrome={
    commands:{getAll:async()=>[{name:"refresh-usage",shortcut:"Ctrl+Shift+Y"}]},
    runtime:{sendMessage:async msg=>{
      if(msg==="mirror-status")return {ok:flags.confirmed?{status:"verified",seq:9,count:2,calls:8,turns:2,at:Date.now()}:{status:"unconfirmed"}};
      commands.push(msg);
      if(msg==="mirror-refresh"){flags.chatSeq=9;flags.confirmed=true;}
      if(msg==="usage-on"){flags.usageEnabled=true;flags.usageStatus="waiting";}
      if(msg==="mirror-on"){flags.chatEnabled=true;flags.chatState="mirrored";}
      if(msg==="auto-on"||msg==="auto-off")flags.chatAuto=msg==="auto-on";
      if(msg==="tasks-on"||msg==="tasks-off")flags.chatTasks=msg==="tasks-on";
      if(msg==="questions-on"||msg==="questions-off")flags.chatQuestions=msg==="questions-on";
      if(msg==="remember-on")flags.restorePin=true;
      if(msg==="pin-on:4"){flags.usageSlot=-1;flags.usageStatus="synced";pinMemory.usagePin={tabId:4,changes:2,when:Date.now()};}
      if(msg==="pin-off")delete pinMemory.usagePin;
      if(msg==="refresh-usage"){
        pinMemory.usageFeedback={code:"sampled",at:Date.now()};
        pinMemory.usagePin??={tabId:5,changes:0};
      }
      if(msg==="revoke"){flags.usageEnabled=false;granted=false;}
      return {ok:true};
    }},
    permissions:{request:async x=>{requested.push(x);granted=!deny;return granted;},contains:async()=>granted,onRemoved:{addListener(){}}},
    tabs:{query:async()=>onUsage?[{id:4,pinned:true,active:true,status:"complete",url:URL_OK}]:[],get:async()=>({pinned:true,active:false})},
    storage:{local:{get:async()=>flags},session:{get:async()=>pinMemory},onChanged:{addListener(){}}}
  };
  await import("./popup.mjs");
  await wait(50);
  check(byId("usage").getAttribute("aria-checked")==="false"&&!requested.length,"No permission prompt on startup");
  byId("usage").click();await wait(70);
  check(commands.length===0&&!byId("error").hidden,"Denied permission keeps switch off");
  deny=false;byId("usage").click();await wait(70);
  check(commands.join()==="usage-on"&&requested[1].permissions[0]==="scripting"&&byId("toggle").getAttribute("aria-checked")==="false","Popup usage consent independent from follow");
  check(!byId("pin-panel").hidden&&!byId("pin").disabled&&byId("pin").getAttribute("aria-checked")==="false","Pinned mode requires a separate user action");
  byId("pin").click();await wait(85);
  check(commands.at(-1)==="pin-on:4"&&byId("pin-state").textContent.includes("后台变化 2 次")&&requested.length===2,
    "Popup shows genuine background percentage counter without new permissions");
  check(byId("shortcut").textContent==="Ctrl+Shift+Y"&&!byId("quick").disabled,"Assigned Chrome shortcut shown in popup");
  byId("quick").click();await wait(75);
  check(commands.at(-1)==="refresh-usage"&&byId("quick-note").textContent.includes("读取固定页")&&requested.length===2,
    "Quick refresh needs no additional permissions");
  byId("remember").click();await wait(70);
  check(commands.at(-1)==="remember-on"&&byId("remember").checked,"Retention requires explicit opt-in");
  byId("mirror").click();await wait(90);
  check(commands.at(-1)==="mirror-on"&&flags.chatEnabled&&byId("toggle").getAttribute("aria-checked")==="false","Mirror permission independent of pairing");
  check(byId("mirror-status").textContent.includes("尚未接收"),"A cached popup result never substitutes for a native mirror acknowledgement");
  check(!byId("questions-row").hidden&&!byId("questions").checked&&!byId("questions").disabled,"Popup question preview defaults off and is actionable after mirror activation");
  const beforeQuestions=requested.length;
  check(!byId("tasks-row").hidden&&!byId("tasks").checked&&!byId("tasks").disabled,"Task path switch defaults off");
  byId("tasks").click();await wait(90);
  check(byId("tasks").checked&&commands.at(-1)==="tasks-on"&&requested.length===beforeQuestions&&!byId("questions").checked,"Task-only switch needs no further origin or prompt preview");
  byId("tasks").click();await wait(90);
  check(!byId("tasks").checked&&commands.at(-1)==="tasks-off"&&flags.chatEnabled,"Turning off paths keeps the mirror");
  byId("questions").click();await wait(90);
  check(byId("questions").checked&&commands.at(-1)==="questions-on"&&requested.length===beforeQuestions,"Popup opt-in needs no additional origin");
  check(byId("auto").checked&&!byId("auto-row").hidden&&document.body.offsetHeight<=600,
    "Natural matching is visible with preview and fits the Chrome popup");
  byId("auto").click();await wait(80);
  check(!byId("auto").checked&&commands.at(-1)==="auto-off"&&flags.chatQuestions,"Natural matching can stop independently");
  byId("auto").click();await wait(80);
  check(byId("auto").checked&&commands.at(-1)==="auto-on"&&requested.length===beforeQuestions,"Natural matching requests no extra permissions");
  byId("questions").click();await wait(90);
  check(!byId("questions").checked&&commands.at(-1)==="questions-off"&&flags.chatEnabled,"Turning off questions preserves the mirror");
  byId("mirror-retry").click();await wait(90);
  check(byId("mirror-status").textContent.includes("2 轮 / 8 次")&&byId("mirror-status").dataset.level==="ok","Popup shows verified response groups and operation count");
  check(document.body.offsetHeight<=600,"Popup fits Chrome height at default scale");
  window.chrome.webview.postMessage({method:"smokeSize",id:60,args:{width:390,height:620}});
  await wait(470);
  window.chrome.webview.postMessage({method:"capture",id:61,args:{name:"46-pinned-popup"}});
  await wait(700);
  onUsage=false;byId("pin").click();await wait(80);
  check(commands.at(-1)==="pin-off"&&byId("usage").getAttribute("aria-checked")==="true"&&byId("pin").getAttribute("aria-checked")==="false",
    "Disable background without disabling foreground usage");
  check(!byId("pin").disabled,"Background switch is clickable without an active usage tab");
  byId("pin").click();await wait(90);
  check(commands.at(-1)==="refresh-usage"&&byId("pin").getAttribute("aria-checked")==="true"&&requested.length===3,
    "Background switch can create and bind a page from a different tab");
  byId("pin").click();await wait(80);
  check(commands.at(-1)==="pin-off"&&!byId("pin").disabled,"Stopping from a different tab leaves the switch usable");
  byId("revoke").click();await wait(70);
  check(commands.at(-1)==="revoke"&&byId("usage").getAttribute("aria-checked")==="false","Popup revoke clears switch");
}
run().then(()=>done({ok:true}),e=>done({ok:false,error:String(e),stack:String(e.stack)}));
