/* Rendering and interaction fixtures for the real shared form consumers. */
exports.monitoringDevice = `
 window.monitoringEditReference={mode:'reject',writes:0,refreshes:0,events:0,device:{id:'camera-demo',device_type:'camera',name:'Camera de demonstration',ip:'192.0.2.10:25000',description:'Avant modification',notify:true,version_token:'v1'}};
 openModal('Monitoring','<section data-shared-surface="workspace"><p>Inventaire de demonstration</p></section>',{inlineHost:'portal'});
 nativeMonitoringModule={refresh:async()=>{monitoringEditReference.refreshes++;}};
 window.addEventListener('nmp:device-mutated',()=>monitoringEditReference.events++);
 requestJson=async(path,options={})=>{
  if(path==='/device-types/camera/schema')return {fields:[{field_key:'name'},{field_key:'ip'},{field_key:'description'},{field_key:'notify'}],actions:[]};
  if(path.endsWith('/access-credentials'))return {items:[],can_manage:false,can_reveal:false};
  if(path==='/devices/camera/camera-demo'){
   if(options.method==='PUT'){
    monitoringEditReference.writes++;
    if(monitoringEditReference.mode==='reject')throw Object.assign(Error('Modification refusee pour la recette.'),{status:422,fieldErrors:{name:'Valeur refusee'}});
    const values=JSON.parse(options.body);if(values.version_token!=='v1')throw Error('Version perdue');
    monitoringEditReference.device={...monitoringEditReference.device,...values,version_token:'v2'};
   }
   return monitoringEditReference.device;
  }
  throw Error('Appel inattendu : '+path);
 };
 await openNativeMonitoringDeviceEditor(monitoringEditReference.device);
`;
exports.device = `
 window.formReference={mode:'reject',writes:0,accessWrites:0,saved:0,resolve:null};
 const device={id:'demo',device_type:'computer',name:'Poste de démonstration',ip:'192.0.2.10',device_subtype:'linux',ssh_user:'legacy-user',notify:true};
 const schema={fields:[{field_key:'name'},{field_key:'ip'},{field_key:'description'},{field_key:'device_subtype',field_kind:'choice',options:'linux,windows'},{field_key:'notify'}],actions:[{action_key:'ssh',target_kind:'builtin',target_value:'ssh',label:'SSH',os_scope:'linux'}]};
 const fail=field=>Object.assign(new Error('Refus de démonstration : vérifiez la saisie.'),{status:422,fieldErrors:{[field]:'Valeur refusée par le serveur de démonstration.'}});
 const controller=window.NMPDeviceEditorController.create({repository:{load:async()=>device,loadSchema:async()=>schema,
   accessCredentials:async()=>({items:[{access:'ssh',login:'demo',has_password:false}],can_manage:true,can_reveal:false}),
   saveAccessCredentials:async(_type,_id,_access,values)=>{if('password' in values && values.password==='')throw Error('Empty password must remain absent');formReference.accessWrites++;if(formReference.mode==='reject')throw fail('login');await new Promise(r=>formReference.resolve=r);}},
   workflow:{updateDevice:async(_type,_id,payload)=>{if(payload.notify!==true)throw Error('Checkbox value lost');if(payload.ssh_user!==device.ssh_user)throw Error('Removing the legacy field must preserve existing data');formReference.writes++;if(formReference.mode==='reject')throw fail('name');await new Promise(r=>formReference.resolve=r);return {...device,...payload};}},
 });
 await controller.openEdit({device,present:({title,bodyMarkup,width})=>{openModal(title,bodyMarkup,{width,inlineHost:'portal'});return {body:appModalBody,close:reason=>closeModal(reason)};},onSaved:async()=>{formReference.saved++;}});
`;

exports.admin = `
 window.formReference={mode:'reject',writes:0,resolve:null,saved:0};
 openModal('Utilisateurs',window.NMPSharedAdminUi.buildUsersModalMarkup({users:[]}),{inlineHost:'portal'});
 const launch=appModalBody.querySelector('[data-action="admin-user-create"]');launch.focus();
 await window.NMPSharedAdminController.handleModalClick(launch,{
  userFormMarkup:()=>window.NMPSharedAdminUi.buildUserFormMarkup({roles:[{code:'reader',label:'Lecture seule'}]}),
  requestJson:async(_path,options)=>{if(options.errorPresentation!=='inline')throw Error('Missing inline errors');formReference.writes++;if(formReference.mode==='reject')throw Object.assign(new Error('Permission refusée pour la démonstration.'),{status:403});await new Promise(r=>formReference.resolve=r);return {};},
  openUsersModal:async()=>{formReference.saved++;},
 });
 window.referenceAdminModal={body:document.querySelector('[data-shared-child-modal] .app-modal-body')};
 const form=referenceAdminModal.body.querySelector('form');form.elements.user_subject.value='demo';form.elements.user_label.value='Camille Exemple';form.elements.user_role_code.value='reader';
`;

