/* Final acceptance on the real UI engines, fake records and intercepted writes. */
exports.menu = `
if(innerWidth<=960)document.querySelector('.shared-page-menu-toggle').click();
window.acceptanceMenuVersion=1;window.acceptanceMenuOpens=0;
topMenuController.open(menuConfiguration,'configuration',{buildMarkup:()=>NMPSharedMenu.createSubmenu('Paramètres',NMPSharedMenu.createMenuButton('Version '+acceptanceMenuVersion,'acceptance:menu')),onAfterOpen:()=>acceptanceMenuOpens++});
topMenuPanel.querySelector('.context-menu-summary').click();
topMenuPanel.querySelector('[data-action="acceptance:menu"]').focus();
`;
exports.date = `
document.querySelector('[name="name"]').focus();
window.acceptanceDate=requestNotificationReminderDate();
`;
exports.volume = `
window.acceptanceRows=Array.from({length:2000},(_,i)=>({id:String(i+1),name:'Équipement '+String(i+1).padStart(4,'0'),site:i%2?'A':'B'}));
openModal('Inventaire volumineux',NMPSharedUi.treeView.buildSectionMarkup({title:'2000 équipements',searchId:'acceptance-search',headId:'acceptance-head',bodyId:'acceptance-body'}),{inlineHost:'portal'});
class AcceptanceTree extends NMPSharedUi.treeView.SharedTreeView {}
window.acceptanceActions=[];
window.acceptanceTree=new AcceptanceTree({headElement:document.getElementById('acceptance-head'),bodyElement:document.getElementById('acceptance-body'),searchInput:document.getElementById('acceptance-search'),getRows:()=>acceptanceRows,searchText:row=>row.name+' '+row.site,getRowKey:row=>row.id,getColumns:()=>[{key:'name',label:'Nom',priority:'primary'},{key:'site',label:'Site'},{key:'actions',label:'Actions',actions:true,sortable:false}],rowActions:[{id:'edit',label:'Modifier',icon:'edit'}],onTreeAction:({rows})=>acceptanceActions.push(rows[0].id),selectable:true});
acceptanceTree.render();
`;

const preferenceSetup = `
window.acceptanceRealFetch=window.fetch;
window.fetch=(url,options={})=>{
 if(!String(url).startsWith('/user-preferences/'))return acceptanceRealFetch(url,options);
 const session=new Headers(options.headers).get('Authorization')||'';
 const store=JSON.parse(sessionStorage.getItem('acceptance-preferences')||'{}');
 const key=session+':'+url;
 if(options.method==='PUT'){store[key]={...JSON.parse(options.body),has_preference:true};sessionStorage.setItem('acceptance-preferences',JSON.stringify(store));}
 return Promise.resolve(new Response(JSON.stringify(store[key]||{}),{headers:{'Content-Type':'application/json'}}));
};
state.moduleAccess=[];showPortal();
window.mountAcceptancePreferences=()=>{
 openModal('Préférences de colonnes',NMPSharedUi.treeView.buildSectionMarkup({title:'Préférences',headId:'pref-head',bodyId:'pref-body'}),{inlineHost:'portal'});
 class PreferenceTree extends NMPSharedUi.treeView.SharedTreeView {}
 window.acceptancePreferenceTree=new PreferenceTree({headElement:document.getElementById('pref-head'),bodyElement:document.getElementById('pref-body'),columnVisibilityStorageKey:'acceptance:reconnect',getColumns:()=>[{key:'name',label:'Nom'},{key:'site',label:'Site'}],getRows:()=>[{id:1,name:'Poste fictif',site:'A'}],getRowKey:row=>String(row.id)});
 acceptancePreferenceTree.render();
};
`;

