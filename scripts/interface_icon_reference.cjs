/* Shared identity acceptance with in-memory modules; no real API mutations. */
exports.overview=`
state.adminData.services[0]={...state.adminData.services[0],icon:'copier',color:'#ffffff'};
state.moduleAccess=state.moduleAccess.map(row=>row.code==='network_equipment'?{...row,icon:'network',color:'#111111'}:row);
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
`;
exports.check=async({scenario,evaluate,capture})=>{
 if(scenario!=='icons')return null;
 await evaluate(`(async()=>{
 window.assertModuleIdentity=(code,icon,color)=>{
  const tile=cardsGrid.querySelector('[data-module-code="'+code+'"] .shared-module-mark');
  const nav=[...document.querySelectorAll('[data-navigation-id="'+code+'"] .shared-module-mark')];
  if(!nav.length)throw Error('Missing navigation identity');
  for(const node of [tile,...nav]) {
   if(!node||node.querySelector('svg')?.dataset.icon!==icon||node.style.getPropertyValue('--module-color')!==color)throw Error('Different module identity: '+code);
   if(getComputedStyle(node.querySelector('svg')).strokeWidth!=='1.9px')throw Error('Inconsistent icon stroke');
   if(getComputedStyle(node.querySelector('svg')).color!==getComputedStyle(node).color)throw Error('Active navigation overrides configured icon contrast');
  }
 };
 portalPageShell.navigation.setActive('service_demo');
 assertModuleIdentity('service_demo','print','#ffffff');assertModuleIdentity('network_equipment','network','#111111');
 const nav=document.querySelector('[data-navigation-id="service_demo"]');nav.focus();
 state.adminData.services[0].color='#ff8800';renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
 assertModuleIdentity('service_demo','print','#ff8800');
 if(innerWidth>=1000&&document.activeElement.dataset.navigationId!=='service_demo')throw Error('Color refresh lost navigation focus');
 window.originalMonitoringHandler=handlePortalCardsContextMenuAction;window.monitoringClicked=null;
 handlePortalCardsContextMenuAction=async(action,row)=>{monitoringClicked={action,code:row.code};};
 cardsGrid.querySelector('[data-card-visual-action="monitoring-global"]').click();
 if(monitoringClicked?.code!=='monitoring'||monitoringClicked.action!=='portal-card:toggle-monitoring-global')throw Error('Monitoring power action lost');
 handlePortalCardsContextMenuAction=originalMonitoringHandler;
 })()`);
 await capture('aligned');
 await evaluate(`
 state.noCodeServiceEditor=createNoCodeServiceEditor(state.adminData.services[0]);
 openModal('Identite du module',buildNoCodeServiceEditorMarkup(),{inlineHost:'portal'});
 const gallery=appModalBody.querySelector('[data-shared-icon-picker]');
 if(gallery.querySelectorAll('.service-icon-choice').length!==NMPSharedIcons.list().length+1)throw Error('Incomplete gallery');
 const input=gallery.querySelector('[name="service_color"]');input.value='#ffffff';input.dispatchEvent(new Event('input',{bubbles:true}));
 for(const mark of gallery.querySelectorAll('.shared-module-mark'))if(mark.style.getPropertyValue('--module-ink')!=='#000000')throw Error('White color has unreadable icons');
 if(getComputedStyle(gallery.querySelector('.service-icon-choice')).color!==getComputedStyle(appModalBody).color)throw Error('Gallery label uses custom white instead of theme text');
 syncNoCodeServiceEditorFromForm();
 if(state.noCodeServiceEditor.icon!=='copier'||state.noCodeServiceEditor.color!=='#ffffff')throw Error('Legacy identity changed on form synchronization');
 gallery.querySelector('[data-service-icon="users"]').click();
 `);
 await evaluate(`if(state.noCodeServiceEditor.icon!=='users'||state.noCodeServiceEditor.color!=='#ffffff'||appModalBody.querySelector('[name="service_icon"]').value!=='users')throw Error('Gallery selection lost the color');appModalBody.querySelector('[data-shared-icon-picker]').scrollIntoView({block:'start'});`);
 await capture('gallery');
 await evaluate(`
 state.adminData.services[0]={...state.adminData.services[0],icon:'users',color:'#ffffff'};
 const chip=noCodeRelationSummaryChipMarkup({linkedServiceCode:'demo',label:'Fiche de demonstration'});
 openModal('Cartouches des fiches','<div class="relation-summary-values">'+chip+'</div>',{inlineHost:'portal'});
 const node=appModalBody.querySelector('.relation-summary-chip');
 if(node.style.getPropertyValue('--relation-chip-color')!=='#ffffff'||node.querySelector('svg').dataset.icon!=='users')throw Error('Chip lost configured identity');
 if(getComputedStyle(node).color!==getComputedStyle(appModalBody).color)throw Error('Chip text does not inherit readable theme color');
 if(noCodeRelationModuleColor({code:'utilisateurs',color:'#eedd00'},'utilisateurs')!=='#eedd00')throw Error('People color cannot be customized');
 `);
 await capture('chips');
 return {menuTileIdentity:true,liveColorRefreshAndFocus:true,monitoringPowerAction:true,completeGallery:true,legacyIconPreserved:true,selectionPreservesColor:true,readableChips:true,peopleCustomColor:true};
};
