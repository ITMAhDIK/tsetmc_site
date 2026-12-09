const test = require("node:test");
const assert = require("node:assert/strict");
const { buildGroups, periodReturn, rotationMap } = require("../../docs/sector-indices-data.js");

test("groups are assembled from API series and labels without sample values", () => {
  const groups = buildGroups([
    {sector_code:"27",index_type:"sector_cap_price",status:"provisional",latest_value:1200,latest_daily_return:.01,latest_cumulative_return:.2},
    {sector_code:"27",index_type:"sector_equal_price",latest_value:1100,latest_daily_return:.02},
    {sector_code:"34",index_type:"sector_cap_price",latest_value:null}
  ], {"27":"فلزات اساسی"});
  assert.equal(groups.length,2);
  assert.equal(groups[0].name,"فلزات اساسی");
  assert.equal(groups[0].cap.latest_value,1200);
  assert.equal(groups[0].equal.latest_value,1100);
  assert.equal(groups[0].monthly_return,.2);
  assert.equal(groups[0].status,"provisional");
  assert.equal(groups[1].name,"گروه 34");
});

test("period return uses trading observations and fails closed on insufficient history", () => {
  const rows = Array.from({length:22},(_,i)=>({date:`2026-01-${String(i+1).padStart(2,"0")}`,close_value:100+i}));
  assert.ok(Math.abs(periodReturn(rows,20)-(121/101-1))<1e-9);
  assert.equal(periodReturn(rows,30),null);
  assert.equal(periodReturn([],5),null);
});

test("rotation quadrants are cross-sectional and deterministic", () => {
  const histories = {
    a:Array.from({length:61},(_,i)=>({date:String(i).padStart(3,"0"),close_value:100+i*2})),
    b:Array.from({length:61},(_,i)=>({date:String(i).padStart(3,"0"),close_value:100+i})),
    c:Array.from({length:61},(_,i)=>({date:String(i).padStart(3,"0"),close_value:100+i*.2})),
  };
  const out=rotationMap([{sector_code:"a",name:"A"},{sector_code:"b",name:"B"},{sector_code:"c",name:"C"}],histories);
  assert.equal(out.length,3);
  assert.ok(out.every(x=>["Leading","Weakening","Lagging","Improving"].includes(x.quadrant)));
  assert.ok(out.every(x=>Number.isFinite(x.rs)&&Number.isFinite(x.momentum)));
});

test("empty or incomplete histories never manufacture returns", () => {
  const out=rotationMap([{sector_code:"empty",name:"بدون داده"}],{empty:[]});
  assert.equal(out[0].rs,null);
  assert.equal(out[0].momentum,null);
});


test("sector groups preserve blocked/provisional readiness status from the API", () => {
  const groups = buildGroups([
    {sector_code:"10",index_type:"sector_cap_price",status:"blocked",latest_value:null},
    {sector_code:"20",index_type:"sector_equal_price",status:"provisional",latest_value:1000},
  ], {});
  assert.equal(groups.find(x=>x.sector_code==="10").status,"blocked");
  assert.equal(groups.find(x=>x.sector_code==="20").status,"provisional");
});
