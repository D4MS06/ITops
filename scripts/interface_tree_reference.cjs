/* Real shared TreeView and pilot adapters; data and domain mutations remain in memory. */
exports.network = `
state.inventory = Array.from({length: 12}, (_, index) => ({id:index+1,device_type:'computer',name:index===0?'Poste avec un libellé très long pour vérifier les petites largeurs':'Poste '+String(index+1).padStart(2,'0'),ip:'192.0.2.'+(index+1),description:'Données fictives',notify:true,custom_data:{deployment_status:index%2?'Stocké':'Déployé'}}));
state.deviceSchemas.computer={fields:[],actions:[{action_key:'remote_desktop',label:'Remote Desktop',target_kind:'builtin',target_value:'remote_desktop',os_scope:'windows'}]};
state.inventory[0].device_subtype='windows';state.inventory[0].action_double_click='remote_desktop';
renderInventoryList();
window.treeReference = {tree:ensureInventoryTreeView(),actions:[]};
runConfiguredDefaultRemoteAction=async item=>{treeReference.remoteDevice=item.id;};
openDeviceModal = async item => {treeReference.actions.push({action:item?'edit':'add',id:item?.id??null});};
`;

exports.inventory = `
const ctx=state.noCodeServiceRecordContext;
ctx.records=Array.from({length:12},(_,index)=>({id:index+1,label:'Matériel '+String(index+1).padStart(2,'0'),values:{nom:index===0?'Matériel avec un libellé très long pour vérifier les petites largeurs':'Matériel '+String(index+1).padStart(2,'0'),site:index%2?'Bâtiment B':'Bâtiment A'}}));
ctx.recordsPage={...ctx.recordsPage,source:'all',limit:0,total:12,offset:0};
ctx.service.fields.find(field=>field.field_key==='site').quick_filter=true;
renderNoCodeServiceRecordsModal({inline:true});
state.moduleAccess.find(row=>row.code==='service_demo').permissions.push('configure');
setActiveModuleMenuContext({kind:'service',code:'service_demo',serviceCode:'demo',label:ctx.service.label});
applyPortalModuleTileVisibility();
window.treeReference={tree:ctx._recordsTreeView,actions:[]};
openNoCodeRecordEditor = row => {treeReference.actions.push({action:'edit',id:row.id});};
if(innerWidth<640)ctx._recordsTreeView.viewTools.scrollIntoView({block:'center'});
`;

