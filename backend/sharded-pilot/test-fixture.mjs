import assert from 'node:assert/strict';import {spawn} from 'node:child_process';import {createInterface} from 'node:readline';import {readFileSync,writeFileSync} from 'node:fs';
const env={...process.env,HOST:'127.0.0.1',PORT:'0'};
let n=0;const manifest=JSON.parse(readFileSync('runtime-data.json'));
const child=spawn(process.execPath,['--max-old-space-size=256','sharded-api.mjs'],{env,stdio:['ignore','pipe','inherit']});
try {let port;for await(const line of createInterface({input:child.stdout})){port=JSON.parse(line).port;break}
 const base='http://127.0.0.1:'+port,post=async (p,x)=>await (await fetch(base+p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(x)})).json();
 let x=await (await fetch(base+'/health')).json();assert.equal(x.data_kind,'SYNTHETIC_TEST_ONLY');assert.equal(x.gtfs_revision,manifest.gtfs_revision);assert.equal(x.invalid_trips,0);n++;
 x=await (await fetch(base+'/direct?from=101&to=102&date=2027-01-01&time=07:59:00')).json();assert.equal(x.routes.length,1);assert.equal(x.routes[0].arr,29400);n++;
 x=await (await fetch(base+'/shape?id=P1')).json();assert.deepEqual(x.coordinates,[[0.2,0.1],[0.202,0.101]]);n++;
 x=await post('/stops',{q:'north fiction'});assert.equal(x.stops[0].id,101);n++;
 x=await post('/nearby',{lat:0.1,lon:0.2});assert.equal(x.stops[0].distance_m,0);n++;
 x=await post('/places',{q:'Invented Park',city:'Fiction City'});assert.equal(x.places[0].label,'Invented Park');assert.match(x.attribution,/Invented/);n++;
} finally {child.kill('SIGTERM');await new Promise(r=>child.on('exit',r))}
writeFileSync('runtime-data.json',JSON.stringify({...manifest,invalid_trips:-1}));try{const invalid=spawn(process.execPath,['sharded-api.mjs'],{env,stdio:'ignore'});const code=await new Promise(r=>invalid.on('exit',r));assert.equal(code,1);n++}finally{writeFileSync('runtime-data.json',JSON.stringify(manifest))}
console.log({passed:n});
