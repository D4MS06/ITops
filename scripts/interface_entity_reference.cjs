/* Real shared navigation and inventories; all entity writes stay in memory. */
exports.seed=`
state.adminData.services[0].fields[1]={field_key:'site',label:'Entite',field_kind:'list',options:'Mairie,Ecole',quick_filter:true,quick_filter_default:'none',show_in_list:true};
window.entityRecords=[{id:'m',label:'Copieur mairie',values:{nom:'Copieur mairie',site:'Mairie'}},{id:'e',label:'Copieur ecole',values:{nom:'Copieur ecole',site:'Ecole'}}];
window.entityConfig={revision:0,entities:[{code:'mairie',label:'Mairie',modules:[{module_code:'service_demo',filters:{site:'Mairie'}}]},{code:'ecole',label:'Ecole',modules:[{module_code:'service_demo',filters:{site:'Ecole'}}]}]};
window.entityCatalog=[{code:'service_demo',label:'Copieurs',fields:[{key:'site',label:'Entite',options:['Mairie','Ecole']}]},{code:'monitoring',label:'Monitoring',fields:[]}];
state.navigationEntities=entityConfig.entities;state.moduleAccess.find(row=>row.code==='service_demo').label='Copieurs';
window.entityApi=requestJson;window.entityRequestedFilters=null;window.entityQueryCount=0;
requestJson=async(path,options)=>{
 if(path==='/monitoring/snapshot')return {summary:{running_any:false},types:[{type_code:'computer',label:'Ordinateurs',monitoring_enabled:true,total:2,online:1,offline:1}],devices:{computer:[{id:1,name:'Poste en ligne',ip:'192.0.2.1',status:'online'},{id:2,name:'Poste hors ligne',ip:'192.0.2.2',status:'offline'}]}};
 if(path==='/navigation/entities')return entityConfig;
 if(path==='/admin/navigation/entities'&&options?.method==='PUT'){const data=JSON.parse(options.body);if(data.revision!==entityConfig.revision)throw Error('Stale entity revision');entityConfig={...data,revision:data.revision+1};return entityConfig;}
 if(path==='/admin/navigation/entities')return {...entityConfig,catalog:entityCatalog};
 if(String(path).includes('/demo/records/query?')){entityQueryCount++;const params=new URL(path,location.origin).searchParams;entityRequestedFilters=JSON.parse(params.get('filters'));const items=entityRecords.filter(row=>!entityRequestedFilters.site||row.values.site===entityRequestedFilters.site);return {items,total:items.length,limit:50,offset:0};}
 if(String(path).endsWith('/demo/relations'))return [];
 return entityApi(path,options);
};
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,send,capture})=>{
 if(scenario!=='entities')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await evaluate(`if(document.querySelectorAll('.shared-page-sidebar [data-navigation-id$=":service_demo"]').length!==2||document.querySelector('.shared-page-sidebar [data-navigation-id="service_demo"]'))throw Error('Shared module was duplicated globally or missing in entity groups');await portalPageShell.navigation.navigate('entity:mairie:service_demo');if(entityRequestedFilters.site!=='Mairie'||state.noCodeServiceRecordContext.records[0].id!=='m')throw Error('Mairie view did not apply before server query');`);
 await capture('mairie');
 await evaluate(`state.noCodeServiceRecordContext.recordsPage.offset=50;state.noCodeServiceRecordContext.selectedRecordKeys=['m'];state.noCodeServiceRecordContext.searchQuery='Mairie';await portalPageShell.navigation.navigate('entity:ecole:service_demo');if(entityRequestedFilters.site!=='Ecole'||state.noCodeServiceRecordContext.records[0].id!=='e'||state.noCodeServiceRecordContext.recordsPage.offset!==0||state.noCodeServiceRecordContext.selectedRecordKeys.length||state.noCodeServiceRecordContext.searchQuery||!location.hash.includes('entity=ecole'))throw Error('Ecole view inherited Mairie list state');`);
 await capture('ecole');
 await evaluate(`window.history.back();`);
 await waitUntil(`state.noCodeServiceRecordContext?.viewKey==='entity:mairie:service_demo'&&entityRequestedFilters.site==='Mairie'`);
 await evaluate(`state.noCodeServiceRecordContext.quickFilters.site='';await refreshActiveModuleData();if(entityRequestedFilters.site)throw Error('Ordinary refresh reapplied initial filter');clearNoCodeServiceRecordsFilters(state.noCodeServiceRecordContext);if(state.noCodeServiceRecordContext.quickFilters.site!=='Mairie')throw Error('Reset did not restore entity defaults');await portalPageShell.navigation.navigate('service_demo');if(entityRequestedFilters.site||state.noCodeServiceRecordContext.viewKey||state.noCodeServiceRecordContext.records.length!==2)throw Error('Canonical module route retained entity filters');await openNavigationEntitiesManager();document.querySelector('[data-action="navigation:entity:create"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] form')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');form.elements.label.value='Annexe';form.querySelector('[data-tree-action="filters"]').click();`);
 await waitUntil(`document.querySelectorAll('[data-shared-child-modal]').length===2`);
 await evaluate(`const form=[...document.querySelectorAll('[data-shared-child-modal] form')].at(-1);form.elements.override_0.checked=true;form.elements.value_0.value='Ecole';form.requestSubmit();`);
 await waitUntil(`document.querySelectorAll('[data-shared-child-modal]').length===1`);
 await evaluate(`document.querySelector('[data-shared-child-modal] form').requestSubmit();`);
 await waitUntil(`entityConfig.revision===1&&!document.querySelector('[data-shared-child-modal]')`);
 await evaluate(`const annexe=entityConfig.entities.find(row=>row.label==='Annexe');if(annexe.modules.length!==1||annexe.modules[0].module_code!=='service_demo'||annexe.modules[0].filters.site!=='Ecole'||entityRecords.length!==2)throw Error('Entity creation lost filters or changed records');`);
 await capture('configured');
 await evaluate(`const row=document.querySelector('[data-tree-row-key="mairie"]');row.querySelector('[data-tree-action="edit"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] form')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');form.elements.label.value='Hotel de ville';form.requestSubmit();`);
 await waitUntil(`entityConfig.revision===2&&!document.querySelector('[data-shared-child-modal]')`);
 await evaluate(`if(entityConfig.entities[0].code!=='mairie'||entityConfig.entities[0].modules[0].filters.site!=='Mairie')throw Error('Renaming changed entity identity or existing assignment');document.querySelector('[data-tree-row-key="mairie"] [data-tree-action="down"]').click();`);
 await waitUntil(`entityConfig.revision===3`);
 await evaluate(`if(entityConfig.entities[1].code!=='mairie')throw Error('Entity ordering was not saved');const annexe=entityConfig.entities.find(row=>row.label==='Annexe');document.querySelector('[data-tree-row-key="'+annexe.code+'"] [data-tree-action="delete"]').click();`);
 await waitUntil(`!!document.querySelector('[data-itops-confirm-ok]')`);
 await evaluate(`document.querySelector('[data-itops-confirm-ok]').click();`);
 await waitUntil(`entityConfig.revision===4`);
 await evaluate(`if(entityConfig.entities.some(row=>row.label==='Annexe')||entityRecords.length!==2)throw Error('Deleting entity changed modules or records');const count=entityQueryCount;let refused=false;try{await openNoCodeServiceRecords('demo',{navigationView:{id:'stale',label:'Stale',filters:{missing:'Mairie'}}});}catch(error){refused=error.message.includes('filtre');}if(!refused||entityQueryCount!==count)throw Error('Invalid entity filter silently opened the unfiltered module');await openPortalModuleCard(state.moduleAccess.find(row=>row.code==='monitoring'),{id:'entity:mairie:monitoring',moduleCode:'monitoring',label:'Mairie',filters:{status:'offline'}});`);
 await waitUntil(`document.querySelector('[data-monitoring-filter="status"]')?.value==='offline'&&document.querySelectorAll('#monitoring-native-tree-body tr[data-tree-row-key]').length===1`);
 await capture('monitoring-filtered');
 await evaluate(`nativeMonitoringModule.destroy();nativeMonitoringModule=null;requestJson=entityApi;`);
 return {manyToManyGroups:true,filtersAppliedBeforeQuery:true,independentEntityContext:true,historyRestoresView:true,refreshPreservesUserFilters:true,resetRestoresEntityDefaults:true,createWithSharedFormsAndTrees:true,renamePreservesAssignments:true,reorderAndDelete:true,noRecordMutation:true,staleFilterRefusedBeforeQuery:true,nativeMonitoringFilter:true};
};
