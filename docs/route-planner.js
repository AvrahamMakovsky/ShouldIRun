'use strict';
/* Timetable route planning against official dated GTFS records. No auth, location, live ETA, or unverified journey inference. */
(function(){
const API='https://open-bus-stride-api.hasadna.org.il', cap=300, pathCap=700, routeCap=6;
const pos=x=>Number.isSafeInteger(x)&&x>0;
const dateOk=s=>typeof s==='string'&&/^20\d\d-\d\d-\d\d$/.test(s)&&!Number.isNaN(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const fmt=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Jerusalem',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
function parts(ms){const p=Object.fromEntries(fmt.formatToParts(new Date(ms)).map(v=>[v.type,v.value]));return {day:p.year+'-'+p.month+'-'+p.day,time:p.hour+':'+p.minute+':'+p.second}}
function localTime(day,time){
 if(!dateOk(day)||typeof time!=='string'||!/^([01]\d|2[0-3]):[0-5]\d$/.test(time))throw Error('Choose a valid departure date and time');
 const naive=Date.parse(day+'T'+time+':00Z'),matches=[2,3].map(x=>naive-x*3600000).filter(x=>{const p=parts(x);return p.day===day&&p.time===time+':00'});
 if(matches.length!==1)throw Error('This Israel time is ambiguous or unavailable due to the clock change');
 return matches[0];
}
const ts=s=>typeof s==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(s)?Date.parse(s):NaN;
const text=(v,n=160)=>typeof v==='string'&&v.length>0&&v.length<=n;
const fold=s=>s.normalize('NFKC').toLocaleLowerCase().trim();
const url=(path,q)=>{const u=new URL(API+path);for(const [k,v] of Object.entries(q))u.searchParams.set(k,String(v));return String(u)};
const iso=ms=>new Date(ms).toISOString();
async function get(path,q,signal,maxBytes=1500000){
 const res=await fetch(url(path,q),{credentials:'omit',referrerPolicy:'no-referrer',signal,headers:{Accept:'application/json'}});
 if(!res.ok)throw Error('Public data provider HTTP '+res.status);
 const str=await res.text();if(str.length>maxBytes)throw Error('Response exceeded safety limit');const rows=JSON.parse(str);if(!Array.isArray(rows))throw Error('Unexpected provider response');return rows;
}
function filterStops(rows,query,day,city){
 if(!Array.isArray(rows)||rows.length>4000||!dateOk(day)||!text(query,80))throw Error('Invalid stop search');
 const byCode=/^\d{1,10}$/.test(query),seen=new Set(),matches=[];
 for(const x of rows){
  if(!x||x.date!==day||!pos(x.id)||!pos(x.code)||!text(x.name)||!text(x.city)||seen.has(x.id))continue;
  seen.add(x.id);if(byCode?String(x.code)!==query:(x.city!==city||!fold(x.name).includes(fold(query))))continue;
  matches.push({id:x.id,code:x.code,name:x.name,city:x.city,day});
 }
 return {matches:matches.sort((a,b)=>a.city.localeCompare(b.city)||a.name.localeCompare(b.name)||a.code-b.code).slice(0,30),partial:rows.length>=4000||matches.length>30,total:matches.length};
}
function point(x,day,selected){
 if(!x||!pos(x.id)||!pos(x.gtfs_stop_id)||!pos(x.gtfs_ride_id)||!pos(x.gtfs_ride__gtfs_route_id)||!pos(x.gtfs_route__line_ref)||!pos(x.gtfs_route__operator_ref)||!pos(x.gtfs_stop__code)||!Number.isSafeInteger(x.stop_sequence)||x.stop_sequence<0||x.gtfs_stop__date!==day||x.gtfs_route__date!==day||String(x.gtfs_route__route_type)!=='3'||!text(x.gtfs_ride__journey_ref)||!text(x.gtfs_route__route_short_name,12)||!text(x.gtfs_route__route_long_name,300)||!text(x.gtfs_route__agency_name)||!text(x.gtfs_route__route_mkt,12)||!text(x.gtfs_route__route_direction,12)||typeof x.gtfs_route__route_alternative!=='string'||x.gtfs_route__route_alternative.length>12||!text(x.gtfs_stop__name)||!text(x.gtfs_stop__city))return null;
 if(selected&&(x.gtfs_stop_id!==selected.id||x.gtfs_stop__code!==selected.code||x.gtfs_stop__name!==selected.name||x.gtfs_stop__city!==selected.city))return null;
 const arr=ts(x.arrival_time),dep=ts(x.departure_time);if(!Number.isFinite(arr)||!Number.isFinite(dep)||dep<arr||dep-arr>3600000)return null;
 return {row:x.id,stop:x.gtfs_stop_id,code:x.gtfs_stop__code,name:x.gtfs_stop__name,city:x.gtfs_stop__city,ride:x.gtfs_ride_id,route:x.gtfs_ride__gtfs_route_id,journey:x.gtfs_ride__journey_ref,line:x.gtfs_route__route_short_name,operator:x.gtfs_route__operator_ref,agency:x.gtfs_route__agency_name,label:x.gtfs_route__route_long_name,office:x.gtfs_route__route_mkt,dir:x.gtfs_route__route_direction,variant:x.gtfs_route__route_alternative,lineRef:x.gtfs_route__line_ref,seq:x.stop_sequence,arr,dep,pick:x.pickup_type===0,drop:x.drop_off_type===0};
}
function sameRide(a,b){return a.ride===b.ride&&a.route===b.route&&a.journey===b.journey&&a.line===b.line&&a.operator===b.operator&&a.agency===b.agency&&a.label===b.label&&a.office===b.office&&a.dir===b.dir&&a.variant===b.variant&&a.lineRef===b.lineRef}
function leg(a,b){return sameRide(a,b)&&a.stop!==b.stop&&a.pick&&b.drop&&a.seq<b.seq&&b.arr>a.dep&&b.arr-a.dep<=14400000?{a,b}:null}
function normalized(rows,day,stop){
 if(!Array.isArray(rows)||rows.length>pathCap)throw Error('Invalid timetable response');
 const counts=new Map();for(const x of rows){if(x&&pos(x.id))counts.set(x.id,(counts.get(x.id)||0)+1)}
 return rows.map(x=>point(x,day,stop)).filter(x=>x&&counts.get(x.row)===1);
}
const tripKey=t=>t.legs.map(l=>l.a.ride+':'+l.a.stop+':'+l.a.seq+':'+l.b.stop+':'+l.b.seq).join('/');
function results(trips){const m=new Map();for(const t of trips){const k=tripKey(t);if(!m.has(k))m.set(k,t)}return [...m.values()].sort((a,b)=>a.arr-b.arr||a.legs.length-b.legs.length||a.dep-b.dep).slice(0,12)}
function direct(orig,dest,at){
 const map=new Map();for(const b of dest){if(!map.has(b.ride))map.set(b.ride,[]);map.get(b.ride).push(b)}
 const trips=[];for(const a of orig){if(a.dep<at||a.dep>at+7200000)continue;for(const b of map.get(a.ride)||[]){const l=leg(a,b);if(l&&b.arr<=at+14400000)trips.push({legs:[l],dep:a.dep,arr:b.arr})}}
 return results(trips);
}
function samples(points,at,side){
 const sorted=points.filter(p=>side==='from'?p.pick&&p.dep>=at&&p.dep<=at+7200000:p.drop&&p.arr>at&&p.arr<=at+14400000).sort((a,b)=>side==='from'?a.dep-b.dep:a.arr-b.arr);
 const routes=new Set();return sorted.filter(p=>{if(routes.has(p.route))return false;routes.add(p.route);return true}).slice(0,routeCap);
}
function transfer(orig,dest,paths,at){
 const trips=[];
 for(const a of orig)for(const d of dest){
  if(a.ride===d.ride||a.dep<at||d.arr>at+14400000)continue;
  const p=paths.filter(x=>sameRide(x,a)),q=paths.filter(x=>sameRide(x,d));
  // Require endpoint row itself in both returned paths, independently of the search receipt.
  if(!p.some(x=>x.row===a.row&&x.seq===a.seq&&x.stop===a.stop&&x.dep===a.dep)||!q.some(x=>x.row===d.row&&x.seq===d.seq&&x.stop===d.stop&&x.arr===d.arr))continue;
  for(const x of p)for(const y of q){
   const wait=y.dep-x.arr;if(x.stop!==y.stop||x.code!==y.code||x.name!==y.name||x.city!==y.city||x.stop===a.stop||x.stop===d.stop||wait<300000||wait>2700000)continue;
   const l=leg(a,x),r=leg(y,d);if(l&&r)trips.push({legs:[l,r],dep:a.dep,arr:d.arr});
  }
 }
 return results(trips);
}
const U={dateOk,localTime,filterStops,point,normalized,sameRide,leg,direct,samples,transfer,results};
if(typeof module!=='undefined'&&module.exports)module.exports=U;
if(typeof document==='undefined')return;
const $=id=>document.getElementById(id),state={From:[],To:[]},stopRequests={From:0,To:0};let run=0,controller=null;
const now=parts(Date.now());$('planDate').value=now.day;$('planTime').value=now.time.slice(0,5);
function tab(history){$('planPanel').hidden=history;$('historyPanel').hidden=!history;$('planTab').setAttribute('aria-selected',String(!history));$('historyTab').setAttribute('aria-selected',String(history))}
$('planTab').addEventListener('click',()=>tab(false));$('historyTab').addEventListener('click',()=>tab(true));
function resetTrips(){run++;if(controller)controller.abort();$('planGo').disabled=false;$('planResults').hidden=true;$('planCards').textContent='';$('plannerStatus').textContent='Choose origin and destination.'}
function clearStop(side){stopRequests[side]++;state[side]=[];$('plan'+side+'Stop').textContent='';const o=document.createElement('option');o.value='';o.textContent='Search stops first';$('plan'+side+'Stop').appendChild(o);$(side.toLowerCase()+'Status').textContent='';$('find'+side).disabled=false;resetTrips()}
for(const side of ['From','To']){
 $('plan'+side).addEventListener('input',()=>clearStop(side));$('plan'+side+'City').addEventListener('input',()=>clearStop(side));$('plan'+side+'Stop').addEventListener('change',resetTrips);
 $('find'+side).addEventListener('click',()=>findStop(side));
}
$('planDate').addEventListener('input',()=>{clearStop('From');clearStop('To')});$('planTime').addEventListener('input',resetTrips);$('planTransfers').addEventListener('change',resetTrips);
const cache=new Map();
async function findStop(side){
 const query=$('plan'+side).value.trim(),city=$('plan'+side+'City').value.trim(),day=$('planDate').value,code=/^\d{1,10}$/.test(query),status=$(side.toLowerCase()+'Status');
 clearStop(side);const g=stopRequests[side];if(!dateOk(day)||!text(query,80)||(!code&&!text(city,50))){status.textContent='Enter a bus stop code, or a stop name and city in Hebrew.';return}
 $('find'+side).disabled=true;status.textContent='Searching dated stop catalog…';
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),30000);try{
  const key=day+'|'+city;
  let rows=(!code&&cache.has(key))?cache.get(key):await get('/gtfs_stops/list',{date_from:day,date_to:day,limit:code?10:4000,...(code?{code:query}:{city})},ctl.signal);
  if(g!==stopRequests[side])return;if(!code&&rows.length<4000&&cache.size<4)cache.set(key,rows);
  const m=filterStops(rows,query,day,city);if(code&&rows.length>=10)m.partial=true;state[side]=m.matches;const menu=$('plan'+side+'Stop');menu.textContent='';
  for(const [i,x] of m.matches.entries()){const o=document.createElement('option');o.value=String(i);o.textContent=x.name+' · '+x.city+' · '+x.code;menu.appendChild(o)}
  status.textContent=m.matches.length?m.matches.length+' matching stops'+(m.partial?' (limited search; refine the name)':'. Select the exact stop.'):'No matching stops returned; try an exact stop code or Hebrew city/name.';
 }catch(e){if(g===stopRequests[side])status.textContent='Stop lookup unavailable: '+(e.name==='AbortError'?'timed out':e.message)}
 finally{clearTimeout(timer);if(g===stopRequests[side])$('find'+side).disabled=false}
}
function chosen(side){const v=$('plan'+side+'Stop').value;return /^\d+$/.test(v)?state[side][Number(v)]:null}
const labelTime=(ms,day)=>{const p=parts(ms);return p.time.slice(0,5)+(p.day===day?'':' ('+p.day+')')};
const mins=ms=>Math.round(ms/60000)+' min';
function addText(el,tag,content,cls){const n=document.createElement(tag);n.textContent=content;if(cls)n.className=cls;el.appendChild(n);return n}
function card(t,at,day){
 const c=document.createElement('article');c.className='trip';addText(c,'h3',t.legs.map(x=>x.a.line).join(' → ')+' · '+(t.legs.length===1?'Direct':'One transfer'));
 addText(c,'strong',labelTime(t.dep,day)+' → '+labelTime(t.arr,day)+' · '+mins(t.arr-at)+' total scheduled');
 addText(c,'p','Scheduled time before first departure: '+mins(t.dep-at),'muted');
 for(const [i,l] of t.legs.entries()){
  if(i)addText(c,'p','Transfer at '+l.a.name+' · '+mins(l.a.dep-t.legs[i-1].b.arr)+' scheduled connection','muted');
  addText(c,'p',l.a.line+' · '+l.a.agency+' · '+l.a.name+' '+labelTime(l.a.dep,day)+' → '+l.b.name+' '+labelTime(l.b.arr,day));
  addText(c,'p',mins(l.b.arr-l.a.dep)+' scheduled ride · '+l.a.label,'muted');
  const b=addText(c,'button','Explore line reliability','small secondary');
  b.addEventListener('click',()=>{tab(true);document.dispatchEvent(new CustomEvent('shouldirun:history',{detail:{day,line:l.a.line,operator:l.a.operator,office:l.a.office,dir:l.a.dir,variant:l.a.variant,lineRef:l.a.lineRef,label:l.a.label}}))});
 }$('planCards').appendChild(c);
}
async function plan(){
 resetTrips();const a=chosen('From'),b=chosen('To'),day=$('planDate').value;
 if(!a||!b||a.day!==day||b.day!==day||a.id===b.id||a.code===b.code){$('plannerStatus').textContent='Choose distinct origin and destination stops for this date.';return}
 let at;try{at=localTime(day,$('planTime').value)}catch(e){$('plannerStatus').textContent=e.message;return}
 const g=run;controller=new AbortController();const ctl=controller,timer=setTimeout(()=>ctl.abort(),60000);$('planGo').disabled=true;$('plannerStatus').textContent='Checking exact scheduled departures and arrivals…';
 const q={gtfs_route__date_from:day,gtfs_route__date_to:day,gtfs_route__route_type:3,arrival_time_from:iso(at-900000),order_by:'arrival_time asc',limit:cap};
 try{
  const [ra,rb]=await Promise.all([get('/gtfs_ride_stops/list',{...q,gtfs_stop_ids:a.id,arrival_time_to:iso(at+7200000)},ctl.signal),get('/gtfs_ride_stops/list',{...q,gtfs_stop_ids:b.id,arrival_time_to:iso(at+14400000)},ctl.signal)]);
  if(g!==run)return;const ap=normalized(ra,day,a),bp=normalized(rb,day,b),ds=direct(ap,bp,at);let transfers=[],transferStatus='Transfer search not selected.';
  if($('planTransfers').checked){
   const sa=samples(ap,at,'from'),sb=samples(bp,at,'to'),ids=[...new Set([...sa,...sb].map(x=>x.ride))];
   transferStatus='No transfer candidates in bounded sample.';
   if(ids.length){
    $('plannerStatus').textContent='Checking up to six sampled rides at each endpoint…';
    try{const raw=await get('/gtfs_ride_stops/list',{gtfs_ride_ids:ids.join(','),gtfs_route__date_from:day,gtfs_route__date_to:day,arrival_time_from:iso(at-14400000),arrival_time_to:iso(at+14400000),limit:pathCap},ctl.signal);
     if(raw.length>=pathCap)throw Error('path cap reached');const paths=normalized(raw,day,null).filter(x=>ids.includes(x.ride));transfers=transfer(sa,sb,paths,at);transferStatus='One-transfer sample: '+ids.length+' rides, '+transfers.length+' verified options; not exhaustive.';
    }catch(e){transferStatus='Transfer search unavailable: '+(e.name==='AbortError'?'timed out':e.message)}
   }
  }
  if(g!==run)return;const found=results([...ds,...transfers]);for(const x of found)card(x,at,day);
  $('planCoverage').textContent='Origin '+ra.length+' records; destination '+rb.length+' records. '+(ra.length>=cap||rb.length>=cap?'Partial (record cap reached). ':'Bounded timetable scan. ')+ds.length+' direct options (max 12). '+transferStatus;
  $('plannerStatus').textContent=found.length?'Showing '+found.length+' scheduled options.':'No verified route within the queried dates and time window; not proof that no route exists.';$('planResults').hidden=false;
 }catch(e){if(g===run)$('plannerStatus').textContent='Route lookup unavailable: '+(e.name==='AbortError'?'request timed out':e.message)}
 finally{clearTimeout(timer);if(g===run)$('planGo').disabled=false}
}
$('planGo').addEventListener('click',plan);
})();
