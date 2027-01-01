import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,readFileSync,existsSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import {execFileSync,spawnSync} from 'node:child_process';
const here=fileURLToPath(new URL('.',import.meta.url)), work=mkdtempSync(join(tmpdir(),'sir-gtfs-'));
let passed=0;const check=(name,fn)=>{fn();console.log('PASS '+name);passed++};
const source=join(work,'input'),root=join(work,'output'),zip=join(work,'synthetic.zip');
const files={
'shapes.txt':'shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nP1,0.1,0.2,1\nP1,0.101,0.202,2\n',
'stop_times.txt':'trip_id,arrival_time,departure_time,stop_id,stop_sequence,pickup_type,drop_off_type,shape_dist_traveled\nT1,08:00:00,08:00:00,101,1,0,0,0\nT1,08:10:00,08:10:00,102,2,0,0,1\nT2,08:01:00,08:01:00,101,1,0,0,0\nT2,07:59:00,07:59:00,102,2,0,0,1\n',
'trips.txt':'trip_id,route_id,service_id,direction_id,shape_id\nT1,11,S1,0,P1\nT2,11,S1,0,P1\n',
'routes.txt':'route_id,route_short_name,route_long_name,route_desc,agency_id,route_type\n11,9,Invented Route,Fixture only,99,3\n',
'calendar.txt':'service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nS1,1,1,1,1,1,1,1,20270101,20270131\n',
'stops.txt':'stop_id,stop_code,stop_name,stop_desc,stop_lat,stop_lon,location_type\n101,101,תחנה צפונית,עיר: עיר דמיונית רציף: 1,0.1,0.2,0\n102,102,תחנה דרומית,עיר: עיר דמיונית רציף: 2,0.101,0.202,0\n',
'translations.txt':'trans_id,lang,translation\nתחנה צפונית,EN,Invented North\nתחנה דרומית,EN,Invented South\nעיר דמיונית,EN,Fiction City\n'
};
const sha=p=>createHash('sha256').update(readFileSync(p)).digest('hex');
const run=(p,h,out)=>spawnSync(process.execPath,[join(here,'build-gtfs.mjs'),p,h,out],{encoding:'utf8',timeout:90000});
const shard=s=>{let v=2166136261;for(let i=0;i<s.length;i++)v=Math.imul(v^s.charCodeAt(i),16777619);return(v>>>0)%256};
try{
 mkdirSync(source);for(const [n,c] of Object.entries(files))writeFileSync(join(source,n),c);
 execFileSync('zip',['-q',zip,...Object.keys(files)],{cwd:source});
 check('wrong SHA does not create output',()=>{let x=run(zip,'0'.repeat(64),root);assert.notEqual(x.status,0);assert.match(x.stderr,/feed hash mismatch/);assert(!existsSync(root));});
 check('build exact feed',()=>{let x=run(zip,sha(zip),root);assert.equal(x.status,0,x.stderr);assert.match(x.stdout,/GTFS_ARTIFACT_READY/);});
 const rec=JSON.parse(readFileSync(join(root,'gtfs-build-receipt.json')));
 check('receipt excludes malformed trip and preserves pin',()=>assert.deepEqual(rec,{schema:1,gtfs_revision:sha(zip),invalid_trips:1,valid_stop_times:2,trip_count:2,data_kind:'STATIC_SNAPSHOT_NOT_LIVE_ETA'}));
 const unzipText=p=>gunzipSync(readFileSync(join(root,p))).toString();
 check('reverse stop index excludes invalid trip',()=>{assert.equal(unzipText('stop-index/'+shard('101')+'.csv.gz'),'101,T1,1,28800,28800,0,0\n');assert.equal(unzipText('stop-index/'+shard('102')+'.csv.gz'),'102,T1,2,29400,29400,0,0\n')});
 check('shape rows preserved',()=>assert.equal(unzipText('shapes/'+shard('P1')+'.csv.gz'),'P1,0.1,0.2,1\nP1,0.101,0.202,2\n'));
 check('bilingual search includes city and both stop names',()=>{const a=JSON.parse(unzipText('metadata/stop-search.json.gz'));assert.equal(a.length,2);assert.equal(a[0].name,'תחנה צפונית');assert.equal(a[0].english,'Invented North');assert.equal(a[0].city_en,'Fiction City');assert.match(a[0].search,/invented north/);});
 check('existing output fails before mutation',()=>{const old=sha(join(root,'gtfs-build-receipt.json'));let x=run(zip,sha(zip),root);assert.notEqual(x.status,0);assert.match(x.stderr,/require new output directory/);assert.equal(sha(join(root,'gtfs-build-receipt.json')),old)});
 check('calendar overrides fail closed',()=>{const z=join(work,'overrides.zip'),out=join(work,'overrides');writeFileSync(join(source,'calendar_dates.txt'),'service_id,date,exception_type\nS1,20270101,2\n');execFileSync('zip',['-q',z,...Object.keys(files),'calendar_dates.txt'],{cwd:source});let x=run(z,sha(z),out);assert.notEqual(x.status,0);assert.match(x.stderr,/unsupported feed schema/);assert(!existsSync(out))});
 check('missing resource fails closed',()=>{const z=join(work,'missing.zip'),out=join(work,'missing');execFileSync('zip',['-q',z,...Object.keys(files).filter(x=>x!=='translations.txt')],{cwd:source});let x=run(z,sha(z),out);assert.notEqual(x.status,0);assert.match(x.stderr,/unsupported feed schema/);assert(!existsSync(out))});
 console.log(`BUILDER_TESTS_PASSED=${passed}`);
}finally{rmSync(work,{recursive:true,force:true})}
