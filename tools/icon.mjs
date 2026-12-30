// Render a multi-size four-color sparkle for the local Windows and extension entry points.
// No input images, downloads, fonts or image-processing dependencies.
import {writeFile} from "node:fs/promises";
import {deflateSync,crc32} from "node:zlib";
const sizes = [16,24,32,48,64,128,256];
const word = n=>{const b=Buffer.alloc(4);b.writeUInt32BE(n);return b;};
function chunk(id,payload) {
  const body=Buffer.concat([Buffer.from(id),payload]);
  return Buffer.concat([word(payload.length),body,word(crc32(body))]);
}
function png(n) {
  const data=Buffer.alloc(n*(n*4+1));
  function color(x,y) {
    const px=Math.abs(x-.5)*2,py=Math.abs(y-.5)*2;
    if(Math.pow(px,.62)+Math.pow(py,.62)>1.001)return null;
    const mix=(a,b,w)=>a.map((v,i)=>v+(b[i]-v)*Math.max(0,Math.min(w,1)));
    let c=[74,137,255];
    c=mix(c,[45,174,85],(y-.46)*3.6);
    c=mix(c,[255,88,70],(.52-y)*3);
    c=mix(c,[255,196,0],(.56-x)*3.35-Math.abs(y-.52)*.6);
    return mix(c,[64,135,255],(x-.43)*2.25);
  }
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
    const k=y*(4*n+1)+4*x+1,rgb=[0,0,0];
    let alpha=0;
    for(let i=0;i<4;i++)for(let j=0;j<4;j++){
      const c=color((x+(i+.5)/4)/n,(y+(j+.5)/4)/n);
      if(!c)continue;
      alpha++;
      c.forEach((v,m)=>rgb[m]+=v);
    }
    if(alpha)rgb.forEach((v,m)=>data[k+m]=Math.round(v/alpha));
    data[k+3]=Math.round(255*alpha/16);
  }
  return Buffer.concat([Buffer.from("89504e470d0a1a0a","hex"),
    chunk("IHDR",Buffer.concat([word(n),word(n),Buffer.from([8,6,0,0,0])])),
    chunk("IDAT",deflateSync(data)),chunk("IEND",Buffer.alloc(0))]);
}
const entries=Buffer.alloc(6+16*sizes.length),images=[];
entries.writeUInt16LE(1,2);entries.writeUInt16LE(sizes.length,4);
let offset=entries.length;
for(const [i,n] of sizes.entries()){
  const image=png(n),p=6+i*16;
  images.push(image);
  entries[p]=entries[p+1]=n===256?0:n;entries.writeUInt16LE(1,p+4);entries.writeUInt16LE(32,p+6);
  entries.writeUInt32LE(image.length,p+8);entries.writeUInt32LE(offset,p+12);offset+=image.length;
  if([16,32,48,128].includes(n))await writeFile(new URL("../companion/logo"+n+".png",import.meta.url),image);
}
await writeFile(new URL("../assets/WebAGY.ico",import.meta.url),Buffer.concat([entries,...images]));
