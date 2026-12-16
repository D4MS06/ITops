/* Real shared view editor, history tables and audit form; isolated in-memory transport. */
exports.editorSeed=require('./interface_form_layout_reference.cjs').settingsSeed+`
state.noCodeServiceEditor.fields.push({field_key:'statut',label:'Statut',field_kind:'list',options:'Actif,Panne',track_history:false,inline_editable:false});
state.noCodeServiceEditor.wizardStep=6;renderNoCodeServiceEditorShell();
document.querySelector('[data-mv-action="add"]').click();
const source=document.querySelector('[data-mv="source"]');source.value='audits';source.dispatchEvent(new Event('change',{bubbles:true}));
`;
exports.readerSeed=require('./interface_form_layout_reference.cjs').settingsSeed+`
const service=state.adminData.services[0];
service.fields=[{field_key:'nom',label:'Nom',field_kind:'text'},{field_key:'commentaire',label:'Commentaire',field_kind:'text'},{field_key:'statut',label:'Statut',field_kind:'list',options:'Actif,Panne',track_history:true}];
service.tile_config={row_formatting:{enabled:true,field_key:'statut',colors:{Actif:'#84cc16',Panne:'#ef4444'}},linked_views:[{id:'weekly',label:'Audits hebdomadaires',source:'audits',field_key:'statut',enabled:true,allow_create:true,group_by:'week_author',columns:['record_label','old_value','new_value','changed_at','changed_by','audit_comment','result']}]};
window.auditFixture={calls:[],saves:[],record:{id:'r1',service_code:'demo',label:'Journal de démonstration',values:{nom:'Journal de démonstration',statut:'Actif',commentaire:'Observation initiale'},children:[],version_token:'version-1'}};
const previousTransport=NMPSharedApi.requestJson;
NMPSharedApi.requestJson=async(path,options)=>{
 if(path==='/admin/custom-services/demo/records/r1' && options?.method==='PUT'){
  const update=JSON.parse(options.body);
  auditFixture.individual=update;
  return auditFixture.record={...auditFixture.record,values:update.values,version_token:'version-3',history_summary:{statut:{
   changed_at:'2026-01-06 09:00:00',last_audit_date:'2026-01-06',last_audit_comment:update.values.commentaire}}};
 }
 if(path==='/admin/custom-services/demo/views/weekly/audits' && options?.method==='POST'){
  const batch=JSON.parse(options.body);
  auditFixture.saves.push(batch);
  const item=batch.items.find(row=>row.record_id==='r1');
  auditFixture.record={...auditFixture.record,version_token:'version-2',values:{...auditFixture.record.values,statut:item.value,commentaire:item.comment}};
  return {items:batch.items.map(item=>({id:item.record_id,value:item.value,comment:item.comment,version_token:'version-2'}))};
 }
 if(path.startsWith('/admin/custom-services/demo/views/weekly')){
  auditFixture.calls.push(path);
  const filter=new URL(path,location.origin).searchParams.get('result_filter');
  const same={id:'h1',record_id:'r1',record_label:'Journal de démonstration',old_value:'Actif',new_value:'Actif',observed_value:'Actif',changed_at:'2026-12-07 08:15:00',changed_by:'technicien',audit_comment:'Contrôle sans anomalie',result:'Valeur inchangée',week:'2026-12-07'};
  const changed={...same,id:'h2',record_id:'r2',record_label:'Autre panneau',observed_value:'Panne',new_value:'Panne',audit_comment:'Écran éteint',result:'Valeur modifiée'};
  const items={summary:[],all:[same,changed],changed:[changed],unchanged:[same]}[filter];
  return {view:{comment_field_key:'commentaire'},total:filter==='summary'?2:items.length,items,groups:[{id:'week-1',audit_dates:['2026-12-08'],week:'2026-12-07',changed_by:'technicien',total:2,changes:1,unchanged:1}]};
 }
 if(path.startsWith('/admin/custom-services/demo/records/query'))return {items:[auditFixture.record,
  {...auditFixture.record,id:'r2',label:'Autre panneau',values:{nom:'Autre panneau',statut:'Actif'}}],total:2,offset:0,limit:50};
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
exports.importSeed=`
window.importSaved=false;
void NMPSharedImport.chooseRecordImportSource().then(source=>{
 if(source!=='records')throw Error('Missing source');
 return NMPSharedImport.openRecordMapping({title:'Inventaire',request:async(step,payload)=>{
  const mapped=payload.column_mappings?.[0]?.target_field==='gps_coordinates';
  if(step==='apply')return {saved:mapped&&payload.preview_token==='ok'&&payload.fill_missing_values_only};
  return {detected_rows:22,issues:[],internal:{filled:{ancien:22,gps_coordinates:0},targets:['gps_coordinates'],fields:{ancien:'Ancien GPS',gps_coordinates:'Position GPS'},
   changes:[['1','Position GPS','','43.641726, 7.141642']],updates:22,token:mapped?'ok':'',
   replacements:0,protected:0,empty:0,unchanged:0,invalid:0,duplicates:0}};
 },onSaved:async result=>{window.importSaved=result.saved}});
});
`;
exports.check=async({scenario,evaluate,waitUntil,capture})=>{
 if(scenario==='module-internal-import'){
  await evaluate(`document.querySelector('[data-import-source="records"]').click()`);
  await waitUntil(`!!document.querySelector('[data-record-mapping]')`);
  await evaluate(`(()=>{
    const form=document.querySelector('[data-record-mapping]');
    if(!form.textContent.includes('22/22'))throw Error('Missing source count');
    const select=form.querySelector('[data-source-column="ancien"] select');
    select.value="gps_coordinates";
    select.dispatchEvent(new Event('change',{bubbles:true}));
    form.requestSubmit();
  })()`);
  await waitUntil(`document.querySelector('[data-record-mapping]').textContent.includes('Appliquer à 22')`);
  await capture('preview');
  await evaluate(`document.querySelector('[data-record-mapping]').requestSubmit()`);
  await waitUntil(`window.importSaved===true`);
  return;
 }
 if(scenario==='module-views-records'){
  await waitUntil(`!!document.querySelector('#mv-event-body [data-tree-action="record"]')`);
  await evaluate(`(()=>{
   const root=document.querySelector('[data-module-view-runtime]');
   if(root.querySelector('[name="mv_author"]')||root.querySelector('[data-mv-runtime="audit"]'))throw Error('Record view offers event filters or audit creation');
   if(!root.querySelector('#mv-event-body').textContent.includes('Actif'))throw Error('Record view did not render module fields');
   if(root.querySelector('#mv-group-body'))throw Error('Record view exposes event grouping');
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
 await evaluate(`(()=>{
  const summary={old_value:'Actif',new_value:'Panne',changed_at:'2026-01-04 23:30:00',change_source:'audit',
    last_audit_date:'2026-01-12',last_audit_performer:'Alex Martin',last_audit_comment:'RAS'};
  const row={history_summary:{statut:summary}};
  const column={field_key:'statut',kind:'list',track_history:false};
  const source={tile_config:{linked_views:[{source:'audits',field_key:'statut',enabled:true}]}};
  const text=()=>noCodeRecordHistoryTooltip(row,column,source);
  if(text().includes('changement')||!text().includes('12/01/2026')||!text().includes('Alex Martin')||!text().includes('RAS'))throw Error('Incorrect inspection tooltip');
  column.track_history=true;
  if(!text().includes('05/01/2026')||!text().includes('00:30')||!text().includes('12/01/2026'))throw Error('Mixed dates or wrong timezone');
  source.tile_config.linked_views[0].enabled=false;
  if(text().includes('inspection')||!text().includes('changement'))throw Error('Disabled view visible');
  column.track_history=false;
  if(text()||noCodeRecordHistoryTooltip(row,column,{}))throw Error('Unexpected history tooltip');
 })()`);
 await evaluate(`(()=>{
  if(document.querySelector('#mv-event-body'))throw Error('Inline detail remains visible');
  document.querySelector('#mv-group-search').value='tech';
  document.querySelector('#mv-group-body [data-tree-action="week"]').click();
 })()`);
 await waitUntil(`!!document.querySelector('.app-modal-child #mv-event-body [data-tree-action="record"]')`);
 await evaluate(`(()=>{
  const url=auditFixture.calls.at(-1),panel=document.querySelector('.app-modal-child .app-modal-panel');
  if(!['author=technicien','date_from=2026-12-07','date_to=2026-12-13','result_filter=all'].every(s=>url.includes(s)))throw Error('Incorrect week filters');
  if(!panel.textContent.includes('Réalisé le 08/12/2026') || panel.querySelector('#mv-event-head').textContent.includes('Date du contrôle') || panel.querySelector('[data-mv-page]:not([hidden])'))throw Error('Incorrect audit header or pagination');
  if(Math.abs(panel.getBoundingClientRect().width-Math.min(innerWidth,Math.max(innerWidth*.65,760)))>2)throw Error('Incorrect detail width');
  if(panel.querySelectorAll('#mv-event-body tr').length!==2 || panel.querySelector('[data-mv-filter="all"]').getAttribute('aria-pressed')!=='true')throw Error('Expected all controls by default');
 })()`);
 await capture('detail');
 await evaluate(`document.querySelector('[data-mv-filter="unchanged"]').click()`);
 await waitUntil(`document.querySelector('#mv-event-body').textContent.includes('sans anomalie')`);
 await evaluate(`document.querySelector('#mv-event-body [data-tree-action="record"]').click()`);
 await waitUntil(`!!document.querySelector('.linked-record-view [data-action="modal:close"]')`);
 await evaluate(`document.querySelector('.linked-record-view [data-action="modal:close"]').click()`);
 await waitUntil(`document.querySelector('#mv-event-body')?.textContent.includes('sans anomalie') && document.querySelector('[data-mv-filter="unchanged"]').getAttribute('aria-pressed')==='true'`);
 await evaluate(`document.querySelector('[data-mv-filter="changed"]').click()`);
 await waitUntil(`document.querySelectorAll('#mv-event-body tr').length===1 && document.querySelector('#mv-event-body tr').style.getPropertyValue('--tree-row-color')==='#ef4444'`);
 await evaluate(`document.querySelector('.app-modal-child [data-action="modal:close"]').click()`);
 await waitUntil(`!document.querySelector('#mv-event-body')`);
 await evaluate(`(()=>{
  if(auditFixture.calls.length!==5 || document.querySelector('#mv-group-search').value!=='tech'||document.querySelector('[name="mv_author"]').value)throw Error('Summary context changed');
  document.querySelector('[data-mv-runtime="audit"]').click();
 })()`);
 await waitUntil(`!!document.querySelector('#mv-audit-body select[data-audit-part="value"]')`);
 await evaluate("(() => { const search = document.querySelector('#mv-audit-search'); search.value = 'Journal'; search.dispatchEvent(new Event('input', { bubbles: true })); })()");
    await waitUntil("document.querySelectorAll('#mv-audit-body [data-audit-part]').length === 2");
    await capture('audit-form');
 await evaluate(`(()=>{
  const body=document.querySelector('#mv-audit-body');
  const editors=body.querySelectorAll('.no-code-inline-edit-control[aria-label]');
  if(editors.length!==2 || body.querySelector('.shared-field-label,[data-field-error]'))throw Error('Expected compact inventory controls');
  const toggle=document.querySelector('[data-audit-work] [data-tree-view="density"]');
  const height=()=>body.querySelector('tr').getBoundingClientRect().height;
  const compact=height();
  toggle.click();
  if(height()<=compact)throw Error('Density toggle did not change audit row height');
  toggle.click();
  if(height()!==compact)throw Error('Compact audit height was not restored');
  if(body.querySelector('tr').style.getPropertyValue('--tree-row-color')!=='#84cc16')throw Error('Initial status color missing');
  if(body.querySelector('select').value!=='Actif')throw Error('Audit status lost the current value');
  const note=body.querySelector('[data-audit-part="note"]');
  const headers=document.querySelector('#mv-audit-head').textContent;
  if((headers.match(/Commentaire/gi)||[]).length!==1 || headers.includes('Descriptif') || note.value!=='Observation initiale')throw Error('Missing or duplicated record comment');
  note.value='Contrôle inchangé';note.dispatchEvent(new Event('input',{bubbles:true}));
  document.querySelector('[data-mv-runtime="save-audit"]').click();
 })()`);
 await waitUntil(`document.querySelector('[data-audit-day]')?.textContent===new Date().toLocaleDateString('fr-FR')`);
 await evaluate(`document.querySelector('[data-history-decision="history"]').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}))`);
 await waitUntil(`!document.querySelector('[data-audit-day]') && !!document.querySelector('[data-mv-runtime="save-audit"]:enabled')`);
 await evaluate(`if(auditFixture.saves.length || document.querySelector('[data-audit-part="note"]').value!=='Contrôle inchangé')throw Error('Cancelled audit lost draft');document.querySelector('[data-mv-runtime="save-audit"]').click()`);
 await waitUntil(`!!document.querySelector('[data-audit-day]')`);
 await evaluate(`document.querySelector('[data-history-decision="history"]').click()`);
 await waitUntil(`auditFixture.saves.length===1 && !!document.querySelector('[data-mv-runtime="save-audit"]:enabled')`);
 await evaluate(`(()=>{
  const success=document.querySelector('.shared-notification[data-kind="success"]');
  if(!success?.textContent.includes('2 fiches contrôlées')||document.querySelector('.shared-notification[data-kind="loading"]'))throw Error('Missing audit result');
  const button=document.querySelector('[data-mv-runtime="save-audit"]');
  if(button.offsetWidth>=button.parentElement.clientWidth)throw Error('Oversized audit action');
  const notices=NMPSharedUi.notifications;
  for(let i=0;i<2;i++)notices.show({kind:'error',message:'Erreur de test'});
  const errors=document.querySelectorAll('.shared-notification[data-kind="error"]');
  if(errors.length!==1||!errors[0].querySelector('[role="alert"]'))throw Error('Error notification duplication');
  errors[0].querySelector('button').click();
  if(errors[0].isConnected||!success.isConnected)throw Error('Notification dismissal failed');
 })()`);
 await capture('audit-result');
 await evaluate(`(()=>{
  const notices=NMPSharedUi.notifications;
  const key=notices.show({kind:'loading',message:'Test'});
  notices.show({key,kind:'error',message:'Erreur persistante'});
  if(document.querySelectorAll('.shared-notification').length!==2)throw Error('Notification replacement failed');
  NMPSharedAuth.clearSessionContext({});
  if(document.querySelector('.shared-notifications'))throw Error('Notification survived session reset');
 })()`);
 await evaluate(`(()=>{const items=auditFixture.saves[0].items;
  if(auditFixture.saves[0].comment_field_key!=='commentaire'||document.querySelector('[data-audit-part="note"]').value!=='Contrôle inchangé')throw Error('Comment binding lost');
  if(items.length!==2||items[1].record_id!=='r2'||items[1].value!=='Actif'||items[1].comment!=='')throw Error('Missing unchanged hidden record');
  const body=items[0];if(body.value!=='Actif'||!body.request_id||body.comment!=='Contrôle inchangé'||body.version_token!=='version-1')throw Error('Unchanged control lost its observation or concurrency token');})()`);
 await evaluate(`(()=>{
  const select=document.querySelector('#mv-audit-body select');
  select.value='Panne';select.dispatchEvent(new Event('change',{bubbles:true}));
  if(document.querySelector('#mv-audit-body tr').style.getPropertyValue('--tree-row-color')!=='#ef4444')throw Error('Draft status color missing');
  document.querySelector('[data-mv-runtime="save-audit"]').click();
 })()`);
 await waitUntil(`!!document.querySelector('[data-history-advanced]')`);
 await evaluate(`(()=>{
  const performer=document.querySelector('[name="audit_performed_by"]');
  if(performer.required)throw Error('Performer must remain optional');
  performer.value='  Alex Martin  ';
  document.querySelector('[data-history-advanced]').click();
  const input=document.querySelector('[data-history-changed-at]');
  input.value='2025-01-02T10:00';input.dispatchEvent(new Event('change',{bubbles:true}));
  if(document.querySelector('[data-audit-day]').textContent!=='02/01/2025')throw Error('Date incorrecte');
  document.querySelector('[data-history-decision="history"]').click();
 })()`);
 await waitUntil(`auditFixture.saves.length===2`);
 await evaluate(`if(auditFixture.saves[0].performed_by!==''||auditFixture.saves[1].performed_by!=='Alex Martin'||auditFixture.saves[1].items[0].value!=='Panne'||auditFixture.saves[1].history_changed_at!==new Date('2025-01-02T10:00').toISOString())throw Error('Audit incorrect');`);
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
 await evaluate(`(()=>{
  const service=state.adminData.services[0];
  service.fields.find(f=>f.field_key==='statut').inline_editable=true;
  if(!state.modalDirty.services.demo)throw Error('Missing audit invalidation');
  void closeModalWithContextBack();
 })()`);
 await waitUntil(`!!document.querySelector('[data-no-code-inline-field="statut"]')`);
 await evaluate(`(()=>{
  const select=document.querySelector('[data-no-code-inline-field="statut"][data-original-value="Panne"]');
  if(!select || select.value!=='Panne')throw Error('Stale audit status');
  state.noCodeServiceRecordContext.searchQuery='Journal';
  select.value='Actif';
  select.dispatchEvent(new Event('change',{bubbles:true}));
 })()`);
 await waitUntil(`!!document.querySelector('[name="record_comment"]')`);
 await evaluate(`(()=>{
  const note=document.querySelector('[name="record_comment"]');
  if(note.value!=='Contrôle inchangé')throw Error('Missing audit comment');
  note.value='Écran éteint';
  document.querySelector('[data-history-decision="history"]').click();
 })()`);
 await waitUntil(`!!auditFixture.individual`);
 await evaluate(`(()=>{
  if(state.noCodeServiceRecordContext.searchQuery!=='Journal')throw Error('Inventory search cleared');
  if(auditFixture.individual.values.commentaire!=='Écran éteint'||auditFixture.individual.values.statut!=='Actif'||auditFixture.saves.length!==2)throw Error('Individual update lost state or triggered batch');
  if(!Array.from(document.querySelectorAll('[data-no-code-inline-field="statut"]')).some(control=>control.closest('td').title.includes('Écran éteint')))throw Error('Stale inventory tooltip');
  state.token=state.token || 'fixture';
  auditFixture.record={...auditFixture.record,values:{...auditFixture.record.values,statut:'Panne',commentaire:'Autre onglet'}};
  const sender=new BroadcastChannel('itops-module-changes');
  sender.postMessage('demo');
  sender.close();
 })()`);
 await waitUntil(`state.noCodeServiceRecordContext.records.some(row=>row.values.commentaire==='Autre onglet') && !!document.querySelector('[data-no-code-inline-field="statut"][data-original-value="Panne"]')`);
};
