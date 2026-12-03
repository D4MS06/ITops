const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../web/shared_monitoring_module.js'),'utf8');
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};};
function runtime(){
 const sockets=[],intervals=[];
 class Socket {
  constructor(){this.listeners={};sockets.push(this);}
  addEventListener(name,handler){this.listeners[name]=handler;}
  emit(data){this.listeners.message?.({data:JSON.stringify({event:'monitoring.snapshot',data})});}
  close(){this.listeners.close?.();}
 }
 const window={WebSocket:Socket,location:{protocol:'http:',host:'fixture.invalid'},setInterval:handler=>{intervals.push(handler);return intervals.length;},clearInterval(){},NMPSharedUi:{formControls:{setFeedbackState(){}}}};
 vm.runInNewContext(source,{window,HTMLElement:class {},document:{activeElement:null}});
 return {create:window.NMPMonitoringModule.create,sockets,intervals};
}
test('destroyed monitoring ignores pending snapshots and settles its loading state',async()=>{
 const env=runtime(),request=deferred(),snapshots=[],loading=[];
 const module=env.create({requestJson:()=>request.promise,onSnapshot:value=>snapshots.push(value),onLoadingChange:value=>loading.push(value)});
 const pending=module.mount();module.destroy();request.resolve({types:[],devices:{}});await pending;
 assert.deepEqual(snapshots,[]);assert.deepEqual(loading,[true,false]);assert.equal(env.intervals.length,0);
});
test('overlapping refreshes share one request and a newer realtime snapshot wins',async()=>{
 const env=runtime(),snapshots=[];let calls=0,next;
 const module=env.create({websocketToken:'fixture',requestJson:()=>{calls++;return next?.promise || Promise.resolve({revision:1});},onSnapshot:value=>snapshots.push(value.revision)});
 await module.mount();assert.equal(env.sockets.length,1);
 next=deferred();const first=module.refresh(),second=module.refresh();await Promise.resolve();
 assert.equal(calls,2);env.sockets[0].emit({revision:3});next.resolve({revision:2});await Promise.all([first,second]);
 assert.deepEqual(snapshots,[1,3]);module.destroy();env.sockets[0].emit({revision:4});assert.deepEqual(snapshots,[1,3]);
});
test('polling consumes transient failures and remains able to refresh',async()=>{
 const env=runtime();let failed=false,calls=0;
 const module=env.create({requestJson:async()=>{calls++;if(failed)throw Error('offline');return {};}});
 await module.mount();failed=true;await env.intervals[0]();failed=false;await env.intervals[0]();assert.equal(calls,3);module.destroy();
});

test('a transient schema error can recover without remounting the module',async()=>{
 const env=runtime();let calls=0;
 const module=env.create({initialContext:{filter:'computer'},requestJson:async()=>({types:[{type_code:'computer',monitoring_enabled:true}],devices:{}}),loadTypeSchema:async()=>{if(++calls===1)throw Error('offline');return {fields:[]};}});
 await module.mount();assert.equal(calls,1);await module.refresh();assert.equal(calls,2);await module.refresh();assert.equal(calls,2);module.destroy();
});
