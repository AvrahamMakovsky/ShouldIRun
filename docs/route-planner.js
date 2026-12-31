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
const fold=s=>s.normalize('NFKC').toLocaleLowerCase().replace(/[\u0591-\u05c7]/g,'').replace(/['"׳״]/g,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim();
function nameMatch(name,query){const tokens=fold(query).split(' ').filter(Boolean),words=fold(name).split(' ');return tokens.length>0&&tokens.every(q=>words.some(w=>w.startsWith(q)))}
function coords(x){return typeof x.lat==='number'&&typeof x.lon==='number'&&Number.isFinite(x.lat)&&Number.isFinite(x.lon)&&x.lat>=-90&&x.lat<=90&&x.lon>=-180&&x.lon<=180}
function relative(a,b){if(!coords(a)||!coords(b)||a.id===b.id)return '';const rad=Math.PI/180,y=(a.lat-b.lat)*111195,x=(a.lon-b.lon)*111195*Math.cos((a.lat+b.lat)/2*rad),d=Math.round(Math.hypot(x,y));if(!d)return 'Same mapped location as '+b.code+' (within coordinate precision)';const bearing=(Math.atan2(x,y)/rad+360)%360,dir=['N','NE','E','SE','S','SW','W','NW'][Math.round(bearing/45)%8];return d+' m '+dir+' of stop '+b.code}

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
  seen.add(x.id);if(byCode?String(x.code)!==query:(x.city!==city||!nameMatch(x.name,query)))continue;
  matches.push({id:x.id,code:x.code,name:x.name,city:x.city,day,...(coords(x)?{lat:x.lat,lon:x.lon}:{})});
 }
 return {matches:matches.sort((a,b)=>Number(fold(b.name)===fold(query))-Number(fold(a.name)===fold(query))||a.city.localeCompare(b.city)||a.name.localeCompare(b.name)||a.code-b.code).slice(0,30),partial:rows.length>=4000||matches.length>30,total:matches.length};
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
// Compare the exact matching stop IDs jointly, never infer a walking route from names or coordinates.
function rankPairs(orig,dest,rawA,rawB,day,at){
 const left=orig.slice(0,6),right=dest.slice(0,6),out=[];
 for(const a of left)for(const b of right){
  if(a.id===b.id||a.code===b.code||a.day!==day||b.day!==day)continue;
  const ap=normalized(rawA,day,a),bp=normalized(rawB,day,b),trips=direct(ap,bp,at);
  if(trips.length)out.push({a,b,trip:trips[0],count:trips.length});
 }
 return out.sort((x,y)=>x.trip.arr-y.trip.arr||y.trip.dep-x.trip.dep||x.a.code-y.a.code||x.b.code-y.b.code);
}
function recentReports(rows,route,now){
 if(!Array.isArray(rows)||rows.length>100||!pos(route.lineRef)||!pos(route.operator)||!Number.isFinite(now))throw Error('Invalid recent vehicle response');
 const best=new Map();
 for(const x of rows){
  if(!x||!pos(x.id)||!pos(x.siri_ride__id)||x.siri_route__line_ref!==route.lineRef||x.siri_route__operator_ref!==route.operator||!coords(x))continue;
  const ms=ts(x.recorded_at_time),snapshot=x.siri_snapshot__snapshot_id;
  if(!Number.isFinite(ms)||ms>now||now-ms>300000||typeof snapshot!=='string'||!/^\d{4}\/\d{2}\/\d{2}\/\d{2}\/\d{2}$/.test(snapshot))continue;
  const p=snapshot.split('/'),snap=Date.parse(p.slice(0,3).join('-')+'T'+p.slice(3).join(':')+':00Z');
  if(!Number.isFinite(snap)||snap>now||now-snap>360000||Math.abs(snap-ms)>120000)continue;
  const previous=best.get(x.siri_ride__id),report={ms,lat:x.lat,lon:x.lon};
  if(!previous||ms>previous.ms)best.set(x.siri_ride__id,report);
 }
 return [...best.values()].sort((a,b)=>b.ms-a.ms).slice(0,10);
}
const U={recentReports,rankPairs,dateOk,localTime,filterStops,nameMatch,relative,point,normalized,sameRide,leg,direct,samples,transfer,results};
if(typeof module!=='undefined'&&module.exports)module.exports=U;
if(typeof document==='undefined')return;
const $=id=>document.getElementById(id),state={From:[],To:[]},indexState={From:[],To:[]},autoCity={From:false,To:false},searchPartial={From:false,To:false},stopRequests={From:0,To:0},autoTimers={},directions={},activeOption={From:-1,To:-1},focusSide={From:false,To:false};let run=0,controller=null,stopIndex=null,indexLoad=null;
const indexProvider=globalThis.ShouldIRunStopIndex;
function loadIndex(){if(!indexProvider)return Promise.resolve(null);if(stopIndex)return Promise.resolve(stopIndex);if(!indexLoad)indexLoad=indexProvider.load().then(x=>stopIndex=x).catch(()=>null).finally(()=>indexLoad=null);return indexLoad}
if(indexProvider)loadIndex();
const now=parts(Date.now());$('planDate').value=now.day;$('planTime').value=now.time.slice(0,5);
function tab(history){$('planPanel').hidden=history;$('historyPanel').hidden=!history;$('planTab').setAttribute('aria-selected',String(!history));$('historyTab').setAttribute('aria-selected',String(history))}
$('planTab').addEventListener('click',()=>tab(false));$('historyTab').addEventListener('click',()=>tab(true));
function resetTrips(){if($('livePanel')){$('livePanel').hidden=true;$('liveControls').textContent='';$('liveObservations').textContent='';$('liveStatus').textContent=''}if($('smartPanel')){$('smartPanel').hidden=true;$('smartCards').textContent=''}run++;if(controller)controller.abort();$('planGo').disabled=false;$('planResults').hidden=true;$('planCards').textContent='';$('plannerStatus').textContent='Choose origin and destination.'}
function hideSuggestions(side){$('suggest'+side).hidden=true;$('plan'+side).setAttribute('aria-expanded','false');$('plan'+side).setAttribute('aria-activedescendant','');activeOption[side]=-1}
function clearStop(side){hideSuggestions(side);clearTimeout(autoTimers[side]);stopRequests[side]++;state[side]=[];indexState[side]=[];searchPartial[side]=false;directions[side]=null;$('stopCards'+side).textContent='';$('dir'+side).hidden=true;$('plan'+side+'Stop').textContent='';const o=document.createElement('option');o.value='';o.textContent='Search stops first';$('plan'+side+'Stop').appendChild(o);$(side.toLowerCase()+'Status').textContent='';$('find'+side).disabled=false;resetTrips()}
for(const side of ['From','To']){
 function suggest(){clearStop(side);const q=$('plan'+side).value.trim();if(q.length>=2&&(!/^\d+$/.test(q)||q.length>=4))autoTimers[side]=setTimeout(()=>findStop(side,false),300)}
 $('plan'+side).addEventListener('input',()=>{focusSide[side]=true;if(autoCity[side]){$('plan'+side+'City').value='';autoCity[side]=false}suggest()});$('plan'+side+'City').addEventListener('input',()=>{autoCity[side]=false;suggest()});
 $('plan'+side).addEventListener('focus',()=>{focusSide[side]=true;const day=$('planDate').value,city=$('plan'+side+'City').value.trim();if(indexProvider)loadIndex();else if(dateOk(day)&&text(city,50)&&!/^\d+$/.test($('plan'+side).value.trim()))cityCatalog(day,city).catch(()=>{});if(state[side].length||indexState[side].length)showSuggestions(side)});
 $('plan'+side).addEventListener('blur',()=>{focusSide[side]=false;hideSuggestions(side)});
 $('plan'+side).addEventListener('keydown',e=>{
 const count=(state[side].length||indexState[side].length),open=!$('suggest'+side).hidden;
 if(e.key==='Escape'){hideSuggestions(side);return}
 if(count&&(e.key==='ArrowDown'||e.key==='ArrowUp')){e.preventDefault();if(!open)showSuggestions(side);activeOption[side]=activeOption[side]<0?(e.key==='ArrowDown'?0:count-1):(activeOption[side]+(e.key==='ArrowDown'?1:-1)+count)%count;highlight(side);return}
 if(e.key==='Enter'){e.preventDefault();if(open&&activeOption[side]>=0)chooseSuggestion(side,activeOption[side]);else if(open&&count===1)chooseSuggestion(side,0);else findStop(side)}
 });
 $('plan'+side+'Stop').addEventListener('change',()=>{resetTrips();renderStops(side)});
 $('find'+side).addEventListener('click',()=>findStop(side));$('dir'+side).addEventListener('click',()=>compareDirections(side));
}
$('planDate').addEventListener('input',()=>{for(const side of ['From','To']){const prior=chosen(side);if(prior){$('plan'+side).value=String(prior.code);if(autoCity[side]){$('plan'+side+'City').value='';autoCity[side]=false}}clearStop(side)}});$('planTime').addEventListener('input',()=>{resetTrips();for(const side of ['From','To']){directions[side]=null;renderStops(side)}});$('planTransfers').addEventListener('change',resetTrips);
let cacheEpoch=0;const cache=new Map(), pending=new Map(),catalogSource=new Map(),catalog=typeof globalThis.ShouldIRunCatalog==='object'?globalThis.ShouldIRunCatalog:null;
const validCity=(rows,day,city)=>Array.isArray(rows)&&rows.length>0&&rows.length<4000&&rows.every(x=>x&&x.date===day&&x.city===city&&pos(x.id)&&pos(x.code)&&text(x.name)&&coords(x));
$('clearCatalog').addEventListener('click',()=>{cacheEpoch++;cache.clear();pending.clear();catalogSource.clear();catalog?.clear();$('plannerStatus').textContent='Public catalog cache cleared.'});

async function cityCatalog(day,city){
 const key=day+'|'+city,valid=rows=>validCity(rows,day,city);const m=cache.get(key);if(m&&Date.now()-m.saved<21600000&&valid(m.rows)){catalogSource.set(key,'Memory catalog');return m.rows}const stored=catalog?.get('stops',day,city,valid);if(stored){cache.set(key,stored);catalogSource.set(key,'Device-cached catalog');return stored.rows}if(pending.has(key))return pending.get(key);
 const epoch=cacheEpoch,ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),30000);
 const p=get('/gtfs_stops/list',{date_from:day,date_to:day,limit:4000,city},ctl.signal).then(rows=>{catalogSource.set(key,'Fresh public catalog');if(epoch===cacheEpoch&&valid(rows)){if(cache.size>=4)cache.delete(cache.keys().next().value);cache.set(key,{rows,saved:Date.now()});catalog?.put('stops',day,city,rows,valid)}return rows}).finally(()=>{clearTimeout(timer);if(pending.get(key)===p)pending.delete(key)});
 pending.set(key,p);return p;
}
function highlight(side){const nodes=$('suggest'+side).children;for(let i=0;i<nodes.length;i++)nodes[i].setAttribute('aria-selected',String(i===activeOption[side]));$('plan'+side).setAttribute('aria-activedescendant',activeOption[side]>=0?'suggest'+side+'-'+activeOption[side]:'');if(activeOption[side]>=0)nodes[activeOption[side]]?.scrollIntoView?.({block:'nearest'})}
function alias(r){return stopIndex?.exact(r)||r}
function stopLabel(r){const v=alias(r);return v.name+(v.english&&v.english!==v.name?' / '+v.english:'')+' · '+v.code}
function cityLabel(r){const v=alias(r);return v.city+(v.cityEnglish&&v.cityEnglish!==v.city?' / '+v.cityEnglish:'')}
function selectedCity(side,r){if(!$('plan'+side+'City').value.trim()||autoCity[side]){$('plan'+side+'City').value=r.city;autoCity[side]=true}}
function selectStop(side,i){const r=state[side][i];if(!r)return;$('plan'+side+'Stop').value=String(i);$('plan'+side).value=stopLabel(r);selectedCity(side,r);hideSuggestions(side);resetTrips();renderStops(side)}
function chooseSuggestion(side,i){return state[side].length?selectStop(side,i):selectIndexStop(side,i)}
function setDatedMatches(side,matches,partial){state[side]=matches;searchPartial[side]=partial;const menu=$('plan'+side+'Stop');menu.textContent='';const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent=matches.length>1?'Choose the exact stop':'Select a stop';menu.appendChild(placeholder);
for(const [i,x] of matches.entries()){const o=document.createElement('option');o.value=String(i);o.textContent=stopLabel(x)+' · '+cityLabel(x);menu.appendChild(o)}menu.value='';renderStops(side)}
function boundMatches(raw,r,day){return filterStops(raw,String(r.code),day,'').matches.filter(x=>x.city===r.city&&x.name===r.name)}
async function selectIndexStop(side,i){
 const r=indexState[side][i];if(!r)return;
 const day=$('planDate').value,g=++stopRequests[side],status=$(side.toLowerCase()+'Status'),ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),20000);
 clearTimeout(autoTimers[side]);hideSuggestions(side);status.textContent='Verifying '+r.code+' on '+day+'…';$('find'+side).disabled=true;$('planGo').disabled=true;
 try{const raw=await get('/gtfs_stops/list',{date_from:day,date_to:day,limit:10,code:r.code},ctl.signal);
 if(g!==stopRequests[side]||day!==$('planDate').value)return;
 const found=boundMatches(raw,r,day);if(found.length!==1||raw.length>=10){status.textContent='Could not verify this exact stop on the selected date. Try another result or enter its code.';return}
 indexState[side]=[];setDatedMatches(side,found,false);selectStop(side,0);status.textContent='Stop verified for '+day+'.';
 }catch(e){if(g===stopRequests[side])status.textContent='Stop verification unavailable: '+(e.name==='AbortError'?'timed out':e.message)}
 finally{clearTimeout(timer);if(g===stopRequests[side]){$('find'+side).disabled=false;$('planGo').disabled=false}}
}
async function resolveIndexCandidates(side,day){
 const rows=indexState[side].slice(0,30);if(!rows.length)return;
 const g=stopRequests[side],status=$(side.toLowerCase()+'Status'),cities=[...new Set(rows.map(x=>x.city))].slice(0,4);
 status.textContent='Checking matching stops against the selected service date…';
 const results=await Promise.allSettled(cities.map(c=>cityCatalog(day,c)));if(g!==stopRequests[side]||day!==$('planDate').value)return;
 const map=new Map(cities.map((c,i)=>[c,results[i].status==='fulfilled'?results[i].value:[]]));
 const found=[],seen=new Set();for(const r of rows){const raw=map.get(r.city)||[],matches=boundMatches(raw,r,day);if(matches.length===1&&!seen.has(matches[0].id)){seen.add(matches[0].id);found.push(matches[0])}}
 const partial=searchPartial[side]||results.some(x=>x.status==='rejected'||x.value?.length>=4000)||rows.some(r=>!cities.includes(r.city))||found.length!==rows.length;
 if(!found.length){status.textContent='No suggested stop was verified for this date. Select a suggestion to check its exact code; results may be incomplete.';return}
 setDatedMatches(side,found,partial);status.textContent=found.length+' verified dated stop matches'+(partial?' (limited sample).':'');if(focusSide[side])showSuggestions(side)
}
function showSuggestions(side){
 const box=$('suggest'+side),items=state[side].length?state[side]:indexState[side];box.textContent='';if(!items.length){hideSuggestions(side);return}
 activeOption[side]=-1;
 for(const [i,r] of items.entries()){
  const b=addText(box,'button',stopLabel(r),'suggestion');b.id='suggest'+side+'-'+i;b.type='button';b.tabIndex=-1;b.setAttribute('role','option');b.setAttribute('aria-selected','false');
  addText(b,'small',cityLabel(r)+(i&&relative(r,items[0])?' · '+relative(r,items[0]):''));
  b.addEventListener('pointerdown',e=>e.preventDefault());b.addEventListener('mousedown',e=>e.preventDefault());b.addEventListener('click',()=>chooseSuggestion(side,i));
 }
 box.hidden=false;$('plan'+side).setAttribute('aria-expanded','true');
}
function renderStops(side){
 const box=$('stopCards'+side),menu=$('plan'+side+'Stop'),items=state[side];box.textContent='';
 const selected=Number(menu.value),showAll=!!directions[side],visible=showAll?items.slice(0,8):menu.value!==''&&items[selected]?[items[selected]]:[];
 for(const r of visible){const i=items.indexOf(r);
  const card=document.createElement('div');card.className='stopChoice';addText(card,'strong',stopLabel(r));
  addText(card,'p',cityLabel(r)+(i&&relative(r,items[0])?' · '+relative(r,items[0]):''),'muted');
  if(coords(r)){const link=addText(card,'a','View exact stop on map');link.href='https://www.openstreetmap.org/?mlat='+r.lat+'&mlon='+r.lon+'#map=19/'+r.lat+'/'+r.lon;link.target='_blank';link.rel='noopener noreferrer'}
  const d=directions[side]?.get(r.id);if(d){addText(card,'p',d.length?d.join(' • '):'No matching scheduled departures/arrivals returned in the checked window.','muted')}
  if(showAll&&menu.value!==String(i)){const pick=addText(card,'button','Choose this stop','small');pick.type='button';pick.addEventListener('click',()=>selectStop(side,i))}else if(menu.value===String(i))addText(card,'p','Selected stop','muted');box.appendChild(card);
 }
 if(showAll&&items.length>visible.length)addText(box,'p','More matches in the search dropdown. Refine your text to compare directions.','muted');
 $('dir'+side).hidden=items.length<1;
}
async function compareDirections(side){
 const g=stopRequests[side],items=state[side].slice(0,8),day=$('planDate').value,status=$(side.toLowerCase()+'Status');let at;
 try{at=localTime(day,$('planTime').value)}catch(e){status.textContent=e.message;return}if(!items.length)return;
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),30000);$('dir'+side).disabled=true;status.textContent='Checking scheduled directions for the displayed stops…';
 try{const raw=await get('/gtfs_ride_stops/list',{gtfs_stop_ids:items.map(x=>x.id).join(','),gtfs_route__date_from:day,gtfs_route__date_to:day,gtfs_route__route_type:3,arrival_time_from:iso(at-900000),arrival_time_to:iso(at+5400000),order_by:'arrival_time asc',limit:300},ctl.signal);
 if(g!==stopRequests[side]||day!==$('planDate').value||at!==localTime(day,$('planTime').value))return;
 const map=new Map();for(const stop of items){const rows=normalized(raw,day,stop).filter(x=>side==='From'?x.pick&&x.dep>=at:x.drop&&x.arr>=at);const unique=new Map();for(const x of rows){const key=x.route;if(!unique.has(key))unique.set(key,x.line+' '+x.agency+' · '+x.label+' · '+labelTime(side==='From'?x.dep:x.arr,day))}map.set(stop.id,[...unique.values()].slice(0,4))}
 directions[side]=map;renderStops(side);status.textContent='Scheduled '+(side==='From'?'departures':'arrivals')+' within 90 minutes; '+(raw.length>=300?'partial (cap reached).':'bounded sample.')+' Not live vehicle direction.';
 }catch(e){if(g===stopRequests[side])status.textContent='Direction lookup unavailable: '+e.message}
 finally{clearTimeout(timer);$('dir'+side).disabled=false}
}

