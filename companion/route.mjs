// Intentionally conservative. A route is a display hint, never a credential.
export const pattern = "https://gemini.google.com/*";
export function conversation(raw) {
  if (typeof raw !== "string" || !raw.startsWith("https://gemini.google.com/")) return null;
  try {
    const url = new URL(raw);
    if (url.origin !== "https://gemini.google.com" || url.username || url.password) return null;
    const path = raw.split(/[?#]/, 1)[0].slice(url.origin.length);
    if (path !== url.pathname) return null;
    const m = path.match(/^\/(?:u\/([0-9]{1,3})\/)?app\/([a-zA-Z0-9_-]{8,100})\/?$/);
    if (!m) return null;
    return "gemini-v1/" + (m[1] ?? "default") + "/" + m[2];
  } catch { return null; }
}
export function receipt(link) {
  if (typeof link !== "string") return null;
  return link.match(/^https:\/\/pair\.webagy\.invalid\/#(pair_[A-Za-z0-9_-]{24})$/)?.[1] ?? null;
}
export function hex(data) {
  return Array.from(new Uint8Array(data), b => b.toString(16).padStart(2, "0")).join("");
}
export async function localRoute(secret, key) {
  if (!key) return "";
  const encoder = new TextEncoder();
  const mac = await crypto.subtle.importKey("raw", encoder.encode(secret), {name:"HMAC", hash:"SHA-256"}, false, ["sign"]);
  return hex(await crypto.subtle.sign("HMAC", mac, encoder.encode(key)));
}
export function clickPair(info, tab) {
  if (info.frameId || tab?.incognito || !tab?.active || !conversation(info.pageUrl) ||
      conversation(info.pageUrl) !== conversation(tab.url)) return null;
  const ticket = receipt(info.linkUrl);
  return ticket ? {ticket, key:conversation(info.pageUrl)} : null;
}
