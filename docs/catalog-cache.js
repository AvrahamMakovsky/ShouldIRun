'use strict';
/* Browser-local public catalog snapshots only. Never cache timetable, GPS, history queries or user position. */
(function(root){
const KEY='shouldirun.publicCatalog.v1',TTL=6*60*60*1000,MAX_TOTAL=1800000,MAX_ENTRY=550000;
function create(storage,now=()=>Date.now()){
 let mem=[];
 function read(){let list=mem;try{const raw=storage?.getItem(KEY);if(raw){const value=JSON.parse(raw);if(Array.isArray(value))list=value}}catch{}return list.filter(x=>x&&typeof x.key==='string'&&['stops','routes'].includes(x.kind)&&Number.isFinite(x.saved)&&x.saved<=now()&&now()-x.saved<TTL&&Array.isArray(x.rows))}
 function persist(list){mem=list;try{storage?.setItem(KEY,JSON.stringify(list))}catch{}}
 function key(kind,day,id){return JSON.stringify([kind,day,id])}
 function get(kind,day,id,valid){const list=read(),k=key(kind,day,id),x=list.find(v=>v.key===k&&v.kind===kind);if(!x)return null;try{if(valid(x.rows))return {rows:x.rows,saved:x.saved}}catch{}return null}
 function put(kind,day,id,rows,valid){
  if(!['stops','routes'].includes(kind)||!Array.isArray(rows)||!rows.length||!valid(rows))return false;
  const k=key(kind,day,id),entry={kind,key:k,saved:now(),rows};
  if(JSON.stringify(entry).length>MAX_ENTRY)return false;
  let list=[entry,...read().filter(x=>x.key!==k).sort((a,b)=>b.saved-a.saved)],n=0,m=0;
  list=list.filter(x=>x.kind==='stops'?++n<=4:++m<=16);while(list.length&&JSON.stringify(list).length>MAX_TOTAL)list.pop();persist(list);return list.some(x=>x.key===k);
 }
 function clear(){mem=[];try{storage?.removeItem(KEY)}catch{}}
 return {get,put,clear};
}
if(typeof module!=='undefined'&&module.exports)module.exports={create,TTL};
let storage=null;try{storage=root.localStorage}catch{}root.ShouldIRunCatalog=create(storage);
})(typeof globalThis!=='undefined'?globalThis:this);
