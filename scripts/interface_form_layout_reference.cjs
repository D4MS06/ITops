/* Real form engines with in-memory API responses; no production writes. */
exports.seed = `
state.sessionSubject='sa';
window.formLayoutService={...state.adminData.services[0],owner_subject:'sa'};
window.formLayoutRequests=[];window.formLayoutFailure=false;
window.formLayoutApi=NMPSharedApi.requestJson;
NMPSharedApi.requestJson=async(path,...args)=>{
 if(path==='/admin/shared-lists'){
  formLayoutRequests.push(path);
  if(formLayoutFailure)throw Error('Catalogue temporairement indisponible');
  return [{code:'system_navigation_entities',label:'Entités de l’application',is_dynamic:true,is_system:true,item_count:2}];
 }
 if(path==='/admin/shared-lists/system_navigation_entities/items')return [{code:'ecole',label:'École communale avec un libellé très long pour vérifier le contenu et la largeur',is_active:true},{code:'mairie',label:'Mairie',is_active:true}];
 if(path==='/admin/custom-services')return [formLayoutService];
 if(path==='/notifications/templates'||path==='/storage/explorer/roots'||path.endsWith('/demo/relations'))return [];
 return formLayoutApi(path,...args);
};
invalidateAdminData(['sharedLists']);
await openNoCodeServiceEditor(formLayoutService,{inline:true,context:{source:'standalone',inline:true}});
window.showFormLayoutField=()=>{
 state.noCodeServiceEditor.wizardStep=2;
 state.noCodeServiceEditor.fieldEditor={...noCodeFieldEditorSeed(),label:'Entité',field_kind:'list',list_source_kind:'shared'};
 renderNoCodeServiceEditorShell();
};showFormLayoutField();
`;

exports.check = async ({scenario,evaluate,waitUntil,capture}) => {
 if(scenario!=='form-layout')return null;
 await evaluate(`if(formLayoutRequests.length!==1||!document.querySelector('#service-field-shared-list option[value="system_navigation_entities"]'))throw Error('Direct module settings did not load the shared source');
 document.getElementById('service-field-label').value='Entité du copieur — brouillon';
 const select=document.getElementById('service-field-shared-list');select.value='system_navigation_entities';select.dispatchEvent(new Event('change',{bubbles:true}));`);
 await waitUntil(`document.querySelector('#service-field-default option[value="ecole"]')`);
 const geometry=await evaluate(`(()=>{
  const field=document.getElementById('service-field-shared-wrap'),select=document.getElementById('service-field-shared-list');
  const grid=field.parentElement.getBoundingClientRect(),r=select.getBoundingClientRect();
  if(document.getElementById('service-field-label').value!=='Entité du copieur — brouillon')throw Error('Loading a source lost the draft');
  if(field.classList.contains('wide')||r.width>field.clientWidth+1||grid.width>800&&r.width>grid.width*.6)throw Error('Source select consumes the whole editor');
  const controls=[...appModalBody.querySelectorAll('input:not([type="hidden"]),select,textarea')].filter(n=>n.getClientRects().length&&!n.closest('table'));
  for(const control of controls){const c=control.getBoundingClientRect();if(c.left<0||c.right>innerWidth+1)throw Error('Control outside viewport: '+control.outerHTML+' '+JSON.stringify(c.toJSON()));}
  return {grid:grid.width,sourceSelect:r.width,columns:getComputedStyle(field.parentElement).gridTemplateColumns};
 })()`);
 await capture('source-loaded');
 // Test every shared form grid in a narrow container on the same screen.
 const grids=await evaluate(`(()=>{
  const probe=document.createElement('section');probe.id='form-layout-probe';probe.style.cssText='max-width:100%;width:310px';
  const ui=NMPSharedUi;
  probe.innerHTML=['modal-grid','modal-settings-grid','inventory-form-grid','type-schema-field-grid'].map(kind=>'<div class="'+kind+'">'+ui.createFieldMarkup({key:kind+'_short',label:'Champ court',value:'Brouillon'})+ui.createFieldMarkup({key:kind+'_long',label:'Libellé sans espace très long : '+ 'x'.repeat(80),inputType:'select',options:['École '+ 'Long '.repeat(30)]})+'</div>').join('');
  appModalBody.append(probe);
  const rows=[...probe.children].map(grid=>{if(grid.scrollWidth>grid.clientWidth+1)throw Error('Narrow form overflow: '+grid.className);return {kind:grid.className,columns:getComputedStyle(grid).gridTemplateColumns};});
  probe.remove();return rows;
 })()`);
 await evaluate(`(async()=>{formLayoutFailure=true;await openNoCodeServiceEditor(formLayoutService,{inline:true});showFormLayoutField();
 if(state.adminDataLoaded.sharedLists||!state.noCodeSharedListsWarning.includes('Catalogue temporairement indisponible'))throw Error('Catalogue error was cached as an empty success');
 if(appModalBody.textContent.includes('Aucune liste partagee disponible.'))throw Error('Catalogue failure was presented as an empty source');})()`);
 await capture('catalogue-error');
 await evaluate(`(async()=>{formLayoutFailure=false;await openNoCodeServiceEditor(formLayoutService,{inline:true});showFormLayoutField();
 if(!document.querySelector('#service-field-shared-list option[value="system_navigation_entities"]'))throw Error('Source did not recover after retry');})()`);
 return {geometry,grids,directEditorLoadsSource:true,draftPreserved:true,failedCatalogueRetried:true};
};