exports.states = `
 window.referenceBodyOverflow=document.body.style.overflow;
 const ui=window.NMPSharedUi,controls=ui.formControls;
 openModal('Contrôles et états partagés',controls.createFormSectionMarkup({title:'Informations',description:'Données fictives, sans enregistrement.',fields:[
  ui.createFieldMarkup({key:'name',label:'Nom',value:'Exemple',required:true,help:'Un nom lisible pour cet élément.'}),
  ui.createFieldMarkup({key:'role',label:'Rôle',inputType:'select',options:['reader'],value:'reader',readOnly:true}),
  ui.createFieldMarkup({key:'enabled',label:'Actif',inputType:'checkbox',value:false,readOnly:true}),
  ui.createFieldMarkup({key:'notes',label:'Description',multiline:true,readOnly:true,value:'Exemple en lecture seule.',wide:true}),
 ]})+['loading','success','error','empty'].map(kind=>controls.createFeedbackMarkup({kind,message:{loading:'Chargement en cours…',success:'Enregistrement effectué.',error:'Accès refusé par le serveur.',empty:'Aucun élément à afficher.'}[kind]})).join(''));
`;

exports.check = async ({scenario,evaluate,send,waitUntil,capture}) => {
 if(scenario==='monitoring-device-edit') {
  await evaluate(`window.monitoringEditForm=document.getElementById('shared-monitoring-device-editor-form');monitoringEditForm.elements.name.value='Camera modifiee';monitoringEditForm.elements.description.value='Description modifiee';monitoringEditForm.requestSubmit();`);
  await waitUntil(`!monitoringEditForm.dataset.sharedFormBusy&&monitoringEditForm.querySelector('[data-feedback-kind="error"]')`);
  await evaluate(`if(monitoringEditForm.elements.name.value!=='Camera modifiee'||monitoringEditReference.events||monitoringEditReference.refreshes)throw Error('Failure lost the draft or published a mutation');monitoringEditReference.mode='success';monitoringEditForm.requestSubmit();monitoringEditForm.requestSubmit();`);
  await waitUntil(`!document.getElementById('shared-monitoring-device-editor-form')`);
  await evaluate(`if(monitoringEditReference.writes!==2||monitoringEditReference.refreshes!==1||monitoringEditReference.events!==1)throw Error('Duplicate save or missed shared refresh');const saved=getMonitoringDeviceRepository().get('camera','camera-demo');if(saved.name!=='Camera modifiee'||saved.description!=='Description modifiee'||saved.ip!=='192.0.2.10:25000'||saved.version_token!=='v2')throw Error('Shared repository did not retain saved device');const toast=document.querySelector('.shared-notification[data-kind="success"]');if(toast.hidden||toast.dataset.kind!=='success'||!toast.textContent.includes('mis à jour'))throw Error('Missing success notification');if(appModal.dataset.presentation!=='workspace')throw Error('Monitoring context lost');`);
  await capture('saved');
  return {realMonitoringAdapter:true,sharedControllerRepositoryAndWorkflow:true,apiErrorPreservesDraft:true,singleSaveAfterRetry:true,mutationEventAndRefresh:true,successNotification:true,editorClosedOnSuccess:true};
 }
 const key = async name=>{await send('Input.dispatchKeyEvent',{type:'keyDown',key:name,code:name,windowsVirtualKeyCode:name==='Escape'?27:9});await send('Input.dispatchKeyEvent',{type:'keyUp',key:name,code:name,windowsVirtualKeyCode:name==='Escape'?27:9});};
 if(scenario==='form-states') {
  await evaluate(`(async()=>{
   const ui=window.NMPSharedUi;const source=document.querySelector('#app-modal [name="name"]');source.focus();
   const first=ui.shell.createChildModal({title:'Premier enfant',bodyMarkup:ui.createFieldMarkup({key:'one',label:'Premier',value:'Exemple'})});
   await Promise.resolve();window.referenceFirst=first;window.referenceSource=source;
   window.referenceSecond=ui.shell.createChildModal({title:'Second enfant',bodyMarkup:ui.createFieldMarkup({key:'two',label:'Second',value:'Exemple'})});
  })()`);
  await key('Escape');
  await waitUntil(`document.querySelectorAll('[data-shared-child-modal]').length===1&&referenceFirst.panel.contains(document.activeElement)`);
  await key('Escape');
  await waitUntil(`!document.querySelector('[data-shared-child-modal]')&&document.activeElement===referenceSource&&!appModalPanel.inert`);
  await evaluate(`window.referenceConfirmation=window.NMPSharedUi.dialogs.showConfirm({title:'Confirmer',message:'Exemple'});void 0;`);
  await key('Escape');
  if(await evaluate('referenceConfirmation')!==false)throw Error('Confirmation cancellation lost');
  await evaluate(`const probe=document.createElement('form');probe.innerHTML=window.NMPSharedUi.createFieldMarkup({key:'role',label:'Rôle',inputType:'select',options:['reader'],value:'reader',readOnly:true})+window.NMPSharedUi.createFieldMarkup({key:'enabled',label:'Actif',inputType:'checkbox',value:false,readOnly:true});const values=new FormData(probe);if(values.get('role')!=='reader'||values.get('enabled')!=='false')throw Error('Readonly form values lost');closeModal();if(document.body.style.overflow!==referenceBodyOverflow)throw Error('Dialog scroll lock leaked');`);
  return {nestedEscapeClosesOnlyTop:true,parentFocusRestored:true,confirmationKeyboard:true,readonlyFormDataPreserved:true,bodyScrollRestored:true};
 }
 if(scenario!=='device-form'&&scenario!=='admin-form') return null;
 const device=scenario==='device-form';
 if(device) {
  await evaluate(`(()=>{const form=document.querySelector('[data-shared-device-editor]');if(form.querySelector('[name="ssh_user"],[name="device_login"],[name="device_password"]'))throw Error('Legacy credential fields must be absent');if(!form.querySelector('[data-device-access-credentials]').textContent.includes('demo'))throw Error('The access TreeView must retain the SSH login');})()`);
  await evaluate(`document.querySelector('[data-device-access-credentials] [data-tree-action="edit"]').click()`);
  await waitUntil(`!!document.querySelector('[data-shared-child-modal] form')`);
  await evaluate(`document.querySelector('[data-shared-child-modal] form').requestSubmit()`);
  await waitUntil(`document.querySelector('[data-shared-child-modal] [data-feedback-kind="error"]')&&!document.querySelector('[data-shared-child-modal] [aria-busy="true"]')`);
  await capture('access-error');
  await evaluate(`if(document.querySelector('[data-shared-child-modal] input[name="login"]').value!=='demo')throw Error('Credential draft lost');formReference.mode='pending';const f=document.querySelector('[data-shared-child-modal] form');f.requestSubmit();f.requestSubmit();`);
  await waitUntil(`formReference.accessWrites===2&&!!formReference.resolve`);
  await key('Escape');
  if(!await evaluate(`!!document.querySelector('[data-shared-child-modal] [aria-busy="true"]')`))throw Error('Pending action dismissed');
  if(await evaluate('closeModal()')!==false)throw Error('Parent closed while its child was saving');
  await evaluate(`formReference.resolve();`);
  await waitUntil(`!document.querySelector('[data-shared-child-modal]')&&!appModalPanel.inert&&appModalPanel.contains(document.activeElement)`);
  await evaluate(`formReference.mode='reject';formReference.resolve=null;document.querySelector('[data-shared-device-editor]').requestSubmit()`);
 } else await evaluate(`referenceAdminModal.body.querySelector('form').requestSubmit()`);
 const selector=device?'[data-shared-device-editor]':'[data-shared-child-modal] form';
 await waitUntil(`!!document.querySelector('${selector} [data-feedback-kind="error"]')`);
 await capture('form-error');
 await evaluate(`formReference.mode='pending';formReference.resolve=null;const form=document.querySelector('${selector}');form.requestSubmit();form.requestSubmit();`);
 await waitUntil(`formReference.writes===2&&!!formReference.resolve`);
 await capture('form-loading');
 if(device && await evaluate(`closeModal()`)!==false)throw Error('Busy editor closed');
 await evaluate(`formReference.resolve()`);
 await waitUntil(device?`appModal.hidden`:`!document.querySelector('[data-shared-child-modal]')`);
 if(!await evaluate(`formReference.saved>=1&&formReference.writes===2`))throw Error('Submission was lost or duplicated');
 if(!device&&!await evaluate(`!appModalPanel.inert&&appModalPanel.contains(document.activeElement)`))throw Error('User inventory context not restored');
 return {inlineFailure:true,draftPreserved:true,duplicateSubmissionPrevented:true,successClosesForm:true,...(device?{accessInlineFailure:true,accessBusyEscapeBlocked:true,accessContextRestored:true}:{userInventoryContextRestored:true} )};
};
