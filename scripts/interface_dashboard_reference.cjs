/* Real shared dashboard and navigation; all preference writes stay in memory. */
exports.seed=`
window.interfacePreferences={cards_order:['service_demo'],hidden_cards:[],pinned_cards:['service_demo']};
window.interfaceOrder={groups:[],entries:[]};window.interfaceWrites=0;
const quote={code:'service_quotes',label:'Devis',route_path:'#service=quotes',is_active:true,granted:true,icon:'report',color:'#b38439',item_count:6};
state.moduleAccess.push(quote,{code:'service_codes',label:'Codes techniques',route_path:'#service=codes',is_active:true,granted:true,is_technical:true});
for(const entity of entityConfig.entities)entity.modules.push({module_code:'service_quotes',filters:{site:entity.label}});
state.moduleAccess.find(row=>row.code==='service_demo').icon='print';state.moduleAccess.find(row=>row.code==='service_demo').color='#3976b9';
window.interfaceSnapshot=JSON.stringify(state.moduleAccess);window.interfaceApi=requestJson;
window.interfaceCards={};for(const entity of entityConfig.entities){interfaceCards['entity:'+entity.code+':service_demo']={total:1,status:'ready',indicators:[{id:'indicator-0',label:'a traiter',value:1,attention:true,filters:{site:entity.label}}]};interfaceCards['entity:'+entity.code+':service_quotes']={total:3,status:'ready',indicators:[]};}
requestJson=async(path,options)=>{
 if(path==='/dashboard/overview')return {cards:interfaceCards};
 if(path==='/dashboard-preferences/portal'){if(options?.method==='PUT'){interfaceWrites++;interfacePreferences=JSON.parse(options.body);}return structuredClone(interfacePreferences);}
 if(path==='/user-preferences/interface/navigation-order'){if(options?.method==='PUT'){interfaceWrites++;interfaceOrder=JSON.parse(options.body);}return structuredClone(interfaceOrder);}
 return interfaceApi(path,options);
};
portalOverviewSummary=interfaceCards;portalOverviewSummaryStatus='unavailable';
state.monitoringSummary={types:[{total:124,offline:2}]};state.monitoringSummaryLoaded=true;
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,send,width,capture})=>{
 if(scenario!=='interface')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await evaluate(`window.tileOriginalNavigate=portalPageShell.navigation.navigate;window.tileNavigations=[];portalPageShell.navigation.navigate=async(id,options)=>{tileNavigations.push({id,filtered:Boolean(options?.onSelect)});return true;};window.tilePrimary=cardsGrid.querySelector('[data-dashboard-card-id="entity:ecole:service_demo"]');if(tilePrimary.querySelector('[data-dashboard-card-action="open"]') || tilePrimary.getAttribute('role')!=='link' || tilePrimary.tabIndex!==0)throw Error('Redundant open button or missing keyboard access');tilePrimary.querySelector('.shared-overview-totals strong').click();`);
 await waitUntil(`tileNavigations.length===1 && !tilePrimary.disabled`);
 await evaluate(`tilePrimary.focus();`);
 await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter'});
 await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter'});
 await waitUntil(`tileNavigations.length===2 && !tilePrimary.disabled`);
 await send('Input.dispatchKeyEvent',{type:'keyDown',key:' ',code:'Space'});
 await send('Input.dispatchKeyEvent',{type:'keyUp',key:' ',code:'Space'});
 await waitUntil(`tileNavigations.length===3 && !tilePrimary.disabled`);
 await evaluate(`tilePrimary.querySelector('[data-dashboard-card-action="indicator-0"]').click();`);
 await waitUntil(`tileNavigations.length===4`);
 await evaluate(`if(tileNavigations.some(row=>row.id!=='entity:ecole:service_demo') || !tileNavigations[3].filtered || tileNavigations.slice(0,3).some(row=>row.filtered))throw Error('Primary and filtered navigation mixed');await ensurePortalDashboardEditor().setEditing(true);tilePrimary.click();if(tileNavigations.length!==4 || tilePrimary.tabIndex!==-1)throw Error('Editing opened inventory');await ensurePortalDashboardEditor().setEditing(false);const disabled=cardsGrid.querySelector('[data-module-code="inactive"]');if(disabled){disabled.click();if(tileNavigations.length!==4||disabled.tabIndex!==-1)throw Error('Inactive tile navigated');}portalPageShell.navigation.navigate=tileOriginalNavigate;`);
 await evaluate(`if(document.querySelectorAll('[data-dashboard-section]').length!==3)throw Error('Missing entity sections');if(document.querySelector('[data-module-code="service_codes"]'))throw Error('Technical card visible');if(document.querySelectorAll('[data-dashboard-card-id="entity:ecole:service_demo"]').length!==1)throw Error('Entity tile duplicated');if(document.querySelector('[data-dashboard-card-action="favorite"]')||document.querySelector('[data-overview-edit]')||document.querySelector('[data-overview-catalogue]'))throw Error('Redundant dashboard controls remain');document.querySelector('[data-overview-entity="ecole"]').click();if([...document.querySelectorAll('[data-dashboard-section]')].filter(el=>!el.hidden).map(el=>el.dataset.dashboardSection).join()!=='ecole')throw Error('Entity filter failed');`);
 await capture('ecole');
 await evaluate(`document.querySelector('[data-overview-entity="all"]').click();await ensurePortalDashboardEditor().setEditing(true);if(!document.querySelector('.dashboard-edit-dock').textContent.includes('interface'))throw Error('Interface editing label missing');window.dragMenu=(source,target)=>{const dataTransfer=new DataTransfer();source.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer}));target.dispatchEvent(new DragEvent('dragover',{bubbles:true,dataTransfer}));target.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer,clientY:target.getBoundingClientRect().top+1}));};dragMenu(document.querySelector('summary[data-navigation-group="ecole"]'),document.querySelector('summary[data-navigation-group="mairie"]'));`);
 await waitUntil(`interfaceOrder.groups[0]==='ecole'`);
 await evaluate(`if(document.querySelector('[data-dashboard-section]').dataset.dashboardSection!=='ecole')throw Error('Entity dashboard order not aligned');const entries=[...document.querySelectorAll('.shared-page-sidebar [data-navigation-id]')];dragMenu(entries.find(el=>el.dataset.navigationId==='network_equipment'),entries.find(el=>el.dataset.navigationId==='monitoring'));`);
 await waitUntil(`interfaceOrder.entries.indexOf('network_equipment')<interfaceOrder.entries.indexOf('monitoring')`);
 await evaluate(`const before=JSON.stringify(interfaceOrder);dragMenu(document.querySelector('.shared-page-sidebar [data-navigation-id="entity:ecole:service_demo"]'),document.querySelector('.shared-page-sidebar [data-navigation-id="monitoring"]'));if(JSON.stringify(interfaceOrder)!==before)throw Error('Cross-entity move allowed');`);
 if(width===1440){
  await evaluate(`document.querySelector('.shared-page-sidebar [data-navigation-id="network_equipment"]').focus();`);
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowDown',code:'ArrowDown',modifiers:1});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'ArrowDown',code:'ArrowDown',modifiers:1});
  await waitUntil(`interfaceOrder.entries.indexOf('monitoring')<interfaceOrder.entries.indexOf('network_equipment')`);
 }
 await capture('edition');
 await evaluate(`await ensurePortalDashboardEditor().setEditing(false);if(document.querySelector('.shared-page-sidebar [data-reorder-id]'))throw Error('Menu still draggable outside edit mode');await handleOverviewCardAction('entity:ecole:service_demo','indicator-0');if(entityRequestedFilters.site!=='Ecole')throw Error('Indicator escaped entity');await portalPageShell.navigation.navigate('home',{force:true});if(JSON.stringify(state.moduleAccess)!==interfaceSnapshot)throw Error('Customization changed module rights');await ensurePortalDashboardEditor().refresh();if(document.querySelector('.dashboard-card-pinned'))throw Error('Legacy favorites still reorder cards');`);
 await capture('final');
 await evaluate(`const card=document.querySelector('[data-dashboard-card-id="entity:ecole:service_demo"]');card.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:300,clientY:200}));document.querySelector('#cards-context-menu [data-action="portal-card:open"]').click();`);
 await waitUntil(`state.noCodeServiceRecordContext?.viewKey==='entity:ecole:service_demo'`);
 await evaluate(`if(entityRequestedFilters.site!=='Ecole')throw Error('Card context menu lost entity scope');await portalPageShell.navigation.navigate('home',{force:true});`);
 // Restore the same saved order in a new controller (simulates another runtime).
 await evaluate(`const host=document.createElement('nav');document.body.appendChild(host);const nav=window.NMPSharedMenu.createNavigationController({host,getSubject:()=>state.sessionSubject,requestJson:(...args)=>requestJson(...args)});nav.update(window.NMPSharedMenu.moduleNavigationEntries(state.moduleAccess,{entities:entityConfig.entities}));await nav.refreshPreferences();if(host.querySelector('summary').dataset.navigationGroup!=='ecole')throw Error('Saved order not restored in a fresh runtime');nav.destroy();host.remove();`);
 await evaluate(`window.orderRaceSubject='alice';window.orderRaceError='';window.orderRaceHost=document.createElement('nav');document.body.appendChild(orderRaceHost);
 window.orderRace=window.NMPSharedMenu.createNavigationController({host:orderRaceHost,getSubject:()=>orderRaceSubject,onError:error=>{orderRaceError=error.message;},requestJson:async(path,options)=>{
 if(options?.method==='PUT')throw Error('Preference write rejected');
 if(orderRaceSubject==='alice')return new Promise(resolve=>window.releaseAliceOrder=resolve);
 return {groups:['mairie','ecole']};}});
 orderRace.update(window.NMPSharedMenu.moduleNavigationEntries(state.moduleAccess,{entities:entityConfig.entities}));const alice=orderRace.refreshPreferences();orderRaceSubject='bob';orderRace.update(window.NMPSharedMenu.moduleNavigationEntries(state.moduleAccess,{entities:entityConfig.entities}));await orderRace.refreshPreferences();releaseAliceOrder({groups:['ecole','mairie']});await alice;
 if(orderRaceHost.querySelector('summary').dataset.navigationGroup!=='mairie')throw Error('Old-session preference replaced current account');
 await orderRace.setEditing(true);dragMenu(orderRaceHost.querySelector('summary[data-navigation-group="ecole"]'),orderRaceHost.querySelector('summary[data-navigation-group="mairie"]'));`);
 await waitUntil(`orderRaceError==='Preference write rejected'`);
 await evaluate(`if(orderRaceHost.querySelector('summary').dataset.navigationGroup!=='mairie')throw Error('Failed order write was not rolled back');orderRace.destroy();orderRaceHost.remove();`);
 await evaluate(`await portalPageShell.navigation.navigate('entity:mairie:service_demo',{force:true});if(!activeModuleMenuContext())throw Error('Programmatic accordion opening navigated away from module');`);
 await waitUntil(`document.querySelector('details[data-navigation-group="mairie"]').open&&!document.querySelector('details[data-navigation-group="ecole"]').open`);
 await evaluate(`document.querySelector('summary[data-navigation-group="ecole"]').click();`);
 await waitUntil(`!activeModuleMenuContext()&&!cardsGrid.hidden&&location.hash==='#entity=ecole'&&document.querySelector('[data-overview-entity="ecole"]').getAttribute('aria-pressed')==='true'`);
 await evaluate(`if([...document.querySelectorAll('[data-dashboard-section]')].filter(node=>!node.hidden).map(node=>node.dataset.dashboardSection).join()!=='ecole')throw Error('Entity disclosure did not filter the dashboard');const summary=document.querySelector('summary[data-navigation-group="ecole"]');if(summary.getAttribute('aria-current')!=='page')throw Error('Entity overview not marked active');summary.click();`);
 await waitUntil(`!document.querySelector('details[data-navigation-group="ecole"]').open`);
 await evaluate(`if(document.querySelector('[data-overview-entity="ecole"]').getAttribute('aria-pressed')!=='true')throw Error('Collapsing entity cleared dashboard filter');document.querySelector('summary[data-navigation-group="mairie"]').click();`);
 await waitUntil(`location.hash==='#entity=mairie'&&document.querySelector('[data-overview-entity="mairie"]').getAttribute('aria-pressed')==='true'`);
 await evaluate(`window.history.back();`);
 await waitUntil(`location.hash==='#entity=ecole'&&document.querySelector('[data-overview-entity="ecole"]').getAttribute('aria-pressed')==='true'`);
 await capture('entity-dashboard');
 await evaluate(`window.history.replaceState({},'',location.pathname+'#entity=mairie');await consumeModuleHashNavigation();if(document.querySelector('[data-overview-entity="mairie"]').getAttribute('aria-pressed')!=='true')throw Error('Entity deep link lost dashboard filter');await ensurePortalDashboardEditor().setEditing(true);window.editingEntityHref=location.href;const school=document.querySelector('details[data-navigation-group="ecole"]');school.open=false;school.querySelector('summary').click();if(location.href!==editingEntityHref||document.querySelector('[data-overview-entity="mairie"]').getAttribute('aria-pressed')!=='true')throw Error('Editing entity order triggered navigation');await ensurePortalDashboardEditor().setEditing(false);await portalPageShell.navigation.navigate('home',{force:true});if(document.querySelector('[data-overview-entity="all"]').getAttribute('aria-pressed')!=='true')throw Error('Home did not reset entity filter');`);
 return {entitySections:true,entityFilters:true,legacyFavoritesInactive:true,dragGroups:true,dragModules:true,crossEntityMoveBlocked:true,keyboard:width===1440,personalOrderRestored:true,scopedIndicator:true,scopedContextMenu:true,rightsUnchanged:true,oldSessionIgnored:true,failedWriteRolledBack:true,entityDisclosureOpensDashboard:true,programmaticDisclosureKeepsModule:true,entityHistoryRestored:true,entityDeepLink:true,editModeKeepsDashboard:true};
};
