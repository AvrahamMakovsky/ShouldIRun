// Runtime uses only immutable gzip assets. No SQLite, Python or network.
import {readFileSync,createReadStream} from 'node:fs';
import {gunzipSync,createGunzip} from 'node:zlib';
import {createInterface} from 'node:readline';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('./place-index/',import.meta.url));
const manifest=JSON.parse(readFileSync(join(root,'manifest.json')));
const localities=JSON.parse(gunzipSync(readFileSync(join(root,'localities.json.gz'))));
const fold=s=>s.toLowerCase().normalize('NFKD').replace(/\p{M}/gu,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim().replace(/ +/g,' ');
function locality(city){const q=fold(city);const a=localities.filter(x=>[x[3],x[4],x[5]].some(s=>fold(s)===q));if(!a.length)return null;a.sort((x,y)=>Number(x[10]!=='mapped_point')-Number(y[10]!=='mapped_point')||x[0]-y[0]);const first=a[0];if(a.some(x=>Math.hypot((x[8]-first[8])*111.2,(x[9]-first[9])*111.2*Math.cos(first[8]*Math.PI/180))>5))return null;return first}
const cat=s=>s.startsWith('place:')?0:s.startsWith('historic:')||s.startsWith('tourism:')?1:s==='address'?2:3;
export async function places(q,city,nearby){
  q=fold(q);let tokens=q.split(' ').filter(Boolean);if(!tokens.length||q.length<2||q.length>100||tokens.length>10)return [];
  let anchor=city?locality(city):null;if(city&&!anchor)return [];
  if(!city){for(let k=Math.min(4,tokens.length-1);k>0;k--){const a=locality(tokens.slice(-k).join(' '));if(a){anchor=a;tokens=tokens.slice(0,-k);q=tokens.join(' ');break}}}
  const dy=15/111.2,dx=anchor?dy/Math.max(.01,Math.cos(anchor[8]*Math.PI/180)):0;
  const rank=x=>[Number(![x[3],x[4],x[5]].some(s=>fold(s)===q)),cat(x[7]),[...x[3]].length,x[0]];
  const cmp=(a,b)=>a.key[0]-b.key[0]||a.key[1]-b.key[1]||a.key[2]-b.key[2]||a.key[3]-b.key[3];
  const best=[];
  for(const [key,tile] of Object.entries(manifest.tiles)){
    if(anchor&&(tile.max_lat<anchor[8]-dy||tile.min_lat>anchor[8]+dy||tile.max_lon<anchor[9]-dx||tile.min_lon>anchor[9]+dx))continue;
    const input=createReadStream(join(root,key+'.jsonl.gz')).pipe(createGunzip());
    for await(const line of createInterface({input,crlfDelay:Infinity})){
      if(!line||!tokens.every(t=>line.includes(t)))continue;
      const x=JSON.parse(line);
      if(anchor&&(Math.abs(x[8]-anchor[8])>dy||Math.abs(x[9]-anchor[9])>dx))continue;
      if(!tokens.every(t=>x[11].includes(t)))continue;
      const entry={key:rank(x),x};if(best.length<5||cmp(entry,best.at(-1))<0){best.push(entry);best.sort(cmp);if(best.length>5)best.pop()}
    }
  }
  return best.map(({x})=>{const [id,osm_kind,osm_id,label,he,en,city,category,lat,lon,precision]=x;
    const p={osm_kind,osm_id,label,he,en,city,category,lat,lon,precision};if(anchor){p.locality_context=anchor[3];p.locality_context_kind='15_km_mapped_settlement_area_not_boundary'}
    const stops=nearby(lat,lon,500,10);const cities=new Set(stops.slice(0,3).map(s=>s.city).filter(Boolean));
    return {...p,nearby_stops:stops,nearby_stop_city_hint:cities.size===1?[...cities][0]:null}
  })
}
