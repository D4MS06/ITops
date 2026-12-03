/* Module configuration and existing template editor, with in-memory API responses. */
exports.seed=`
{
window.mailPermission=hasNoCodeServicePermission;
hasNoCodeServicePermission=(code,permission)=>code==='demo'?true:mailPermission(code,permission);
const service=state.noCodeServiceRecordContext.service;
service.tile_config={...service.tile_config,record_mail:{enabled:true,template_code:'demo-letter'}};
renderNoCodeRecordEditor();
if(!appModalBody.querySelector('[data-action="service:record:mail-preview"]'))throw Error('Configured non-quote module cannot use shared engine');
service.tile_config.record_mail.enabled=false;renderNoCodeRecordEditor();
if(appModalBody.querySelector('[data-action="service:record:mail-preview"]'))throw Error('Disabled module exposes compose action');
service.tile_config.record_mail.enabled=true;
window.originalGlobalAdmin=hasGlobalAdminRole;hasGlobalAdminRole=()=>true;
window.mailTemplates=[{code:'demo-letter',label:'Courrier du module',module_code:'demo',task_type:'record:preview',is_active:true,subject_template:'Sujet initial',body_template:'Message initial'},
{code:'foreign-letter',label:'Courrier etranger',module_code:'other',task_type:'record:preview',is_active:true}];
window.savedMailTemplate=null;window.mailTemplateSaves=0;window.mailRequest=requestJson;
requestJson=async(path,options)=>{
 if(path==='/notifications/templates'&&options?.method==='POST'){savedMailTemplate=JSON.parse(options.body);mailTemplates.push(savedMailTemplate);mailTemplateSaves++;return savedMailTemplate;}
 if(String(path).startsWith('/notifications/templates/')&&options?.method==='PUT'){savedMailTemplate=JSON.parse(options.body);mailTemplates=mailTemplates.map(row=>row.code===savedMailTemplate.code?savedMailTemplate:row);mailTemplateSaves++;return savedMailTemplate;}
 if(path==='/notifications/templates')return mailTemplates;
 if(path==='/notifications/templates/context/demo')return [{key:'record.fields.nom',label:'Nom'}];
 if(String(path).endsWith('/records/1/mail'))return {templates:mailTemplates.filter(row=>row.module_code==='demo'),draft:null,config:state.noCodeServiceEditor.tile_config.record_mail};
 return mailRequest(path,options);
};
state.noCodeServiceEditor=createNoCodeServiceEditor(service);state.noCodeServiceEditor.notificationTemplates=mailTemplates;state.noCodeServiceEditor.wizardStep=4;
openModal('Parametres du module',buildNoCodeServiceEditorMarkup(),{inlineHost:'portal'});
}
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,capture})=>{
 if(scenario!=='module-mail')return null;
 const evaluate = source => runtimeEvaluate(`(()=>{${source}})()`);
 await evaluate(`const form=document.getElementById('modal-service-form');if(form.querySelector('[name="service_record_mail_template"] option[value="foreign-letter"]'))throw Error('Foreign template leaked into module selector');form.querySelector('[name="service_record_mail_enabled"]').checked=false;syncNoCodeServiceEditorFromForm();state.noCodeServiceEditor.wizardStep=2;renderNoCodeServiceEditorShell();state.noCodeServiceEditor.wizardStep=4;renderNoCodeServiceEditorShell();if(document.querySelector('[name="service_record_mail_enabled"]').checked)throw Error('Changing wizard step lost disabled flag');const label=state.noCodeServiceEditor.label;window.mailModuleLabel=label;document.querySelector('[name="service_record_mail_enabled"]').checked=true;document.querySelector('[data-action="service:mail-template:create"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] #modal-notification-template-form')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');if(!form.elements.module_code.disabled||form.elements.module_code.value!=='demo'||form.elements.task_type.value!=='record:preview')throw Error('Template is not bound to module');form.elements.code.value='new-demo-letter';form.elements.label.value='Nouveau courrier';form.elements.subject_template.value='Sujet personnalise';form.elements.body_template.value='Bonjour ';form.elements.body_template.focus();form.elements.body_template.setSelectionRange(8,8);form.querySelector('[data-template-variable="record.id"]').click();if(!form.elements.body_template.value.includes('record.id'))throw Error('Child template variable insertion broken');form.requestSubmit();`);
 await waitUntil(`!!savedMailTemplate&&!document.querySelector('[data-shared-child-modal]')`);
 await evaluate(`if(savedMailTemplate.module_code!=='demo'||savedMailTemplate.task_type!=='record:preview'||state.noCodeServiceEditor.label!==mailModuleLabel||!state.noCodeServiceEditor.tile_config.record_mail.enabled)throw Error('Template save lost module binding or parent draft');if(!document.querySelector('[name="service_record_mail_template"] option[value="new-demo-letter"]'))throw Error('Module template catalogue not refreshed');`);
 await capture('saved-template');
 await evaluate(`const select=document.querySelector('[name="service_record_mail_template"]');select.value='new-demo-letter';select.dispatchEvent(new Event('change',{bubbles:true}));document.querySelector('[data-action="service:mail-template:edit"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] form')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');if(form.elements.code.value!=='new-demo-letter'||!form.elements.code.readOnly)throw Error('Existing editor not reused for configured template');form.elements.subject_template.value='Sujet modifie depuis le module';form.requestSubmit();`);
 await waitUntil(`mailTemplateSaves===2&&!document.querySelector('[data-shared-child-modal]')`);
 await evaluate(`if(state.noCodeServiceEditor.tile_config.record_mail.template_code!=='new-demo-letter'||savedMailTemplate.subject_template!=='Sujet modifie depuis le module')throw Error('Default template or edited message not preserved');`);
 await capture('edited-template');
 await evaluate(`document.querySelector('[data-action="service:mail-template:create"]').click();`);
 await waitUntil(`!!document.querySelector('[data-shared-child-modal] form')`);
 await evaluate(`document.querySelector('[data-shared-child-modal] form [data-action="modal:close"]').click();if(appModal.hidden||!document.querySelector('#modal-service-form')||document.querySelector('[data-shared-child-modal]'))throw Error('Cancelling template editor closed parent module');`);
 await runtimeEvaluate(`openRecordMailPreview('demo','1')`);
 await evaluate(`const form=document.querySelector('[data-shared-child-modal] form');if(form.elements.model.value!=='new-demo-letter')throw Error('Compose window does not propose configured module template');document.querySelector('[data-shared-child-modal] [data-action="modal:close"]').click();`);
 await evaluate(`requestJson=mailRequest;hasGlobalAdminRole=originalGlobalAdmin;hasNoCodeServicePermission=mailPermission;`);
 return {moduleOptIn:true,noBusinessHardcoding:true,foreignTemplatesExcluded:true,wizardStatePreserved:true,sharedChildTemplateEditor:true,templateVariableInsertion:true,templateSaveAndParentPreserved:true,defaultTemplateSelection:true,existingTemplatePersonalization:true,composerUsesDefault:true};
};
