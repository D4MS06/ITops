/* Deferred read-only responses exercise the real portal loading pipeline. */
exports.seed=`
state.sessionSubject='loading-demo';state.token='fixture-token';state.sessionRoleCode='admin';
state.moduleAccessLoaded=true;state.moduleAccess=[
 {code:'monitoring',label:'Monitoring',granted:true,is_active:true,route_path:'/monitoring'},
 {code:'service_demo',label:'Copieurs',granted:true,is_active:true,route_path:'#service=demo',item_count:999}
];
window.loadingRequests=[];window.loadingGates={};window.loadingOriginalRequest=requestJson;
requestJson=(path,options={})=>{
 loadingRequests.push(path);
 if(['/navigation/entities','/dashboard/overview','/monitoring/snapshot','/dashboard-preferences/portal','/user-preferences/interface/navigation-order','/settings/active-directory/sources','/auth/me/modules'].includes(path))
  return new Promise((resolve,reject)=>{loadingGates[path]={resolve,reject};});
 return loadingOriginalRequest(path,options);
};
window.loadingEntities={entities:[{code:'mairie',label:'Mairie',modules:[{module_code:'service_demo',filters:{}}]}],assigned_module_codes:['service_demo']};
window.loadingSnapshot={summary:{},types:[{type_code:'computer',label:'Ordinateurs',monitoring_enabled:true,total:10,online:9,offline:1}]};
window.loadingOverview={cards:{'entity:mairie:service_demo':{status:'ready',total:7,indicators:[]}}};
showPortal();window.loadingFirst=loadPortalModules();window.loadingDuplicate=loadPortalModules();
`;

exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,capture})=>{
 if(scenario!=='loading')return;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await waitUntil(`!!loadingGates['/monitoring/snapshot'] && !!loadingGates['/dashboard-preferences/portal']`);
 await evaluate(`if(cardsGrid.querySelector('[data-dashboard-card-id]'))throw Error('Partial initial cards');
 if(loadingRequests.filter(path=>path==='/dashboard/overview').length!==1)throw Error('Concurrent loads duplicated requests');
 loadingGates['/navigation/entities'].resolve(loadingEntities);loadingGates['/dashboard/overview'].resolve(loadingOverview);
 loadingGates['/user-preferences/interface/navigation-order'].resolve({groups:['mairie','__common']});
 loadingGates['/dashboard-preferences/portal'].resolve({cards_order:['entity:mairie:service_demo','monitoring'],hidden_cards:[]});
 `);
 await evaluate(`if(cardsGrid.querySelector('[data-dashboard-card-id]'))throw Error('Cards published before all counters');`);
 await capture('chargement');
 await evaluate(`loadingGates['/monitoring/snapshot'].resolve(loadingSnapshot);await Promise.all([loadingFirst,loadingDuplicate]);
 window.loadingCard=cardsGrid.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"]');
 window.loadingSection=loadingCard.closest('[data-dashboard-section]');window.loadingOpen=loadingCard;
 if(!loadingSection || loadingCard.querySelector('.shared-overview-totals strong').textContent!=='7')throw Error('Initial data or grouping not ready');
 if(cardsGrid.textContent.includes('999') || cardsGrid.textContent.includes('Chargement'))throw Error('Initial provisional totals: '+cardsGrid.textContent);
 if(cardsGrid.getAttribute('aria-busy')!=='false')throw Error('Busy state not released');
 loadingGates['/settings/active-directory/sources'].resolve({});
 window.loadingOffline=cardsGrid.querySelector('[data-dashboard-card-action="offline"]');loadingOffline.focus();
 window.loadingCalls=loadingRequests.length;
 applyPortalMonitoringSnapshot({...loadingSnapshot,types:[{...loadingSnapshot.types[0],offline:2,online:8}]});
 if(document.activeElement!==loadingOffline || !loadingOffline.isConnected || !loadingOffline.textContent.includes('2'))throw Error('Live counter update lost focus');
 if(loadingRequests.length!==loadingCalls)throw Error('Live counters triggered API reads');`);
 await capture('pret');
 await evaluate(`window.loadingRefresh=loadPortalModules({forceRefresh:true});`);
 await waitUntil(`!!loadingGates['/auth/me/modules']`);
 await evaluate(`loadingOpen.focus();if(!loadingCard.isConnected || !loadingSection.isConnected)throw Error('Refresh discarded previous view');
 loadingGates['/auth/me/modules'].resolve(state.moduleAccess);`);
 // The monitoring request follows the refreshed permissions.
 await waitUntil(`loadingRequests.filter(path=>path==='/monitoring/snapshot').length===2`);
 await evaluate(`applyPortalMonitoringSnapshot({...loadingSnapshot,types:[{...loadingSnapshot.types[0],offline:3,online:7}]});
 if(loadingOffline.textContent.includes('3'))throw Error('Published a partial refresh');
 loadingGates['/navigation/entities'].resolve(loadingEntities);loadingGates['/dashboard/overview'].resolve({cards:{'entity:mairie:service_demo':{status:'ready',total:8,indicators:[]}}});
 loadingGates['/monitoring/snapshot'].resolve(loadingSnapshot);loadingGates['/settings/active-directory/sources'].resolve({});await loadingRefresh;
 if(cardsGrid.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"]')!==loadingCard || loadingCard.closest('[data-dashboard-section]')!==loadingSection || document.activeElement!==loadingOpen)throw Error('Refresh rebuilt card or section');
 if(loadingCard.querySelector('.shared-overview-totals strong').textContent!=='8' || !loadingOffline.textContent.includes('3'))throw Error('Refresh lost new counters');
 if(loadingRequests.filter(path=>path==='/dashboard-preferences/portal').length!==1)throw Error('Refresh reloaded preferences');`);
 await capture('actualisation');
 await evaluate(`window.loadingFailed=loadPortalModules({forceRefresh:true});loadingGates['/auth/me/modules'].reject(Error('Offline'));`);
 await waitUntil(`loadingRequests.filter(path=>path==='/monitoring/snapshot').length===3`);
 await evaluate(`for(const path of ['/navigation/entities','/dashboard/overview','/monitoring/snapshot','/settings/active-directory/sources'])loadingGates[path].reject(Error('Offline'));await loadingFailed;
 if(loadingCard.querySelector('.shared-overview-totals strong').textContent!=='8' || !loadingOffline.textContent.includes('3'))throw Error('Failure erased last data');
 window.loadingLate=loadPortalModules({forceRefresh:true});loadingGates['/auth/me/modules'].resolve(state.moduleAccess);`);
 await waitUntil(`loadingRequests.filter(path=>path==='/monitoring/snapshot').length===4`);
 await evaluate(`clearSessionState();state.sessionSubject='another-user';state.token='another-fixture';
 for(const path of ['/navigation/entities','/dashboard/overview','/monitoring/snapshot','/settings/active-directory/sources'])loadingGates[path].resolve({cards:{old:{}},entities:loadingEntities.entities,types:loadingSnapshot.types});await loadingLate;
 if(state.moduleAccess.length || state.navigationEntities.length || portalOverviewSummary || state.monitoringSummary)throw Error('Old session response applied: '+JSON.stringify({modules:state.moduleAccess.length,entities:state.navigationEntities.length,overview:portalOverviewSummary,monitoring:state.monitoringSummary}));`);
 return {coherentFirstPaint:true,concurrentLoadsDeduplicated:true,stableCardsAndFocus:true,liveCountersWithoutRequests:true,preferencesReadOnce:true,refreshFailurePreservesData:true,lateSessionResponseIgnored:true};
};
