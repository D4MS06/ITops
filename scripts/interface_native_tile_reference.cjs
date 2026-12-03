/* Native providers simulated; actual card actions, directory filters and iframe route. */
exports.seed=`
state.moduleAccess.push({code:'directory_agents',label:'Agents',route_path:'#directory=agents',is_active:true,granted:true,permissions:['read']});
entityConfig.entities[0].modules.push({module_code:'network_equipment',filters:{}},{module_code:'directory_agents',filters:{}});
window.nativeTileCards={};
for(const id of ['network_equipment','entity:mairie:network_equipment'])nativeTileCards[id]={status:'ready',total:3,total_label:'equipements au total',indicators:[
 {id:'type:switch',label:'Switches',value:2,filters:{device_type:'switch'}},{id:'type:server',label:'Serveurs',value:0,filters:{device_type:'server'}}]};
for(const id of ['directory_agents','entity:mairie:directory_agents'])nativeTileCards[id]={status:'ready',total:3,total_label:'agents au total',indicators:[
 {id:'agents:active',label:'Actifs',value:2,filters:{__directory_agent_view:'active'}}]};
window.nativeAgentView='';window.nativeTileApi=requestJson;
requestJson=async(path,options)=>{
 if(path==='/dashboard/overview')return {cards:nativeTileCards};
 if(String(path).startsWith('/directory/agents?')){nativeAgentView=new URL(path,location.origin).searchParams.get('view');const all=[{id:'one',identity:'Alice',status:'Actif'},{id:'two',identity:'Bob',status:'Actif'},{id:'three',identity:'Camille',status:'Desactive'}];const items=all.filter(row=>nativeAgentView==='all'||(nativeAgentView==='active'?row.status==='Actif':row.status==='Desactive'));return {items,total:items.length,offset:0};}
 if(String(path).endsWith('/utilisateurs/relations'))return [];
 return nativeTileApi(path,options);
};
portalOverviewSummary=nativeTileCards;portalOverviewSummaryStatus='unavailable';renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,capture})=>{
 if(scenario!=='native-tiles')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await evaluate(`const card=document.querySelector('[data-dashboard-card-id="entity:mairie:directory_agents"]');const mark=card.querySelector('.shared-module-mark').getBoundingClientRect();const title=card.querySelector('.dash-card-title').getBoundingClientRect();if(mark.right>title.left)throw Error('Compact icon overlaps tile title');const school=document.querySelector('[data-dashboard-card-id="entity:ecole:service_demo"]');if(Math.abs(school.getBoundingClientRect().width-card.getBoundingClientRect().width)>2)throw Error('Single tile stretched across its section');`);
 await evaluate(`const card=document.querySelector('[data-dashboard-card-id="entity:mairie:network_equipment"]');if(!card.textContent.includes('3')||!card.textContent.includes('2 Switches')||!card.textContent.includes('0 Serveurs')||card.querySelector('[data-dashboard-card-action="type:router"]'))throw Error('Primary equipment shortcuts or total incorrect');if(card.getBoundingClientRect().height>240)throw Error('Equipment tile is not compact');if(card.querySelector('[data-dashboard-card-action="type:switch"]').getBoundingClientRect().height>32)throw Error('Equipment shortcut button is too tall');const agents=document.querySelector('[data-dashboard-card-id="entity:mairie:directory_agents"]');if(!agents.textContent.includes('3')||!agents.textContent.includes('agents au total'))throw Error('Missing scoped agent total');card.querySelector('[data-dashboard-card-action="type:switch"]').click();`);
 await waitUntil(`!!document.querySelector('iframe[src*="device_type=switch"]')`);
 await capture('switches');
 await evaluate(`if(state.activeNavigationView.filters.device_type!=='switch')throw Error('Type filter lost before inventory open');await portalPageShell.navigation.navigate('home',{force:true});document.querySelector('[data-dashboard-card-id="entity:mairie:directory_agents"] [data-dashboard-card-action="agents:active"]').click();`);
 await waitUntil(`nativeAgentView==='active'&&state.noCodeServiceRecordContext?.records.length===2`);
 await capture('agents-actifs');
 await evaluate(`await portalPageShell.navigation.navigate('home',{force:true});const card=document.querySelector('[data-dashboard-card-id="entity:mairie:directory_agents"]');if(card.querySelectorAll('[data-dashboard-card-action^="agents:"]').length!==1||card.querySelector('[data-dashboard-card-action="agents:all"]')||card.querySelector('[data-dashboard-card-action="agents:disabled"]'))throw Error('Redundant agent shortcuts remain');if(!card.querySelector('.shared-overview-totals').textContent.includes('3'))throw Error('Agent total was removed');await handleOverviewCardAction('entity:mairie:directory_agents','agents:disabled');if(activeModuleMenuContext())throw Error('Removed shortcut still navigates');`);
 await capture('agents-dashboard');
 await evaluate(`await portalPageShell.navigation.navigate('home',{force:true});nativeTileCards['entity:mairie:network_equipment']={status:'unavailable',total:null,indicators:[]};renderModuleCards(state.moduleAccess);if(!document.querySelector('[data-dashboard-card-id="entity:mairie:network_equipment"]').textContent.includes('Indisponible'))throw Error('Native failure replaced with a global count');`);
 await capture('indisponible');
 return {nativeScopedTotals:true,primaryTypeShortcutsOnly:true,compactCard:true,compactButtons:true,zeroPreserved:true,sharedInventoryShortcut:true,agentActiveOnly:true,agentTotalPreserved:true,errorNotZero:true};
};
