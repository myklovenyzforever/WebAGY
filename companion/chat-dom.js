// Visible Gemini navigation and WebAGY IDs. Paired prompt excerpts require a separate opt-in. No page control.
(() => {
  "use strict";
  const origin="https://gemini.google.com";
  const pattern=/^\/(?:u\/(\d{1,3})\/)?app(?:\/([A-Za-z0-9_-]{8,100}))?\/?$/;
  const nav="conversations-list,conversation-list,bard-sidenav,side-navigation-content,mat-sidenav,mat-drawer,nav,aside,[role=navigation],[data-test-id='conversation-list'],[data-testid='conversation-list'],.conversations-container,.conversation-list,.side-navigation-content,.sidenav-content,side-nav,side-navigation,.sidebar,.side-nav,[class*='side-navigation'],[class*='conversation-list'],[class*='sidenav-'],[data-test-id='side-nav']";
  const exclude="model-response,user-query,message-content,[role=dialog],[role=menu],.response-container,.markdown,.query-text,[data-message-author-role],.conversation-container:has(model-response)";
  const busy="[aria-busy=true],mat-spinner,[role=progressbar],.loading-indicator,.skeleton-loader";
  const assistant="model-response,[data-message-author-role='model'],[data-message-author-role='assistant']";
  const fallback=".model-response-text,.response-container-content,message-content,.response-container";
  const code="code,pre,td,[data-test-id='inline-code'],.inline-code,.code-inline";
  const human="user-query,[data-message-author-role='user']";
  const ignore="script,style,button,textarea,input,form,[contenteditable=true],nav,aside,[role=dialog],[role=menu],[role=button],svg,mat-icon,[hidden],[inert],[aria-hidden=true],.attachment,.file-preview,.cdk-visually-hidden,.visually-hidden,.sr-only,.screen-reader-only,.a11y-hidden";
  const row="a.conversation,.conversation,.conversation-link,.conversation-item,.conversation-list-item,conversation-list-item,conversation-item,[data-test-id='conversation'],[data-testid='conversation'],[data-test-id='conversation-item'],[class*='conversation-item-']";
  const title=".conversation-title,.conversation-title-text,[data-test-id='conversation-title'],[data-testid='conversation-title'],.conversation-name,[class*='conversation-title'],[class*='conversation-name']";
  const chosen="[aria-current=page],[aria-current=true],[aria-selected=true],.selected,.active,.is-selected,.is-active,.conversation-selected,.selected-conversation,.conversation-active,.mat-mdc-list-item-activated,.mdc-list-item--activated";
  const links='[href*="/app/"],[routerlink*="/app/"],a[href^="app/"],[role=link][href]';
  let issue="";
  function page(value){
    try{
      const u=new URL(value,origin);
      const m=u.pathname.match(pattern);
      if(!m||u.origin!==origin||u.username||u.password||u.port||u.searchParams.has("authuser"))return null;
      return {slot:m[1]??"default",id:m[2]??""};
    }catch{return null;}
  }
  const rendered=el=>{
    if(!el?.isConnected||el.closest("[hidden],[aria-hidden=true],[inert],template"))return false;
    const box=el.getBoundingClientRect(),s=getComputedStyle(el);
    return box.width>0&&box.height>0&&box.right>0&&box.left<innerWidth&&
      s.visibility==="visible"&&s.display!=="none"&&s.opacity!=="0";
  };
  const clean=s=>Array.from((s||"").replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g," ").replace(/\s+/g," ").trim()).slice(0,120).join("");
  function nameOf(link){
    const exact=link.matches(title)?link:link.querySelector(title)||link.querySelector("[dir=auto]");
    if(exact&&rendered(exact))return clean(exact.textContent);
    const lab=clean(link.getAttribute("title")||link.getAttribute("aria-label"));
    if(lab)return lab;
    // Scope this fallback to an actual conversation link/row. Skip badges, dates and menus.
    const text=[];
    const walk=node=>{
      for(const child of node.childNodes){
        if(child.nodeType===3)text.push(child.nodeValue);
        else if(child.nodeType===1&&!child.matches("svg,button,mat-icon,md-icon,time,script,style,[role=button],[aria-hidden=true],.badge,.icon,.menu")&&rendered(child))walk(child);
      }
    };
    walk(link);
    return clean(text.join(" "));
  }
  function rail(el){
    if(el.closest(exclude)||!rendered(el))return null;
    const parent=el.closest(nav);
    if(parent&&!parent.closest(exclude))return parent;
    if(el.closest("main,[role=main]")&&!el.matches(row))return null;
    // A visible conversation link in the left rail may have no navigation landmark.
    const box=el.getBoundingClientRect();
    return (el.matches(row)||el.matches(links)&&box.left>=0&&box.right<=Math.min(520,innerWidth*.45))?el:null;
  }
  function missing(reason){issue=reason;return null;}
  function sidebar(doc,here){
    const items=new Map(),checked=new Set(),unlinked=new Set();
    let empty=false,selected="",partial=false;
    for(const a of doc.querySelectorAll(links)){
      const parent=rail(a);
      if(!parent)continue;
      if(!checked.has(parent)){
        checked.add(parent);
        if(parent.closest("[aria-busy=true]")||Array.from(parent.querySelectorAll(busy)).some(rendered))return missing("loading");
      }
      const link=page(a.getAttribute("href")||a.getAttribute("routerlink"));
      if(!link?.id)continue;
      if(link.slot!==here.slot&&link.slot!=="default")return missing("wrong-slot");
      const label=nameOf(a);
      if(!label||items.has(link.id)&&items.get(link.id)!==label)return missing("no-title");
      const target=a.closest(row);
      if(a.matches(chosen)||target?.matches(chosen)||a.querySelector(chosen)){
        if(selected&&selected!==link.id)return missing("switching");
        selected=link.id;
      }
      items.set(link.id,label);
      if(items.size>160)return missing("too-many");
    }
    // Gemini sometimes renders the active conversation as a button with no href.
    // Only an explicitly selected, visible conversation row may use the current URL.
    for(const el of doc.querySelectorAll(row+","+title)){
      if(el.closest(links)||el.querySelector(links)||!rail(el))continue;
      const marked=el.closest(chosen)||el.querySelector(chosen);
      if(!marked||!rendered(marked)||marked.matches(nav)){partial=true;continue;}
      const t=nameOf(el.querySelector(title)||el);
      if(t)unlinked.add(t);
    }
    if(selected&&selected!==here.id)return missing("switching");
    if(here.id&&!items.has(here.id)){
      if(unlinked.size===1){
        items.set(here.id,[...unlinked][0]);
        partial=true;
      }else if(items.size)return missing("switching");
      else return missing(partial||unlinked.size?"no-link":"missing");
    }
    if(items.size>160)return missing("too-many");
    if(!items.size){
      for(const box of doc.querySelectorAll(nav)){
        if(box.closest(exclude)||!rendered(box)||box.getBoundingClientRect().width<120||box.querySelector(busy))continue;
        if(Array.from(box.querySelectorAll("[data-test-id='empty-conversations'],.empty-conversations,.no-conversations")).some(rendered))empty=true;
      }
      if(!empty||partial)return missing("missing");
    }
    return {items:[...items],partial};
  }
  // Include only visible text of the one user bubble paired with this response.
  // A missing structure, ambiguous wrapper or edited bubble yields no excerpt.
  function userBubble(response){
    if(response.matches(human))return response;
    const parent=response.closest(".conversation-container,[data-test-id=conversation-turn]");
    const query=parent?parent.querySelector(human):response.previousElementSibling;
    if(!query?.matches(human))return null;
    if(parent&&(parent.querySelectorAll(human).length!==1||parent.querySelectorAll(assistant).length!==1||
                 !(query.compareDocumentPosition(response)&Node.DOCUMENT_POSITION_FOLLOWING)))return null;
    return query;
  }
  function visibleQuery(query){
    if(!query||!rendered(query)||query.closest(ignore+","+assistant))return null;
    if([...query.querySelectorAll("form,textarea,input,[contenteditable=true]")].some(rendered))return null;
    const candidates=query.querySelectorAll(".query-text,[data-test-id='query-text'],.user-query-text,query-content");
    const block=[...candidates].find(x=>rendered(x)&&!x.closest(ignore));
    return block||(candidates.length?null:query);
  }
  function sentText(block,plain){
    if(!block)return "";
    let text="";
    function walk(el){
      for(const child of el.childNodes){
        if(text.length>32768)return;
        if(child.nodeType===3)text+=child.nodeValue;
        else if(child.nodeType===1){
          if(child.matches("wbr"))continue;
          if(child.matches("br"))text+="\n";
          else if(child.matches(ignore+","+assistant)||(plain&&child.matches("a,[role=link]")))text+=" ";
          else if(rendered(child)){
            walk(child);
            if(child.matches("div,p,li"))text+="\n";
          }
        }
      }
    }
    walk(block);
    return text.length<=32768?text:"";
  }
  // Only sent bubbles are in scope. Join formatting splits such as <wbr> and
  // <strong>, but reject mixed markers, assistant quotes, links and drafts.
  function marker(query){
    const text=sentText(visibleQuery(query),true),values=new Set();
    for(const m of text.matchAll(/(?:^|[^A-Za-z0-9_:/-])WAG-([a-f0-9]{20}):[\\/]/gi))values.add("wgt_"+m[1].toLowerCase());
    return values.size===1?[...values][0]:"";
  }
  function excerpt(response){
    const block=visibleQuery(userBubble(response));
    const text=sentText(block,false);
    if(/-----BEGIN .{0,48}PRIVATE KEY|(?:api[_ -]?key|cookie|password|passwd|access_token|refresh_token|client_secret|凭据|口令|密钥|密码)\s*["']?\s*[:=：]|bearer\s+\S+|(?:sk-|ghp_|github_pat_|AIza|ya29\.)[\w.-]{10,}/i.test(text))return "";
    const chars=Array.from(text.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g," ").replace(/\s+/g," ").trim()
      .replace(/WAG-[a-f0-9]{20}:[\\/]/gi,"[任务路径]/").replace(/\b(?:entry_[a-zA-Z0-9_-]{24}|wa_[a-f0-9]{20})\b/g,"[回执]"));
    return chars.length>1600?chars.slice(0,1599).join("")+"…":chars.join("");
  }
  // Only the most recent, newly appended, rendered sent bubble is eligible.
  // Loading history, editing drafts and switching a saved route never open a turn.
  const appLabel=/(?:^|[^a-z0-9_])@?webagy(?![a-z0-9_])/i;
  const spinner="button[data-test-id='stop-button'],button[aria-label*='Stop response' i],button[aria-label*='Stop generating' i],button[aria-label*='停止生成'],button[aria-label*='停止回答'],button[aria-label*='停止回复'],button[aria-label='停止'],button.stop-button,button.send-button.stop";
  const appChip=".mention,.mention-button,mention-chip,app-chip,[data-test-id='app-chip'],[data-test-id='mention-chip'],.mention-chip,.app-chip,[data-test-id='tool-name'],.tool-name,[aria-label*='WebAGY' i]";
  const anchors=new WeakMap();
  function paired(query){
    const parent=query.closest(".conversation-container,[data-test-id=conversation-turn]");
    const reply=parent?parent.querySelector(assistant):query.nextElementSibling;
    return reply?.matches(assistant)&&userBubble(reply)===query?reply:null;
  }
  const visibleAny=(root,selector)=>!!root&&[...root.querySelectorAll(selector)].some(rendered);
  function hasMention(root,tool=false){
    return !!root&&[...root.querySelectorAll(appChip)].some(el=>rendered(el)&&
      !el.closest("form,textarea,[contenteditable=true],nav,aside,[role=dialog],[role=menu],.attachment,.file-preview,a,[role=link],blockquote,code,pre")&&
      (!tool||!el.closest(".markdown,.model-response-text,.response-container-content p"))&&
      (appLabel.test(el.getAttribute("aria-label")||"")||appLabel.test((el.textContent||"").slice(0,90))));
  }
  function watchTurns(){
    let previous=null,current=null;
    const reset=()=>{previous=current=null;};
    // Hidden tabs are never scanned. If generation finished unseen, bound the
    // window to the last positive observation instead of claiming a long gap.
    const suspend=(t=Date.now())=>{if(current&&!current.end)current.away=t;};
    function sample(doc,raw,t=Date.now()){
      const here=page(raw);
      if(doc.hidden||!here)return null;
      const sent=doc.querySelectorAll(human);
      const query=sent[sent.length-1]||null;
      const old=previous;
      previous={slot:here.slot,id:here.id,query,count:sent.length};
      const newRoute=old&&old.slot===here.slot&&!old.id&&here.id;
      if(!old||old.slot!==here.slot||old.id!==here.id&&!newRoute){current=null;return null;}
      if(!query||!rendered(query)){if(!query)current=null;return null;}
      const response=paired(query);
      const spinning=visibleAny(doc,spinner)||!!(response&&(
        response.matches("[aria-busy=true],[data-is-streaming=true],.streaming")||
        visibleAny(response,".loading-indicator,mat-spinner,[role=progressbar],[aria-busy=true]")));
      const finished=!!response&&!spinning&&visibleAny(response,
        "message-actions,.response-actions,.response-footer,button[aria-label*='复制'],button[aria-label*='Copy' i],[data-test-id='copy-button'],[data-test-id='response-actions']");
      if(current&&current.query!==query)current=null;
      const appended=old.query!==query&&sent.length===old.count+1&&
        (old.query?old.query.isConnected&&sent[sent.length-2]===old.query:old.count===0);
      if(appended&&!finished&&(!old.id||here.id===old.id)){
        current={query,start:t,edge:t,end:false,running:spinning,nonce:Array.from(
          crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("")};
      }
      if(!current||t-current.start>45*60000)return null;
      if(spinning)current.running=true;
      if(!here.id)return null;
      // Explicit task paths take precedence. A later receipt can upgrade this local display hint.
      const block=visibleQuery(query);
      if(!block||marker(query))return null;
      const text=excerpt(query);
      if(!text||text.includes("[回执]")||text.includes("[任务路径]"))return null;
      // An unrelated discussion of WebAGY in mid-sentence is not an invocation.
      const named=/^(?:(?:你说|you said)\s*[:：]?\s*)?(?:(?:请|麻烦)?(?:你)?(?:帮我)?(?:使用|用|调用|通过|让|借助|use|ask)\s*)?@?webagy(?![a-z0-9_])/i.test(text)||
        /(?:^|\s)@webagy(?![a-z0-9_])/i.test(text)||hasMention(query)||hasMention(response,true)||
        [...query.querySelectorAll("strong,b,span")].some(el=>rendered(el)&&!el.closest(ignore)&&
          /^@?webagy$/i.test(el.textContent.trim()));
      if(!current.running&&!spinning)return null;
      // The tool chip can disappear when the final answer replaces it.
      // Only an identical, already observed bubble can retain its own attribution.
      if(!named&&!current.text)return null;
      if(current.text&&current.text!==text){current=null;return null;}
      current.text=text;
      if(!current.end){
        if(spinning){current.quiet=0;current.away=0;}
        else if(response&&!current.quiet)current.quiet=t;
        // Some tool cards briefly replace the spinner while a call is pending.
        if(finished||current.quiet&&t-current.quiet>=5000){
          current.end=true;
          const seen=current.away?Math.min(t,current.away+25000):t;
          current.edge=Math.max(current.edge,Math.min(seen,current.quiet||t));
        }else if(t-current.edge>=12000&&spinning)current.edge=t;
      }
      return {nonce:current.nonce,start:current.start,edge:current.edge,end:current.end,text,anchor:-1};
    }
    function attach(packet,seen){
      if(!packet||!seen||!current||seen.nonce!==current.nonce)return;
      const a=anchors.get(packet.receipts)?.get(current.query);
      if(Number.isInteger(a))seen.anchor=a;
      packet.observation=seen;
    }
    return {sample,attach,reset,suspend};
  }
  function identifierText(node){
    // A visible operation ID is sometimes split by <wbr> or syntax colour spans.
    // Never concatenate separate cells, message bubbles, hidden nodes or inputs.
    let result="",nodes=0;
    function visit(el){
      if(result.length>8192||++nodes>160)return;
      for(const n of el.childNodes){
        if(n.nodeType===3)result+=n.nodeValue;
        else if(n.nodeType===1){
          if(n.matches("wbr"))continue;
          if(n.matches("span,b,strong,i,em,samp,kbd,mark")&&rendered(n)&&!n.closest(ignore))visit(n);
          else result+=" ";
        }
      }
    }
    visit(node);
    return nodes>160||result.length>8192?"":result;
  }
  function receipts(doc,includeQuestions,includeTaskPaths,tasksOnly=false){
    const indexes=new Map(),groups=new Map();
    let hits=0,scanned=0;
    // Some Gemini renderings use plain paragraphs or list items for receipts.
    // Scan individual visible text nodes only, never a transcript or page snapshot.
    for(const node of tasksOnly?[]:doc.querySelectorAll(code+",p,li,samp,[data-test-id=tool-result],.tool-result")){
      const container=node.closest(assistant)||node.closest(fallback);
      if(!container||node.closest(human+","+ignore+",.query-text")||!rendered(node))continue;
      if(node.matches("pre,td")&&node.querySelector("code,pre,.inline-code"))continue;
      if(++scanned>15000)break;
      const text=identifierText(node);
      if(!text||text.length>8192||!text.includes("entry_")&&!text.includes("wa_"))continue;
      for(const m of text.matchAll(/(?:^|[^a-zA-Z0-9_-])(entry_[a-zA-Z0-9_-]{24}|wa_[a-f0-9]{20})(?![a-zA-Z0-9_-])/g)){
        if(!indexes.has(m[1]))indexes.set(m[1],indexes.size);
        if(!groups.has(container))groups.set(container,new Set());
        groups.get(container).add(indexes.get(m[1]));
        if(indexes.size>=320||++hits>=640)break;
      }
      if(indexes.size>=320||hits>=640)break;
    }
    if(includeTaskPaths){
      const replies=new Map();
      for(const group of groups.keys()){
        const query=userBubble(group);
        if(query)replies.set(query,replies.has(query)?null:group);
      }
      for(const query of doc.querySelectorAll(human)){
        if(indexes.size>=320||groups.size>=320||hits>=640)break;
        const id=marker(query);
        if(!id||indexes.has(id))continue;
        const target=replies.get(query)||query;
        if(!groups.has(target))groups.set(target,new Set());
        indexes.set(id,indexes.size);
        groups.get(target).add(indexes.get(id));hits++;
      }
    }
    const result={receipts:[...indexes.keys()],turns:[...groups.values()].map(g=>[...g])};
    if(includeQuestions&&groups.size){
      const map=new Map();
      for(const [i,container] of [...groups.keys()].entries()){
        const q=userBubble(container);
        if(q)map.set(q,map.has(q)?null:i);
      }
      anchors.set(result.receipts,map);
      const questions=Array(groups.size).fill(""),boxes=[...groups.keys()];
      let remaining=32000;
      for(let i=boxes.length-1;i>=0&&remaining>0;i--){
        const text=excerpt(boxes[i]);
        const size=new TextEncoder().encode(JSON.stringify(text)).length;
        if(text&&size<=remaining){questions[i]=text;remaining-=size;}
      }
      if(questions.some(Boolean))result.questions=questions;
    }
    return result;
  }
  function read(doc,raw,includeQuestions=false,includeTaskPaths=false,activeTurn=false){
    issue="";
    const here=page(raw);
    if(!here||doc.hidden)return missing("waiting");
    const list=sidebar(doc,here);
    if(!list){
      // Never merge a partial list or attach model receipts when navigation
      // is ambiguous. A local matching path can identify its own task only.
      if((!includeTaskPaths&&!activeTurn)||!here.id||!["missing","no-link"].includes(issue))return null;
      if(Array.from(doc.querySelectorAll(nav)).some(x=>rendered(x)&&
        (x.closest("[aria-busy=true]")||Array.from(x.querySelectorAll(busy)).some(rendered))))return null;
      const ids=receipts(doc,includeQuestions===true,includeTaskPaths===true,true);
      if(!ids.receipts.length&&!activeTurn)return null;
      return {active:here.id,slot:here.slot,items:null,partial:true,...ids};
    }
    const ids=here.id?receipts(doc,includeQuestions===true,includeTaskPaths===true):{receipts:[],turns:[]};
    return {active:here.id,slot:here.slot,...list,...ids};
  }
  globalThis.WebAGYSidebar={page,read,watchTurns,reason:()=>issue||"missing"};
})();
