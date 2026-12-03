/* Real shared configuration and context menu; every mutation stays in memory. */
exports.seed=`
entityConfig.entities[0].color='';entityConfig.entities[1].color='#eab308';
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,send,capture})=>{
 if(scenario!=='interface-polish')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await evaluate(`if(document.querySelector('[data-dashboard-card-action="favorite"]')||document.querySelector('[data-overview-edit]')||document.querySelector('[data-overview-catalogue]')||document.querySelector('.shared-overview-section-rule'))throw Error('Redundant dashboard controls remain');if(document.querySelector('[data-dashboard-section="ecole"]').style.getPropertyValue('--entity-color')!=='#eab308')throw Error('School color missing');if(document.querySelector('[data-dashboard-section="mairie"]').style.getPropertyValue('--entity-color'))throw Error('Mairie default color changed');await openNavigationEntitiesManager();document.querySelector('[data-action="navigation:entity:create"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] form input[name="color"]')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');form.elements.label.value='Annexe';form.elements.color.value='#33aa77';form.querySelector('[data-tree-row-key="service_demo"] [data-tree-select-row]').click();`);
 await capture('couleur');
 await evaluate(`document.querySelector('[data-shared-child-modal] form').requestSubmit();`);
 await waitUntil(`entityConfig.entities.some(row=>row.label==='Annexe'&&row.color==='#33aa77')&&!document.querySelector('[data-shared-child-modal]')`);
 await evaluate(`await portalPageShell.navigation.navigate('home',{force:true});const annexe=entityConfig.entities.find(row=>row.label==='Annexe');if(document.querySelector('[data-dashboard-section="'+annexe.code+'"]').style.getPropertyValue('--entity-color')!=='#33aa77')throw Error('Saved entity color not rendered');`);
 await capture('entites');
 await evaluate(`openModal('Monitoring','<div id="polish-monitor"></div>',{inlineHost:'portal'});window.polishActions=[];window.polishMonitor=NMPMonitoringModule.create({root:document.getElementById('polish-monitor'),requestJson:async()=>({summary:{},types:[{type_code:'computer',label:'Ordinateurs',monitoring_enabled:true,total:2,online:1,offline:1}],devices:{computer:[{id:1,name:'Poste A',ip:'192.0.2.1',status:'online'},{id:2,name:'Poste B',ip:'192.0.2.2',status:'offline'}]}}),getDeviceActions:()=>[{id:'edit',label:'Modifier',icon:'edit'},{id:'logs',label:'Journaux',icon:'list'},{id:'tool:ping',label:'Ping',group:'Outils réseau'},{id:'tool:dns',label:'DNS',group:'Outils réseau'}],onDeviceAction:(action,row)=>polishActions.push({action,id:row.id})});await polishMonitor.mount();const table=document.querySelector('#polish-monitor table');if(table.dataset.density!=='compact'||table.querySelector('[data-tree-select-row]'))throw Error('Monitoring should be compact and individual');table.querySelector('tbody tr[data-tree-row-key="computer:1"] td').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:200,clientY:180}));`);
 await waitUntil(`!!document.querySelector('.shared-treeview-action-menu .context-menu-summary')`);
 await evaluate(`const menu=document.querySelector('.shared-treeview-action-menu');if(menu.querySelector('.context-menu-group > [data-tree-context-action^="tool:"]'))throw Error('Tools not grouped');if(menu.querySelector('.context-menu-submenu-panel').getClientRects().length)throw Error('Tools submenu starts expanded');menu.querySelector('.context-menu-summary').click();if(!menu.isConnected||menu.querySelector('.context-menu-summary').getAttribute('aria-expanded')!=='true')throw Error('Submenu click closed the menu');`);
 await capture('outils');
 await evaluate(`document.querySelector('[data-tree-context-action="tool:ping"]').click();if(polishActions.length!==1||polishActions[0].id!==1)throw Error('Tool targeted the wrong device');document.querySelector('#polish-monitor tbody tr[data-tree-row-key="computer:2"] td').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:200,clientY:180}));`);
 await waitUntil(`!!document.querySelector('[data-tree-context-action="edit"]')`);
 await evaluate(`document.querySelector('[data-tree-context-action="edit"]').click();if(polishActions.length!==2||polishActions[1].id!==2)throw Error('Individual context reused a previous selection');polishMonitor.destroy();`);
 return {menuOnlyPersonalization:true,noFavoriteButton:true,noEntityRule:true,entityColorSaved:true,mairieColorPreserved:true,schoolYellow:true,compactDefault:true,monitoringIndividual:true,networkToolsSubmenu:true,correctContextRows:true};
};
