import {mkdirSync,writeFileSync} from 'node:fs';
import {gzipSync} from 'node:zlib';
import {createHash} from 'node:crypto';
const h=s=>{let v=2166136261;for(let i=0;i<s.length;i++)v=Math.imul(v^s.charCodeAt(i),16777619);return (v>>>0)%256};
const gz=(p,s)=>writeFileSync(p,gzipSync(s));
for(const d of ['metadata','shapes','stop-index','place-index'])mkdirSync(d,{recursive:true});
const trips='trip_id,route_id,service_id,direction_id,shape_id\nT1,11,S1,0,P1\n';
gz('metadata/trips.csv.gz',trips);
gz('metadata/routes.csv.gz','route_id,route_short_name,route_long_name,route_desc,agency_id,route_type\n11,9,Invented Route,Fixture only,99,3\n');
gz('metadata/calendar.csv.gz','service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,1,1,20270101,20270131\n');
let stops=[{id:101,code:'101',name:'Invented North',english:'Invented North',city:'Fiction City',city_en:'Fiction City',lat:0.1,lon:0.2,search:'invented north fiction city 101'},{id:102,code:'102',name:'Invented South',english:'Invented South',city:'Fiction City',city_en:'Fiction City',lat:0.101,lon:0.202,search:'invented south fiction city 102'}];
gz('metadata/stop-search.json.gz',JSON.stringify(stops));
for(let i=0;i<256;i++){gz('shapes/'+i+'.csv.gz',i===h('P1')?'P1,0.1,0.2,1\nP1,0.101,0.202,2\n':'');gz('stop-index/'+i+'.csv.gz',(i===h('101')?'101,T1,1,28800,28800,0,0\n':'')+(i===h('102')?'102,T1,2,29400,29400,0,0\n':''))}
const place=[1,'node',1,'Invented Park','','Invented Park','Fiction City','tourism:park',0.1,0.2,'mapped_point','invented park fiction city'];
writeFileSync('place-index/manifest.json',JSON.stringify({tiles:{fixture:{min_lat:0,max_lat:1,min_lon:0,max_lon:1}}}));
gz('place-index/fixture.jsonl.gz',JSON.stringify(place)+'\n');
gz('place-index/localities.json.gz',JSON.stringify([[2,'node',2,'Fiction City','','Fiction City','Fiction City','place:city',0.1,0.2,'mapped_point','fiction city']]));
const revision=createHash('sha256').update(trips).digest('hex');
writeFileSync('runtime-data.json',JSON.stringify({schema:1,gtfs_revision:revision,osm_revision:'2027-01-01',invalid_trips:0,data_kind:'SYNTHETIC_TEST_ONLY'}));
