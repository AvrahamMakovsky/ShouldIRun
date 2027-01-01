import {createServer} from 'node:http';
import {readFileSync,createReadStream} from 'node:fs';
import {gunzipSync,createGunzip} from 'node:zlib';
import {createInterface} from 'node:readline';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('.',import.meta.url)), N=256;
const hash=s=>{let h=2166136261;for(let i=0;i<s.length;i++)h=Math.imul(h^s.charCodeAt(i),16777619);return(h>>>0)%N};
function csv(s){let a=[],v='',q=false;for(let i=0;i<s.length;i++){const c=s[i];if(q){if(c==='"'&&s[i+1]==='"'){v+='"';i++}else if(c==='"')q=false;else v+=c}else if(c===','){a.push(v);v=''}else if(c==='"'&&v==='')q=true;else v+=c}if(q)throw Error('invalid CSV');a.push(v);return a}
async function rows(file,fn){let h;const input=createReadStream(join(root,'metadata',file+'.csv.gz')).pipe(createGunzip());for await(const line of createInterface({input,crlfDelay:Infinity})){if(!h){h=csv(line.replace(/^\uFEFF/,''));continue}if(!line)continue;const v=csv(line);if(v.length!==h.length)throw Error('CSV width');fn(Object.fromEntries(h.map((k,i)=>[k,v[i]])))}}
const trips=new Map(),routes=new Map(),calendar=new Map();let ix=0;
await rows('trips',r=>trips.set(r.trip_id,[++ix,r.route_id,r.service_id,r.direction_id,r.shape_id]));
await rows('routes',r=>routes.set(r.route_id,{route_id:Number(r.route_id),number:r.route_short_name,label:r.route_long_name,description:r.route_desc,agency:Number(r.agency_id),kind:Number(r.route_type)}));
await rows('calendar',r=>calendar.set(r.service_id,r));
const sec=s=>{if(!/^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(s))throw new RangeError('time');const a=s.split(':').map(Number);return a[0]*3600+a[1]*60+a[2]};
const validStop=s=>{if(!/^[1-9]\d{0,9}$/.test(s))throw new RangeError('stop');return s};
const keyed=(dir,key)=>gunzipSync(readFileSync(join(root,dir,hash(key)+'.csv.gz'))).toString().split('\n').filter(s=>s.startsWith(key+',')).map(s=>s.split(','));
function direct(from,to,date,time){
  validStop(from);validStop(to);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||Number.isNaN(Date.parse(date))||new Date(date).toISOString().slice(0,10)!==date)throw new RangeError('date');
  const leave=sec(time),day=date.replaceAll('-',''),weekday=['sunday','monday','tuesday','wednesday','thursday','friday','saturday'][new Date(date+'T12:00:00Z').getUTCDay()];
  if(from===to)return [];
  const origins=keyed('stop-index',from),dest=new Map(),matches=[];
  for(const row of keyed('stop-index',to)){const arr=dest.get(row[1])??[];arr.push(row);dest.set(row[1],arr)}
  for(const o of origins){const [_,key,seq,arr,dep,pick]=o;if(+pick!==0||+dep<leave||+dep>leave+7200)continue;const trip=trips.get(key);if(!trip)throw Error('unknown trip');const route=routes.get(trip[1]),svc=calendar.get(trip[2]);if(!route||route.kind!==3||!svc||svc[weekday]!=='1'||day<svc.start_date||day>svc.end_date)continue;for(const d of dest.get(key)??[]){if(+seq>=+d[2]||+d[3]<=+dep||+d[3]>leave+14400||+d[6]!==0)continue;const {kind,...rr}=route;matches.push({ord:trip[0],trip_key:key,...rr,dep:+dep,arr:+d[3],direction:trip[3],shape:trip[4]})}}
  matches.sort((a,b)=>a.arr-b.arr||a.dep-b.dep||a.ord-b.ord);return matches.slice(0,12).map(({ord,...r})=>r)
}
const stops=JSON.parse(gunzipSync(readFileSync(join(root,'metadata','stop-search.json.gz'))).toString());
const fold=s=>s.toLowerCase().normalize('NFKD').replace(/\p{M}/gu,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim().replace(/ +/g,' ');
const bin=(a,b)=>a===b?0:a<b?-1:1;
function stopSearch(q){const tokens=fold(q).split(' ').filter(Boolean);if(!tokens.length||q.length>80)return [];return stops.filter(s=>tokens.every(t=>s.search.includes(t))).sort((a,b)=>Number(b.code===q)-Number(a.code===q)||bin(a.city,b.city)||bin(a.name,b.name)||bin(a.code,b.code)).slice(0,20).map(({search,...s})=>s)}
function nearby(lat,lon,radius=500,limit=12){if(!Number.isFinite(lat)||!Number.isFinite(lon)||lat< -90||lat>90||lon< -180||lon>180|| !Number.isInteger(radius)||radius<1||radius>2000)throw new RangeError('coords');const rad=x=>x*Math.PI/180,dy=radius/111195,dx=dy/Math.max(.01,Math.cos(rad(lat)));return stops.filter(s=>s.lat!==null&&s.lon!==null&&Math.abs(s.lat-lat)<=dy+1e-5&&Math.abs(s.lon-lon)<=dx+1e-5).map(({search,city_en,...s})=>{const a=Math.sin(rad(s.lat-lat)/2)**2+Math.cos(rad(lat))*Math.cos(rad(s.lat))*Math.sin(rad(s.lon-lon)/2)**2;const d=2*6371000*Math.asin(Math.min(1,Math.sqrt(a)));return {s,d}}).filter(x=>x.d<=radius).map(({s,d})=>({...s,distance_m:Math.round(d)})).sort((a,b)=>a.distance_m-b.distance_m||a.id-b.id).slice(0,limit)}
const provenance=JSON.parse(readFileSync(join(root,'runtime-data.json'),'utf8'));
const keys=['schema','gtfs_revision','osm_revision','invalid_trips','data_kind'];
if(!provenance||typeof provenance!=='object'||Array.isArray(provenance)||Object.keys(provenance).length!==keys.length||keys.some(k=>!Object.hasOwn(provenance,k))||provenance.schema!==1||
 !['STATIC_SNAPSHOT_NOT_LIVE_ETA','SYNTHETIC_TEST_ONLY'].includes(provenance.data_kind)||
 !Number.isSafeInteger(provenance.invalid_trips)||provenance.invalid_trips<0||
 typeof provenance.gtfs_revision!=='string'||!/^[0-9a-f]{64}$/.test(provenance.gtfs_revision)||
 (provenance.osm_revision!==null&&(typeof provenance.osm_revision!=='string'||!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(provenance.osm_revision)||
 Number.isNaN(Date.parse(provenance.osm_revision))||new Date(provenance.osm_revision).toISOString().slice(0,10)!==provenance.osm_revision)))throw Error('invalid data provenance');
const placeAvailable=provenance.osm_revision!==null;
const places=placeAvailable?(await import('./place-search.mjs')).places:null;
const base=()=>({gtfs_revision:provenance.gtfs_revision,data_kind:provenance.data_kind});
function query(raw){if(raw.length>1024||!raw.startsWith('/')||raw.startsWith('//')||raw.includes('#'))throw new RangeError('path');const u=new URL(raw,'http://localhost');const p=u.searchParams;
  const fields=expected=>{if([...p.keys()].length!==expected.length||expected.some(k=>p.getAll(k).length!==1||!p.get(k)))throw new RangeError('parameters')};
  if(u.pathname==='/health'){fields([]);return {...base(),status:'ready',invalid_trips:provenance.invalid_trips,place_search_available:placeAvailable}}
  if(u.pathname==='/direct'){fields(['from','to','date','time']);return {...base(),routes:direct(p.get('from'),p.get('to'),p.get('date'),p.get('time')),coverage:'direct scheduled bus rides on selected GTFS service day; no transfers, walking, or observed arrival time'}}
  if(u.pathname==='/shape'){fields(['id']);const id=p.get('id');if(!/^[a-zA-Z0-9_-]{1,60}$/.test(id))throw new RangeError('id');const rows=keyed('shapes',id).sort((a,b)=>Number(a[3])-Number(b[3]));return {...base(),complete:rows.length<=10000,coordinates:rows.slice(0,10000).map(r=>[Number(r[2]),Number(r[1])])}}
  return null
}
async function post(path,obj){if(!obj||typeof obj!=='object'||Array.isArray(obj))throw new RangeError('body');if(path==='/stops'){if(Object.keys(obj).length!==1||typeof obj.q!=='string'||!obj.q)throw new RangeError('query');return {...base(),stops:stopSearch(obj.q)}}if(path==='/nearby'){if(Object.keys(obj).some(k=>!['lat','lon','radius'].includes(k))||typeof obj.lat!=='number'||typeof obj.lon!=='number'||(obj.radius!==undefined&&typeof obj.radius!=='number'))throw new RangeError('coordinates');return {...base(),stops:nearby(obj.lat,obj.lon,obj.radius),distance_kind:'straight_line_not_walking'}}if(path==='/places'){if(Object.keys(obj).some(k=>!['q','city'].includes(k))||typeof obj.q!=='string'||!obj.q||(obj.city!==undefined&&typeof obj.city!=='string'))throw new RangeError('query');if(!placeAvailable)return {...base(),osm_revision:null,available:false,reason:'geographic place index not installed',places:[]};return {...base(),available:true,osm_revision:provenance.osm_revision,attribution:provenance.data_kind==='SYNTHETIC_TEST_ONLY'?'Invented test fixture; not OSM data':'© OpenStreetMap contributors (ODbL): https://www.openstreetmap.org/copyright',places:await places(obj.q,obj.city??'',nearby),distance_kind:'straight_line_not_walking'}}return null}
function parseBody(raw){
  const obj=JSON.parse(raw);
  const keys=new Set();
  for(let i=0;i<raw.length;i++){
    if(raw[i]!=='"')continue;
    const start=i++;
    while(i<raw.length&&raw[i]!=='"'){if(raw[i]==='\\')i++;i++}
    let end=i+1;
    while(/\s/.test(raw[end]??''))end++;
    if(raw[end]===':'){const key=JSON.parse(raw.slice(start,i+1));if(keys.has(key))throw new RangeError('duplicate key');keys.add(key)}
  }
  return obj;
}
const allowedOrigin='https://avrahammakovsky.github.io';
const host=process.env.HOST??'127.0.0.1', port=Number(process.env.PORT??'0');
if(!['127.0.0.1','0.0.0.0'].includes(host)||!Number.isInteger(port)||port<0||port>65535)throw Error('invalid listen configuration');
const server=createServer({requestTimeout:5000,headersTimeout:5000,maxHeaderSize:8192},async (req,res)=>{
  let body,status=200;
  const cors=req.headers.origin===allowedOrigin?{'Access-Control-Allow-Origin':allowedOrigin,'Vary':'Origin'}:{'Vary':'Origin'};
  if(req.method==='OPTIONS'){
    if(req.headers.origin!==allowedOrigin||!['GET','POST'].includes(req.headers['access-control-request-method'])||!['','content-type'].includes((req.headers['access-control-request-headers']??'').toLowerCase())||!['/health','/direct','/shape','/stops','/nearby','/places'].includes((req.url??'').split('?')[0])){res.writeHead(403,cors);return res.end()}
    res.writeHead(204,{...cors,'Access-Control-Allow-Methods':'GET, POST','Access-Control-Allow-Headers':'Content-Type','Access-Control-Max-Age':'300'});return res.end();
  }
  if(req.method==='POST'){try{if(!['/stops','/nearby','/places'].includes(req.url)){status=405;body={error:'method not allowed'}}else{if(req.headers['content-type']!=='application/json'||!/^\d{1,3}$/.test(req.headers['content-length']??'')||+req.headers['content-length']>512||+req.headers['content-length']<1)throw new RangeError('body');let bytes=0,parts=[];for await(const part of req){bytes+=part.length;if(bytes>512)throw new RangeError('size');parts.push(part)}if(bytes!==+req.headers['content-length'])throw new RangeError('length');body=await post(req.url,parseBody(Buffer.concat(parts).toString()));if(req.url==='/places'&&body.available===false)status=503;}}catch(e){status=400;body={error:'invalid body'}}}
  else if(req.method!=='GET'){status=405;body={error:'method not allowed'}}else try{body=query(req.url);if(!body){status=404;body={error:'not found'}}}catch(e){status=e instanceof RangeError?400:503;body={error:status===400?'invalid query':'cache unavailable'}}
  let out=JSON.stringify(body);if(Buffer.byteLength(out)>1048576){status=503;out='{"error":"response unavailable"}'}
  res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Connection':'close',...cors});res.end(out)
});
server.maxConnections=8;
server.listen(port,host,()=>console.log(JSON.stringify({port:server.address().port,trip_count:trips.size,peak_rss_kib:process.resourceUsage().maxRSS})));
process.on('SIGTERM',()=>{console.log(JSON.stringify({peak_rss_kib:process.resourceUsage().maxRSS}));server.close(()=>process.exit(0))});
