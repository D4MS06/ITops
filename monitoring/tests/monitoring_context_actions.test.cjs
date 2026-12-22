const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
function extract(file,name,context){
 const source=fs.readFileSync(path.join(__dirname,'../web',file),'utf8');
 const asyncStart=source.indexOf('async function '+name+'(');
 const start=asyncStart>=0?asyncStart:source.indexOf('function '+name+'('),end=source.indexOf('\n}',start)+2;
 vm.runInNewContext(source.slice(start,end),context);
 return context[name];
}
function remoteContext(){
 const window={};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_remote_actions.js'),'utf8'),{window});
 return window;
}

test('snapshot OS compatibility also preserves DSM web access on its default port',()=>{
 const remote=remoteContext().NMPRemoteActions;
 assert.equal(remote.builtinActionUrl({type:'nas',subtype:'DSM',ip:'192.0.2.3'},'web'),'http://192.0.2.3:5000');
});

for(const file of ['app.js','portal.js'])test(`${file}: scan web access reuses its remote handler and preserves the scan`,async()=>{
 const window=remoteContext(),opened=[];
 window.open=(...args)=>opened.push(args);
 const remote=window.NMPRemoteActions;
 let options,closed=0;
 window.NMPNetworkScan={open:spec=>{options=spec;return {close:()=>closed++};}};
 const context={window,state:{token:'fixture-session'},headers:()=>({}),escapeHtml:value=>value,
  normalizeErrorMessage:value=>value,openModal:()=>{},closeModal:()=>closed++,inventoryFeedback:{},
  shouldUseSwitchWebProxy:remote.shouldUseSwitchWebProxy,
  switchUiProxyUrl:device=>remote.switchWebProxyUrl(device,'fixture-session'),
  builtinActionUrl:remote.builtinActionUrl,
  inventoryDeviceByIp:()=>null,monitoringDeviceByIp:()=>null,
  getMonitoringDeviceRepository:()=>({loadAll:async()=>{}})};
 const handler=file==='app.js'?'runBuiltinAction':'executeNativeMonitoringRemoteAction';
 extract(file,handler,context);
 const name=file==='app.js'?'openNetworkScanModal':'openMonitoringNetworkScanModal';
 const source=fs.readFileSync(path.join(__dirname,'../web',file),'utf8');
 const start=source.indexOf('async function '+name+'('),end=source.indexOf('\n}',start)+2;
 vm.runInNewContext(source.slice(start,end),context);
 await context[name](window.NMPNetworkScan.open);
 await options.onWeb({ip:'192.0.2.2'});
 const device={ip:'192.0.2.1',name:'Switch principal',device_type:'switch',web_url:'8443'};
 await options.onWeb({ip:device.ip,existingDevice:device});
 await options.onWeb({ip:device.ip,existingDevice:{...device,custom_data:{web_direct_no_proxy:'true'}}});
 assert.deepEqual(opened.map(([url])=>url),['http://192.0.2.2',
  '/devices/switch/Switch_principal/web-ui?token=fixture-session','http://192.0.2.1:8443']);
 assert.ok(opened.every(([,target,features])=>target==='_blank'&&features==='noopener,noreferrer'));
 assert.equal(closed,0);
});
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

