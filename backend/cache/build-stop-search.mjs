import {createReadStream,writeFileSync} from 'node:fs';
import {createGunzip,gzipSync} from 'node:zlib';
import {createInterface} from 'node:readline';
export const fold=s=>s.toLowerCase().normalize('NFKD').replace(/\p{M}/gu,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim().replace(/ +/g,' ');
function csv(s){let a=[],v='',q=false;for(let i=0;i<s.length;i++){const c=s[i];if(q){if(c==='"'&&s[i+1]==='"'){v+='"';i++}else if(c==='"')q=false;else v+=c}else if(c===','){a.push(v);v=''}else if(c==='"'&&v==='')q=true;else v+=c}if(q)throw Error('invalid CSV');a.push(v);return a}
async function rows(file,fn){let h;for await(const line of createInterface({input:createReadStream('metadata/'+file+'.csv.gz').pipe(createGunzip()),crlfDelay:Infinity})){if(!h){h=csv(line.replace(/^\uFEFF/,''));continue}if(!line)continue;const v=csv(line);if(v.length!==h.length)throw Error('CSV width');fn(Object.fromEntries(h.map((k,i)=>[k,v[i]])))}}
const en=new Map();await rows('translations',r=>{if(r.lang==='EN'&&r.translation.trim()){const a=en.get(r.trans_id)??new Set();a.add(r.translation);en.set(r.trans_id,a)}});
const eng=s=>{const a=en.get(s);return a?.size===1?[...a][0]:''};
const stops=[];await rows('stops',r=>{if(Number(r.location_type||0)!==0)return;const city=r.stop_desc.match(/עיר:\s*(.*?)\s+רציף:/u)?.[1]?.trim()??'',english=eng(r.stop_name),city_en=eng(city);stops.push({id:Number(r.stop_id),code:r.stop_code,name:r.stop_name,english,city,city_en,lat:r.stop_lat===''?null:Number(r.stop_lat),lon:r.stop_lon===''?null:Number(r.stop_lon),search:fold([r.stop_name,english,city,city_en,r.stop_desc,r.stop_code].join(' '))})});
const data=gzipSync(JSON.stringify(stops),{level:6});writeFileSync('metadata/stop-search.json.gz',data);console.log({stops:stops.length,bytes:data.length,peak_rss_kib:process.resourceUsage().maxRSS});
