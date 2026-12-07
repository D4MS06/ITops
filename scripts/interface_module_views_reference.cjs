/* Real shared view editor, history tables and audit form; isolated in-memory transport. */
exports.editorSeed=require('./interface_form_layout_reference.cjs').settingsSeed+`
state.noCodeServiceEditor.fields.push({field_key:'statut',label:'Statut',field_kind:'list',options:'Actif,Panne',track_history:true});
state.noCodeServiceEditor.wizardStep=6;renderNoCodeServiceEditorShell();
document.querySelector('[data-mv-action="add"]').click();
const source=document.querySelector('[data-mv="source"]');source.value='audits';source.dispatchEvent(new Event('change',{bubbles:true}));
`;
exports.readerSeed=require('./interface_form_layout_reference.cjs').settingsSeed+`
const service=state.adminData.services[0];
service.fields=[{field_key:'nom',label:'Nom',field_kind:'text'},{field_key:'statut',label:'Statut',field_kind:'list',options:'Actif,Panne',track_history:true}];
service.tile_config={linked_views:[{id:'weekly',label:'Audits hebdomadaires',source:'audits',field_key:'statut',enabled:true,allow_create:true,group_by:'week_author',columns:['record_label','old_value','new_value','changed_at','changed_by','audit_comment','result']}]};
window.auditFixture={calls:[],saves:[],record:{id:'r1',service_code:'demo',label:'Journal de démonstration',values:{nom:'Journal de démonstration',statut:'Actif'},children:[],version_token:'version-1'}};
const previousTransport=NMPSharedApi.requestJson;
NMPSharedApi.requestJson=async(path,options)=>{
 if(path.startsWith('/admin/custom-services/demo/views/weekly')){
  auditFixture.calls.push(path);
  return {total:1,items:[{id:'h1',record_id:'r1',record_label:'Journal de démonstration',old_value:'Actif',new_value:'Actif',changed_at:'2026-12-07 08:15:00',changed_by:'technicien',audit_comment:'Contrôle sans anomalie',result:'Valeur inchangée',week:'2026-12-07'}],groups:[{id:'week-1',week:'2026-12-07',changed_by:'technicien',total:1,changes:0,unchanged:1}]};
 }
 if(path==='/admin/custom-services/demo/records/r1'){
  if(options?.method==='PUT'){auditFixture.saves.push(JSON.parse(options.body));return auditFixture.record;}
  return auditFixture.record;
 }
 if(path.startsWith('/admin/custom-services/demo/records/query'))return {items:[auditFixture.record],total:1,offset:0,limit:50};
 return previousTransport(path,options);
};
state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(service,null,{recordsPage:{items:[auditFixture.record],total:1,limit:50,offset:0},relations:[]});
await openActiveModuleView('weekly');
`;
exports.recordsSeed=exports.readerSeed+`
service.tile_config.linked_views.push({id:'overview',label:'Synthèse des fiches',source:'records',enabled:true,allow_create:false,group_by:'none',field_key:'',columns:['field:nom','field:statut']});
const auditTransport=NMPSharedApi.requestJson;
NMPSharedApi.requestJson=async(path,options)=>{
 if(path.startsWith('/admin/custom-services/demo/views/overview')){
  auditFixture.calls.push(path);
  return {total:1,items:[{id:'r1',record_id:'r1','field:nom':'Journal de démonstration','field:statut':'Actif'}],groups:[],columns:[{key:'field:nom',label:'Nom'},{key:'field:statut',label:'Statut'}]};
 }
 return auditTransport(path,options);
};
await openActiveModuleView('overview');
`;
exports.check=async({scenario,evaluate,waitUntil,capture})=>{
 if(scenario==='module-views-records'){
  await waitUntil(`!!document.querySelector('#mv-event-body [data-tree-action="record"]')`);
  await evaluate(`(()=>{
   const root=document.querySelector('[data-module-view-runtime]');
   if(root.querySelector('[name="mv_author"]')||root.querySelector('[data-mv-runtime="audit"]'))throw Error('Record view offers event filters or audit creation');
   if(!root.querySelector('#mv-event-body').textContent.includes('Actif'))throw Error('Record view did not render module fields');
   if(!root.querySelector('[data-mv-groups-wrap]').hidden)throw Error('Record view exposes event grouping');
   if(auditFixture.calls.at(-1).includes('date_from'))throw Error('Record query inherited audit filters');
   const search=root.querySelector('#mv-search');search.value='Journal';search.dispatchEvent(new Event('input',{bubbles:true}));
  })()`);
  await waitUntil(`auditFixture.calls.at(-1).includes('search=Journal')`);
  return;
 }
 if(scenario==='module-views-settings'){
  await evaluate(`(()=>{
   const root=document.querySelector('[data-module-views-editor]');
   root.querySelector('[data-mv="label"]').value='Audits hebdomadaires';
   root.querySelector('[data-mv="field_key"]').value='statut';
   syncNoCodeServiceEditorFromForm();
   const views=state.noCodeServiceEditor.tile_config.linked_views;
   if(views.length!==1||views[0].source!=='audits'||views[0].group_by!=='week_author'||views[0].field_key!=='statut')throw Error('View editor did not save its configuration');
   setNoCodeServiceWizardStep(NO_CODE_SERVICE_WIZARD_STEPS.length);setNoCodeServiceWizardStep(6);
   if(document.querySelector('[data-mv="label"]').value!=='Audits hebdomadaires')throw Error('Wizard navigation lost the view');
  })()`);
  await capture('configured');
  await evaluate(`(()=>{
   const root=document.querySelector('[data-module-views-editor]');
   const columns=[...root.querySelectorAll('fieldset')].find(el=>el.querySelector(':scope > legend')?.textContent==='Colonnes du tableau');
   const first=root.querySelector('fieldset');
   if(columns.getBoundingClientRect().width<first.getBoundingClientRect().width*.9)throw Error('Column selector remains trapped in a grid cell');
   const source=root.querySelector('[data-mv="source"]');source.value='records';source.dispatchEvent(new Event('change',{bubbles:true}));
   if(document.querySelector('[data-mv="field_key"]')||document.querySelector('[data-mv="allow_create"]'))throw Error('Record source displays audit-only controls');
   const selected=[...document.querySelectorAll('[data-mv-column]')];
   if(!selected.length||selected.some(el=>!el.dataset.mvColumn.startsWith('field:')))throw Error('Record columns do not match the module schema');
   syncNoCodeServiceEditorFromForm();
   const view=state.noCodeServiceEditor.tile_config.linked_views[0];
   if(view.source!=='records'||view.group_by!=='none'||view.allow_create)throw Error('Source transition kept audit configuration');
   setNoCodeServiceWizardStep(NO_CODE_SERVICE_WIZARD_STEPS.length);setNoCodeServiceWizardStep(6);
   if(document.querySelector('[data-mv="source"]').value!=='records')throw Error('Wizard lost record source');
  })()`);
  await capture('record-source');
  return;
 }
 if(scenario!=='module-views-audits')return;
 await evaluate(`document.querySelector('#mv-group-body [data-tree-action="week"]').click()`);
 await waitUntil(`auditFixture.calls.length>=2`);
 await evaluate(`if(!auditFixture.calls.at(-1).includes('author=technicien')||!auditFixture.calls.at(-1).includes('date_from=2026-12-07'))throw Error('Week grouping does not filter the events');document.querySelector('#mv-event-body [data-tree-action="audit"]').click();`);
 await waitUntil(`!!document.querySelector('[data-mv-audit-form]')`);
 await capture('audit-form');
 await evaluate(`(()=>{
  const form=document.querySelector('[data-mv-audit-form]');
  if(form.elements.audit_value.value!=='Actif')throw Error('Audit status lost the current value');
  form.elements.audit_note.value='Contrôle inchangé';form.requestSubmit();
 })()`);
 await waitUntil(`auditFixture.saves.length===1&&!document.querySelector('[data-mv-audit-form]')`);
 await evaluate(`(()=>{const body=auditFixture.saves[0];if(body.values.statut!=='Actif'||body.audit_view_id!=='weekly'||!body.audit_request_id||body.audit_comment!=='Contrôle inchangé'||body.version_token!=='version-1')throw Error('Unchanged control lost its observation or concurrency token');})()`);
 await evaluate(`document.querySelector('[data-mv-runtime="audit"]').click()`);
 await waitUntil(`!!document.querySelector('[data-mv-audit-form]')`);
 await evaluate(`document.querySelector('[data-audit-search]').click()`);
 await waitUntil(`document.querySelector('[name="audit_record"]').options.length===2`);
 await evaluate(`const choose=document.querySelector('[name="audit_record"]');choose.value='r1';choose.dispatchEvent(new Event('change',{bubbles:true}));`);
 await waitUntil(`document.querySelector('[data-audit-before]').textContent.includes('Actif')`);
 await evaluate(`(()=>{
  const transport=NMPSharedApi.requestJson;
  auditFixture.restoreTransport=()=>{NMPSharedApi.requestJson=transport;};
  NMPSharedApi.requestJson=(path,options)=>path==='/admin/custom-services/demo/records/r1' && !options?.method
   ? new Promise(resolve=>{auditFixture.releaseRecord=()=>resolve(auditFixture.record);}) : transport(path,options);
  document.querySelector('[name="audit_record"]').dispatchEvent(new Event('change',{bubbles:true}));
  document.querySelector('[data-audit-search]').click();
 })()`);
 await waitUntil(`document.querySelector('[name="audit_record"]').value===''&&!document.querySelector('[data-mv-audit-form] button[type="submit"]').disabled`);
 await evaluate(`auditFixture.releaseRecord();auditFixture.restoreTransport();`);
 await evaluate(`(()=>{
  if(document.querySelector('[data-audit-before]').textContent!=='Sélectionnez une fiche.')throw Error('An obsolete record selection survived a new search');
  const form=document.querySelector('[data-mv-audit-form]');
  form.elements.audit_record.value='r1';form.requestSubmit();
 })()`);
 await waitUntil(`document.querySelector('[data-mv-audit-form] [data-feedback]').textContent.includes('attendez son chargement')`);
 await evaluate(`if(auditFixture.saves.length!==1)throw Error('An obsolete record was saved after a new search');`);
 await evaluate(`document.querySelector('[data-audit-cancel]').click()`);
 await evaluate(`(()=>{
  const transport=NMPSharedApi.requestJson;
  auditFixture.restoreTransport=()=>{NMPSharedApi.requestJson=transport;};
  NMPSharedApi.requestJson=(path,options)=>path.startsWith('/admin/custom-services/demo/views/weekly')
   ? Promise.reject(Error('Chargement indisponible pour la recette')) : transport(path,options);
  document.querySelector('[data-mv-runtime="refresh"]').click();
 })()`);
 await waitUntil(`document.querySelector('[data-module-view-runtime] [data-feedback][role="alert"]')?.textContent.includes('Chargement indisponible pour la recette')`);
 await evaluate(`auditFixture.restoreTransport();document.querySelector('[data-mv-runtime="refresh"]').click();`);
 await waitUntil(`document.querySelector('[data-module-view-runtime] [data-feedback]')?.dataset.feedbackKind==='info'`);
};
