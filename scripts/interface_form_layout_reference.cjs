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
 if(scenario==='module-settings')return checkModuleSettings({evaluate,capture});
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

exports.settingsSeed = exports.seed + `
state.noCodeServiceEditor.fields.push({field_key:'map_state',label:'Etat cartographique',field_kind:'list',options:'Actif,Arret',show_in_list:true});
state.noCodeServiceEditor.tile_config.row_formatting={enabled:false,field_key:'map_state',colors:{Actif:'#22c55e'}};
state.noCodeServiceEditor.wizardStep=1;
renderNoCodeServiceEditorShell();
document.querySelector('.no-code-service-advanced-options').open=true;
`;

async function checkModuleSettings({evaluate,capture}) {
 const checks=await evaluate(`(()=>{
  const form=document.getElementById('modal-service-form');
  const input=name=>form.querySelector('[name="'+name+'"]');
  const set=(name,checked)=>{const control=input(name);control.checked=checked;control.dispatchEvent(new Event('change',{bubbles:true}));};
  const group=name=>input(name).closest('fieldset').querySelector('[data-shared-condition]');
  const remote=input('service_remote_label');remote.value='Interface conservée';
  for(const name of ['service_remote_enabled','service_cartography_enabled']){
   set(name,false);if(!group(name).hidden)throw Error('Disabled options remain visible: '+name);
   set(name,true);if(group(name).hidden)throw Error('Enabled options remain hidden: '+name);
  }
  set('service_remote_enabled',false);
  syncNoCodeServiceEditorFromForm();
  if(state.noCodeServiceEditor.tile_config.remote_access.label!=='Interface conservée')throw Error('Hiding remote settings lost their value');
  set('service_remote_enabled',true);
  for(const control of form.querySelectorAll('[data-map-preview-field]'))control.value='';
  input('service_map_preview_0').value='map_state';
  input('service_map_color_field').value='map_state';
  set('service_cartography_enabled',false);
  syncNoCodeServiceEditorFromForm();
  const mapConfig=state.noCodeServiceEditor.tile_config.cartography;
  if(mapConfig.preview_field_keys.join(',')!=='map_state'||mapConfig.color_field_key!=='map_state')throw Error('Hidden cartography settings lost their values');
  set('service_cartography_enabled',true);
  set('service_is_technical',true);
  if(!input('service_is_active').disabled||!input('service_is_active').checked)throw Error('Technical module must stay active');
  set('service_is_technical',false);
  if(input('service_is_active').disabled||!document.querySelector('.no-code-service-advanced-options').open||remote!==input('service_remote_label'))throw Error('Changing module mode replaced the form');
  const controls=[...form.querySelectorAll('input:not([type="hidden"]):not(.shared-color-native),select,textarea')].filter(n=>n.getClientRects().length);
  for(const control of controls){const r=control.getBoundingClientRect();if(r.left<0||r.right>innerWidth+1)throw Error('Settings control outside viewport: '+control.name);}
  return {conditionalCartography:true,configuredPreview:true,inheritedListColor:true,remoteDraftPreserved:true,technicalModuleKeepsContext:true};
 })()`);
 await capture('enabled');
 await evaluate(`(()=>{
  const editor=state.noCodeServiceEditor;
  for(const step of [3,4]){
   editor.wizardStep=step;renderNoCodeServiceEditorShell();
   const name=step===3?'service_documents_enabled':'service_record_mail_enabled';
   const form=document.getElementById('modal-service-form'),control=form.querySelector('[name="'+name+'"]');
   const group=form.querySelector('[data-shared-condition]');
   for(const checked of [false,true,false,true]){control.checked=checked;control.dispatchEvent(new Event('change',{bubbles:true}));if(group.hidden===checked)throw Error('Dependent module controls not refreshed: '+name);}
   syncNoCodeServiceEditorFromForm();
   if(!(step===3?editor.tile_config.documents.enabled:editor.tile_config.record_mail.enabled))throw Error('Module option not saved to draft');
  }
  const controls=NMPSharedUi.formControls,probe=document.createElement('form');
  probe.innerHTML=controls.createFieldMarkup({key:'outer',label:'Parent',inputType:'checkbox',uncheckedValue:null})+
   controls.createConditionalFieldsMarkup({name:'outer',fields:[
    controls.createFieldMarkup({key:'inner',label:'Enfant',inputType:'checkbox',checked:true,uncheckedValue:null}),
    controls.createConditionalFieldsMarkup({name:'inner',active:true,fields:[controls.createFieldMarkup({key:'draft',label:'Valeur',required:true}),controls.createFieldMarkup({key:'format',label:'Email',inputType:'email',value:'invalide'}),controls.createFieldMarkup({key:'locked',label:'Verrouillé',disabled:true,value:'Conservé'})]})
   ]});
  document.body.append(probe);controls.enhanceFormControls(probe);
  const outer=probe.elements.outer,inner=probe.elements.inner,draft=probe.elements.draft;
  const change=(node,checked)=>{node.checked=checked;node.dispatchEvent(new Event('change',{bubbles:true}));};
  if(draft.willValidate||!probe.checkValidity()||new FormData(probe).has('draft'))throw Error('Hidden required field blocks validation or submission');
  change(outer,true);if(!draft.required||!draft.willValidate||probe.checkValidity())throw Error('Visible required field lost its validation');
  draft.value='Brouillon';change(inner,false);if(draft.willValidate)throw Error('Nested parent is ignored');
  change(outer,false);change(outer,true);if(draft.willValidate||draft.value!=='Brouillon')throw Error('Nested state or value was lost');
  change(inner,true);if(probe.checkValidity())throw Error('Visible email format must be validated');
  change(outer,false);if(!probe.checkValidity())throw Error('Hidden email format blocks validation');
  probe.elements.format.value='demo@example.test';change(outer,true);
  if(!draft.required||!probe.checkValidity()||new FormData(probe).get('draft')!=='Brouillon'||!probe.elements.locked.disabled)throw Error('Reactivation lost form semantics');
  const orphan=document.createElement('fieldset');orphan.dataset.sharedCondition='{"name":"missing","value":true}';probe.append(orphan);
  controls.refreshConditionalFields(probe);if(!orphan.hidden)throw Error('Missing parent must hide its dependent group');
  orphan.dataset.sharedCondition='{invalid';controls.refreshConditionalFields(probe);if(!orphan.hidden)throw Error('Invalid condition must stay hidden');
  probe.remove();
  const choice=document.createElement('form');
  choice.innerHTML=controls.createFieldMarkup({key:'mode',label:'Mode',inputType:'select',value:'simple',options:['simple','detailed']})+
   controls.createConditionalFieldsMarkup({name:'mode',value:'detailed',fields:[controls.createFieldMarkup({key:'detail',label:'Détail',value:'Conservé'})]});
  document.body.append(choice);controls.enhanceFormControls(choice);
  const options=choice.querySelector('[data-shared-condition]');if(!options.hidden)throw Error('Select condition ignored');
  choice.elements.mode.value='detailed';choice.elements.mode.dispatchEvent(new Event('change',{bubbles:true}));
  if(options.hidden||options.disabled||new FormData(choice).get('detail')!=='Conservé')throw Error('Select condition did not reveal its options');
  choice.remove();
 })()`);
 await evaluate(`(async()=>{
  const editor=state.noCodeServiceEditor;
  editor.wizardStep=1;renderNoCodeServiceEditorShell();
  const form=document.getElementById('modal-service-form');
  for(const control of form.querySelectorAll('[data-map-preview-field]'))control.value='';
  form.querySelector('[name="service_map_preview_0"]').value='map_state';
  form.querySelector('[name="service_map_color_field"]').value='map_state';
  setNoCodeServiceWizardStep(NO_CODE_SERVICE_WIZARD_STEPS.length);
  const transport=NMPSharedApi.requestJson;
  let submitted;
  NMPSharedApi.requestJson=async(path,options)=>{
   if(path==='/admin/custom-services/demo'&&options?.method==='PUT'){
    submitted=JSON.parse(options.body);return {tile_config:{}};
   }
   return transport(path,options);
  };
  try {await handleNoCodeModalSubmit(document.getElementById('modal-service-form'));}
  finally {NMPSharedApi.requestJson=transport;}
  if(submitted?.tile_config.cartography.color_field_key!=='map_state'||submitted.tile_config.cartography.preview_field_keys.join(',')!=='map_state')throw Error('Final module submission lost cartography settings');
  if(!document.getElementById('modal-service-form-feedback').textContent.includes('conserv'))throw Error('Server dropping preview settings was reported as success');
  const original=editor.tile_config;
  removeNoCodeField('map_state');
  if(editor.tile_config.cartography.color_field_key||editor.tile_config.cartography.preview_field_keys.length||editor.tile_config.row_formatting.field_key)throw Error('Removed field left invalid presentation references');
  if(original.cartography.color_field_key!=='map_state')throw Error('Field cleanup mutated the previous service snapshot');
 })()`);
 return {...checks,documentsAndMailConditional:true,nestedRequiredValidation:true,missingParentHandled:true};
}
