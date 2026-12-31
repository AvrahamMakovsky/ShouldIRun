const fs=require("node:fs"), vm=require("node:vm"), assert=require("node:assert/strict");
const code=fs.readFileSync("web_candidate.py","utf8").split("<script>")[1].split("</script>")[0];
const callbacks={}; const nodes={origin:{value:"1094",addEventListener:(_k,f)=>callbacks.origin=f},dest:{value:"3144",addEventListener:(_k,f)=>callbacks.dest=f},archivedProgress:{textContent:""},historical:{textContent:""}};
const ctx={document:{getElementById:id=>nodes[id]},window:{addEventListener:(_k,f)=>f()}};
vm.createContext(ctx);vm.runInContext(code,ctx);
const data=JSON.parse(fs.readFileSync("archive-response.json"));let n=0;
const run=(d,rx)=>{ctx.renderArchivedProgress(d);assert.match(nodes.archivedProgress.textContent,rx);n++};
run(data,/71m 47s.*332m.*Actual arrival unknown.*Neither passenger travel time/);
run({...data,archived_progress_observations:null},/not available/);
for (const [key,value] of [["live_eta",42],["passenger_duration",4307],["headway",2400],["actual_arrival","16:23"],["local_date","2026-12-30"],["route","508"],["progress_span_seconds",1586],["destination_code","other"],["second_location_groups",36]]) {
 run({...data,archived_progress_observations:{...data.archived_progress_observations,[key]:value}},/not available/);
}
run(data,/71m 47s/);nodes.dest.value="other";callbacks.dest();assert.match(nodes.archivedProgress.textContent,/not available/);n++;
run(data,/not available/);nodes.dest.value="3144";run(data,/71m 47s/);ctx.swapStops();assert.match(nodes.archivedProgress.textContent,/not available/);n++;
console.log(n+" archive UI checks pass");
