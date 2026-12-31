const fs=require("node:fs"), vm=require("node:vm"), assert=require("node:assert/strict");
let code=fs.readFileSync("web_candidate.py","utf8").split("<script>")[1].split("</script>")[0];
const nodes={origin:{value:"A"},dest:{value:"B"},historical:{textContent:""}};
const ctx={document:{getElementById:id=>nodes[id]},window:{addEventListener(){}}};
vm.createContext(ctx); vm.runInContext(code,ctx);
const base={stops:{origin_exact:{code:"A"},dest_exact:{code:"B"}}};
const panel={evidence:"HISTORICAL_OBSERVATIONS",live_eta:null,origin_code:"A",destination_code:"B",minimum_sample_count:2,bucket:{route_id:'R1',direction:'outbound',local_day_category:'weekday',hour_bucket:15},cards:[
{kind:"WAIT",status:"OK",observed_count:2,unknown_count:0,median_half_microseconds:120000000,p90_microseconds:90000000},
{kind:"SEGMENT",status:"INSUFFICIENT",observed_count:1,unknown_count:1,median_half_microseconds:null,p90_microseconds:null}]};
let n=0;function run(d){ctx.renderHistorical(d);return nodes.historical.textContent}
function check(d,rx){assert.match(run(d),rx);n++}
check(base,/not available/);
check({...base,historical_observations:panel},/Historical observations \(not a live ETA\).*Observed wait: 2 observations, 0 unknown; median 1.0 min, p90 1.5 min.*Observed in-vehicle time: 1 observations, 1 unknown; insufficient/);
check({...base,historical_observations:{...panel,destination_code:"C"}},/not available/);
check({...base,historical_observations:{...panel,live_eta:123}},/not available/);
check({...base,historical_observations:{...panel,bucket:null}},/not available/);
check({...base,historical_observations:{...panel,bucket:{...panel.bucket,hour_bucket:24}}},/not available/);
check({...base,historical_observations:{...panel,cards:[panel.cards[1],panel.cards[0]]}},/not available/);
check({...base,historical_observations:{...panel,cards:[{...panel.cards[0],median_half_microseconds:0,p90_microseconds:0},panel.cards[1]]}},/median 0.0 min/);
check({...base,historical_observations:{...panel,cards:[{...panel.cards[0],observed_count:1},panel.cards[1]]}},/not available/);
check({...base,historical_observations:{...panel,cards:[{...panel.cards[0],median_half_microseconds:"100"},panel.cards[1]]}},/not available/);
nodes.dest.value="C";check({...base,historical_observations:panel},/not available/);
nodes.dest.value="B";check({...base,historical_observations:panel},/Observed wait/);
ctx.clearHistorical();assert.match(nodes.historical.textContent,/not available/);n++;
console.log(n+" actual web UI glue checks passed (synthetic fake DOM)");
