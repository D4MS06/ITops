const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
function extract(file,name,context){
 const source=fs.readFileSync(path.join(__dirname,'../web',file),'utf8');
 const start=source.indexOf('function '+name+'('),end=source.indexOf('\n}',start)+2;
 vm.runInNewContext(source.slice(start,end),context);
 return context[name];
}
test('native monitoring network tools declare a shared submenu without batch actions',()=>{
 const actions=extract('portal.js','nativeMonitoringDeviceActions',{
 monitoringDeviceRepository:null,window:{NMPRemoteActions:{actionsForDevice:()=>[]}},MONITORING_NETWORK_TOOLS:{ping:{label:'Ping'},dns:{label:'DNS'}}
 })({device_type:'switch',id:'1',notify:true});
 assert.deepEqual(Array.from(actions.filter(row=>row.group==='Outils réseau'),row=>row.id),['tool:ping','tool:dns']);
 assert.equal(actions.some(row=>row.id.includes('batch')),false);
 assert.equal(actions.find(row=>row.id==='edit').group,undefined);
 assert.equal(actions.find(row=>row.id==='copy-ip').group,'Copier');
 assert.equal(actions.find(row=>row.id==='config-import').visible,false);
});
test('standalone monitoring keeps tools grouped and omits inventory batch commands',()=>{
 const actions=extract('app.js','supervisionTreeContextActions',{
 networkEquipmentContextActions:()=>[{id:'device:edit'},{id:'device:batch-delete'},{id:'device:batch-notify-on'},{id:'device:copy-ip'}],
 networkToolTitle:key=>key,
 })([{id:1,notify:true}]);
 assert.equal(actions.some(row=>row.id.includes('batch')),false);
 assert.equal(actions.find(row=>row.id==='tool:ping').group,'Outils réseau');
 assert.ok(actions.some(row=>row.id==='device:copy-ip'));
 assert.equal(actions.find(row=>row.id==='device:copy-ip').group,'Copier');
});

test('monitoring configuration actions retain their availability in one group',()=>{
 const build=extract('portal.js','nativeMonitoringDeviceActions',{
  monitoringDeviceRepository:null,window:{NMPRemoteActions:{actionsForDevice:()=>[]}},MONITORING_NETWORK_TOOLS:{}
 });
 const actions=build({device_type:'switch',id:1,has_saved_config:false},{configBackupsEnabled:true});
 const config=actions.filter(row=>row.group==='Configuration');
 assert.equal(config.length,3);assert.ok(config.every(row=>row.visible));
 assert.equal(config.find(row=>row.id==='config-download').disabled,true);
 assert.equal(config.find(row=>row.id==='config-import').disabled,undefined);
});
