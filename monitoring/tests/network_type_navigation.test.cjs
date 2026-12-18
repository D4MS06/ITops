const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
function functions(){
 const calls=[];
 const context={URL,window:{location:{href:'https://itops.example/network-equipment?device_type=switch'},sessionStorage:{getItem:()=>JSON.stringify({device_type:'server',device_id:'old-record',edit:true})}},
  NETWORK_EQUIPMENT_NAVIGATION_STORAGE_KEY:'fixture',networkEquipmentModuleContext:true,state:{deviceTypes:[{code:'switch'}]},inventoryFeedback:{textContent:''},viewDeviceTypeInventory:async type=>calls.push(type)};
 vm.createContext(context);
 for(const name of ['pendingNetworkEquipmentDeviceNavigation','consumeNetworkEquipmentDeviceNavigation']){
  const start=source.indexOf((name.startsWith('consume')?'async ':'')+'function '+name+'(');
  const end=source.indexOf('\n}',start)+2;
  vm.runInContext(source.slice(start,end),context);
 }
 return {context,calls};
}
test('type shortcut opens the shared inventory filter without reopening an old device',async()=>{
 const {context,calls}=functions();
 const target=context.pendingNetworkEquipmentDeviceNavigation(new URL(context.window.location.href));
 assert.equal(target.device_type,'switch');assert.equal(target.device_id,'');assert.equal(target.edit,false);
 await context.consumeNetworkEquipmentDeviceNavigation();assert.deepEqual(calls,['switch']);
});
test('a removed equipment type reports the error without opening a different inventory',async()=>{
 const {context,calls}=functions();context.window.location.href='https://itops.example/network-equipment?device_type=removed';
 await context.consumeNetworkEquipmentDeviceNavigation();assert.equal(calls.length,0);assert.match(context.inventoryFeedback.textContent,/n’existe plus/);
});

test('SNMP shortcut opens the selected device at the approval field and clears navigation',async()=>{
 const {context}=functions();
 const device={id:'nas',device_type:'server'};
 let opened,cleaned;
 context.window.location.href='https://itops.example/network-equipment?device_type=server&device_id=nas&edit=1&focus=snmp';
 context.window.history={replaceState:(_,__,url)=>{cleaned=url;}};
 context.window.sessionStorage.removeItem=()=>{};
 Object.assign(context,{inventoryDeviceByTypeAndId:(type,id)=>type==='server'&&id==='nas'?device:null,
  deviceKey:()=>device.id,renderInventoryDetail:()=>{},ensureInventorySideData:async()=>{},
  openDeviceModal:async(row,options)=>{opened={row,...options};}});
 await context.consumeNetworkEquipmentDeviceNavigation();
 assert.deepEqual(opened,{row:device,mode:'edit',focusSnmp:true});
 assert.equal(cleaned,'/network-equipment');
});