test('inventory and supervision place access before password and editing',()=>{
 const window=remoteContext();
 const context={window,state:{deviceSchemas:{},moduleAccess:[],portalModules:[]},
  configuredDefaultRemoteActionForTree:device=>device.remote,
  schemaRemoteActionsForDevice:()=>[],hasStoredDevicePassword:device=>device.password,
  monitoringDeviceRepository:null,MONITORING_NETWORK_TOOLS:{}};
 const access=extract('app.js','networkEquipmentAccessActions',context);
 const inventory=extract('app.js','networkEquipmentRowActions',context);
 const ids=actions=>Array.from(actions,action=>action.id);
 assert.deepEqual(ids(inventory({})),['device:edit','device:delete']);
 window.NMPSharedTerminal={actions:()=>[{id:'ssh-terminal',rowAction:true}]};
 context.NMPCollectors={detailActions:()=>[{id:'snmp:details'}]};
 const device={device_type:'server',ip:'192.0.2.1',remote:{label:'Web'},password:true};
 const expected=['device:remote-default','ssh-terminal','snmp:details','device:reveal-password'];
 assert.deepEqual(ids(access(device)),expected);
 assert.deepEqual(ids(inventory(device)),[...expected,'device:edit','device:delete']);
 const native=extract('portal.js','nativeMonitoringDeviceActions',context);
 const schema={actions:[{action_key:'web',target_kind:'builtin',target_value:'web'}]};
 assert.deepEqual(ids(native(device,{schema}).filter(action=>action.rowAction)),['remote:web','ssh-terminal']);
 const ssh={action_key:'console',target_value:'ssh',target_kind:'builtin',is_default:true};
 const target={...device,remote:ssh,action_double_click:'console'};
 assert.deepEqual(ids(access(target)),expected.slice(1));
 assert.deepEqual(ids(native(target,{schema:{actions:[ssh]}}).filter(a=>a.rowAction)),['ssh-terminal']);
 window.NMPSharedTerminal.actions=()=>[];
 assert.deepEqual(ids(access(target)),expected.slice(2));
 assert.deepEqual(ids(native(target,{schema:{actions:[ssh]}}).filter(a=>a.rowAction)),[]);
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

for(const plugin of ['remote_desktop','teamviewer','ssh'])test(`monitoring row click launches ${plugin} from the status snapshot contract`,async()=>{
 const window=remoteContext(),calls=[];
 const os=plugin==='ssh'?'Linux':'Windows';
 const action={action_key:plugin,target_kind:'builtin',target_value:plugin,os_scope:os.toLowerCase()};
 const schema={actions:[action]};
 const inventory={id:'1',device_type:'server',device_subtype:os,ip:'192.0.2.1',id_Teamviewer:'123456789',action_double_click:plugin};
 const snapshot={id:'1',device_type:'server',type:'server',subtype:os,ip:inventory.ip,teamviewer_id:inventory.id_Teamviewer,action_double_click:plugin};
 const repository={get:()=>inventory,getSchema:()=>schema};
 window.NMPSharedDeviceEditor={sshLaunchMarkup:device=>`SSH ${device.ip}`};
 const context={window,MONITORING_NETWORK_TOOLS:{},monitoringDeviceRepository:repository,getMonitoringDeviceRepository:()=>repository,
  executeNativeMonitoringRemoteAction:(device,status)=>calls.push({device,builtin:status.builtin}),
  openMonitoringToolModal:(title,body)=>calls.push({title,body})};
 const build=extract('portal.js','nativeMonitoringDeviceActions',context);
 const button=build(snapshot,{schema}).find(row=>row.rowAction);
 assert.equal(button.id,'remote:'+plugin);assert.equal(button.disabled,false);
 extract('portal.js','monitoringRemoteActionsForDevice',context);
 extract('portal.js','runNativeMonitoringRemoteActionFromEditor',context);
 const run=extract('portal.js','runNativeMonitoringRemoteAction',context);
 await run(snapshot,button.id.slice('remote:'.length));
 assert.equal(calls.length,1);
 if(plugin==='ssh')assert.equal(calls[0].body,'SSH '+inventory.ip);
 else {assert.equal(calls[0].builtin,plugin);assert.equal(calls[0].device,snapshot);}
 if(plugin==='teamviewer')assert.equal(window.NMPRemoteActions.builtinActionUrl(snapshot,plugin),'https://start.teamviewer.com/123456789');
});

test('le coffre sépare sa configuration des deux espaces SSH et reste réservé aux administrateurs',()=>{
 const context={window:{},state:{},hasModuleBuilderPermission:()=>false,hasGlobalAdminRole:()=>true};
 const definitions=extract('portal.js','topMenuDefinitions',context);
 const vault=()=>definitions().configuration.find(entry=>entry.label==='Coffre de secrets');
 assert.equal(vault().disabled,false);
 assert.deepEqual(Array.from(vault().items,item=>[item.label,item.action]),[
  ['Configuration','menu:security:vault'],
  ['Comptes et clés SSH','menu:security:ssh'],
  ['Politiques d’accès SSH','menu:security:ssh-policies'],
 ]);
 context.hasGlobalAdminRole=()=>false;
 assert.equal(vault().disabled,true);
 const config=extract('portal.js','buildSecretsVaultModalMarkup',{
  escapeHtml:String,createModalActionsMarkup:({buttons})=>JSON.stringify(buttons),
 })({});
 assert.match(config,/secrets-vault:initialize/);
 assert.match(config,/secrets-vault:test/);
 assert.doesNotMatch(config,/ssh/i);
});

test('les actions utilisent les SVG partagés avec des libellés accessibles',()=>{
 const window=remoteContext();
 const {formControls}=require('./shared_ui_test_helpers.cjs').loadSharedUi(window);
 const symbols=new Set();
 for(const icon of ['add','edit','delete','copy','list','reveal-password','settings','refresh','download','upload','run','stop','key','ban','restore','web','teamviewer','screen','ssh-terminal']){
  const html=formControls.createIconActionButtonMarkup({icon,title:'Action',disabled:true});
  assert.match(html,/aria-label="Action"/);
  assert.match(html,/disabled/);
  const svg=html.match(/<svg[^>]*>(.*?)<\/svg>/)?.[1];
  assert.ok(svg && !symbols.has(svg),icon);
  symbols.add(svg);
 }
 for(const preset of ['cancel','back','close','save','add','settings','refresh','download','import','export','stop','run']){
  assert.match(formControls.createActionButtonMarkup({preset}),/<svg /,preset);
 }
 const remote=['remote_desktop','web','teamviewer','ssh'].map(action_key=>window.NMPRemoteActions.actionIcon({action_key}));
 assert.equal(new Set(remote.map(window.NMPSharedIcons.action)).size,4);
 assert.equal(window.NMPSharedIcons.action('<script>'), '');
});
