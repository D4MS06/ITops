/* Exercise real consumers with in-memory records, never a production session. */
exports.role = `
state.adminData.modules=[{code:'service_demo',label:'Matériel',is_active:true},{code:'module_builder',label:'Modules personnalisés',is_active:true}];
openModal('Rôle - édition',roleFormMarkup({code:'reader',label:'Lecture seule',module_codes:['service_demo'],module_permissions:{service_demo:['read']}}),{inlineHost:'portal'});
`;
exports.record = `
const service={code:'demo',label:'Matériel',fields:[
 {field_key:'nom',label:'Désignation',field_kind:'text',is_required:true,show_in_list:true},
 {field_key:'categorie',label:'Catégorie',field_kind:'list',options:'Poste,Autre',show_in_list:true},
 {field_key:'details',label:'Précisions',field_kind:'text',show_in_list:true},
],tile_config:{field_visibility_rules:[{field_key:'details',when_field_key:'categorie',operator:'equals',value:'Autre'}]}};
state.adminData.services=[service];state.adminDataLoaded.services=true;
state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(service,null,{recordsPage:{items:[{id:1,label:'Poste',values:{nom:'Poste de démonstration',categorie:'Poste',details:'Brouillon conservé'}}],limit:50,total:1,offset:0},relations:[]});
openNoCodeRecordEditor(state.noCodeServiceRecordContext.records[0]);
`;
exports.monitoring = `
openModal('Monitoring','<div id="migration-monitoring"></div>',{inlineHost:'portal'});
window.migrationSnapshot={summary:{running_any:false},types:[{type_code:'computer',label:'Ordinateurs',monitoring_enabled:true,config_backups_enabled:true,total:2,online:1,offline:1}],devices:{computer:[{id:1,name:'Poste 01',ip:'192.0.2.1',status:'online',notify:true},{id:2,name:'Poste 02',ip:'192.0.2.2',status:'offline',notify:false}]}};
window.migrationMonitorActions=[];
window.migrationRemoteSchema={fields:[],actions:[{action_key:'remote_desktop',label:'Remote Desktop',target_kind:'builtin',target_value:'remote_desktop',os_scope:'windows'}]};
migrationSnapshot.devices.computer[0].device_subtype='windows';migrationSnapshot.devices.computer[0].action_double_click='remote_desktop';
window.migrationMonitor=NMPMonitoringModule.create({root:document.getElementById('migration-monitoring'),statusTarget:modalController.createWorkspaceHeaderSlot(),requestJson:async()=>migrationSnapshot,loadTypeSchema:async()=>migrationRemoteSchema,getDeviceActions:nativeMonitoringDeviceActions,onDeviceAction:(action,row)=>migrationMonitorActions.push({action,id:row.id})});
await migrationMonitor.mount();
`;

exports.documents = `
openModal('Documents',NMPSharedUi.treeView.buildSectionMarkup({title:'Documents de démonstration',headId:'migration-documents-head',bodyId:'migration-documents-body'}),{inlineHost:'portal'});
window.migrationDownloads=[];
downloadNoCodeRecordDocument=(...args)=>{migrationDownloads.push(args);};
renderNoCodeDocumentTree({headId:'migration-documents-head',bodyId:'migration-documents-body',canDelete:true,items:[
 {file_id:'own',name:'Document propre.pdf',path:'own.pdf',root_id:'own-root',size_bytes:2048},
 {file_id:'linked',name:'Document hérité.pdf',path:'linked.pdf',root_id:'linked-root',size_bytes:4096,document_source:{module_code:'demo',record_id:'2',module_label:'Matériel',readonly:true}},
]});
`;

const definitions = [
 ['roles','AdminRolesTreeView','admin-roles','modal-admin-roles-search',['code','label','modules','actions']],
 ['users','AdminUsersTreeView','admin-users','modal-admin-users-search',['subject','label','role','actions']],
 ['modules','NoCodeServicesTreeView','no-code-services','no-code-services-search',['code','label','owner','active','credentials','fields','actions']],
 ['lists','SharedListsTreeView','shared-lists','shared-lists-search',['code','label','count','system','actions']],
 ['list-values','SharedListItemsTreeView','shared-list-items','shared-list-items-search',['code','label','active','order','actions']],
 ['tasks','NotificationTasksTreeView','notification-tasks','modal-notification-tasks-search'],
 ['templates','NotificationTemplatesTreeView','notification-templates','modal-notification-templates-search'],
 ['notes','SharedFeedbackNotesTreeView','shared-feedback-notes','shared-feedback-notes-search'],
 ['directories','ActiveDirectorySourcesTreeView','active-directory-sources','modal-active-directory-sources-search',['label','host','base_dn','active','sync','actions']],
 ['remote-storage','StorageRemoteTreeView','storage-remote','storage-remote-search',['label','service','remote','target','status','actions']],
 ['files','StorageLocalTreeView','storage-local','storage-local-search',['name','service','detail','size','modified','sync','actions']],
 ['agents','DirectoryTreeView','directory','directory-search'],
 ['followups','FollowupsTreeView','followups','followups-search'],
];
const runtimeDefinitions = [
 ['types','DeviceTypesModalTreeView','device-types','modal-device-types-search'],
 ['config-files','ConfigFilesTreeView','config-files','config-files-search'],
];

