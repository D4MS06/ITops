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
function remoteContext(){
 const window={};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_remote_actions.js'),'utf8'),{window});
 return window;
}
test('native monitoring network tools declare a shared submenu without batch actions',()=>{
 const actions=extract('portal.js','nativeMonitoringDeviceActions',{
 monitoringDeviceRepository:null,window:remoteContext(),MONITORING_NETWORK_TOOLS:{ping:{label:'Ping'},dns:{label:'DNS'}}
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
  monitoringDeviceRepository:null,window:remoteContext(),MONITORING_NETWORK_TOOLS:{}
 });
 const actions=build({device_type:'switch',id:1,has_saved_config:false},{configBackupsEnabled:true});
 const config=actions.filter(row=>row.group==='Configuration');
 assert.equal(config.length,3);assert.ok(config.every(row=>row.visible));
 assert.equal(config.find(row=>row.id==='config-download').disabled,true);
 assert.equal(config.find(row=>row.id==='config-import').disabled,undefined);
});

test('monitoring exposes only the runnable configured remote action in its row',()=>{
 const window=remoteContext();
 const build=extract('portal.js','nativeMonitoringDeviceActions',{monitoringDeviceRepository:null,window,MONITORING_NETWORK_TOOLS:{}});
 const schema={actions:[{action_key:'remote_desktop',target_kind:'builtin',target_value:'remote_desktop',os_scope:'windows'},{action_key:'teamviewer',target_kind:'builtin',target_value:'teamviewer',os_scope:'windows'}]};
 const device={device_type:'computer',id:'1',device_subtype:'windows',ip:'192.0.2.1',action_double_click:'remote_desktop'};
 const row=build(device,{schema}).filter(action=>action.rowAction);
 assert.deepEqual(Array.from(row,action=>action.id),['remote:remote_desktop']);
 assert.equal(row[0].icon,'screen');assert.equal(row[0].disabled,false);
 assert.equal(build({...device,ip:''},{schema}).some(action=>action.rowAction),false);
 assert.equal(build({...device,action_double_click:'teamviewer'},{schema}).some(action=>action.rowAction),false);
 const ssh={action_key:'ssh',target_kind:'builtin',target_value:'ssh',os_scope:'linux'};
 assert.equal(window.NMPRemoteActions.runnableDefaultActionForDevice({actions:[ssh]},{ip:'192.0.2.2',device_subtype:'linux'}).action_key,'ssh');
 assert.equal(window.NMPRemoteActions.canRunActionForDevice({ip:'192.0.2.2'},{...ssh,target_kind:'command'}),false);
});

test('native monitoring launches SSH through the same handler as the editor',async()=>{
 const source=fs.readFileSync(path.join(__dirname,'../web/portal.js'),'utf8');
 const start=source.indexOf('async function runNativeMonitoringRemoteAction('),end=source.indexOf('\n}',start)+2;
 const window=remoteContext(),calls=[];
 const action={action_key:'ssh',target_kind:'builtin',target_value:'ssh',os_scope:'linux'};
 const device={ip:'192.0.2.2',device_subtype:'linux'};
 const context={window,monitoringRemoteActionsForDevice:async()=>({selected:action,actions:[action],status:window.NMPRemoteActions.webStatus(device,action)}),runNativeMonitoringRemoteActionFromEditor:(...args)=>calls.push(args)};
 vm.runInNewContext(source.slice(start,end),context);
 await context.runNativeMonitoringRemoteAction(device,'ssh');
 await context.runNativeMonitoringRemoteAction(device);
 assert.equal(calls.length,2);
 assert.ok(calls.every(([target,key,schema])=>target===device&&key==='ssh'&&schema.actions[0]===action));
});
