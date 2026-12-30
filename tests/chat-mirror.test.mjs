import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
const origin="https://gemini.google.com",key="fake_id_123456789",other="fake_id_0987654";
const id="fixture",extension="chrome-extension://fixture/",popup={id,url:extension+"popup.html"};
const event={},listen=k=>({addListener:fn=>{event[k]=fn;}});
let state,tab,frames,injects,permitted,revoked;
function reset(){
  tab={id:3,windowId:2,url:origin+"/app/"+key,active:true,status:"complete",incognito:false,title:"SECRET_TITLE"};
  frames=[];injects=[];state={usageEnabled:true,usageSlot:-1};permitted=true;revoked=[];
}
reset();
const source=()=>({id,tab:{...tab},url:tab.url,origin,frameId:0,documentId:"d1",documentLifecycle:"active"});
const msg=()=>({action:"mirror",items:[[key,"测试 A"],[other,"测试 B"]],active:key,slot:"default",receipts:["entry_"+"a".repeat(24)]});
globalThis.chrome={
  storage:{local:{get:async()=>structuredClone(state),set:async x=>Object.assign(state,x),setAccessLevel:async()=>{}},
    session:{get:async()=>({}),set:async()=>{},remove:async()=>{}}},
  permissions:{contains:async()=>permitted,onRemoved:listen("removed"),remove:async p=>revoked.push(p)},
  contextMenus:{onClicked:listen("menu"),removeAll:async()=>{},create:()=>{}},
  action:{setBadgeText:async()=>{}},
  runtime:{id,getURL:path=>extension+path,onStartup:listen("startup"),onInstalled:listen("installed"),onMessage:listen("message"),
    sendNativeMessage:async(name,frame)=>{assert.equal(name,"local.webagy.companion");frames.push(frame);return {status:frame.type==="sidebar"?"mirrored":"synced"};}},
  tabs:{get:async()=>({...tab}),query:async()=>[{...tab}],sendMessage:async()=>{},
    onUpdated:listen("updated"),onActivated:listen("activated"),onRemoved:listen("closed"),onReplaced:listen("replaced")},
  windows:{onFocusChanged:listen("focus"),getLastFocused:async()=>({id:2,focused:false})},
  scripting:{executeScript:async x=>{injects.push(x);return [{frameId:0,documentId:"d1"}];}}
};
await import("../companion/background.mjs");
const worker=await import("../companion/chat-worker.mjs");
const send=(x,from=popup)=>new Promise(resolve=>{if(event.message(x,from,resolve)!==true)resolve(false);});
test("Metadata sync is opt-in, only on ordinary saved routes, and never passes a raw URL, account or tab title",async()=>{
  reset();await event.startup();assert.equal(injects.length,0);
  assert.ok((await send(msg(),source())).stop);
  assert.ok((await send("mirror-on")).ok);
  assert.deepEqual(injects,[{target:{tabId:3,frameIds:[0]},world:"ISOLATED",files:["chat-dom.js","chat-reader.js"]}]);
  assert.ok((await send(msg(),source())).ok);
  const f=frames.at(-1);
  assert.deepEqual(Object.keys(f).sort(),["active","at","items","profile","receipts","seq","type"]);
  assert.equal(f.active,await worker.routeFor("default",key));
  assert.equal(f.items[1][1],"测试 B");
  assert.doesNotMatch(JSON.stringify([state,frames]),/SECRET_TITLE|gemini\.google|fake_id_/);
  assert.doesNotMatch(JSON.stringify(state),/测试 A|entry_/);
  assert.ok((await send("mirror-off")).ok);assert.equal(state.chatEnabled,false);
  assert.ok((await send(msg(),source())).stop);assert.equal(frames.length,1);
});
test("Reject cross-frame, cross-URL, old document, incognito and wrong-slot data",async()=>{
  reset();await send("mirror-on");
  for(const change of [{id:"other"},{documentId:"old"},{frameId:1},{origin:"null"},{documentLifecycle:"cached"},
    {url:origin+"/app/"+other},{tab:{...tab,incognito:true}},{tab:{...tab,frozen:true}},{tab:{...tab,active:false}}]){
    assert.ok(!(await send(msg(),{...source(),...change}))?.ok);
  }
  for(const change of [{items:[[other,"test"]]},{active:other},{slot:"1"},{items:[[key,""]]},
    {items:[[key,"A"],[key,"B"]]},{receipts:["arbitrary"]},{content:"private"}]){
    assert.ok((await send({...msg(),...change},source())).stop);
  }
  state.usageSlot=3;
  assert.ok((await send(msg(),source())).stop);assert.equal(state.chatState,"other-profile");
  assert.equal(frames.length,0);
});
test("Only the current tab may replace the list; closed sidebar never triggers deletion",async()=>{
  reset();await send("mirror-on");
  const stale=source();
  assert.ok((await send({action:"mirror-missing"},source())).ok);
  assert.equal(state.chatState,"missing");assert.equal(frames.length,0);
  tab.url=origin+"/app";
  assert.ok(!(await send(msg(),stale))?.ok);assert.equal(frames.length,0);
  assert.ok((await send({...msg(),active:"",items:[],receipts:[]},source())).ok);
  assert.deepEqual(frames[0].items,[]);
  assert.equal(await send("mirror-on",source()),false);
});
test("Local routing follows a stable ID across title changes and separates same-title pages and slots",async()=>{
  reset();await send("mirror-on");
  const s=msg();
  await send(s,source());s.items[0][1]="更名";await send(s,source());
  assert.equal(frames[0].active,frames[1].active);assert.equal(frames[1].seq,2);
  assert.equal(frames[1].items[0][1],"更名");
  assert.notEqual(frames[1].items[0][0],frames[1].items[1][0]);
  assert.notEqual(await worker.routeFor("1",key),await worker.routeFor("2",key));
  for(const bad of [origin+"/usage",origin+"/app/..//"+key,origin+"/app/"+key+"?authuser=2",
    origin+".example/app/"+key,"http://gemini.google.com/app/"+key])assert.equal(worker.locationOf(bad),null);
});
test("Disabling quota preserves the independent sidebar grant; removing site permission stops both",async()=>{
  reset();await send("mirror-on");
  await send("usage-off");assert.ok(!revoked.length&&state.chatEnabled);
  permitted=false;
  await event.removed({origins:[origin+"/*"]});
  assert.equal(state.chatEnabled,false);
  const before=frames.length;await send(msg(),source());assert.equal(frames.length,before);
});
test("No outgoing requests, page control, clipboard or arbitrary text snapshot channel",async()=>{
  for(const file of ["chat-dom.js","chat-reader.js","chat-worker.mjs"]){
    const src=await readFile(new URL("../companion/"+file,import.meta.url),"utf8");
    assert.doesNotMatch(src,/\.click\(|\.focus\(|\.innerHTML|\.innerText|document\.cookie|document\.body|\.outerHTML|(?<!next\(\))\.value\b|ariaValueText|navigator\.clipboard|fetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|chrome\.(cookies|history|debugger|webRequest)|tabs\.(create|move|update|reload|remove)|setInterval/);
  }
});


test("Only bounded index lists and exact WebAGY receipts pass to the native host; no cached success without a live read",async()=>{
  reset();await send("mirror-on");
  const frame={...msg(),receipts:["wa_"+"1".repeat(20),"entry_"+"Z".repeat(24)],turns:[[0],[1]],partial:false};
  assert.equal((await send("mirror-status")).ok.status,"unconfirmed");
  for(const bad of [{turns:[[0],[2]]},{turns:[[0,0],[1]]},{turns:[[1]]},{turns:[[true],[0]]},
        {turns:[["hidden"]]},{partial:1},{receipts:["wa_"+"1".repeat(19),frame.receipts[1]]}]){
    assert.ok((await send({...frame,...bad},source())).stop);
  }
  assert.ok((await send(frame,source())).ok);
  assert.deepEqual(frames[0].turns,frame.turns);
  assert.ok(!(await send("mirror-status",source())));
  await send("mirror-status");
  assert.deepEqual(Object.keys(frames.at(-1)).sort(),["profile","type"]);
  assert.equal(frames.at(-1).type,"mirror-status");
  assert.equal(frames.at(-1).profile,frames[0].profile);
});


test("The prompt preview has a separate opt-in and never goes into extension storage",async()=>{
  reset();
  assert.equal((await send("questions-on")).ok,false);
  assert.ok((await send("mirror-on")).ok);
  const frame={...msg(),turns:[[0]],partial:false,questions:["只校验合成数据的单位"]};
  assert.ok((await send(frame,source())).stop);
  assert.equal(frames.length,0);
  assert.equal(await send("questions-on",source()),false);
  assert.ok((await send("questions-on")).ok);
  assert.ok((await send(frame,source())).ok);
  assert.deepEqual(frames.at(-1).questions,frame.questions);
  assert.doesNotMatch(JSON.stringify(state),/只校验合成数据的单位|entry_|测试 A/);
  for(const questions of [[],["A","B"],[1],["a".repeat(1601)],["\u202e"],[{}],null]){
    assert.ok((await send({...frame,questions},source())).stop);
  }
  assert.ok((await send("questions-off")).ok);
  assert.ok((await send(frame,source())).stop);
  assert.equal(frames.length,1);
  assert.ok((await send(msg(),source())).ok);
  assert.equal("questions" in frames.at(-1),false);
  await send("questions-on");
  await send("mirror-off");
  assert.equal(state.chatQuestions,false);
  assert.ok((await send(frame,source())).stop);
});
test("Revoke or navigation invalidates prompt forwarding, including delayed tabs",async()=>{
  reset();await send("mirror-on");await send("questions-on");
  const frame={...msg(),turns:[[0]],partial:false,questions:["isolated question"]};
  const prev=source();tab.url=origin+"/app/"+other;
  assert.ok(!(await send(frame,prev)).ok);
  tab.url=prev.url;
  permitted=false;
  await worker.removeChat({origins:["https://gemini.google.com/*"]});
  assert.equal(state.chatQuestions,false);
  assert.ok((await send(frame,source())).stop);
  assert.equal(frames.length,0);
});


test("Sent task paths require their own local switch; stale frames and chat-forged options fail closed",async()=>{
  reset();assert.equal((await send("tasks-on")).ok,false);
  await send("mirror-on");
  const val="wgt_"+"e".repeat(20),m={...msg(),receipts:[val],turns:[[0]],partial:false};
  assert.ok((await send(m,source())).stop);
  assert.equal(await send("tasks-on",source()),false);
  assert.ok((await send("tasks-on")).ok);
  assert.equal(state.chatTasks,true);
  assert.ok((await send(m,source())).ok);
  assert.deepEqual(frames.at(-1).receipts,[val]);
  assert.ok(!JSON.stringify(state).includes(val));
  assert.ok((await send({...m,questions:["not opted in"]},source())).stop);
  assert.ok((await send({...m,receipts:[val+"0"]},source())).stop);
  assert.ok((await send({...msg(),receipts:[val]},source())).stop);
  await send("tasks-off");
  assert.ok((await send(m,source())).stop);
  await send("tasks-on");await send("mirror-off");
  assert.equal(state.chatTasks,false);
});

const settle=async predicate=>{for(let i=0;i<40&&!predicate();i++)await new Promise(r=>setTimeout(r,5));assert.ok(predicate());};
test("Worker pulls a stable packet from the injected top document even when a popup owns focus",async()=>{
  reset();
  const {query,sendMessage}=chrome.tabs,{getLastFocused}=chrome.windows;
  try{
    chrome.windows.getLastFocused=async()=>({id:2,type:"normal",incognito:false,focused:false});
    chrome.tabs.query=async opts=>opts.windowId===2?[{...tab}]:[];
    let options=null;
    chrome.tabs.sendMessage=async (tabId,request,opts)=>{
      options=opts;assert.equal(tabId,3);assert.equal(request.action,"sidebar-read");
      assert.equal(request.active,key);assert.equal(request.questions,false);assert.equal(request.tasks,false);
      return {packet:{...msg(),turns:[[0]],partial:false}};
    };
    await send("mirror-on");
    await settle(()=>state.chatState==="mirrored");
    assert.deepEqual(options,{documentId:"d1"});
    assert.equal(frames.length,1);
    assert.equal(frames[0].active,await worker.routeFor("default",key));
    assert.doesNotMatch(JSON.stringify(state),/entry_|fake_id|测试 A/);
  }finally{chrome.tabs.query=query;chrome.tabs.sendMessage=sendMessage;chrome.windows.getLastFocused=getLastFocused;}
});
test("Changing the saved conversation during the direct read drops its old response and exits checking",async()=>{
  reset();
  const original=chrome.tabs.sendMessage;
  try{
    let resolve;
    chrome.tabs.sendMessage=async()=>new Promise(r=>{resolve=r;});
    await send("mirror-on");await settle(()=>!!resolve);
    tab.url=origin+"/app/"+other;
    resolve({packet:msg()});
    await settle(()=>state.chatState==="switching");
    assert.equal(frames.length,0);
    chrome.tabs.sendMessage=async()=>({error:"unstable"});
    await send("mirror-refresh");await settle(()=>state.chatState==="unstable");assert.ok(state.chatStateAt>0);
    assert.equal(frames.length,0);
  }finally{chrome.tabs.sendMessage=original;}
});
test("Only task IDs with separate consent may use the non-pruning, no-navigation channel",async()=>{
  reset();await send("mirror-on");
  const p={...msg(),items:null,partial:true,turns:[[0]],receipts:["wgt_"+"a".repeat(20)]};
  assert.ok((await send(p,source())).stop);await send("tasks-on");
  for(const patch of [{partial:false},{receipts:msg().receipts},{receipts:[],turns:[]},{active:other}]){
    assert.ok((await send({...p,...patch},source())).stop);
  }
  assert.equal(frames.length,0);
  assert.ok((await send(p,source())).ok);
  assert.equal(frames.at(-1).items,null);
  assert.equal(state.chatState,"task-only");
});
test("A verified SPA document may request a fresh pull but its stale caller cannot inject any data",async()=>{
  reset();await send("mirror-on");
  const original=chrome.tabs.sendMessage;
  try{
    chrome.tabs.sendMessage=async()=>({packet:{...msg(),receipts:[],turns:[],partial:false}});
    const stale={...source(),url:origin+"/app"};
    assert.ok(!(await send(msg(),stale)).ok);
    await settle(()=>frames.length===1);
    assert.equal(frames.at(-1).receipts.length,0);
    assert.equal(state.chatState,"mirrored");
  }finally{chrome.tabs.sendMessage=original;}
});

const livePacket=()=>{
  const t=Date.now();
  return {...msg(),receipts:[],turns:[],partial:false,observation:{
    nonce:"2".repeat(32),start:t-1000,edge:t,end:true,text:"@WebAGY 请查看 heatmap.py",anchor:-1}};
};
test("A new WebAGY prompt uses no manual identity, stores no local text in Chrome and can be disabled",async()=>{
  reset();await send("mirror-on");
  const q=livePacket();
  assert.ok((await send(q,source())).stop);
  await send("questions-on");
  assert.ok((await send(q,source())).ok);
  assert.equal(frames.length,1);
  assert.deepEqual(frames[0].observation,q.observation);
  assert.doesNotMatch(JSON.stringify(state),/heatmap|2222222222222222/);
  assert.ok((await send("auto-off")).ok);
  assert.ok((await send(q,source())).stop);
  assert.ok((await send("auto-on")).ok);
  assert.ok((await send(q,source())).ok);
  await send("questions-off");
  assert.ok((await send(q,source())).stop);
  assert.ok((await send(msg(),source())).ok);
  assert.equal(frames.length,3);
});
test("Malformed live signals, stale pages, mixed account, nested sender and forged switches cannot reach native host",async()=>{
  reset();await send("mirror-on");await send("questions-on");
  const q=livePacket();
  for(const part of [{start:1},{nonce:"oops"},{end:1},{anchor:0},{text:""},{text:"x".repeat(1601)},
                     {text:"x\n"},{edge:Date.now()+5000},{url:"private"}]){
    assert.ok(!(await send({...q,observation:{...q.observation,...part}},source()))?.ok);
  }
  for(const m of [{active:other},{slot:"1"},{extra:true},{receipts:[null]}])
    assert.ok(!(await send({...q,...m},source()))?.ok);
  assert.ok(!(await send(q,{...source(),frameId:1})).ok);
  assert.equal(await send("auto-off",source()),false);
  state.usageSlot=1;
  assert.ok(!(await send(q,source())).ok);
  assert.equal(frames.length,0);
});
test("No-sidebar live observations are partial and only use the verified active tab",async()=>{
  reset();await send("mirror-on");await send("questions-on");
  const packet={...livePacket(),items:null,partial:true};
  assert.ok((await send(packet,source())).ok);
  assert.equal(frames.at(-1).items,null);assert.equal(frames.at(-1).partial,true);
  tab.active=false;
  assert.ok(!(await send(packet,source())).ok);
  assert.equal(frames.length,1);
});
