'use strict';
/* Public Ministry GTFS lookup. Index rows are suggestions, not date-bound trip IDs. */
(function(root){
 const version='2026-12-30T17:39:59Z';
 const fold=s=>String(s??'').normalize('NFKC').toLocaleLowerCase().replace(/[\u0591-\u05c7]/g,'').replace(/['"׳״]/g,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim();
 const words=s=>fold(s).split(' ').filter(Boolean);
 const match=(q,w)=>w===q?4:w.startsWith(q)?3:q.length>=3&&w.includes(q)?1:0;
 const best=(q,ws)=>ws.reduce((n,w)=>Math.max(n,match(q,w)),0);
 const key=r=>r.code+'|'+r.name+'|'+r.city;
 function create(payload){
  if(payload?.version!==version||!Array.isArray(payload.rows)||payload.rows.length>40000||payload.rows.length===0)throw Error('Invalid stop index');
  const rows=[],lookup=new Map();
  for(const a of payload.rows){
   if(!Array.isArray(a)||a.length!==5||!Number.isSafeInteger(a[0])||a[0]<1||a.slice(1).some(x=>typeof x!=='string'||x.length>200)||!a[1]||!a[3])throw Error('Invalid stop index row');
   const r={code:a[0],name:a[1],english:a[2],city:a[3],cityEnglish:a[4]};
   if(lookup.has(key(r)))throw Error('Duplicate stop index identity');
   lookup.set(key(r),r);
   rows.push({r,n:words(r.name+' '+r.english),c:words(r.city+' '+r.cityEnglish),he:fold(r.name),en:fold(r.english)});
  }
  function search(query,filter='',preferred=''){
   const qs=words(query),cs=words(filter),q=fold(query);if(!qs.length||q.length<2||q.length>80)return {matches:[],total:0,partial:false};
   const found=[];
   for(const x of rows){
    if(cs.length&&!cs.every(t=>best(t,x.c)))continue;
    const ns=qs.map(t=>best(t,x.n)),combined=qs.map((t,i)=>Math.max(ns[i],best(t,x.c)));
    if(!combined.every(Boolean)||!ns.some(Boolean))continue;
    const score=(q===x.he||q===x.en?75:0)+combined.reduce((a,b)=>a+b,0)*4+ns.reduce((a,b)=>a+b,0)*2+(preferred===x.r.city?2:0);
    found.push({r:x.r,score});
   }
   found.sort((a,b)=>b.score-a.score||a.r.city.localeCompare(b.r.city)||a.r.name.localeCompare(b.r.name)||a.r.code-b.r.code);
   return {matches:found.slice(0,30).map(x=>x.r),total:found.length,partial:found.length>30};
  }
  return {search,exact:r=>lookup.get(key(r))||null,size:rows.length,version};
 }
 let pending=null;
 async function load(){
  if(!pending){pending=(async()=>{
   const r=await fetch('stop-index.json.gz?v=20261230',{credentials:'omit',referrerPolicy:'no-referrer'});
   if(!r.ok)throw Error('Stop index HTTP '+r.status);
   const bytes=new Uint8Array(await r.arrayBuffer());
   if(bytes.length>4000000)throw Error('Stop index exceeds size limit');
   let data=bytes;if(bytes[0]===31&&bytes[1]===139){
    if(typeof DecompressionStream!=='function')throw Error('This browser does not support compressed stop index');
    const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    const reader=stream.getReader();const chunks=[];let total=0;
    try{while(true){const {done,value}=await reader.read();if(done)break;total+=value.length;if(total>5000000){await reader.cancel();throw Error('Expanded stop index exceeds limit')}chunks.push(value)}}finally{reader.releaseLock()}
    data=new Uint8Array(total);let i=0;for(const c of chunks){data.set(c,i);i+=c.length}
   }
   return create(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(data)));
  })().catch(e=>{pending=null;throw e})}
  return pending;
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={create,fold,version};
 root.ShouldIRunStopIndex={load};
})(typeof globalThis!=='undefined'?globalThis:this);
