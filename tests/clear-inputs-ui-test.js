const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('../docs/index.html','utf8');
const keys=['planFrom','planTo','planFromCity','planToCity','exploreLine','origin','dest'];
const el=(value='')=>({value,events:{},focus(){this.focused=true},dispatchEvent(event){this.events[event.type]?.(event)},addEventListener(t,f){this.events[t]=f}});
const input=Object.fromEntries(keys.map(k=>[k,el('valid sample')]));
let count=0;
const buttons=keys.map(k=>({...el(),dataset:{clear:k}}));
for(const k of keys){assert.match(html,new RegExp('id="'+k+'"[^>]*>\\s*<button[^>]*data-clear="'+k+'"[^>]*aria-label="Clear '));input[k].addEventListener('input',()=>count++);}
assert.equal((html.match(/data-clear="/g)||[]).length,keys.length);
assert.match(html,/<details class="planner-advanced"><summary>Trip options/);
assert.equal((html.match(/id="planGo"/g)||[]).length,1);
assert.match(html,/input:placeholder-shown\+\.clearInput/);
vm.runInNewContext(fs.readFileSync('../docs/clear-inputs.js','utf8'),{document:{querySelectorAll:()=>buttons,getElementById:k=>input[k]},Event:class{constructor(type,opts){this.type=type;this.bubbles=opts.bubbles}}});
for(const b of buttons){const k=b.dataset.clear; b.events.click();assert.equal(input[k].value,'');assert(input[k].focused);assert.equal(count,keys.indexOf(k)+1);for(const other of keys.slice(keys.indexOf(k)+1))assert.equal(input[other].value,'valid sample');}
console.log('7 clear controls: clear, focus, input invalidation, independent fields; advanced options collapsed');

// The real controller receives the same input event and invalidates existing route state.
const routeIds=['planDate','planTime','planPanel','historyPanel','planTab','historyTab','planGo','planResults','planCards','plannerStatus','planCoverage','planTransfers','planFrom','planFromCity','planFromStop','fromStatus','findFrom','stopCardsFrom','dirFrom','suggestFrom','planTo','planToCity','planToStop','toStatus','findTo','stopCardsTo','dirTo','suggestTo','clearCatalog','smartPanel','smartCoverage','smartCards','livePanel','liveStatus','liveControls','liveObservations'];
function element(){return {...el(),hidden:false,checked:true,disabled:false,children:[],setAttribute(){},appendChild(x){this.children.push(x)},_t:'',set textContent(v){this._t=v;this.children=[]},get textContent(){return this._t}}}
const E=Object.fromEntries(routeIds.map(k=>[k,element()]));const realButton={...el(),dataset:{clear:'planFrom'}},ctx={document:{querySelectorAll:()=>[realButton],getElementById:k=>E[k],createElement:element},Event:class{constructor(type){this.type=type}},Date,Intl,URL,AbortController,setTimeout,clearTimeout};
vm.runInNewContext(fs.readFileSync('../docs/route-planner.js','utf8'),ctx);
vm.runInNewContext(fs.readFileSync('../docs/clear-inputs.js','utf8'),ctx);
E.planFrom.value='Origin';E.planTo.value='Destination';E.planResults.hidden=false;E.planCards.children.push(element());E.planFromStop.value='0';E.suggestFrom.hidden=false;E.smartPanel.hidden=false;E.livePanel.hidden=false;
realButton.events.click();
assert.equal(E.planFrom.value,'');assert.equal(E.planTo.value,'Destination');assert.equal(E.planResults.hidden,true);assert.equal(E.planCards.children.length,0);assert.equal(E.suggestFrom.hidden,true);assert.equal(E.smartPanel.hidden,true);assert.equal(E.livePanel.hidden,true);assert(E.planFrom.focused);
console.log('8 real-controller checks: clear origin invalidates stale suggestions, selections and route results');
