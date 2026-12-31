const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('index.html','utf8'),code=html.split('<script>')[1].split('</script>')[0];
const nodes={},callbacks={};
function element(){return {value:'',hidden:false,children:[],_text:'',set textContent(x){this._text=x;this.children=[]},get textContent(){return this._text},appendChild(c){this.children.push(c)}}}
for(const id of ['origin','dest','hour','metrics','schedule','median','range','holdout','historicalRouteReference','compare','overview','hourRows']){
 nodes[id]=element();nodes[id].value=({origin:'1094',dest:'3144',hour:'15'})[id]||'';nodes[id].addEventListener=(e,fn)=>callbacks[id+e]=fn;
}
const ctx={document:{getElementById:id=>nodes[id],createElement:()=>element()}};vm.createContext(ctx);vm.runInContext(code,ctx);
let n=0;const check=fn=>{fn();n++};
check(()=>assert.equal(nodes.median.textContent,'50m 2s'));
check(()=>assert.equal(nodes.hourRows.children.length,18));
for(const [h,median] of [['14','43m 50s'],['16','37m 50s'],['6','26m 12s'],['23','25m 22s']]){
  check(()=>{nodes.hour.value=h;callbacks.hourinput();assert.equal(nodes.metrics.hidden,true);callbacks.compareclick();assert.equal(nodes.median.textContent,median);assert.equal(nodes.metrics.hidden,false)});
}
check(()=>{nodes.dest.value='3145';callbacks.destinput();callbacks.compareclick();assert.equal(nodes.metrics.hidden,true);assert.equal(nodes.overview.hidden,true);assert.ok(nodes.historicalRouteReference.textContent.includes('No verified'))});
nodes.dest.value='3144';nodes.hour.value='5';callbacks.compareclick();check(()=>assert.equal(nodes.metrics.hidden,true));
nodes.hour.value='15';callbacks.compareclick();check(()=>assert.equal(nodes.metrics.hidden,false));
const selected=vm.runInContext('DATA',ctx);
check(()=>assert.deepEqual(JSON.parse(JSON.stringify(selected)),JSON.parse(fs.readFileSync('../backend/historical-hourly-509.json','utf8'))));
check(()=>assert.doesNotMatch(code,/\bfetch\s*\(|XMLHttpRequest|navigator\.geolocation|localStorage|document\.cookie/));
console.log(n+' static expanded-hour checks passed');
