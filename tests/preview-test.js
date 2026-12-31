const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('index.html','utf8');
const code=html.split('<script>')[1].split('</script>')[0];
const nodes={},callbacks={};
for(const id of ['origin','dest','hour','metrics','schedule','median','range','holdout','historicalRouteReference','compare']) nodes[id]={value:({origin:'1094',dest:'3144',hour:'15'})[id]||'',textContent:'',hidden:false,addEventListener:(e,fn)=>callbacks[id+e]=fn};
const ctx={document:{getElementById:id=>nodes[id]}};
vm.createContext(ctx);vm.runInContext(code,ctx);
let n=0;
function test(fn){fn();n++}
test(()=>assert.equal(nodes.metrics.hidden,false));
test(()=>assert.equal(nodes.schedule.textContent,'26m 26s'));
test(()=>assert.equal(nodes.median.textContent,'50m 2s'));
test(()=>assert.equal(nodes.range.textContent,'39m 24s – 71m 37s'));
test(()=>assert.match(nodes.holdout.textContent,/12\/15.*7m 43s.*24m 20s/));
test(()=>assert.match(nodes.historicalRouteReference.textContent,/not current applicability/));
for(const [id,value] of [['hour','14'],['dest','3145'],['origin','3144']]){
 const old=nodes[id].value;
 test(()=>{nodes[id].value=value;callbacks[id+'input']();assert.equal(nodes.metrics.hidden,true);assert.equal(nodes.median.textContent,'')});
 test(()=>{callbacks.compareclick();assert.equal(nodes.metrics.hidden,true);assert.match(nodes.historicalRouteReference.textContent,/not available/)});
 nodes[id].value=old;callbacks.compareclick();
 test(()=>assert.equal(nodes.metrics.hidden,false));
}
test(()=>assert.doesNotMatch(code,/\bfetch\s*\(|XMLHttpRequest|navigator\.geolocation|localStorage|document\.cookie/));
console.log(n+' static preview checks passed');
