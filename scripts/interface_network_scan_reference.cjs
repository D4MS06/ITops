/* Shared scan controls and streaming results; no real discovery requests. */
exports.seed = `
window.scanReferenceCalls=[];window.scanReferenceRequests=[];
const realFetch=window.fetch;
window.fetch=async(url,options)=>{
 if(url!=='/network-scan/stream')return realFetch(url,options);
 const request={payload:JSON.parse(options.body),signal:options.signal};scanReferenceRequests.push(request);
 const stream=new ReadableStream({start(controller){request.controller=controller;options.signal.addEventListener('abort',()=>{try{controller.error(new DOMException('Aborted','AbortError'));}catch{}});}});
 return new Response(stream,{headers:{'Content-Type':'application/x-ndjson'}});
};
let child;
const childMode=window.referenceScanChild===true;
const session=NMPNetworkScan.open({
 openModal:childMode?(title,bodyMarkup)=>{child=NMPSharedUi.shell.createChildModal({title,bodyMarkup});return child;}:openModal,
 onClose:()=>childMode?child.close():closeModal(),
 resolveKnown:ip=>ip==='192.0.2.1'?{id:1,name:'Switch déjà inventorié',ip}:null,
 onAdd:row=>scanReferenceCalls.push(['add',row.ip]),onEdit:row=>scanReferenceCalls.push(['edit',row.ip]),
 onWeb:row=>scanReferenceCalls.push(['web',row.ip]),
});
const form=document.querySelector('[data-network-scan-form]'),input=name=>form.elements.namedItem(name);
const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const send=(request,items)=>request.controller.enqueue(new TextEncoder().encode(items.map(item=>JSON.stringify(item)).join('\\n')+'\\n'));
const start=async()=>{form.requestSubmit();await frame();return scanReferenceRequests.at(-1);};
if(input('scan_mode').tagName!=='SELECT'||!input('scan_start_ip').matches(':disabled'))throw Error('Scan mode must use a shared select and suspend inactive fields');
const request=await start();
if(request.payload.mode!=='vlan'||request.payload.timeout_ms!==800||!input('scan_advanced').closest('[data-shared-field]'))throw Error('Scan defaults or shared fields changed');
send(request,[{type:'row',row:{ip:'192.0.2.1',hostname:'ignored'}},
 {type:'row',row:{ip:'192.0.2.2',hostname:'Switch <test>',vendor:'Fabricant avec un nom très long',mac:'00:11:22:33:44:55'}},
 {type:'row',row:{ip:'192.0.2.3',hostname:'Proxy',role:'itops_proxy'}},{type:'progress',done:65,total:254}]);
await frame();
const body=form.querySelector('#network-scan-body');
if(!body.classList.contains('shared-treeview-body')||body.querySelectorAll('tr[data-tree-row-key]').length!==3)throw Error('Scan results must use the shared TreeView');
if(body.querySelector('[data-tree-row-key="192.0.2.3"] [data-tree-action]')||body.querySelector('test'))throw Error('Proxy must not be added and remote strings must be escaped');
for(const [ip,actions] of [['192.0.2.1',['web','edit']],['192.0.2.2',['add','web']]]){
 const buttons=[...body.querySelectorAll('[data-tree-row-key="'+ip+'"] [data-tree-action]')];
 if(JSON.stringify(buttons.map(button=>button.dataset.treeAction))!==JSON.stringify(actions))throw Error('Scan actions do not match the device state');
 if(buttons.some(button=>!button.querySelector('.ui-action-btn-icon')||!button.getAttribute('aria-label')||button.querySelector('.ui-action-btn-label')))throw Error('Scan actions must use accessible shared icons');
 if(!buttons.find(button=>button.dataset.treeAction==='web').querySelector('[data-icon="screen"]'))throw Error('Web access must use the shared screen icon');
}
body.querySelector('[data-tree-row-key="192.0.2.2"] [data-tree-action="web"]').click();await frame();
if(JSON.stringify(scanReferenceCalls.pop())!==JSON.stringify(['web','192.0.2.2'])||!document.contains(form))throw Error('Web access must target the clicked row and keep the scan open');
body.querySelector('[data-tree-action="add"]').click();await frame();
body.querySelector('[data-tree-action="edit"]').click();await frame();
if(JSON.stringify(scanReferenceCalls)!==JSON.stringify([['add','192.0.2.2'],['edit','192.0.2.1']]))throw Error('Shared row actions lost their target');
const search=form.querySelector('#network-scan-search');
const enter=new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});search.dispatchEvent(enter);
if(!enter.defaultPrevented)throw Error('Filtering scan results must not submit or restart a discovery');
search.value='déjà';search.dispatchEvent(new Event('input',{bubbles:true}));
await frame();
if(body.querySelectorAll('tr[data-tree-row-key]').length!==1)throw Error('Shared scan search must filter results');
search.value='';search.dispatchEvent(new Event('input',{bubbles:true}));await frame();
form.querySelector('[data-stop]').click();await frame();
if(!request.signal.aborted||form.querySelector('[type="submit"]').disabled)throw Error('Stopping must abort and release scan controls');
input('scan_mode').value='manual';input('scan_mode').dispatchEvent(new Event('change',{bubbles:true}));
input('scan_advanced').checked=true;input('scan_advanced').dispatchEvent(new Event('change',{bubbles:true}));
input('scan_start_ip').value='192.0.2.1';input('scan_end_ip').value='192.0.2.254';input('scan_timeout_ms').value='1200';input('scan_workers').value='8';
const manual=await start();
if(!input('scan_vlan').matches(':disabled')||manual.payload.mode!=='manual'||manual.payload.start_ip!=='192.0.2.1'||manual.payload.timeout_ms!==1200||manual.payload.max_workers!==8)throw Error('Manual and advanced scan settings changed');
send(manual,[{type:'row',row:{ip:'192.0.2.2',hostname:'Premier nom'}},{type:'row',row:{ip:'192.0.2.2',hostname:'Nom actualisé'}}]);
manual.controller.enqueue(new TextEncoder().encode(JSON.stringify({type:'done',ok:true})));manual.controller.close();await frame();
if(body.querySelectorAll('tr[data-tree-row-key]').length!==1||!body.textContent.includes('Nom actualisé')||form.querySelector('[data-feedback]').dataset.feedbackKind!=='success')throw Error('Stream updates and a final packet without newline must complete correctly');
const truncated=await start();truncated.controller.close();await frame();
if(form.querySelector('[data-feedback]').dataset.feedbackKind!=='error')throw Error('A truncated scan must not be reported as a success');
const pending=await start();session.close();await frame();
if(!pending.signal.aborted||document.contains(form))throw Error('Closing a scan must abort the request and remove its view');
const finalSession=NMPNetworkScan.open({
 openModal:childMode?(title,bodyMarkup)=>{child=NMPSharedUi.shell.createChildModal({title,bodyMarkup});return child;}:openModal,
 onClose:()=>childMode?child.close():closeModal(),onAdd:()=>{},onEdit:()=>{},onWeb:()=>{},resolveKnown:ip=>ip==='192.0.2.1'?{name:'Switch principal',ip}:null,
});
const finalForm=document.querySelector('[data-network-scan-form]');finalForm.requestSubmit();await frame();
send(scanReferenceRequests.at(-1),[{type:'row',row:{ip:'192.0.2.1',hostname:'Switch principal'}},
 {type:'row',row:{ip:'192.0.2.2',hostname:'Équipement réseau avec un nom particulièrement long',vendor:'Fabricant réseau',mac:'00:11:22:33:44:55'}},
 {type:'progress',done:65,total:254}]);await frame();
const panel=finalForm.closest('.app-modal-panel');
if(innerWidth>=1024&&panel.getBoundingClientRect().width<innerWidth*.7)throw Error('The shared sheet must widen for discovery results');
const checkboxes=[...finalForm.querySelectorAll('input[type="checkbox"]')];
if(checkboxes.some(control=>control.getBoundingClientRect().width>24))throw Error('Scan options must keep compact checkbox sizing');
`;
