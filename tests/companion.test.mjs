import {test} from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {createHash} from "node:crypto";
import {conversation, receipt, localRoute, clickPair} from "../companion/route.mjs";
const url = "https://gemini.google.com/app/6b9c2e96ff4b2f96";
const other = "https://gemini.google.com/app/7cc8ffb902543676";
const link = "https://pair.webagy.invalid/#pair_"+"t".repeat(24);

test("only canonical saved chats, never tracking parameters",()=>{
  assert.equal(conversation(url),conversation(url+"/?q=ignore#x"));
  assert.notEqual(conversation(url),conversation(other));
  assert.notEqual(conversation(url),conversation(url.replace("/app/","/u/0/app/")));
  for(const u of ["https://gemini.google.com/app","https://gemini.google.com/share/123456789",
    url+"/extra",url.replace("com","com.evil.invalid"),url.replace("https:","http:"),url.replace("app/","app/%2E%2E/app/"),
    url.replace("gemini","fake@gemini"),url+"/../abcdabcd",null,42]){
    assert.equal(conversation(u),null);
  }
});
test("HMAC separates installations and conversations",async()=>{
  const a=await localRoute("private1",conversation(url));
  assert.match(a,/^[a-f0-9]{64}$/);
  assert.equal(a,await localRoute("private1",conversation(url+"?a=b")));
  assert.notEqual(a,await localRoute("private1",conversation(other)));
  assert.notEqual(a,await localRoute("private2",conversation(url)));
  assert.equal("",await localRoute("private1",null));
});
test("one-time displayed link requires same top-level tab",()=>{
  assert.equal(receipt(link),"pair_"+"t".repeat(24));
  const a={pageUrl:url,linkUrl:link,frameId:0},tab={url,active:true};
  assert.equal(clickPair(a,tab).key,conversation(url));
  for(const t of [{...tab,active:false},{...tab,url:other},{...tab,incognito:true}]){
    assert.equal(clickPair(a,t),null);
  }
  assert.equal(clickPair({...a,frameId:2},tab),null);
  assert.equal(receipt(link.replace(".invalid",".example.com")),null);
});
test("extension identity and least privilege manifest",async()=>{
  const raw=JSON.parse(await readFile(new URL("../companion/manifest.json",import.meta.url)));
  assert.deepEqual(raw.permissions.sort(),["contextMenus","nativeMessaging","storage"]);
  assert.deepEqual(raw.optional_host_permissions,["https://gemini.google.com/*"]);
  assert.equal(raw.content_scripts,undefined);
  assert.equal(raw.host_permissions,undefined);
  assert.equal(raw.incognito,"not_allowed");
  assert.match(raw.content_security_policy.extension_pages,/connect-src 'none'/);
  const id=createHash("sha256").update(Buffer.from(raw.key,"base64")).digest("hex").slice(0,32)
    .replace(/./g, x=>"abcdefghijklmnop"[parseInt(x,16)]);
  assert.equal(id,"lnljodmjeadbmcjnfohncfmhbmeimgjg");
});

test("mocked Chrome lifecycle never sends raw URL or title",async()=>{
  const handlers={},event=name=>({addListener:f=>{handlers[name]=f;}});
  const state={enabled:true},sent=[];
  let current={id:22,url,active:true,title:"sensitive title"};
  globalThis.chrome={
    storage:{local:{get:async()=>({...state}),set:async changes=>Object.assign(state,changes),setAccessLevel:async()=>{}}},
    action:{setBadgeText:async()=>{}},
    runtime:{onInstalled:event("install"),onStartup:event("startup"),onMessage:event("refresh"),
      sendNativeMessage:async(h,msg)=>{sent.push(msg);return {status:"seen"};},getURL:s=>s},
    permissions:{contains:async()=>true,onRemoved:event("removed")},
    windows:{getLastFocused:async()=>({focused:true,id:5}),onFocusChanged:event("focus"),WINDOW_ID_NONE:-1},
    contextMenus:{onClicked:event("click"),removeAll:async()=>{},create:()=>{}},
    tabs:{get:async()=>current,query:async()=>[current],onActivated:event("activate"),onUpdated:event("update"),
          onRemoved:event("close"),onReplaced:event("replaced")}
  };
  const until=async n=>{for(let i=0;i<50&&sent.length<n;i++)await new Promise(r=>setTimeout(r,4));assert.equal(sent.length,n);};
  await import("../companion/background.mjs");
  await handlers.startup();await until(1);
  current={...current,url:other};handlers.activate();await until(2);
  assert.notEqual(sent[0].route,sent[1].route);
  current={...current,url};handlers.update(22,{url});await until(3);
  assert.equal(sent[0].route,sent[2].route);
  handlers.click({menuItemId:"pair-webagy",pageUrl:url,linkUrl:link},current);
  await until(4);
  assert.equal(sent[3].type,"pair");
  await handlers.removed({origins:["https://gemini.google.com/*"]});await until(5);
  assert.equal(sent[4].route,"");
  assert.doesNotMatch(JSON.stringify({sent,state}),/gemini\.google|6b9c2e96|sensitive title/);
  assert.deepEqual(sent.map(m=>m.seq),[1,2,3,4,5]);
});
