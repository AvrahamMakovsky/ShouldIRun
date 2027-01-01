// Build one pinned official feed in a new local output directory.
// This is deliberately source-only: the feed and generated data are not published.
import {spawn,execFileSync} from 'node:child_process';
import {createReadStream,createWriteStream,mkdirSync,writeFileSync,copyFileSync,existsSync,rmSync,readFileSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {createGzip} from 'node:zlib';
import {pipeline} from 'node:stream/promises';
const [,,source,expectedSha,output]=process.argv;
if(!source||!output||!/^([a-f0-9]{64})$/.test(expectedSha))throw Error('usage: build-gtfs.mjs ZIP SHA256 NEW_OUTPUT_DIR');
const script=fileURLToPath(new URL('.',import.meta.url));const zip=resolve(source),root=resolve(output);
if(existsSync(root))throw Error('require new output directory');
const sha=createHash('sha256');for await(const b of createReadStream(zip))sha.update(b);const revision=sha.digest('hex');
if(revision!==expectedSha)throw Error('feed hash mismatch');
const files=execFileSync('unzip',['-Z1',zip],{encoding:'utf8'}).trim().split(/\r?\n/);
const needed=['shapes','stop_times','trips','routes','calendar','stops','translations'].map(f=>f+'.txt');
if(files.includes('calendar_dates.txt')||needed.some(f=>files.filter(x=>x===f).length!==1))throw Error('unsupported feed schema: missing/duplicate resource or calendar overrides');
mkdirSync(root,{recursive:false});mkdirSync(join(root,'metadata'));
function run(file,args,cwd=root){
  const out=execFileSync(process.execPath,[join(script,file),...args],{cwd,encoding:'utf8',maxBuffer:1024*1024});
  process.stdout.write(out);return out;
}
async function metadata(name){
  const p=spawn('unzip',['-p',zip,name+'.txt'],{stdio:['ignore','pipe','inherit']});
  const done=new Promise((ok,bad)=>{p.on('error',bad);p.on('close',n=>n===0?ok():bad(Error('unzip '+n)))});
  await Promise.all([pipeline(p.stdout,createGzip({level:6}),createWriteStream(join(root,'metadata',name+'.csv.gz'),{flags:'wx'})),done]);
}
for(const name of ['trips','routes','calendar','stops','translations'])await metadata(name);
run('build-shards.mjs',[zip,root]);
const report=JSON.parse(run('build-stop-index.mjs',[zip,root,'build']).trim());
run('build-stop-search.mjs',[]);
rmSync(join(root,'times'),{recursive:true});
for(const name of ['stops','translations'])rmSync(join(root,'metadata',name+'.csv.gz'));
for(const name of ['sharded-api.mjs','place-search.mjs','Dockerfile'])copyFileSync(join(script,name),join(root,name));
writeFileSync(join(root,'gtfs-build-receipt.json'),JSON.stringify({schema:1,gtfs_revision:revision,invalid_trips:report.invalid,valid_stop_times:report.validStopTimes,trip_count:report.tripCount,data_kind:'STATIC_SNAPSHOT_NOT_LIVE_ETA'}));
console.log(JSON.stringify({status:'GTFS_ARTIFACT_READY',gtfs_revision:revision,invalid_trips:report.invalid,trip_count:report.tripCount}));
