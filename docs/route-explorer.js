'use strict';
/* Public historical route lookup. No credentials, no device location, no live ETA. */
(function(){
const STRIDE='https://open-bus-stride-api.hasadna.org.il';
const MOT='https://data.gov.il/api/3/action/datastore_search';
const RESOURCES={'2025':'084b8e33-e359-47aa-95f7-26782e52c9af','2026':'eafccff0-7552-44ee-8beb-26e5c3d94133'};
const fields='OperatorId,ClusterId,OperatorLineId,OfficeLineId,Direction,LineAlternative,TripId,trip_dt,trip_time,bitzua_history_start_dt,bitzua_history_end_dt';
const goodLine=s=>typeof s==='string'&&/^[0-9A-Za-z\u0590-\u05FF#-]{1,12}$/.test(s);
const dateOk=s=>typeof s==='string'&&/^202[56]-\d\d-\d\d$/.test(s)&&!Number.isNaN(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const id=x=>Number.isSafeInteger(x)&&x>0;
const decimal=s=>typeof s==='string'&&/^\d{1,12}$/.test(s)&&id(Number(s));
const dur=x=>{const t=Math.round(x);return Math.floor(t/60)+'m '+t%60+'s'};
const median=a=>{const n=a.length,v=[...a].sort((x,y)=>x-y);return n%2?v[(n-1)/2]:(v[n/2-1]+v[n/2])/2};
const fq=(base,path,params)=>{const u=new URL(base+path);for(const [k,v] of Object.entries(params))u.searchParams.set(k,String(v));return String(u)};
const fmt=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Jerusalem',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
function localParts(ms){
 const o=Object.fromEntries(fmt.formatToParts(new Date(ms)).map(x=>[x.type,x.value]));
 return {day:o.year+'-'+o.month+'-'+o.day,time:o.hour+':'+o.minute+':'+o.second};
}
function localStamp(s){
 if(typeof s!=='string'||!/^202[56]-\d\d-\d\d \d\d:\d\d:\d\d$/.test(s))throw Error('timestamp');
 const [day,time]=s.split(' ');const ms=Date.parse(day+'T'+time+'Z');if(!Number.isFinite(ms))throw Error('timestamp');
 const matching=[2,3].map(h=>ms-h*3600000).filter(n=>{const a=localParts(n);return a.day===day&&a.time===time});
 if(matching.length!==1)throw Error('ambiguous or nonexistent local time');
 return matching[0];
}
function routesFor(raw,line,day){
 if(!Array.isArray(raw)||raw.length>60)throw Error('invalid route response');
 const m=new Map();
 for(const x of raw){
  if(!x||x.date!==day||x.route_short_name!==line||String(x.route_type)!=='3'||!id(x.id)||!id(x.operator_ref)||!id(x.line_ref)||!decimal(x.route_mkt)||!decimal(x.route_direction)||typeof x.route_alternative!=='string'||x.route_alternative.length>12||typeof x.route_long_name!=='string'||!x.route_long_name||typeof x.agency_name!=='string'||!x.agency_name)continue;
  if(m.has(x.id))throw Error('duplicate route identity');
  m.set(x.id,x);
 }
 return [...m.values()].sort((a,b)=>a.agency_name.localeCompare(b.agency_name)||a.route_long_name.localeCompare(b.route_long_name)||a.route_direction.localeCompare(b.route_direction)||a.route_alternative.localeCompare(b.route_alternative));
}
const samePerformanceRoute=(a,b)=>a.operator_ref===b.operator_ref&&a.route_mkt===b.route_mkt&&a.route_short_name===b.route_short_name&&a.route_direction===b.route_direction&&a.route_alternative===b.route_alternative;
/* Same weekday across weeks; never pool a changed route or incomplete day. */
function comparisonDates(day,count){
 if(!dateOk(day)||![1,3,5].includes(count))throw Error('Invalid date or comparison period');
 const days=Array.from({length:count},(_,i)=>new Date(Date.parse(day)-i*7*86400000).toISOString().slice(0,10));
 if(!days.every(dateOk))throw Error('Comparison extends beyond supported historical datasets');
 return days;
}
function routeForDate(raw,base,day){
 if(!Array.isArray(raw)||raw.length>=60)throw Error('Date catalog capped or unavailable');
 const matches=routesFor(raw,base.route_short_name,day).filter(x=>samePerformanceRoute(x,base));
 if(matches.length!==1)throw Error('Missing or ambiguous route identity on '+day);
 const r=matches[0];
 if(r.line_ref!==base.line_ref||r.route_long_name!==base.route_long_name||r.agency_name!==base.agency_name)throw Error('Route identity changed on '+day);
 return r;
}
function poolDays(days,requested){
 if(!Array.isArray(days)||!Array.isArray(requested)||new Set(requested).size!==requested.length||requested.length>5)throw Error('Invalid comparison input');
 const accepted=[],excluded=[],seen=new Set(),clusters=new Set(),hours=new Map();
 for(const d of days){
  if(!requested.includes(d.day)||seen.has(d.day))throw Error('Duplicate or unrequested date');
  seen.add(d.day);
  if(!d.p?.terminal||!d.s?.terminal||d.p.cluster===null||!d.p.counts.recorded||!d.s.returned||!d.s.hours.size){excluded.push(d.day);continue}
  clusters.add(d.p.cluster);accepted.push(d);
 }
 if(clusters.size>1)throw Error('Ministry cluster changed across dates; no pooling');
 for(const d of accepted){
  for(const h of new Set([...d.p.hours.keys(),...d.s.hours.keys()])){
   if(!hours.has(h))hours.set(h,{recorded:[],scheduled:[],recordedDays:0,scheduledDays:0,dailyBounds:[]});
   const v=hours.get(h),rec=d.p.hours.get(h)||[],plan=d.s.hours.get(h)||[];
   v.recorded.push(...rec);v.scheduled.push(...plan);if(rec.length){v.recordedDays++;v.dailyBounds.push({day:d.day,low:Math.min(...rec),high:Math.max(...rec),n:rec.length})}if(plan.length)v.scheduledDays++;
  }
 }
 return {hours,accepted:accepted.map(x=>x.day),excluded:[...excluded,...requested.filter(x=>!seen.has(x))]};
}
function monthTypical(bounds,month){
 const samples=bounds.filter(x=>x.day.slice(0,7)===month);const n=samples.reduce((a,x)=>a+x.n,0);
 if(samples.length<2||n<10)return null;
 return {low:samples.reduce((a,x)=>a+x.low,0)/samples.length,high:samples.reduce((a,x)=>a+x.high,0)/samples.length,days:samples.length,n};
}
function performanceUrl(r,day){
 if(!dateOk(day)||!goodLine(r.route_short_name)||r.date!==day||!id(r.operator_ref)||!decimal(r.route_mkt)||!decimal(r.route_direction)||typeof r.route_alternative!=='string'||r.route_alternative.length>12)throw Error('invalid route');
 return fq(MOT,'',{resource_id:RESOURCES[day.slice(0,4)],filters:JSON.stringify({OperatorId:r.operator_ref,OperatorLineId:r.route_short_name,OfficeLineId:Number(r.route_mkt),Direction:Number(r.route_direction),LineAlternative:r.route_alternative,trip_dt:day}),fields,sort:'trip_time asc',limit:300});
}
function summarizePerformance(raw,r,day){
 if(!raw||raw.success!==true||raw.result?.resource_id!==RESOURCES[day.slice(0,4)]||!Array.isArray(raw.result.records)||raw.result.records.length>300||!Number.isSafeInteger(raw.result.total)||raw.result.total<raw.result.records.length)throw Error('unexpected Ministry response');
 const rows=raw.result.records,required=fields.split(','),counts={recorded:0,missingBoth:0,incomplete:0,invalid:0,duplicate:0};
 const groups=new Map(),clusters=new Set(),hours=new Map();
 for(const x of rows){
  if(!x||!required.every(k=>Object.prototype.hasOwnProperty.call(x,k))||x.OperatorId!==r.operator_ref||x.OperatorLineId!==r.route_short_name||x.OfficeLineId!==Number(r.route_mkt)||x.Direction!==Number(r.route_direction)||x.LineAlternative!==r.route_alternative||x.trip_dt!==day||!id(x.ClusterId)||!(typeof x.TripId==='number'||typeof x.TripId==='string')||!/^\d{1,15}$/.test(String(x.TripId))||Number(x.TripId)<=0){counts.invalid++;continue}
  clusters.add(x.ClusterId);
  const k=String(x.TripId);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(x);
 }
 if(clusters.size>1)throw Error('Multiple Ministry clusters share this route key; historical records not combined.');
 for(const g of groups.values()){
  if(g.length!==1){counts.duplicate+=g.length;continue}
  const x=g[0],a=x.bitzua_history_start_dt,b=x.bitzua_history_end_dt;
  const missing=v=>v===null||v===undefined||(typeof v==='string'&&(v===''||v.toLowerCase()==='null'));
  if(missing(a)&&missing(b)){counts.missingBoth++;continue}if(missing(a)||missing(b)){counts.incomplete++;continue}
  try{
   if(typeof x.trip_time!=='string'||!/^([01]\d|2[0-3]):[0-5]\d$/.test(x.trip_time))throw Error('invalid time');
   const st=localStamp(a),en=localStamp(b),pl=localStamp(day+' '+x.trip_time+':00'),s=(en-st)/1000;
   if(!Number.isSafeInteger(s)||s<=0||s>43200||Math.abs(st-pl)>43200000)throw Error('invalid duration');
   const hour=Number(x.trip_time.slice(0,2));if(!hours.has(hour))hours.set(hour,[]);hours.get(hour).push(s);counts.recorded++;
  }catch(e){counts.invalid++}
 }
 return {counts,hours,total:raw.result.total,returned:rows.length,terminal:rows.length===raw.result.total,cluster:clusters.size===1?[...clusters][0]:null};
}
function summarizeSchedule(rows,r,day){
 if(!Array.isArray(rows)||rows.length>300)throw Error('unexpected GTFS rides');
 const hours=new Map(),ids=new Map();let invalid=0;
 for(const x of rows){if(x&&id(x.id))ids.set(x.id,(ids.get(x.id)||0)+1)}
 for(const x of rows){
  try{
   if(!x||!id(x.id)||ids.get(x.id)!==1||x.gtfs_route_id!==r.id||x.gtfs_route__date!==day||x.gtfs_route__line_ref!==r.line_ref||x.gtfs_route__operator_ref!==r.operator_ref||x.gtfs_route__route_mkt!==r.route_mkt||x.gtfs_route__route_direction!==r.route_direction||x.gtfs_route__route_alternative!==r.route_alternative)throw Error('route mismatch');
   const st=Date.parse(x.start_time),en=Date.parse(x.end_time);if(!Number.isFinite(st)||!Number.isFinite(en))throw Error('timestamp');
   const lp=localParts(st),s=(en-st)/1000;if(lp.day!==day||!Number.isSafeInteger(s)||s<=0||s>43200)throw Error('duration');
   const h=Number(lp.time.slice(0,2));if(!hours.has(h))hours.set(h,[]);hours.get(h).push(s);
  }catch(e){invalid++}
 }
 return {hours,invalid,returned:rows.length,terminal:rows.length<300};
}
async function getJson(url,signal){
 const response=await fetch(url,{credentials:'omit',referrerPolicy:'no-referrer',signal,headers:{Accept:'application/json'}});
 if(!response.ok)throw Error('Provider returned HTTP '+response.status);
 const text=await response.text();if(text.length>1000000)throw Error('Provider response exceeded bounded size');
 return JSON.parse(text);
}
let catalogSource='';
async function catalogRoutes(line,day,signal){
 const c=typeof globalThis.ShouldIRunCatalog==='object'?globalThis.ShouldIRunCatalog:null,valid=rows=>Array.isArray(rows)&&rows.length>0&&rows.length<60&&routesFor(rows,line,day).length===rows.length;
 const hit=c?.get('routes',day,line,valid);if(hit){catalogSource='Device-cached dated catalog';return hit.rows}
 const rows=await getJson(fq(STRIDE,'/gtfs_routes/list',{date_from:day,date_to:day,route_short_name:line,limit:60}),signal);
 if(valid(rows))c?.put('routes',day,line,rows,valid);catalogSource='Fresh public catalog';return rows;
}
const U={routesFor,performanceUrl,summarizePerformance,summarizeSchedule,localStamp,dateOk,median,samePerformanceRoute,comparisonDates,routeForDate,poolDays,monthTypical};
if(typeof module!=='undefined'&&module.exports)module.exports=U;
if(typeof document==='undefined')return;
const qs=x=>document.getElementById(x);
let generation=0,controller=null,choices=[],currentLine='',currentDay='',searchCapped=false;
function resetResults(){
 qs('exploreResults').hidden=true;qs('exploreRows').textContent='';qs('exploreCoverage').textContent='';
}
function resetAll(){
 generation++;if(controller)controller.abort();
 choices=[];searchCapped=false;qs('exploreSelection').hidden=true;qs('exploreRoute').textContent='';qs('exploreIdentity').textContent='';
 qs('exploreSearch').disabled=false;qs('exploreLoad').disabled=false;qs('exploreCompare').disabled=false;resetResults();
}
function selection(){
 const i=Number(qs('exploreRoute').value);return Number.isSafeInteger(i)&&i>=0&&i<choices.length?choices[i]:null;
}
function describe(r){return r.agency_name+' · '+r.route_long_name+' · route '+r.route_mkt+' / direction '+r.route_direction+' / variant '+(r.route_alternative||'(none)')+' · line ref '+r.line_ref;}
function showIdentity(){
 resetResults();const r=selection();
 qs('exploreIdentity').textContent=r?describe(r):'Select a route.';
}
async function search(){
 resetAll();const line=qs('exploreLine').value.trim(),day=qs('exploreDate').value;
 if(!goodLine(line)||!dateOk(day)){qs('exploreStatus').textContent='Enter a short bus line and a valid 2025 or 2026 historical date.';return}
 currentLine=line;currentDay=day;const g=generation;controller=new AbortController();const ctl=controller;const timeout=setTimeout(()=>ctl.abort(),25000);
 qs('exploreSearch').disabled=true;qs('exploreStatus').textContent='Searching the public GTFS route catalog…';
 try{
  const raw=await catalogRoutes(line,day,ctl.signal);
  if(g!==generation)return;
  choices=routesFor(raw,line,day);searchCapped=raw.length===60;
  if(!choices.length){qs('exploreStatus').textContent='No matching verified bus routes returned for this line/date. Provider coverage may be incomplete.';return}
  const menu=qs('exploreRoute');
  choices.forEach((r,i)=>{const o=document.createElement('option');o.value=String(i);o.textContent=describe(r);menu.appendChild(o)});
  qs('exploreSelection').hidden=false;qs('exploreStatus').textContent=choices.length+' route variants returned from '+new Set(choices.map(x=>x.operator_ref)).size+' operators'+(searchCapped?' (limited to 60 records; more may exist).':'. Choose the exact route. '+catalogSource+'.');showIdentity();
 }catch(e){if(g===generation)qs('exploreStatus').textContent='Route lookup unavailable: '+(e.name==='AbortError'?'request timed out':e.message)+'. No empty-route assumption.'}
 finally{clearTimeout(timeout);if(g===generation)qs('exploreSearch').disabled=false}
}
async function loadDay(){
 const r=selection();resetResults();if(!r||qs('exploreLine').value.trim()!==currentLine||qs('exploreDate').value!==currentDay)return;
 if(searchCapped||choices.filter(x=>samePerformanceRoute(x,r)).length!==1){qs('exploreStatus').textContent='The catalog is capped or multiple GTFS variants share this Ministry route key; observed records cannot safely be assigned.';return}
 generation++;if(controller)controller.abort();const g=generation;controller=new AbortController();const ctl=controller;const timeout=setTimeout(()=>ctl.abort(),30000);
 qs('exploreLoad').disabled=true;qs('exploreCompare').disabled=true;qs('exploreStatus').textContent='Loading exact route/day Ministry records and GTFS timetable…';
 try{
  const settled=await Promise.allSettled([getJson(performanceUrl(r,currentDay),ctl.signal),getJson(fq(STRIDE,'/gtfs_rides/list',{gtfs_route_id:r.id,limit:300}),ctl.signal)]);
  if(g!==generation)return;
  let p=null,s=null,errors=[];
  try{if(settled[0].status==='rejected')throw settled[0].reason;p=summarizePerformance(settled[0].value,r,currentDay)}catch(e){errors.push('Recorded history unavailable: '+e.message)}
  try{if(settled[1].status==='rejected')throw settled[1].reason;s=summarizeSchedule(settled[1].value,r,currentDay)}catch(e){errors.push('Timetable unavailable: '+e.message)}
  if(!p&&!s){qs('exploreStatus').textContent=errors.join(' | ');return}
  const hours=new Set([...(p?.hours.keys()||[]),...(s?.hours.keys()||[])]);
  for(const h of [...hours].sort((a,b)=>a-b)){
   const vals=p?.hours.get(h)||[],plan=s?.hours.get(h)||[];
   const tr=document.createElement('tr');
   const items=[String(h).padStart(2,'0')+':00',plan.length?dur(median(plan))+' ('+plan.length+')':'Unavailable',p?String(vals.length):'Unavailable',vals.length>=3?dur(median(vals)):'Insufficient',vals.length>=3?dur(Math.min(...vals))+' – '+dur(Math.max(...vals)):'Insufficient','Compare weeks'];
   for(const v of items){const td=document.createElement('td');td.textContent=v;tr.appendChild(td)}qs('exploreRows').appendChild(tr);
  }
  const cover=p?'Ministry '+p.returned+'/'+p.total+' records returned; '+p.counts.recorded+' valid recorded whole-route durations, '+p.counts.missingBoth+' both timestamps absent, '+p.counts.incomplete+' incomplete, '+p.counts.invalid+' invalid, '+p.counts.duplicate+' duplicate records. Missing timestamps do not prove cancellation. '+(p.terminal?'Terminal bounded result.':'Partial: cap reached.'):'Recorded data unavailable.';
  const sch=s?' GTFS '+s.returned+' timetable records, '+s.invalid+' rejected. '+(s.terminal?'Bounded result.':'Partial: cap reached.'):' Timetable unavailable.';
  qs('exploreCoverage').textContent=describe(r)+' · '+currentDay+'. '+cover+sch+' '+errors.join(' | ');
  qs('exploreStatus').textContent=hours.size?'Historical result displayed; passenger journey and live ETA unverified.':'No valid hourly records returned; provider coverage uncertain.';
  qs('exploreResults').hidden=false;
 }catch(e){if(g===generation)qs('exploreStatus').textContent='Route-day history unavailable: '+e.message}
 finally{clearTimeout(timeout);if(g===generation){qs('exploreLoad').disabled=false;qs('exploreCompare').disabled=false}}
}
async function loadComparison(){
 const base=selection();resetResults();
 if(!base||qs('exploreLine').value.trim()!==currentLine||qs('exploreDate').value!==currentDay)return;
 if(searchCapped||choices.filter(x=>samePerformanceRoute(x,base)).length!==1){qs('exploreStatus').textContent='Route identity is ambiguous or capped. Comparison unavailable.';return}
 let dates;try{dates=comparisonDates(currentDay,Number(qs('exploreWeeks').value))}catch(e){qs('exploreStatus').textContent=e.message;return}
 generation++;if(controller)controller.abort();const g=generation;controller=new AbortController();const ctl=controller;const timeout=setTimeout(()=>ctl.abort(),60000);
 qs('exploreLoad').disabled=true;qs('exploreCompare').disabled=true;
 const days=[],failures=[];
 try{
  for(const day of dates){
   if(g!==generation)return;
   if(ctl.signal.aborted){failures.push(day+' timed out');continue}
   qs('exploreStatus').textContent='Checking '+day+' ('+(days.length+failures.length+1)+'/'+dates.length+')…';
   try{
    const r=day===currentDay?base:routeForDate(await catalogRoutes(currentLine,day,ctl.signal),base,day);
    const [pr,sr]=await Promise.all([getJson(performanceUrl(r,day),ctl.signal),getJson(fq(STRIDE,'/gtfs_rides/list',{gtfs_route_id:r.id,limit:300}),ctl.signal)]);
    days.push({day,p:summarizePerformance(pr,r,day),s:summarizeSchedule(sr,r,day)});
   }catch(e){failures.push(day+' '+(e.name==='AbortError'?'timed out':e.message))}
  }
  if(g!==generation)return;
  const pooled=poolDays(days,dates);
  for(const h of [...pooled.hours.keys()].sort((a,b)=>a-b)){
   const {recorded:rec,scheduled:plan,recordedDays:rd,scheduledDays:sd,dailyBounds}=pooled.hours.get(h);
   const enough=rec.length>=10&&rd>=2,typical=monthTypical(dailyBounds,currentDay.slice(0,7));
   const values=[String(h).padStart(2,'0')+':00',plan.length?dur(median(plan))+' ('+plan.length+' / '+sd+' days)':'Unavailable',rec.length+' / '+rd+' days',enough?dur(median(rec)):'Insufficient',enough?dur(Math.min(...rec))+' – '+dur(Math.max(...rec)):'Insufficient',typical?dur(typical.low)+' – '+dur(typical.high)+' ('+typical.days+' dates)':'Insufficient'];
   const tr=document.createElement('tr');for(const v of values){const td=document.createElement('td');td.textContent=v;tr.appendChild(td)}qs('exploreRows').appendChild(tr);
  }
  qs('exploreCoverage').textContent=describe(base)+'. Accepted '+pooled.accepted.length+'/'+dates.length+' same-weekday dates: '+(pooled.accepted.join(', ')||'none')+'. Excluded: '+(pooled.excluded.join(', ')||'none')+'. '+(failures.join(' | '))+' Only terminal route-day results pooled. No holiday/service-change adjustment or trip-level pairing.';
  qs('exploreStatus').textContent=pooled.hours.size?'Historical same-weekday sample displayed; not a live forecast.':'No eligible comparable days; no duration estimate.';
  qs('exploreResults').hidden=false;
 }catch(e){if(g===generation)qs('exploreStatus').textContent='Comparison unavailable: '+e.message}
 finally{clearTimeout(timeout);if(g===generation){qs('exploreLoad').disabled=false;qs('exploreCompare').disabled=false}}
}
for(const name of ['exploreLine','exploreDate'])qs(name).addEventListener('input',()=>{resetAll();qs('exploreStatus').textContent='Selection changed. Find routes again.'});
qs('exploreRoute').addEventListener('change',()=>{generation++;if(controller)controller.abort();qs('exploreLoad').disabled=false;qs('exploreCompare').disabled=false;showIdentity();qs('exploreStatus').textContent='Route selected. Load recorded day.'});
qs('exploreWeeks').addEventListener('change',()=>{generation++;if(controller)controller.abort();qs('exploreLoad').disabled=false;qs('exploreCompare').disabled=false;resetResults()});
qs('exploreCompare').addEventListener('click',loadComparison);
qs('exploreSearch').addEventListener('click',search);qs('exploreLoad').addEventListener('click',loadDay);
document.addEventListener('shouldirun:history',async event=>{
 const r=event.detail;if(!r||!goodLine(r.line)||!id(r.operator)||!decimal(r.office)||!decimal(r.dir)||!id(r.lineRef)||typeof r.variant!=='string'||typeof r.label!=='string')return;
 const selectedDate=Date.parse(r.day),today=localParts(Date.now()).day;
 if(!Number.isFinite(selectedDate))return;
 // A trip planned today or in the future is not historical evidence.
 const day=r.day<today?r.day:new Date(selectedDate-7*86400000).toISOString().slice(0,10);
 qs('exploreLine').value=r.line;
 if(!dateOk(day)||day>=today){resetAll();qs('exploreStatus').textContent='Choose a supported earlier historical date for this route.';return}
 qs('exploreDate').value=day;
 await search();
 if(qs('exploreLine').value!==r.line||qs('exploreDate').value!==day)return;
 const match=choices.map((x,i)=>({x,i})).filter(({x})=>x.operator_ref===r.operator&&x.route_mkt===r.office&&x.route_direction===r.dir&&x.route_alternative===r.variant&&x.line_ref===r.lineRef&&x.route_long_name===r.label);
 if(!searchCapped&&match.length===1){qs('exploreRoute').value=String(match[0].i);showIdentity();qs('exploreStatus').textContent='Exact historical route selected. Load a day or compare weeks.'}
 else {qs('exploreStatus').textContent='The selected trip route could not be uniquely matched to this historical date. Choose an appropriate date and route.'}
});
})();