async function findStop(side, explicit=true){
 const query=$('plan'+side).value.trim(),city=$('plan'+side+'City').value.trim(),day=$('planDate').value,code=/^\d{1,10}$/.test(query),status=$(side.toLowerCase()+'Status');
 clearStop(side);const g=stopRequests[side];if(!dateOk(day)||!text(query,80)||(!code&&query.length<2)){status.textContent='Enter at least two letters of a stop name, or its stop code.';return}
 $('find'+side).disabled=true;status.textContent='Searching dated stop catalog…';
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),30000);try{
  const key=day+'|'+city;
  if(!code&&indexProvider){
   const idx=await loadIndex();if(g!==stopRequests[side])return;
   if(idx){const m=idx.search(query,city,chosen(side==='From'?'To':'From')?.city||'');indexState[side]=m.matches;searchPartial[side]=m.partial;
    if(m.matches.length){if(focusSide[side]||explicit)showSuggestions(side);status.textContent=m.total+' matching stops'+(m.partial?' (showing first 30; add a city or more letters).':'. Choose a suggestion, or find routes to compare matches.');return}
    if(!city){status.textContent='No indexed stop matches. Refine the name, add a city, or try a stop code.';return}
   }else if(!city){status.textContent='Nationwide index unavailable. Enter a stop code or a Hebrew city and name.';return}
  }
  if(!code&&!text(city,50)){status.textContent='Enter a stop code or a Hebrew city and name.';return}
  let rows;if(code){const m=cache.get(day+'|'+city),stored=catalog?.get('stops',day,city,r=>validCity(r,day,city)),candidate=m&&Date.now()-m.saved<21600000?m:stored;const local=candidate?.rows.filter(x=>String(x.code)===query)||[];rows=local.length?local:await get('/gtfs_stops/list',{date_from:day,date_to:day,limit:10,code:query},ctl.signal)}else rows=await cityCatalog(day,city);
  if(g!==stopRequests[side])return;
  const m=filterStops(rows,query,day,city);if(code&&rows.length>=10)m.partial=true;setDatedMatches(side,m.matches,m.partial);if(focusSide[side]||explicit)showSuggestions(side);status.textContent=m.matches.length?m.matches.length+' matching stops'+(m.partial?' (limited search; refine the name)':'. Choose from the suggestions.')+(!code&&catalogSource.has(key)?' '+catalogSource.get(key)+'.':''):'No matching stops returned; try an exact stop code or Hebrew city/name.';
 }catch(e){if(g===stopRequests[side])status.textContent='Stop lookup unavailable: '+(e.name==='AbortError'?'timed out':e.message)}
 finally{clearTimeout(timer);if(g===stopRequests[side])$('find'+side).disabled=false}
}
function chosen(side){const v=$('plan'+side+'Stop').value;return /^\d+$/.test(v)?state[side][Number(v)]:null}
const labelTime=(ms,day)=>{const p=parts(ms);return p.time.slice(0,5)+(p.day===day?'':' ('+p.day+')')};
const mins=ms=>Math.round(ms/60000)+' min';
function addText(el,tag,content,cls){const n=document.createElement(tag);n.textContent=content;if(['p','strong','small','h3'].includes(tag))n.setAttribute('dir','auto');if(cls)n.className=cls;el.appendChild(n);return n}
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
async function recommend(day,at){
 const a=chosen('From'),b=chosen('To'),left=a?[a]:state.From.slice(0,6),right=b?[b]:state.To.slice(0,6);
 if(!left.length||!right.length){$('plannerStatus').textContent='Choose distinct origin and destination stops for this date.';return}
 const g=run,ctl=new AbortController();controller=ctl;const timer=setTimeout(()=>ctl.abort(),45000);$('planGo').disabled=true;$('plannerStatus').textContent='Comparing matching stops and their scheduled routes…';
 const q={gtfs_route__date_from:day,gtfs_route__date_to:day,gtfs_route__route_type:3,arrival_time_from:iso(at-900000),order_by:'arrival_time asc',limit:pathCap};
 try{
  const [ra,rb]=await Promise.all([get('/gtfs_ride_stops/list',{...q,gtfs_stop_ids:left.map(x=>x.id).join(','),arrival_time_to:iso(at+7200000)},ctl.signal),get('/gtfs_ride_stops/list',{...q,gtfs_stop_ids:right.map(x=>x.id).join(','),arrival_time_to:iso(at+14400000)},ctl.signal)]);
  if(g!==run)return;
  const ranked=rankPairs(left,right,ra,rb,day,at);
  const limited=(state.From.length>6||searchPartial.From)&&!a||(state.To.length>6||searchPartial.To)&&!b||ra.length>=pathCap||rb.length>=pathCap;
  $('smartPanel').hidden=false;
  $('smartCoverage').textContent=(limited?'Limited sample. ':'')+'Compared '+left.length+' boarding × '+right.length+' arrival stops. Ranked by earliest scheduled arrival on a direct bus; walking time and live delays are not included.';
  $('plannerStatus').textContent=ranked.length?'Choose a recommended stop pair below or select stops manually.':'No verified direct option among these matches. Choose stops manually to check transfers, or refine the names.';
  for(const [i,v] of ranked.slice(0,3).entries()){
   const card=document.createElement('article');card.className='trip';
   addText(card,'h3',i===0?'Best scheduled arrival':'Alternative '+(i+1));
   const l=v.trip.legs[0];
   addText(card,'strong',l.a.line+' · '+l.a.agency+' · '+labelTime(v.trip.dep,day)+' → '+labelTime(v.trip.arr,day)).setAttribute('dir','ltr');
   addText(card,'p','Board: '+v.a.name+' · '+v.a.code+' ('+v.a.city+')');
   addText(card,'p','Get off: '+v.b.name+' · '+v.b.code+' ('+v.b.city+')');
   if(coords(v.a)&&coords(v.b)){addText(card,'p','Check the exact stop locations before travelling.','muted')}
   const button=addText(card,'button',i===0?'Use recommended stops':'Use these stops','small');
   button.type='button';button.addEventListener('click',()=>{if(g!==run)return;selectStop('From',state.From.indexOf(v.a));selectStop('To',state.To.indexOf(v.b));return plan()});
   $('smartCards').appendChild(card);
  }
  if(!ranked.length){for(const side of ['From','To']){if(!chosen(side)&&state[side].length)showSuggestions(side)}}
 }catch(e){if(g===run)$('plannerStatus').textContent='Stop comparison unavailable: '+(e.name==='AbortError'?'timed out':e.message)+'. Choose stops manually.'}
 finally{clearTimeout(timer);if(g===run)$('planGo').disabled=false}
}
let liveRequest=0;
async function loadLive(route,day){
 if(day!==parts(Date.now()).day)return;
 const g=run,request=++liveRequest,ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),20000),status=$('liveStatus'),box=$('liveObservations');
 status.textContent='Checking recent vehicle reports for '+route.line+' · '+route.agency+'…';box.textContent='';
 const now=Date.now();
 try{
  const raw=await get('/siri_vehicle_locations/list',{siri_routes__line_ref:route.lineRef,siri_routes__operator_ref:route.operator,recorded_at_time_from:iso(now-600000),recorded_at_time_to:iso(now),order_by:'recorded_at_time desc',limit:100},ctl.signal);
  if(g!==run||request!==liveRequest)return;
  const observed=Date.now(),valid=recentReports(raw,route,observed);
  status.textContent=valid.length?route.line+' · '+route.agency+': '+valid.length+' fresh GPS reports from distinct rides'+(raw.length>=100?' (sample capped)':'')+'. Checked '+parts(observed).time+' Israel time. Not an arrival prediction; direction and exact departure are unverified.':'No fresh verified GPS report returned for this operator and line reference. This does not mean the buses are absent.';
  for(const v of valid){const item=document.createElement('div');item.className='stopChoice';addText(item,'strong','Observed '+parts(v.ms).time+' Israel time · '+Math.floor((observed-v.ms)/1000)+'s old at check').setAttribute('dir','ltr');
   const link=addText(item,'a','View reported position on map');link.href='https://www.openstreetmap.org/?mlat='+v.lat+'&mlon='+v.lon+'#map=17/'+v.lat+'/'+v.lon;link.target='_blank';link.rel='noopener noreferrer';box.appendChild(item)}
 }catch(e){if(g===run&&request===liveRequest)status.textContent='Recent vehicle reports unavailable: '+(e.name==='AbortError'?'timed out':e.message)}
 finally{clearTimeout(timer)}
}
function renderLive(trips,day){
 if(!$('livePanel')||day!==parts(Date.now()).day||!trips.length)return;
 const unique=new Map();
 for(const t of trips)for(const l of t.legs){const r=l.a,k=r.operator+':'+r.lineRef;if(!unique.has(k))unique.set(k,r)}
 $('livePanel').hidden=false;
 for(const r of [...unique.values()].slice(0,6)){const b=addText($('liveControls'),'button','Check '+r.line+' · '+r.agency,'small secondary');b.type='button';b.addEventListener('click',()=>loadLive(r,day))}
}
async function plan(){
 // If typing has not populated the catalog yet, load the entered query first.
 const snapshot=()=>['planDate','planTime','planFrom','planTo','planFromCity','planToCity'].map(id=>$(id).value).join('\u0000');
 const initial=snapshot();
 for(const side of ['From','To']){if(!state[side].length&&!indexState[side].length&&$('plan'+side).value.trim().length>=2){await findStop(side,false);if(initial!==snapshot())return}if(!state[side].length&&indexState[side].length){await resolveIndexCandidates(side,$('planDate').value);if(initial!==snapshot())return}}
 resetTrips();const day=$('planDate').value;let at;
 try{at=localTime(day,$('planTime').value)}catch(e){$('plannerStatus').textContent=e.message;return}
 for(const side of ['From','To'])if(!chosen(side)&&state[side].length===1&&!searchPartial[side])selectStop(side,0);
 if((!chosen('From')||!chosen('To'))&&state.From.length&&state.To.length)return recommend(day,at);
 const a=chosen('From'),b=chosen('To');
 if(!a||!b||a.day!==day||b.day!==day||a.id===b.id||a.code===b.code){$('plannerStatus').textContent='Choose distinct origin and destination stops for this date.';return}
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
  if(g!==run)return;const found=results([...ds,...transfers]);for(const x of found)card(x,at,day);renderLive(found,day);
  $('planCoverage').textContent='Origin '+ra.length+' records; destination '+rb.length+' records. '+(ra.length>=cap||rb.length>=cap?'Partial (record cap reached). ':'Bounded timetable scan. ')+ds.length+' direct options (max 12). '+transferStatus;
  $('plannerStatus').textContent=found.length?'Showing '+found.length+' scheduled options.':'No verified route within the queried dates and time window; not proof that no route exists.';$('planResults').hidden=false;
 }catch(e){if(g===run)$('plannerStatus').textContent='Route lookup unavailable: '+(e.name==='AbortError'?'request timed out':e.message)}
 finally{clearTimeout(timer);if(g===run)$('planGo').disabled=false}
}
$('planGo').addEventListener('click',plan);
})();
