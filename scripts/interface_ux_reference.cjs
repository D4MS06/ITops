/* UX acceptance on shared components; fixture requests never reach the real API. */
exports.overview=`
state.monitoringSummaryLoaded=true;
state.monitoringSummary={types:[{type_code:'computer',label:'Ordinateurs',total:8,online:5,offline:3}]};
state.moduleAccess=state.moduleAccess.map(row=>({...row,item_count:row.code==='service_demo'?12:undefined}));
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.records=`
window.uxContext=state.noCodeServiceRecordContext;
uxContext.searchQuery='Poste';uxContext.selectedRecordKeys=['1'];uxContext.serverSort='label';uxContext.sort={column:'field:nom',direction:'desc'};
renderNoCodeServiceRecordsModal({inline:true});
`;
exports.check=async({scenario,width,evaluate:runtimeEvaluate,send,waitUntil,capture})=>{
 const evaluate = source => runtimeEvaluate(`(async()=>{${source}})()`);
 if(scenario==='ux-overview'){
  await evaluate(`if(cardsGrid.hidden||!document.querySelector('.shared-overview-head')||!cardsGrid.textContent.includes('3 hors ligne')||!cardsGrid.textContent.includes('Indisponible'))throw Error('Operational home missing counts or truthful unavailable state');`);
  await evaluate(`window.uxRequest=requestJson;window.uxPreferences=null;requestJson=async(path,options)=>path==='/dashboard-preferences/portal'&&options?.method==='PUT'?(uxPreferences=JSON.parse(options.body),uxPreferences):path==='/dashboard-preferences/portal'?{layout_mode:'sidebar-right',hidden_cards:['network_equipment']}:uxRequest(path,options);await ensurePortalDashboardEditor().refresh();if(document.querySelector('[data-dashboard-card-action="favorite"]')||document.querySelector('[data-overview-edit]')||document.querySelector('[data-overview-catalogue]'))throw Error('Redundant dashboard controls remain');if(!cardsGrid.querySelector('[data-module-code="network_equipment"]').hidden)throw Error('Hidden preference lost');profileMenuButton.click();profileMenuPanel.querySelector('[data-action="profile:dashboard-edit"]').click();`);
  await waitUntil(`ensurePortalDashboardEditor().isEditing()`);
  await evaluate(`const hidden=cardsGrid.querySelector('[data-module-code="network_equipment"]');if(hidden.hidden)throw Error('Interface editing did not reveal hidden authorized tiles');hidden.querySelector('[data-dashboard-action="visibility"]').click();`);
  await waitUntil(`!!uxPreferences&&!uxPreferences.hidden_cards.includes('network_equipment')`);
  await evaluate(`await ensurePortalDashboardEditor().setEditing(false);if(uxPreferences.layout_mode!=='sidebar-right'||portalPanel.dataset.dashboardLayout!=='grid'||cardsGrid.querySelector('[data-module-code="network_equipment"]').hidden)throw Error('Visibility personalization changed the layout or was lost');`);
  await capture('personnalisation');
  await evaluate(`window.uxNavigate=portalPageShell.navigation.navigate;window.uxDestination=null;window.uxMonitoringContext=null;portalPageShell.navigation.navigate=async id=>{uxDestination=id;nativeMonitoringModule={setContext:value=>uxMonitoringContext=value};return true;};document.querySelector('[data-module-code="monitoring"] [data-dashboard-card-action="offline"]').click();`);
  await waitUntil(`!!uxMonitoringContext`);
  await evaluate(`if(uxDestination!=='monitoring'||uxMonitoringContext.status!=='offline')throw Error('Monitoring card lost its filtered destination');portalPageShell.navigation.navigate=uxNavigate;nativeMonitoringModule=null;requestJson=uxRequest;setActiveModuleMenuContext({kind:'service',code:'service_demo',serviceCode:'demo',label:'Matériel'});openModal('Inventaire',NMPSharedUi.treeView.buildSectionMarkup({title:'Liste'}),{inlineHost:'portal'});if(!cardsGrid.hidden||!document.querySelector('.shared-overview-head').hidden)throw Error('Tiles remain in the module workspace');`);
  await capture('workspace');
  await evaluate(`if(menuSupervision.textContent!=='Gestion'||menuConfiguration.textContent!=='Configuration')throw Error('Global navigation changed with the module');const action=appModalPanel.querySelector('[data-workspace-action="data"]');if(!action||action.closest('[hidden]'))throw Error('Contextual actions missing from workspace');action.click();const r=topMenuPanel.getBoundingClientRect();if(topMenuPanel.hidden||getComputedStyle(topMenuPanel).visibility==='hidden'||r.width===0||!topMenuPanel.querySelector('[data-action="menu:active-module:refresh"]'))throw Error('Workspace menu is hidden with the mobile sidebar');const before=action;applyPortalModuleTileVisibility();if(before!==appModalPanel.querySelector('[data-workspace-action="data"]'))throw Error('Navigation refresh replaced the focused workspace action');`);
  await capture('workspace-menu');
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await waitUntil(`topMenuPanel.hidden&&!appModal.hidden&&document.activeElement.matches('[data-workspace-action="data"]')`);
  await evaluate(`window.uxServiceContext=activeModuleMenuContext();window.uxDirectRefresh=0;nativeMonitoringModule={refresh:async()=>{uxDirectRefresh++;}};setActiveModuleMenuContext({kind:'monitoring',code:'monitoring',label:'Monitoring'});applyPortalModuleTileVisibility();const button=appModalPanel.querySelector('[data-workspace-action="menu:active-module:refresh"]');if(!button||button.textContent.trim()!=='Actualiser'||appModalPanel.querySelector('[data-workspace-action="data"]'))throw Error('Single action did not become a direct refresh button');button.click();`);
  await waitUntil(`uxDirectRefresh===1`);
  await evaluate(`if(!topMenuPanel.hidden)throw Error('Direct refresh opened a submenu');nativeMonitoringModule=null;setActiveModuleMenuContext(uxServiceContext);applyPortalModuleTileVisibility();`);
  await evaluate(`window.uxReloadModules=loadPortalModules;window.uxHomeReloaded=false;loadPortalModules=async options=>{uxHomeReloaded=options.forceRefresh;};state.overviewNeedsRefresh=true;if(appModalPanel.querySelector('[data-workspace-action="services"]'))throw Error('Redundant module switch remains');document.querySelector('[data-navigation-id="home"]').click();`);
  await waitUntil(`!cardsGrid.hidden&&!document.querySelector('.shared-overview-head').hidden`);
  await evaluate(`if(!uxHomeReloaded||state.overviewNeedsRefresh)throw Error('Returning home did not refresh changed counters');loadPortalModules=uxReloadModules;`);
  return {truthfulIndicators:true,personalVisibilityPreferences:true,legacyLayoutPreserved:true,filteredMonitoringDestination:true,tilesOnlyAtHome:true,globalNavigationStable:true,workspaceMenusVisibleOnMobile:true,homeCountersRefreshedAfterChanges:true};
 }
 if(scenario!=='ux-records')return null;
 await evaluate(`window.uxBody=document.getElementById('service-records-body');openNoCodeRecordEditor(uxContext.records[0]);const control=appModalBody.querySelector('[name="record_field_nom"]');control.value='Brouillon non validé';pushModalBackSnapshot();openModal('Fiche liée','<form class="modal-form"><input name="linked" value="Autre fiche"></form>',{inlineHost:'portal'});`);
 await evaluate(`await restoreNextModalBackSnapshot();`);
 await waitUntil(`document.querySelector('[name="record_field_nom"]')?.value==='Brouillon non validé'`);
 await evaluate(`if(state.noCodeRecordEditor.values.nom!=='Brouillon non validé')throw Error('Draft restored only in DOM');`);
 await capture('parent-draft');
 await evaluate(`await closeModalWithContextBack();if(state.noCodeServiceRecordContext!==uxContext||document.getElementById('service-records-body')!==uxBody)throw Error('Returning from linked sheets disconnected the inventory callbacks');openNoCodeRecordEditor(uxContext.records[0]);`);
 // A server refresh after saving must retain selection/query/sort and replace
 // only the rows. Mutations are represented by in-memory responses here.
 await evaluate(`window.uxRequest=requestJson;window.uxServerRows=uxContext.records.map(row=>({...row,version_token:'fresh',values:{...row.values,nom:row.id===1?'Poste actualisé':row.values.nom}}));requestJson=async(path,options)=>String(path).includes('/records/query?')||String(path).endsWith('/records')?{items:uxServerRows,total:uxServerRows.length,limit:50,offset:0}:String(path).endsWith('/relations')?[]:uxRequest(path,options);await openNoCodeServiceRecords('demo');`);
 await evaluate(`const context=state.noCodeServiceRecordContext;if(context.searchQuery!=='Poste'||!context.selectedRecordKeys.includes('1')||context.sort.direction!=='desc'||context.serverSort!=='label'||context.records[0]?.version_token!=='fresh')throw Error('Refresh lost list state or freshness: '+JSON.stringify({search:context.searchQuery,keys:context.selectedRecordKeys,sort:context.sort,serverSort:context.serverSort,record:context.records[0]}));requestJson=uxRequest;`);
 await capture('list-refreshed');
 await evaluate(`openModal('Fiche en cours','<form data-shared-form-busy="true"><input name="draft" value="Données fictives"></form>',{inlineHost:'portal'});showAuth();if(!appModal.hidden||modalController.hasWorkspace||appModalBody.textContent)throw Error('Session end retained a visible or suspended workspace');`);
 return {linkedSheetDraftPreserved:true,selectionQuerySortAfterRefresh:true,serverVersionsRefreshed:true,sessionEndClearsWorkspace:true};
};
