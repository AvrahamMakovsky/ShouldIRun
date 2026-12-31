const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs');
const day='2026-02-22',at=Date.parse(day+'T13:00:00Z'),calls=[],events=[];
function el(){return {value:'',hidden:false,disabled:false,checked:true,children:[],events:{},attrs:{},_t:'',set textContent(x){this._t=x;this.children=[];if(x==='')this.value=''},get textContent(){return this._t},appendChild(x){this.children.push(x);if(x.value!==''&&!this.value)this.value=x.value},addEventListener(n,f){this.events[n]=f},setAttribute(k,v){this.attrs[k]=v}}}
const names=['planDate','planTime','planPanel','historyPanel','planTab','historyTab','planGo','planResults','planCards','plannerStatus','planCoverage','planTransfers','planFrom','planFromCity','planFromStop','fromStatus','findFrom','stopCardsFrom','dirFrom','suggestFrom','planTo','planToCity','planToStop','toStatus','findTo','stopCardsTo','dirTo','suggestTo','clearCatalog','smartPanel','smartCoverage','smartCards','livePanel','liveStatus','liveControls','liveObservations'];
const E=Object.fromEntries(names.map(x=>[x,el()])),A={id:77,code:1094,name:'Origin',city:'ירושלים',date:day},B={id:88,code:3144,name:'Destination',city:'ירושלים',date:day};
function rec(s,id,seq,min){return {id,gtfs_stop_id:s.id,gtfs_ride_id:11,gtfs_ride__gtfs_route_id:11509,gtfs_ride__journey_ref:'trip-11',gtfs_route__line_ref:1234,gtfs_route__operator_ref:16,gtfs_route__route_type:'3',gtfs_route__route_short_name:'509',gtfs_route__route_long_name:'Route A to B',gtfs_route__agency_name:'Superbus',gtfs_route__route_mkt:'11509',gtfs_route__route_direction:'1',gtfs_route__route_alternative:'0',gtfs_stop__date:day,gtfs_route__date:day,gtfs_stop__code:s.code,gtfs_stop__name:s.name,gtfs_stop__city:s.city,stop_sequence:seq,arrival_time:new Date(at+min*60000).toISOString(),departure_time:new Date(at+min*60000).toISOString(),pickup_type:0,drop_off_type:0}}
function response(u){let x=new URL(u);calls.push(x);const q=x.searchParams;if(x.pathname.endsWith('/gtfs_stops/list'))return q.get('code')==='1094'?[A]:[B];if(q.has('gtfs_ride_ids')){assert(q.has('arrival_time_from'));assert(q.has('arrival_time_to'));return [rec(A,1,1,10),rec(B,2,8,36)]}return q.get('gtfs_stop_ids')==='77'?[rec(A,1,1,10)]:[rec(B,2,8,36)]}
const A2={...A,id:78,code:1095,name:'Origin reverse'},B2={...B,id:89,code:3145,name:'Destination reverse'};
const baseResponse=response;let smart=false;
function smartResponse(u){if(!smart)return baseResponse(u);const x=new URL(u),q=x.searchParams;calls.push(x);if(x.pathname.endsWith('/gtfs_stops/list'))return [A,A2,B,B2];const ids=q.get('gtfs_stop_ids')?.split(',')||[];return [...(ids.includes('77')?[rec(A,1,8,10)]:[]),...(ids.includes('78')?[rec(A2,3,1,5)]:[]),...(ids.includes('88')?[rec(B,2,9,36)]:[]),...(ids.includes('89')?[rec(B2,4,7,20)]:[])];}
const fakeNow=Date.parse(day+'T13:20:00Z');
class TestDate extends Date {static now(){return fakeNow}}
const gps={id:200,siri_ride__id:11,siri_route__line_ref:1234,siri_route__operator_ref:16,lat:31.8,lon:35.2,recorded_at_time:day+'T13:19:00Z',siri_snapshot__snapshot_id:day.replace(/-/g,'/')+'/13/19'};
let failLive=false;
const ctx={document:{getElementById:k=>E[k],createElement:el,dispatchEvent:e=>events.push(e)},CustomEvent:class{constructor(type,opt){this.type=type;this.detail=opt.detail}},fetch:async u=>({ok:true,text:async()=>JSON.stringify(new URL(u).pathname.endsWith('/siri_vehicle_locations/list')?(failLive?[{...gps,siri_route__operator_ref:99}]:[gps]):smartResponse(u))}),URL,Intl,Date:TestDate,AbortController,setTimeout,clearTimeout};
vm.runInNewContext(fs.readFileSync('../docs/route-planner.js','utf8'),ctx);
(async()=>{
 E.planDate.value=day;E.planTime.value='15:00';E.planFrom.value='1094';E.planTo.value='3144';
 await E.findFrom.events.click();await E.findTo.events.click();
 assert.match(E.fromStatus.textContent,/1 matching/);assert.match(E.toStatus.textContent,/1 matching/);
 E.planFromStop.value='0';E.planToStop.value='0';
 await E.planGo.events.click();assert.equal(E.planResults.hidden,false);assert.equal(E.planCards.children.length,1);
 const card=E.planCards.children[0];assert.match(card.children[0].textContent,/509 · Direct/);assert.match(card.children[1].textContent,/15:10 → 15:36/);
 assert.equal(E.planGo.disabled,false);assert.match(E.planCoverage.textContent,/1 direct options/);
 const button=card.children.find(x=>x.textContent==='Explore line reliability');button.events.click();assert.equal(E.historyPanel.hidden,false);assert.equal(E.planPanel.hidden,true);assert.equal(events[0].detail.office,'11509');assert.equal(events[0].detail.operator,16);
 E.planTab.events.click();assert.equal(E.planPanel.hidden,false);
 E.planFrom.value='other';E.planFrom.events.input();assert.equal(E.planResults.hidden,true);await E.planGo.events.click();assert.match(E.plannerStatus.textContent,/Choose distinct/);
 smart=true;E.planFromCity.value=E.planToCity.value='ירושלים';E.planFrom.value='Origin';E.planTo.value='Destination';E.planFrom.events.input();E.planTo.events.input();await E.planGo.events.click();
 assert.equal(E.smartPanel.hidden,false);assert.match(E.smartCards.children[0].children[0].textContent,/Best scheduled arrival/);assert.match(E.smartCards.children[0].children[2].textContent,/1095/);assert.match(E.smartCards.children[0].children[3].textContent,/3145/);
 assert.equal(E.planFromStop.value,'');assert.equal(E.planToStop.value,'');
 E.planTransfers.checked=false;await E.smartCards.children[0].children.at(-1).events.click();assert.equal(E.planResults.hidden,false);assert.match(E.planFrom.value,/1095/);assert.match(E.planTo.value,/3145/);
 assert.equal(E.livePanel.hidden,false);assert.equal(E.liveControls.children.length,1);
 await E.liveControls.children[0].events.click();assert.match(E.liveStatus.textContent,/1 fresh GPS reports/);assert.match(E.liveObservations.children[0].children[0].textContent,/60s old at check/);
 assert.match(E.liveObservations.children[0].children[1].href,/openstreetmap/);
 failLive=true;await E.liveControls.children[0].events.click();assert.match(E.liveStatus.textContent,/No fresh verified GPS/);assert.equal(E.liveObservations.children.length,0);
 E.planTime.events.input();assert.equal(E.livePanel.hidden,true);
 console.log('8 recent vehicle UI state, stale/mismatch and map checks passed');
 console.log('9 smart planner UI assertions passed');
 console.log('15 route planner UI assertions passed with synthetic API responses');
})().catch(e=>{console.error(e);process.exitCode=1});
