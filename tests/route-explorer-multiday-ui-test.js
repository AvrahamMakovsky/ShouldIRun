const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const day='2026-02-22',week='2026-02-15',older='2026-02-08',calls=[];
const route={id:123,date:day,line_ref:20272,operator_ref:16,route_short_name:'509',route_long_name:'Har Hotzvim → Malha',route_mkt:'11509',route_direction:'1',route_alternative:'0',agency_name:'Superbus',route_type:'3'};
function node(){return {value:'',hidden:false,disabled:false,children:[],events:{},_t:'',set textContent(t){this._t=t;this.children=[]},get textContent(){return this._t},appendChild(x){this.children.push(x)},addEventListener(k,f){this.events[k]=f}}}
const names=['exploreLine','exploreDate','exploreSearch','exploreStatus','exploreRoute','exploreSelection','exploreIdentity','exploreLoad','exploreResults','exploreRows','exploreCoverage','exploreWeeks','exploreCompare'];
const el=Object.fromEntries(names.map(x=>[x,node()]));el.exploreLine.value='509';el.exploreDate.value=day;el.exploreRoute.value='0';el.exploreWeeks.value='3';
const idByDate={[day]:123,[week]:124,[older]:125};
let ambiguous=false;
function result(url){
 const u=new URL(url);calls.push(u);const q=u.searchParams;
 if(u.pathname.endsWith('/gtfs_routes/list')){
  const d=q.get('date_from');if(d===older)return [{...route,date:d,id:125,line_ref:999}];
  return [{...route,date:d,id:idByDate[d]},...(ambiguous&&d===week?[{...route,date:d,id:555}]:[])];
 }
 if(u.pathname.endsWith('/gtfs_rides/list')){
  const rid=Number(q.get('gtfs_route_id')),d=Object.keys(idByDate).find(k=>idByDate[k]===rid);
  return Array.from({length:6},(_,i)=>({id:100+i,gtfs_route_id:rid,gtfs_route__date:d,gtfs_route__line_ref:20272,gtfs_route__operator_ref:16,gtfs_route__route_mkt:'11509',gtfs_route__route_direction:'1',gtfs_route__route_alternative:'0',start_time:d+'T13:10:00+00:00',end_time:d+'T13:35:00+00:00'}));
 }
 const f=JSON.parse(q.get('filters')),d=f.trip_dt;
 assert.equal(f.OperatorId,16);assert.equal(f.OfficeLineId,11509);assert.equal(f.Direction,1);assert.equal(f.LineAlternative,'0');
 return {success:true,result:{resource_id:q.get('resource_id'),total:6,records:Array.from({length:6},(_,i)=>({OperatorId:16,ClusterId:10,OperatorLineId:'509',OfficeLineId:11509,Direction:1,LineAlternative:'0',TripId:100+i,trip_dt:d,trip_time:'15:10',bitzua_history_start_dt:d+' 15:10:00',bitzua_history_end_dt:d+(d===day?' 15:30:00':' 15:50:00')}))}};
}
const sandbox={document:{getElementById:k=>el[k],createElement:node,addEventListener(){}},fetch:async u=>({ok:true,text:async()=>JSON.stringify(result(u))}),URL,Intl,Date,AbortController,setTimeout,clearTimeout};
vm.runInNewContext(fs.readFileSync('../docs/route-explorer.js','utf8'),sandbox);
(async()=>{
 await el.exploreSearch.events.click();assert.equal(el.exploreSelection.hidden,false);
 await el.exploreCompare.events.click();assert.equal(el.exploreResults.hidden,false);assert.match(el.exploreCoverage.textContent,/Accepted 2\/3/);assert.match(el.exploreCoverage.textContent,/Excluded: 2026-02-08/);
 assert.deepEqual(el.exploreRows.children[0].children.map(x=>x.textContent),['15:00','25m 0s (12 / 2 days)','12 / 2 days','30m 0s','20m 0s – 40m 0s','30m 0s – 30m 0s (2 dates)']);
 assert.equal(el.exploreCompare.disabled,false);assert.equal(el.exploreLoad.disabled,false);
 assert.equal(calls.filter(u=>u.hostname==='data.gov.il').length,2);
 assert(!calls.some(u=>u.searchParams.get('filters')?.includes(older)));
 ambiguous=true;await el.exploreCompare.events.click();assert.match(el.exploreCoverage.textContent,/Accepted 1\/3/);assert.equal(el.exploreRows.children[0].children[3].textContent,'Insufficient');
 el.exploreWeeks.value='5';el.exploreWeeks.events.change();assert.equal(el.exploreResults.hidden,true);
 console.log('12 multi-week UI fake-DOM integration checks passed');
})().catch(e=>{console.error(e);process.exitCode=1});
