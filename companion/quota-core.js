// Plain script shared by the MV3 isolated world, the extension worker and offline tests.
// Never receives application globals or network data.
(() => {
  "use strict";
  const HOUR=3600000, spans=[5*HOUR,168*HOUR];
  const normalize=s=>String(s||"").normalize("NFKC").replace(/[\u200b-\u200f\u202a-\u202e\u2066-\u2069]/g,"").replace(/\s+/g," ").trim();
  const EN_MONTH="jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
  const DAYS="sun mon tue wed thu fri sat".split(" ");
  // A path slot is an opaque browser position, not proof of a Google identity.
  function slot(raw){
    try{
      if(typeof raw!=="string"||!raw.startsWith("https://gemini.google.com/"))return null;
      const url=new URL(raw);
      if(url.origin!=="https://gemini.google.com"||url.username||url.password||
         raw.split(/[?#]/,1)[0]!==url.origin+url.pathname)return null;
      const m=url.pathname.match(/^\/(?:u\/(0|[1-9]\d{0,2})\/)?usage\/?$/);
      if(!m)return null;
      const a=url.searchParams.getAll("authuser");
      if(a.length>1||a.length&&(!/^(?:0|[1-9]\d{0,2})$/.test(a[0])||m[1]!==undefined&&a[0]!==m[1]))return null;
      return Number(m[1]??a[0]??-1);
    }catch{return null;}
  }
  function label(s){
    const name=normalize(s).replace(/[:：]$/,"").trim();
    if(/^(?:current (?:usage|window|limit|session)|(?:5|five)[ -]*hour(?:ly|s)?(?: limit| usage| window)?|(?:当前|目前|當前)(?:的)?(?:用量|使用量|使用情况|使用狀況|限额|限額|使用限额|使用限額)|5\s*小[时時]\s*(?:用量|使用量|限额|限額|上限|用量限额|使用限额)?)$/i.test(name))return 0;
    if(/^(?:weekly(?: (?:usage )?(?:limit|usage|cap))?|(?:每周|本周|每週|本週|周|週)(?:的)?(?:用量|使用量|限额|限額|上限|用量限[额額]|使用限[额額]|使用上限|使用量上限|使用限制))$/i.test(name))return 1;
    return -1;
  }
  function percentage(text){
    text=normalize(text);
    const p=[...text.matchAll(/([+-]?\d+(?:\.\d+)?)\s*%/g)];
    if(p.length!==1||!/^\d{1,3}(?:\.\d{1,2})?$/.test(p[0][1])||Number(p[0][1])>100)return null;
    const left=text.slice(0,p[0].index).trimEnd(), right=text.slice(p[0].index+p[0][0].length).trimStart();
    if(/[<>≈~.,−]$/.test(left)||text.match(/%/g).length!==1)return null;
    const used=/(?:\bused|\bconsumed|已(?:经|經)?(?:使用|用掉|用|消耗)了?|使用了)\s*:?\s*$/i.test(left)||/^(?:used\b|consumed\b|已(?:使用|用|消耗))/i.test(right);
    const rem=/(?:\bremaining|\bleft|剩余|剩餘|还剩|可用)\s*:?\s*$/i.test(left)||/^(?:remaining\b|left\b|剩余|剩餘|可用)/i.test(right);
    if(used===rem)return null;
    const bp=Math.round(Number(p[0][1])*100);
    return used?bp:10000-bp;
  }
  function localDate(y,m,d,h,min){
    const date=new Date(y,m,d,h,min,0,0);
    if(date.getFullYear()!==y||date.getMonth()!==m||date.getDate()!==d||
       date.getHours()!==h||date.getMinutes()!==min)return NaN;
    // A repeated local clock hour is not an unambiguous timestamp.
    const later=new Date(+date+HOUR);
    if(later.getHours()===h&&later.getDate()===d&&later.getMinutes()===min)return NaN;
    return +date;
  }
  const validReset=(n,i,at)=>Number.isSafeInteger(n)&&n>at&&n<=at+spans[i]+60000?n:null;
  function reset(text,i,at,iso){
    if(iso&&/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/.test(iso)){
      return validReset(Date.parse(iso),i,at);
    }
    let t=normalize(text).toLowerCase().replace(/\d+(?:\.\d+)?\s*%/g,"").replace(/(\d)\s*:\s*(\d)/g,"$1:$2");
    if(!/(?:resets?|refresh(?:es)?|renews?|重置|刷新|重設|更新)/.test(t))return null;
    if(/\b(?:gmt|utc|[ecmp][ds]t|[a-z]{2,5}st)\b|[+-]\d\d:?\d\d\b/i.test(t))return null;
    const relative=t.match(/(?:resets?|refresh(?:es)?|renews?)\s+in\s+((?:\d+\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?:\s*(?:,|and)?\s*)){1,4})/i)||
      t.match(/((?:\d+\s*(?:天|小[时時]|分[钟鐘]?|秒)\s*){1,4})(?:[后後]|内)/);
    if(relative){
      let sum=0;
      for(const m of relative[1].matchAll(/(\d+)\s*([dhms天小分秒])/gi)){
        const unit=m[2];
        sum+=Number(m[1])*(/[d天]/.test(unit)?86400:/[h小]/.test(unit)?3600:/[m分]/.test(unit)?60:1);
      }
      return validReset(at+sum*1000,i,at);
    }
    const times=[...t.matchAll(/(?<!\d)(?:(上午|下午|晚上|中午|凌晨|早上)\s*)?(\d{1,2}):(\d\d)(?!\d)\s*(a\.?m\.?|p\.?m\.?)?/ig)];
    if(times.length!==1)return null;
    const [,zh,hr,minute,ampm]=times[0];
    let hour=Number(hr);
    if(ampm||zh){
      if(ampm&&zh||hour<1||hour>12)return null;
      hour=hour%12+(/^(?:p|下午|晚上|中午)/i.test(ampm||zh)?12:0);
    }
    if(hour>23||+minute>59)return null;
    const date=new Date(at), year=date.getFullYear();
    const build=(y,m,d)=>localDate(y,m,d,hour,+minute);
    const dayOffset=offset=>{
      const day=new Date(year,date.getMonth(),date.getDate()+offset,12);
      return build(day.getFullYear(),day.getMonth(),day.getDate());
    };
    const cn=t.match(/(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号號]?/);
    const en=t.match(/\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d{2}))?\b/i);
    const rev=t.match(/\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:,?\s+(20\d{2}))?\b/i);
    if(cn||en||rev){
      const month=cn?+cn[2]-1:EN_MONTH.indexOf(en?en[1]:rev[2]);
      const day=Number(cn?cn[3]:en?en[2]:rev[1]);
      const explicit=cn?cn[1]:(en||rev)[3];
      const y=explicit?Number(explicit):year+(date.getMonth()===11&&month===0?1:0);
      return validReset(build(y,month,day),i,at);
    }
    if(/\d+\s*[.\/-]\s*\d+/.test(t))return null;
    const dayName=t.match(/\b(sun|mon|tue|wed|thu|fri|sat)(?:day|sday|nesday|rsday|urday)?\b/)||t.match(/(?:星期|周|週)([日天一二三四五六])/);
    if(dayName){
      const n=DAYS.includes(dayName[1])?DAYS.indexOf(dayName[1]):"日一二三四五六".indexOf(dayName[1].replace("天","日"));
      return validReset(dayOffset((n-date.getDay()+7)%7),i,at);
    }
    if(/tomorrow|明天|明日/.test(t))return validReset(dayOffset(1),i,at);
    if(/today|今天|今日/.test(t))return validReset(dayOffset(0),i,at);
    // Only the five-hour window can be disambiguated from a clock without a date.
    if(i===1)return null;
    return validReset(dayOffset(0)>at?dayOffset(0):dayOffset(1),i,at);
  }
  function validWindows(v,at){
    return Array.isArray(v)&&v.length===2&&v.every((w,i)=>w&&Object.keys(w).length===2&&
      Number.isInteger(w.used)&&w.used>=0&&w.used<=10000&&
      (w.reset===null||Number.isSafeInteger(w.reset)&&w.reset>=at-60000&&w.reset<=at+spans[i]+120000));
  }
  globalThis.WebAGYQuota=Object.freeze({slot,label,percentage,reset,validWindows,normalize});
})();
