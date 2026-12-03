const test=require('node:test');
const assert=require('node:assert/strict');
const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');
const fit=(columns,width)=>Array.from(loadSharedUi().treeView.fitColumnWidths(columns,width));
const sum=values=>values.reduce((total,value)=>total+value,0);

test('auto column sizing preserves natural proportions and the action width',()=>{
 const widths=fit([{naturalWidth:80},{naturalWidth:240},{naturalWidth:110,minWidth:110,maxWidth:110,fixed:true}],600);
 assert.ok(Math.abs(sum(widths)-600)<.01);
 assert.ok(widths[1]>widths[0]*2);
 assert.equal(widths[2],110);
});
test('narrow layouts shrink data columns without clipping actions',()=>{
 const columns=[{naturalWidth:400,minWidth:100},{naturalWidth:200,minWidth:70},{naturalWidth:120,minWidth:120,fixed:true}];
 const widths=fit(columns,360);
 assert.ok(Math.abs(sum(widths)-360)<.01);assert.equal(widths[2],120);
 assert.ok(widths[0]>=100 && widths[1]>=70);
 assert.deepEqual(fit(columns,180),[100,70,120]);
});
test('explicit column limits and empty data remain valid',()=>{
 const widths=fit([{naturalWidth:180,minWidth:80,maxWidth:200},{naturalWidth:100,maxWidth:130}],900);
 assert.deepEqual(widths,[200,130]);
 assert.deepEqual(fit([],900),[]);
 assert.ok(fit([{naturalWidth:NaN}],NaN).every(Number.isFinite));
});