exports.check = async ({scenario,width,evaluate,send,waitUntil,capture}) => {
 if(!['network','inventory'].includes(scenario))return null;
 const network=scenario==='network';
 if(!network){
  await evaluate(`const actions=appModalPanel.querySelector('.shared-workspace-actions');const gear=actions.querySelector('[data-workspace-action="menu:active-module:data:definition"]');if(!gear||actions.firstElementChild!==gear||gear.querySelector('.ui-action-btn-label')||!gear.getAttribute('aria-label'))throw Error('Missing accessible configuration gear before data');const toolbar=appModalBody.querySelector('[data-action="service:record:add"]').parentElement;if(toolbar.querySelector('button').dataset.action!=='service:record:add'||appModalBody.querySelector('[data-action="service:definition:edit"]'))throw Error('Inventory action order or obsolete definition button');window.toolbarActionCalls=[];window.savedToolbarAction=runActiveModuleDataAction;runActiveModuleDataAction=async action=>{toolbarActionCalls.push(action);return true;};gear.click();`);
  await waitUntil(`toolbarActionCalls.length===1`);
  await evaluate(`if(toolbarActionCalls[0]!=='menu:active-module:data:definition')throw Error('Configuration action not routed');appModalBody.querySelector('[data-action="service:records:transfer"]').click();`);
  await waitUntil(`!topMenuPanel.hidden`);
  await evaluate(`const items=[...topMenuPanel.querySelectorAll('[data-action]')];if(items.length!==2||items[0].dataset.action!=='service:records:import'||items[1].dataset.action!=='service:records:export')throw Error('Missing import/export child choices');window.savedRecordAction=handleNoCodeModalClick;handleNoCodeModalClick=async button=>{if(button.dataset.action==='service:records:export'){toolbarActionCalls.push(button.dataset.action);return true;}return savedRecordAction(button);};`);
  await capture('transfer-menu');
  await evaluate(`topMenuPanel.querySelector('[data-action="service:records:export"]').click();`);
  await waitUntil(`toolbarActionCalls.length===2`);
  await evaluate(`if(toolbarActionCalls[1]!=='service:records:export')throw Error('Export routing lost');handleNoCodeModalClick=savedRecordAction;runActiveModuleDataAction=savedToolbarAction;const row=state.moduleAccess.find(row=>row.code==='service_demo');row.permissions=row.permissions.filter(p=>p!=='configure');applyPortalModuleTileVisibility();if(appModalPanel.querySelector('[data-workspace-action="menu:active-module:data:definition"]'))throw Error('Configuration exposed without permission');`);
 }
 if(network){
  await evaluate(`window.transferCalls=[];window.savedInventoryImport=runDeviceInventoryImportFlow;window.savedInventoryExport=runDeviceInventoryExportFlow;runDeviceInventoryImportFlow=async()=>transferCalls.push('import');runDeviceInventoryExportFlow=async()=>transferCalls.push('export');state.moduleAccess.find(row=>row.code==='network_equipment').permissions=['export'];inventoryTypeFilter.value='';document.querySelector('[data-inventory-transfer]').click();if(!topMenuPanel.querySelector('[data-action="inventory:import"]').disabled)throw Error('Import enabled without a type');closeTopMenu();inventoryTypeFilter.value='computer';document.querySelector('[data-inventory-transfer]').click();if(topMenuPanel.querySelectorAll('[data-action]').length!==2)throw Error('Missing native transfer choices');topMenuPanel.querySelector('[data-action="inventory:import"]').click();`);
  await waitUntil(`transferCalls.length===1`);
  await evaluate(`document.querySelector('[data-inventory-transfer]').click();topMenuPanel.querySelector('[data-action="inventory:export"]').click();`);
  await waitUntil(`transferCalls.length===2`);
  await evaluate(`if(transferCalls.join(',')!=='import,export')throw Error('Native transfer handlers changed');runDeviceInventoryImportFlow=savedInventoryImport;runDeviceInventoryExportFlow=savedInventoryExport;inventoryTypeFilter.value='';`);
  await evaluate(`const button=document.querySelector('[data-tree-action="device:remote-default"]'),svg=button?.querySelector('svg[data-icon="screen"]');if(!svg||!button.getAttribute('aria-label')?.includes('Remote Desktop'))throw Error('Missing accessible remote action icon');const size=svg.getBoundingClientRect();if(size.width<16||size.width>20||size.height<16||size.height>20||getComputedStyle(svg).stroke==='none')throw Error('Unreadable action glyph size or stroke');button.click();`);
  await waitUntil(`treeReference.remoteDevice===1`);
  await evaluate(`const actions=ensureSupervisionTreeView().rowActions([state.inventory[0]]);if(!actions.some(action=>action.id==='device:remote-default'&&action.icon==='screen'))throw Error('Standalone monitoring lacks the shared remote action');`);
  await capture('remote-action');
 }
 const search=network?'inventory-search':'service-records-search';
 const sort=network?'name':'field:nom';
 const edit=network?'device:edit':'edit';
 await evaluate(`(()=>{
  const tree=treeReference.tree;
  if(!(tree instanceof NMPSharedUi.treeView.SharedTreeView)||tree.getVisibleRows().length!==12)throw Error('Pilot missing rows');
  tree.sortState.column='';tree.sortState.direction='asc';
  const header=tree.headElement.querySelector('[data-col="${sort}"]');
  if(!header)throw Error('Missing sortable column');
  header.click();
  if(tree.sortState.direction!=='asc')throw Error('Duplicate sort binding');
  tree.headElement.querySelector('[data-col="${sort}"]').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  if(tree.sortState.direction!=='desc')throw Error('Keyboard sort lost');
  const checkbox=tree.bodyElement.querySelector('[data-tree-select-row]');
  checkbox.checked=true;checkbox.dispatchEvent(new Event('change',{bubbles:true}));
  treeReference.selected=checkbox.value;
  if(tree.getSelectedRows().length!==1)throw Error('Selection lost');
  const input=document.getElementById('${search}');input.value='12';input.dispatchEvent(new Event('input',{bubbles:true}));
 })()`);
 await evaluate(`(async()=>{
  const tree=treeReference.tree,save=NMPSharedDownload.saveBlob;
  let csv='';
  NMPSharedDownload.saveBlob=async blob=>{csv=await blob.text();return 'demo.csv';};
  try {
   await NMPSharedImport.downloadTreeViewExport({resourceCode:'${network?'network_equipment':'demo'}',tree,
    getCellValue:(row,column)=>${network?'row[column.key]':'noCodeRecordColumnValue(row,column)'}});
   if(csv.split('\\r\\n')[0].includes('Actions')||csv.split('\\r\\n').length!==tree.getVisibleRows().length+2)throw Error('Export projection lost its columns or rows');
  } finally {NMPSharedDownload.saveBlob=save;}
 })()`);
 await waitUntil('treeReference.tree.getVisibleRows().length===1');
 await evaluate(`treeReference.tree.bodyElement.querySelector('[data-tree-action="${edit}"]').click()`);
 await waitUntil('treeReference.actions.length===1');
 await evaluate(`(()=>{
  const tree=treeReference.tree;
  if(treeReference.actions[0].id!==12)throw Error('Action targeted another record after sort/filter');
  const input=document.getElementById('${search}');input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));
  if(!tree.getSelectedKeys().includes(treeReference.selected))throw Error('Filter lost selection');
  tree.clearSelection();
  tree.bodyElement.querySelector('td:not(.shared-treeview-select-cell)').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:40,clientY:100}));
  if(!document.querySelector('[data-tree-context-action]'))throw Error('Context menu with no previous selection lost');
 })()`);
 await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'});
 await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'});
 if(network){
  await evaluate(`inventoryDeploymentStatusFilter.value='Stocké';inventoryDeploymentStatusFilter.dispatchEvent(new Event('change',{bubbles:true}));`);
  await waitUntil('treeReference.tree.getVisibleRows().length===6');
  await evaluate(`inventoryDeploymentStatusFilter.value='';inventoryDeploymentStatusFilter.dispatchEvent(new Event('change',{bubbles:true}));`);
 } else {
  await evaluate(`(()=>{const filter=document.querySelector('[data-no-code-quick-filter="site"]');if(!filter)throw Error('Filter not declared');filter.value='Bâtiment B';filter.dispatchEvent(new Event(filter.tagName==='SELECT'?'change':'input',{bubbles:true}));})()`);
  await waitUntil('treeReference.tree.getVisibleRows().length===6');
  await evaluate(`(()=>{const filter=document.querySelector('[data-no-code-quick-filter="site"]');filter.value='';filter.dispatchEvent(new Event(filter.tagName==='SELECT'?'change':'input',{bubbles:true}));})()`);
 }
 await waitUntil('treeReference.tree.getVisibleRows().length===12');
 await evaluate(`(()=>{
  const tree=treeReference.tree;
  tree.clearSelection();
  tree.headElement.querySelector('[data-tree-select-all]').click();
  if(tree.getSelectedRows().length!==12)throw Error('Select all targeted wrong rows');
  if(!tree.batchActionsElement.querySelector('[data-tree-batch-select]'))throw Error('Batch toolbar missing');
 })()`);
 await capture('selection');
 await evaluate(`(()=>{
  const tree=treeReference.tree;tree.clearSelection();
  tree.viewTools.querySelector('[data-tree-view="density"]').click();
  if(tree.tableElement.dataset.density!=='comfortable')throw Error('Density toggle did not leave the global compact default');
  tree.viewTools.querySelector('[data-tree-view="density"]').click();
  tree.viewTools.querySelector('[data-tree-view="columns"]').click();
  if(!document.querySelector('[data-tree-column-toggle]'))throw Error('Column picker unavailable');
  if(innerWidth<640) {
   for(const button of document.querySelectorAll('.shared-treeview-title-actions button,.shared-treeview-pagination button')) {
    const rect=button.getBoundingClientRect();
    if(rect.right>innerWidth||rect.left<0)throw Error('Inventory action clipped');
   }
  }
 })()`);
 await capture('columns');
 await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'});
 await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'});
 await evaluate(`(()=>{
  const tree=treeReference.tree;
  const columns=tree._resolveColumns(),secondary=columns.find(column=>column.priority==='secondary'&&!column.actions);
  const index=columns.indexOf(secondary);
  tree._setColumnHidden(secondary,index,true);
  if(tree.getVisibleColumns().includes(secondary))throw Error('Hidden column still exported');
  tree._setColumnHidden(secondary,index,false);
  const keys=columns.map((column,index)=>tree._columnKey(column,index));
  tree.columnOrder=keys.slice().reverse();tree.render();
  const head=[...tree.headElement.querySelectorAll('[data-tree-column-key]')].map(node=>node.dataset.treeColumnKey);
  const cells=[...tree.bodyElement.querySelector('tr').querySelectorAll('[data-tree-column-key]')].map(node=>node.dataset.treeColumnKey);
  if(head.join()!==cells.join())throw Error('Cells lost their declared column after reorder');
  tree.columnOrder=[];tree.render();
 })()`);
 if(width===390){
  await evaluate(`(()=>{
   const tree=treeReference.tree,secondary=tree.bodyElement.querySelector('.shared-treeview-secondary');
   if(!secondary||getComputedStyle(secondary).display!=='none')throw Error('Secondary columns did not collapse');
   const actions=tree.bodyElement.querySelector('.shared-treeview-actions-cell');
   if(actions.getBoundingClientRect().width===0)throw Error('Essential actions unavailable');
   tree.viewTools.querySelector('[data-tree-view="all"]').click();
   if(getComputedStyle(secondary).display==='none')throw Error('Secondary columns cannot be revealed');
   if(document.documentElement.scrollWidth>innerWidth)throw Error('Document overflow');
  })()`);
  await capture('all-columns');
 }
 await evaluate(`(async()=>{
  const old=treeReference.tree,head=old.headElement,body=old.bodyElement;
  if(${network}) { old.destroy();old.destroy();networkEquipmentTreeView=null;treeReference.tree=ensureInventoryTreeView(); }
  else { old.destroy();old.destroy();state.noCodeServiceRecordContext._recordsTreeView=null;treeReference.tree=ensureServiceRecordsTreeView(state.noCodeServiceRecordContext); }
  const tree=treeReference.tree;tree.render();
  if(old.render().length||head!==tree.headElement||body!==tree.bodyElement)throw Error('Destroy/remount contract broken');
  const before=tree.sortState.direction;
  tree.headElement.querySelector('[data-col="${sort}"]').click();
  if(tree.sortState.direction===before)throw Error('Remount retained duplicate handlers');
  if(tree.wrapElement.previousElementSibling!==tree.viewTools)throw Error('View controls duplicated');
 })()`);
 if(network){
  await evaluate(`(()=>{
   const tree=treeReference.tree;tree.clearSelection();
   tree.wrapElement.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:40,clientY:100}));
   document.querySelector('[data-tree-context-action="device:add"]').click();
  })()`);
  await waitUntil(`treeReference.actions.some(action=>action.action==='add'&&action.id===null)`);
 }
 if(!network){
  await evaluate(`appModal.classList.remove('app-modal-inline');modalController.lifecycle.sync();treeReference.tree.viewTools.querySelector('[data-tree-view="columns"]').click();`);
  if(!await evaluate(`!!document.activeElement.closest('.shared-treeview-column-menu')`))throw Error('Modal trapped focus outside its column picker');
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'});
  if(!await evaluate(`!appModal.hidden&&!document.querySelector('.shared-treeview-column-menu')`))throw Error('Escape closed the inventory instead of its picker');
  await evaluate(`appModal.classList.add('app-modal-inline');modalController.lifecycle.sync();`);
 }
 return {sharedRowActions:true,keyboardSort:true,filteredActionIdentity:true,selectionPreserved:true,domainFilters:true,batchToolbar:true,columnPicker:true,columnVisibilityAndOrder:true,exportProjection:true,responsive:width===390,destroyRemount:true};
};
