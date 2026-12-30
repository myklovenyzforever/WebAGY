// Only run on the separately gated Usage page. Never read a document's body text.
// Require two unique labelled, disjoint blocks within a limited main surface.
(() => {
  "use strict";
  const {normalize,label,percentage,reset}=globalThis.WebAGYQuota;
  const skip="nav,aside,footer,form,button,a,input,textarea,select,script,style,template,noscript,svg,canvas,iframe,"+
    "[hidden],[inert],[aria-hidden=true],[contenteditable],[role=navigation],[role=textbox],[role=dialog],[role=menu],"+
    "header[role=banner],[role=complementary],chat-window,chat-history,conversation-container,user-query,model-response,"+
    "message-content,code,pre,blockquote,account-menu,google-account,mat-sidenav";
  const usageRoot="usage-page,usage-limits-page,usage-limits,usage-dashboard,[data-testid=usage-page],[data-testid=usage-limits]";
  const mainSelector="main,[role=main]";
  const exactTitle=/^(?:usage limits?|usage and limits|用量限额|用量限制|使用限额|用量限額|使用限制|用量與限制)$/i;
  const looksLikeReset=/(?:\bresets?\b|\brefresh(?:es)?\b|\brenews?\b|重置|重設|刷新|更新)/i;
  function shown(el){
    if(!el||el.closest(skip)||!el.getClientRects().length)return false;
    if(el.checkVisibility)return el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true,opacityProperty:true,visibilityProperty:true});
    return getComputedStyle(el).visibility==="visible";
  }
  // No HTML, account labels, free-form values or page text go to the worker.
  function direct(el){
    const parts=[];
    for(const child of el.childNodes)if(child.nodeType===3&&child.length<=100){
      const part=normalize(child.data);
      if(part)parts.push(part);
    }
    return parts.join(" ");
  }
  function surfaces(doc){
    const scoped=[...doc.querySelectorAll(usageRoot)].filter(x=>shown(x));
    if(scoped.length)return scoped.filter(x=>!x.parentElement?.closest(usageRoot));
    const roots=[...doc.querySelectorAll(mainSelector)].filter(x=>!x.parentElement?.closest(mainSelector)&&shown(x));
    if(roots.length)return roots;
    const heads=[...doc.querySelectorAll("h1,h2,[role=heading]")].filter(x=>shown(x)&&exactTitle.test(direct(x)));
    if(heads.length!==1)return [];
    const candidates=[];
    for(let node=heads[0].parentElement;node&&node!==doc.body&&candidates.length<5;node=node.parentElement){
      if(node.childElementCount>1)candidates.push(node);
    }
    return candidates.filter(x=>labels(x)).slice(0,1);
  }
  function labels(root){
    const found=[[],[]];
    const candidates=root.querySelectorAll("h1,h2,h3,h4,h5,h6,[role=heading],dt,p,strong,b,span,div,label,th,td,mat-card-title");
    if(candidates.length>3600)return null;
    for(const el of candidates){
      if(el.childElementCount>10||el.closest(skip))continue;
      const value=direct(el);
      if(!value||value.length>68)continue;
      let n=label(value);
      if(n<0&&/%/.test(value))n=label(value.replace(/\s*(?:已(?:用|使用)|剩余|剩餘)?\s*\d+(?:\.\d+)?\s*%.*$/i,""));
      if(n>=0&&shown(el))found[n].push(el);
    }
    return found.every(x=>x.length===1)?found.map(x=>x[0]):null;
  }
  function block(el,peer,root){
    let box=el;
    while(box.parentElement&&box.parentElement!==root&&!box.parentElement.contains(peer)){
      box=box.parentElement;
    }
    return box===root||box.contains(peer)?null:box;
  }
  function readCard(el,peer,root,index,at){
    const frame=block(el,peer,root);
    if(!frame)return null;
    let fallback=null;
    // Climb only as far as the common ancestor. A separate Credits section may
    // be a sibling, and can never supply a missing percentage.
    for(let zone=el;zone&&frame.contains(zone);zone=zone.parentElement){
      const parts=[],times=[],levels=[];
      const all=zone.querySelectorAll("*");
      if(all.length>230)return null;
      const read=node=>{
        if(node.nodeType===3){
          if(node.length>120)return;
          const value=normalize(node.data);
          if(value&&shown(node.parentElement))parts.push(value);
          return;
        }
        if(node.nodeType!==1||node.matches(skip))return;
        if(node.matches("time[datetime]")&&shown(node))times.push(node.getAttribute("datetime"));
        if(node.matches("[role=progressbar],[role=meter],progress")&&shown(node)){
          const aria=node.getAttribute("aria-valuetext")||node.getAttribute("aria-label")||"";
          const used=percentage(aria.slice(0,90));
          if(used!==null)levels.push(used);
        }
        for(const child of node.childNodes)read(child);
      };
      read(zone);
      const text=normalize(parts.join(" "));
      if(/AI credits|credit balance|AI (点数|积分)|剩余积分|点数余额/i.test(text))break;
      if(text.length>480||times.length>1)return null;
      let used=percentage(text);
      if(used===null&&levels.length===1){
        const bare=text.match(/(\d+(?:\.\d{1,2})?)\s*%/g)||[];
        if(!bare.length||bare.length===1&&Math.round(parseFloat(bare[0])*100)===levels[0]&&!/[<>≈~]/.test(text))used=levels[0];
      }
      if(used===null||levels.some(n=>n!==used)){
        if(text.includes("%")&&zone===frame)return null;
        continue;
      }
      // A label and percentage may share a row while the reset is in the next one.
      if(!looksLikeReset.test(text)&&!times.length&&zone!==frame){fallback={used,reset:null};continue;}
      const deadline=reset(text,index,at,times[0]);
      const fixed=deadline!==null&&(!!times[0]||/(?:\d[:：]\s*\d\d)/.test(text)&&!/(?:\bin\s+\d|[后後]|内)/i.test(text));
      return {used,reset:deadline,fixed};
    }
    return fallback;
  }
  globalThis.readWebAGYCards=(doc,at,confirmArea)=>{
    const candidates=[];
    for(const area of surfaces(doc)){
      const pair=labels(area);
      if(!pair)continue;
      const windows=pair.map((el,i)=>readCard(el,pair[1-i],area,i,at));
      if(windows.every(Boolean))candidates.push({windows,area});
    }
    if(candidates.length!==1)return null;
    const {area,windows}=candidates[0];
    confirmArea?.(area,windows.map(w=>!!w.fixed));
    return windows.map(({used,reset})=>({used,reset}));
  };
})();
