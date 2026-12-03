/* Real shared surfaces, fake records. No authenticated mutation is performed. */
exports.context = `
window.sheetReference={tree:state.noCodeServiceRecordContext._recordsTreeView,body:document.getElementById('service-records-body'),search:document.getElementById('service-records-search')};
sheetReference.search.value='Poste';
sheetReference.tree.selectedRowKeys.add('1');
sheetReference.trigger=appModalBody.querySelector('button');sheetReference.trigger.focus();
state.noCodeServiceRecordContext.service.tile_config={form_layout:{single_column:true}};
openNoCodeRecordEditor(state.noCodeServiceRecordContext.records[0]);
`;
exports.profile = `
if(innerWidth<=960)document.querySelector('.shared-page-menu-toggle').click();
profileMenuController.open();
`;
exports.submenu = `
if(innerWidth<=960)document.querySelector('.shared-page-menu-toggle').click();
topMenuController.open(menuConfiguration,'configuration',{buildMarkup:()=>NMPSharedMenu.createSubmenu('Paramètres',NMPSharedMenu.createMenuButton('Action de démonstration','reference:action'))});
topMenuPanel.querySelector('.context-menu-summary').click();
`;
exports.check = async ({scenario,width,evaluate,send,waitUntil,capture}) => {
 const escape = async()=>{
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
 };
 if(scenario==='monitoring-consumer') {
  await evaluate(`window.sheetMonitoringBody=document.getElementById('migration-monitoring');nativeMonitoringModule=migrationMonitor;openModal('Fiche équipement','<form><input name="monitoring_probe"></form>',{inlineHost:'portal'});if(nativeMonitoringModule!==migrationMonitor||!sheetMonitoringBody.isConnected||!modalController.hasWorkspace)throw Error('Monitoring was destroyed by the sheet');closeModal();if(nativeMonitoringModule!==migrationMonitor||document.getElementById('migration-monitoring')!==sheetMonitoringBody)throw Error('Monitoring was remounted on return');nativeMonitoringModule=null;`);
  return {monitoringPreservedWithoutRemount:true};
 }
 if(scenario==='sidebar-submenu') {
  const menu=await evaluate(`(()=>{const summary=topMenuPanel.querySelector('.context-menu-summary'),submenu=summary.nextElementSibling;const p=topMenuPanel.getBoundingClientRect(),s=submenu.getBoundingClientRect();return {expanded:summary.getAttribute('aria-expanded'),visible:s.height>0,contained:s.left>=p.left&&s.right<=p.right,controls:summary.getAttribute('aria-controls')===submenu.id};})()`);
  if(menu.expanded!=='true'||!menu.visible||!menu.contained||!menu.controls)throw Error('Sidebar submenu: '+JSON.stringify(menu));
  await evaluate(`const summary=topMenuPanel.querySelector('.context-menu-summary');summary.click();if(summary.getAttribute('aria-expanded')!=='false'||summary.nextElementSibling.getBoundingClientRect().height)throw Error('Submenu failed to collapse');summary.focus();`);
  if(!await evaluate(`document.activeElement===topMenuPanel.querySelector('.context-menu-summary')`))throw Error('Submenu focus unavailable: '+await evaluate(`JSON.stringify({active:document.activeElement.outerHTML.slice(0,200),inert:topMenuPanel.closest('[inert]')?.className,hidden:topMenuPanel.hidden,disabled:topMenuPanel.querySelector('.context-menu-summary').disabled})`));
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
  await waitUntil(`topMenuPanel.querySelector('.context-menu-summary').getAttribute('aria-expanded')==='true'`);
  await capture('keyboard');
  return {insideSidebar:true,clickAndKeyboardDisclosure:true};
 }
 if(scenario==='profile-menu') {
  const menu=await evaluate(`(()=>{const panel=document.getElementById('profile-menu-panel')||document.querySelector('.shared-profile-menu');const sidebar=document.querySelector('.shared-page-sidebar');const p=panel.getBoundingClientRect(),s=sidebar.getBoundingClientRect();return {left:p.left,right:p.right,sideLeft:s.left,sideRight:s.right,visible:p.height>0,account:!!panel.querySelector('[data-action="profile:account"]')};})()`);
  if(!menu.visible||!menu.account||menu.left<menu.sideLeft||menu.right>menu.sideRight)throw Error('Profile menu is outside the sidebar: '+JSON.stringify(menu));
  await evaluate(`document.querySelector('[data-action="profile:account"]').click()`);
  await waitUntil(`!!document.querySelector('[data-shared-child-modal][data-presentation="sheet"]')`);
  await capture('account');await escape();
  await waitUntil(`!document.querySelector('[data-shared-child-modal]')`);
  return {insideSidebar:true,accountInSharedSheet:true};
 }
 if(scenario!=='sheet-context')return null;
 await waitUntil(`appModal.dataset.presentation==='sheet'&&modalController.hasWorkspace`);
 const dimensions=await evaluate(`(()=>{const r=appModalPanel.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,height:r.height,width:r.width,overflow:appModalBody.scrollWidth-appModalBody.clientWidth};})()`);
 if(Math.abs(dimensions.right-width)>1||dimensions.top!==0||dimensions.height!==1000||Math.abs(dimensions.width-Math.min(width,560))>1||dimensions.overflow>1)throw Error('Sheet geometry: '+JSON.stringify(dimensions));
 await evaluate(`if(!sheetReference.body.isConnected||!sheetReference.body.closest('[inert]')||sheetReference.tree.destroyed)throw Error('Underlying inventory lost');const ids=Array.from(document.querySelectorAll('[id]')).map(n=>n.id);if(new Set(ids).size!==ids.length)throw Error('Suspended workspace duplicated ids');const form=appModalBody.querySelector('form');form.dataset.sharedFormBusy='true';if(closeModal()!==false||appModal.dataset.presentation!=='sheet')throw Error('Busy sheet closed');delete form.dataset.sharedFormBusy;`);
 await escape();
 await waitUntil(`appModal.dataset.presentation==='workspace'&&!state.noCodeRecordEditor`);
 await evaluate(`if(document.getElementById('service-records-body')!==sheetReference.body||sheetReference.search.value!=='Poste'||!sheetReference.tree.selectedRowKeys.has('1')||modalController.hasWorkspace||appModalPanel.getAttribute('aria-modal')!=='false')throw Error('Workspace state was not restored');`);
 await capture('restored');
 await evaluate(`openModal('Nouvelle fiche','<form class="modal-form"><input name="probe" value="Brouillon"></form>',{inlineHost:'portal'});window.sheetChild=NMPSharedUi.shell.createChildModal({title:'Sous-fiche',bodyMarkup:'<form><input name="nested"></form>'});`);
 await escape();await waitUntil(`!document.querySelector('[data-shared-child-modal]')&&appModal.dataset.presentation==='sheet'&&!appModalPanel.inert`);
 await escape();await waitUntil(`appModal.dataset.presentation==='workspace'&&!modalController.hasWorkspace`);
 // Replacing a sheet with a refreshed inventory must release the old trees.
 await evaluate(`openModal('Fiche','<form><input name="probe"></form>');openModal('Inventaire actualisé',NMPSharedUi.treeView.buildSectionMarkup({title:'Liste actualisée'}),{inlineHost:'portal'});if(modalController.hasWorkspace||document.querySelector('.shared-workspace-context')||sheetReference.body.isConnected)throw Error('Old workspace retained after refresh');closeModal();if(document.body.style.overflow==='hidden')throw Error('Scroll lock leaked');`);
 return {rightSheet:dimensions,inventoryPreserved:true,busyClosePrevented:true,selectionAndSearchRestored:true,nestedEscape:true,workspaceReplacementReleased:true};
};