exports.check=async({scenario,width,evaluate,send,waitUntil,capture})=>{
 const escape=async()=>{await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});};
 if(scenario==='acceptance-preferences'){
  const previous=await evaluate(`({token:localStorage.getItem('nmp_token'),theme:document.documentElement.dataset.uiTheme})`);
  await evaluate(`sessionStorage.removeItem('acceptance-preferences');${preferenceSetup}localStorage.setItem('nmp_token','fixture-alice');mountAcceptancePreferences();`);
  await evaluate(`acceptancePreferenceTree.viewTools.querySelector('[data-tree-view="columns"]').click();document.querySelector('[data-tree-column-toggle][value="site"]').click();NMPSharedUi.shell.closeContextMenu();NMPSharedUi.theme.setLocalUiTheme(${JSON.stringify(previous.theme)});`);
  await waitUntil(`JSON.parse(sessionStorage.getItem('acceptance-preferences')||'{}')['Bearer fixture-alice:/user-preferences/treeviews/acceptance%3Areconnect']?.hidden_columns?.includes('site')`);
  await send('Page.reload',{ignoreCache:true});
  await waitUntil(`document.readyState==='complete'&&!!window.NMPSharedUi&&typeof showPortal==='function'`);
  await evaluate(`${preferenceSetup}mountAcceptancePreferences();NMPSharedUi.theme.restorePreference();`);
  await waitUntil(`acceptancePreferenceTree.hiddenColumnKeys.has('site')&&document.documentElement.dataset.uiTheme===${JSON.stringify(previous.theme)}`);
  await capture('after-reload');
  await evaluate(`acceptancePreferenceTree.destroy();localStorage.setItem('nmp_token','fixture-bob');mountAcceptancePreferences();`);
  await waitUntil(`!acceptancePreferenceTree.hiddenColumnKeys.has('site')`);
  // Return to Alice: the persisted preferences must still belong to her.
  await evaluate(`acceptancePreferenceTree.destroy();localStorage.setItem('nmp_token','fixture-alice');mountAcceptancePreferences();`);
  await waitUntil(`acceptancePreferenceTree.hiddenColumnKeys.has('site')`);
  await evaluate(`acceptancePreferenceTree.destroy();window.fetch=acceptanceRealFetch;sessionStorage.removeItem('acceptance-preferences');${previous.token===null?"localStorage.removeItem('nmp_token');":`localStorage.setItem('nmp_token',${JSON.stringify(previous.token)});`}`);
  return {columnsAndThemeAfterReload:true,separateAccounts:true,transport:'real shared API, intercepted persistence in fixture sessionStorage'};
 }
 if(scenario==='acceptance-menu'){
  await evaluate(`(async()=>{acceptanceMenuVersion=2;await Promise.resolve();if(!topMenuController.refresh({menuKey:'configuration'}))throw Error('Menu refresh refused');const summary=topMenuPanel.querySelector('.context-menu-summary');if(summary.getAttribute('aria-expanded')!=='true'||document.activeElement.dataset.action!=='acceptance:menu'||!document.activeElement.textContent.includes('2')||acceptanceMenuOpens!==1)throw Error('Refresh lost disclosure, focus or reran opening hooks');})()`);
  await capture('refreshed');
  await evaluate(`topMenuController.close();if(topMenuController.refresh({menuKey:'configuration'})||!topMenuPanel.hidden)throw Error('Late refresh reopened a closed menu');`);
  return {asyncRefreshPreservesDisclosureAndFocus:true,lateRefreshDoesNotReopen:true};
 }
 if(scenario==='acceptance-date'){
  await evaluate(`const child=document.querySelector('[data-shared-child-modal]');if(!child||child.dataset.presentation!=='sheet'||!appModalPanel.inert)throw Error('Date form does not inherit the child sheet');const form=child.querySelector('form');form.requestSubmit();if(!child.isConnected||!form.querySelector('[name="due_date"]').closest('[data-shared-field]'))throw Error('Empty date submitted or common field missing');`);
  await escape();if(await evaluate('acceptanceDate')!=='')throw Error('Cancelled date lost its contract');
  await evaluate(`window.acceptanceDate=requestNotificationReminderDate({title:'Rappel de démonstration'});const field=document.querySelector('[data-shared-child-modal] [name="due_date"]');field.value='2026-12-15';`);
  await capture('valid');
  await evaluate(`document.querySelector('[data-shared-child-modal] form').requestSubmit()`);
  if(await evaluate('acceptanceDate')!=='2026-12-15')throw Error('Date value lost');
  await waitUntil(`!document.querySelector('[data-shared-child-modal]')&&!appModalPanel.inert&&appModalPanel.contains(document.activeElement)`);
  return {requiredDate:true,cancelAndSave:true,parentRestored:true,sharedFieldsAndSheet:true};
 }
 if(scenario==='acceptance-volume'){
  await evaluate(`if(acceptanceTree.getVisibleRows().length!==2000)throw Error('Large inventory truncated');const search=document.getElementById('acceptance-search');search.value='1999';search.dispatchEvent(new Event('input',{bubbles:true}));`);
  await waitUntil(`acceptanceTree.getVisibleRows().length===1`);
  await evaluate(`document.querySelector('#acceptance-body [data-tree-action="edit"]').click()`);
  await waitUntil(`acceptanceActions.length===1`);
  await evaluate(`if(acceptanceActions[0]!=='1999')throw Error('Action lost filtered identity');window.acceptanceOriginalBody=acceptanceTree.bodyElement;for(let i=0;i<8;i++){openModal('Fiche longue','<form class="modal-form">'+Array.from({length:40},(_,n)=>NMPSharedUi.createFieldMarkup({key:'field_'+n,label:'Champ '+n,value:'Brouillon '+n})).join('')+'</form>',{inlineHost:'portal'});if(appModalPanel.getBoundingClientRect().right!==innerWidth)throw Error('Sheet position changed');closeModal();}if(acceptanceTree.bodyElement!==acceptanceOriginalBody||acceptanceTree._destroyed||acceptanceTree.getVisibleRows().length!==1)throw Error('Repeated sheets reset the inventory');openModal('Fiche longue','<form class="modal-form">'+Array.from({length:40},(_,n)=>NMPSharedUi.createFieldMarkup({key:'long_'+n,label:'Champ '+n,value:'Valeur longue '.repeat(15)})).join('')+'</form>',{inlineHost:'portal'});appModalBody.scrollTop=appModalBody.scrollHeight;`);
  await capture('long-form');
  await send('Emulation.setDeviceMetricsOverride',{width:720,height:500,deviceScaleFactor:2,mobile:false});
  await capture('zoom200');
  await evaluate(`if(document.documentElement.scrollWidth>innerWidth||appModalBody.scrollWidth>appModalBody.clientWidth+1)throw Error('Long sheet overflows at 200 percent');`);
  await send('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:false});
  await escape();await waitUntil(`appModal.dataset.presentation==='workspace'&&!modalController.hasWorkspace`);
  return {rows:2000,filteredActionIdentity:true,repeatedSheetCycles:8,longFormScroll:true,zoom200:true};
 }
 if(scenario==='acceptance-downloads'){
  return await evaluate(`(async()=>{const old=NMPSharedDownload.downloadBinary,calls=[];NMPSharedDownload.downloadBinary=async options=>{calls.push(options);return {filename:options.defaultFilename};};try{await downloadConfigLibraryFile('fixture/id');state.storageExplorer.rootId='fixture-root';await downloadStorageExplorerItem('sous-dossier/demo.cfg');if(calls.length!==2||calls[0].url!=='/config-files/fixture%2Fid/download'||calls[1].defaultFilename!=='demo.cfg'||!calls[1].url.includes('root_id=fixture-root'))throw Error('Downloads do not use the shared authenticated binary transport');return {configurationAndStorageUseSharedDownload:true};}finally{NMPSharedDownload.downloadBinary=old;}})()`);
 }
 return null;
};