exports.check = async ({scenario,width,evaluate,send,waitUntil,capture}) => {
 if(scenario==='form-states') {
  return await evaluate(`(()=>{
   const form=document.createElement('form');
   form.innerHTML='<label class="field"><span>Libellé</span><input id="migration-native" name="native" aria-describedby="migration-help" autocomplete="username"><small id="migration-help">Aide existante</small></label>';
   document.body.append(form);
   const control=form.querySelector('input');control.value='Brouillon';let changes=0;control.addEventListener('change',()=>changes++);
   NMPSharedUi.formControls.enhanceFormControls(form);
   control.dispatchEvent(new Event('change'));
   if(form.querySelector('input')!==control||new FormData(form).get('native')!=='Brouillon'||changes!==1||!control.getAttribute('aria-describedby').includes('migration-help'))throw Error('Native form adoption lost values, hooks or help');
   form.remove();return {nativeControlIdentity:true,formDataPreserved:true,domainBindingsPreserved:true,ariaHelpPreserved:true};
  })()`);
 }
 if(['consumers','runtime-consumers'].includes(scenario)) {
  const runtime=scenario==='runtime-consumers', checked=[];
  for(const [name,type,prefix,search,keys] of runtime?runtimeDefinitions:definitions){
   await evaluate(`(()=>{
    const ui=NMPSharedUi,keys=${JSON.stringify(keys||['name','actions'])};
    const head=keys.map(key=>'<th data-${prefix}-col="'+key+'">'+(key==='actions'?'Actions':key)+'</th>').join('');
    openModal(${JSON.stringify(name)},ui.treeView.buildSectionMarkup({title:${JSON.stringify(name)},headId:'${prefix}-head',bodyId:'${prefix}-body',searchId:'${search}',headMarkup:'<tr>'+head+'</tr>',beforeTableMarkup:'<div id="${prefix}-batch-actions"></div>'}),${runtime?'{}':"{inlineHost:'portal'}"});
    ${runtime?'':"state.directoryContext={kind:'agents',records:[],relations:[]};"}
    const rows=[1,2].map(id=>({id:String(id),code:'demo_'+id,subject:'demo_'+id,label:'Démonstration '+id,name:'Démonstration '+id,content:'Note '+id,status:'idle',owner_subject:'demo',is_active:true,is_primary:id===1,is_system:id===1,can_delete:id!==1,fields_count:2,module_code:'service_demo',service_code:'demo',service_label:'Matériel',managed_by:'storage_targets',remote_path:'\\\\demo.invalid\\share',target_path:'/mnt/demo',detail:'Données fictives',size_label:'2 Ko',modified_label:'2026-12-01',sync_label:'Synchronisé',sort_order:id,role_codes:['reader'],module_codes:['service_demo'],version_token:'version-'+id,host:'ldap.demo.invalid',base_dn:'dc=demo,dc=invalid',path:'demo/file-'+id+'.cfg'}));
    ${runtime?'':"state.adminData.roles=rows;state.adminData.users=rows;state.adminData.services=rows;"}
    window.migrationTree=new ${type}();
    migrationTree.getRows=()=>rows;
    migrationTree.render();
    if(migrationTree.getVisibleRows().length!==2)throw Error('Missing ${name} rows');
    const cell=migrationTree.bodyElement.querySelector('.shared-treeview-actions-cell');
    if(cell&&cell.querySelector('[data-action]:not([data-tree-action])'))throw Error('Local action renderer in ${name}');
    const keysBefore=migrationTree.getVisibleRows().map((row,index)=>migrationTree.getRowKey(row,index));
    if(new Set(keysBefore).size!==2)throw Error('Row identities collided in ${name}');
    migrationTree.viewTools.scrollIntoView({block:'center'});
    if(document.documentElement.scrollWidth>innerWidth)throw Error('Overflow in ${name}');
   })()`);
   await capture(name);
   if(name==='users'){
    await evaluate(`migrationTree.bodyElement.querySelector('[data-tree-action="admin-user-edit"]').click()`);
    await waitUntil(`!!document.querySelector('[data-shared-child-modal]')`);
    if(!await evaluate(`document.querySelector('[name="user_subject"]').value==='demo_1'&&document.querySelector('[name="user_subject"]').readOnly`))throw Error('User action lost its canonical subject');
    await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'});
    await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'});
   }
   checked.push(name);
  }
  return {consumers:checked,sharedActions:true,stableKeys:true};
 }
 if(scenario==='role-permissions'){
  const result=await evaluate(`(()=>{
   const form=document.getElementById('modal-role-form'),parse=NMPSharedAdminUi.parseRoleForm;
   const before=parse(form).payload;
   if(before.module_permissions.service_demo.join()!=='read')throw Error('Role permissions changed during rendering');
   if(form.querySelector('input[name="role_permission_service_demo"][value="read"]').type!=='checkbox')throw Error('Shared checkbox value lost');
   if(form.querySelectorAll('input[name="role_permission_module_builder"]').length!==3)throw Error('Custom module rights widened');
   const select=form.querySelector('select[name="role_module_profile_service_demo"]');select.value='technician';select.dispatchEvent(new Event('change',{bubbles:true}));
   const after=parse(form).payload.module_permissions.service_demo;
   if(after.includes('delete')||!after.includes('credentials_manage'))throw Error('Role template contract changed');
   return {readerPreserved:true,templatePreserved:true,customModuleRightsPreserved:true};
  })()`);
  return result;
 }
 if(scenario==='conditional-record'){
  await evaluate(`(()=>{
   const form=document.getElementById('modal-service-record-form');
   if(!form||!form.querySelector('[data-shared-field]'))throw Error('Record fields did not inherit shared controls');
   const control=form.querySelector('select[name="record_field_categorie"]')||form.querySelector('[data-record-field-key="categorie"]');
   if(!control)throw Error('Category control absent');
   control.value='Autre';control.dispatchEvent(new Event('change',{bubbles:true}));
  })()`);
  await waitUntil(`!!document.querySelector('[name="record_field_details"]')`);
  await capture('conditional-visible');
  await evaluate(`(()=>{
   const name=document.querySelector('[name="record_field_nom"]');
   if(name.value!=='Poste de démonstration')throw Error('Conditional refresh lost the draft');
   const modules=state.portalModules;
   state.portalModules=modules.map(module=>({...module,permissions:['read','export']}));
   renderNoCodeRecordEditor();
   if(!document.querySelector('[name="record_field_nom"]').readOnly||!document.querySelector('[name="record_field_categorie"]').disabled)throw Error('Reader role can edit controls');
   state.portalModules=modules;
  })()`);
  await capture('readonly');
  return {sharedFields:true,domainControlPreserved:true,conditionalRefresh:true,draftPreserved:true,readerReadOnly:true};
 }
 if(scenario==='monitoring-consumer'){
  await waitUntil(`!!document.querySelector('[data-tree-action="remote:remote_desktop"] svg[data-icon="screen"]')`);
  await evaluate(`const button=document.querySelector('[data-tree-action="remote:remote_desktop"]');if(!button.getAttribute('aria-label').includes('Remote Desktop'))throw Error('Missing remote action label');button.click();`);
  await waitUntil(`migrationMonitorActions.length===1`);
  await evaluate(`if(migrationMonitorActions[0].action!=='remote:remote_desktop'||migrationMonitorActions[0].id!==1)throw Error('Remote action targets another device');migrationMonitorActions.length=0;const actions=nativeMonitoringDeviceActions({id:'missing',device_type:'computer',device_subtype:'windows',ip:'',action_double_click:'remote_desktop'},{schema:migrationRemoteSchema});if(actions.some(action=>action.rowAction))throw Error('Unavailable remote action visible');`);
  await capture('remote-action');
  await evaluate(`(()=>{const search=document.querySelector('[data-monitoring-filter="query"]');search.value='02';search.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await waitUntil(`document.querySelectorAll('#monitoring-native-tree-body tr[data-tree-row-key]').length===1`);
  await evaluate(`document.querySelector('#monitoring-native-tree-body [data-tree-action="logs"]').click()`);
  await waitUntil(`migrationMonitorActions.length===1`);
  if(!await evaluate(`migrationMonitorActions[0].id===2`))throw Error('Monitoring action used another device');
  await evaluate(`document.querySelector('#monitoring-native-tree-body td').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:80,clientY:120}));`);
  await waitUntil(`!!document.querySelector('[data-tree-context-action="notify"]')`);
  await capture('context');
  await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape'});
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape'});
  await evaluate(`migrationMonitor.destroy();if(document.querySelector('.shared-treeview-view-tools'))throw Error('Monitoring tree lifecycle leaked');`);
  await evaluate(`openModal('Remplacement','<section data-shared-surface="workspace"></section>',{inlineHost:'portal'});if(appModalPanel.querySelector('[data-shared-workspace-header]'))throw Error('Previous module header retained');`);
  return {filteredDeviceIdentity:true,sharedContextMenu:true,destroyed:true};
 }
 if(scenario==='setup'||scenario==='login'){
  await evaluate(`(()=>{
   const form=document.getElementById('${scenario==='setup'?'setup-form':'auth-form'}');
   const control=form.querySelector('input');
   if(!control.closest('[data-shared-field]')||!control.getAttribute('aria-describedby'))throw Error('Static form did not inherit shared controls');
  })()`);
  if(scenario==='login'){
   await evaluate(`(()=>{
    window.migrationLoginRequests=0;window.migrationFetch=window.fetch;
    window.fetch=(url,options)=>String(url)==='/auth/login'?(migrationLoginRequests++,Promise.resolve(new Response(JSON.stringify({detail:'Identifiants de démonstration refusés.'}),{status:401,headers:{'Content-Type':'application/json'}}))):migrationFetch(url,options);
    usernameInput.value='fixture';passwordInput.value='fixture-only';
    authForm.requestSubmit();authForm.requestSubmit();
   })()`);
   await waitUntil(`migrationLoginRequests===1&&!authError.hidden&&!authForm.dataset.sharedFormBusy`);
   if(!await evaluate(`appModal.hidden&&authError.dataset.feedbackKind==='error'`))throw Error('Authentication failure lost its inline feedback');
   await capture('failure');
   await evaluate(`window.fetch=migrationFetch;passwordInput.value='';`);
  } else {
   await evaluate(`(()=>{
    const form=document.getElementById('setup-form');
    for(const key of ['admin_password','admin_password_confirm','mariadb_root_password','mariadb_root_password_confirm'])form.elements[key].value='fixture-only';
    window.migrationSetupRequests=0;window.migrationFetch=window.fetch;
    window.fetch=(url,options)=>String(url)==='/setup/finalize'?(migrationSetupRequests++,new Promise(resolve=>window.resolveMigrationSetup=resolve)):migrationFetch(url,options);
    form.requestSubmit();form.requestSubmit();
   })()`);
   await waitUntil(`migrationSetupRequests===1&&!!window.resolveMigrationSetup`);
   await evaluate(`resolveMigrationSetup(new Response(JSON.stringify({detail:[{loc:['body','db_user'],msg:'Utilisateur refusé pour la démonstration.'}]}),{status:422,headers:{'Content-Type':'application/json'}}))`);
   await waitUntil(`!document.getElementById('setup-error').hidden&&!document.getElementById('setup-form').dataset.sharedFormBusy`);
   if(!await evaluate(`document.getElementById('db-user').getAttribute('aria-invalid')==='true'&&migrationSetupRequests===1`))throw Error('Setup validation or submit guard lost');
   await capture('failure');
   await evaluate(`window.fetch=migrationFetch;document.querySelectorAll('input[type="password"]').forEach(node=>node.value='')`);
  }
  return {nativeFormEnhanced:true,inlineFailure:true,duplicateSubmissionPrevented:true};
 }
 if(scenario==='document-consumers'){
  await evaluate(`(()=>{
   const body=document.getElementById('migration-documents-body');
   const inherited=body.querySelector('[data-tree-row-key="linked"]');
   if(inherited.querySelector('[data-tree-action="delete"]'))throw Error('Inherited document exposes deletion');
   inherited.querySelector('[data-tree-action="download-name"]').click();
  })()`);
  await waitUntil(`migrationDownloads.length===1`);
  if(!await evaluate(`migrationDownloads[0][1]==='linked.pdf'&&migrationDownloads[0][2]==='linked-root'`))throw Error('Document download used another source');
  return {sourceOwnershipPreserved:true,sharedDownloadAction:true};
 }
 return null;
};
