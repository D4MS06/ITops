/* Role editing and navigation run against in-memory API fixtures only. */
exports.seed=`
state.adminInlineMode=true;
window.roleEntityDocument={entities:[{code:'mairie',label:'Mairie',modules:[{module_code:'service_demo',filters:{}}]},{code:'ecole',label:'Ecole',modules:[{module_code:'service_demo',filters:{}}]}]};
window.roleEntityRole={code:'school',label:'Personnel scolaire',module_codes:['service_demo'],module_permissions:{service_demo:['read','update']},navigation_entity_codes:['ecole'],version_token:'v1'};
window.roleModuleSnapshot=JSON.stringify(state.moduleAccess);
window.roleEntityApi=requestJson;window.roleEntityLoader=loadAdministrationData;
requestJson=async(path,options)=>{
 if(path==='/admin/navigation/entities')return roleEntityDocument;
 if(path==='/navigation/entities')return {entities:roleEntityDocument.entities.filter(entity=>roleEntityRole.navigation_entity_codes===null||roleEntityRole.navigation_entity_codes.includes(entity.code)),assigned_module_codes:['service_demo']};
 if(path==='/admin/roles/school'&&options?.method==='PUT'){roleEntityRole={...JSON.parse(options.body),version_token:'v'+(Number(roleEntityRole.version_token.slice(1))+1)};return roleEntityRole;}
 return roleEntityApi(path,options);
};
loadAdministrationData=async()=>{state.adminData.modules=state.moduleAccess;state.adminData.roles=[roleEntityRole];state.adminData.roleNavigationEntities=roleEntityDocument.entities;};
await loadAdministrationData();await loadNavigationEntities();renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();
openModal('Role - edition',roleFormMarkup(roleEntityRole));
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,send,width,capture})=>{
 if(scenario!=='role-entities')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 await evaluate(`if(document.querySelector('.shared-page-sidebar [data-navigation-group="mairie"]')||!document.querySelector('.shared-page-sidebar [data-navigation-group="ecole"]')||document.querySelector('.shared-page-sidebar [data-navigation-id="service_demo"]'))throw Error('Role-specific group visibility is incorrect');const form=document.getElementById('modal-role-form');if(!form.querySelector('[name="role_navigation_entity"][value="ecole"]').checked||form.querySelector('[name="role_navigation_entity"][value="mairie"]').checked)throw Error('Saved role selection not reflected in shared form');form.querySelector('[name="role_navigation_mode"]').scrollIntoView({block:'start'});`);
 await capture('school-selected');
 await evaluate(`const form=document.getElementById('modal-role-form');form.querySelector('[name="role_navigation_entity"][value="ecole"]').checked=false;form.querySelector('[name="role_navigation_entity"][value="mairie"]').checked=true;form.requestSubmit();`);
 await waitUntil(`!document.getElementById('modal-role-form')&&roleEntityRole.navigation_entity_codes?.[0]==='mairie'`);
 await evaluate(`if(roleEntityRole.module_permissions.service_demo.join(',')!=='read,update'||JSON.stringify(state.moduleAccess)!==roleModuleSnapshot)throw Error('Navigation selection changed module grants');if(!document.querySelector('.shared-page-sidebar [data-navigation-group="mairie"]')||document.querySelector('.shared-page-sidebar [data-navigation-group="ecole"]'))throw Error('Navigation did not refresh after role save');openModal('Role - edition',roleFormMarkup(roleEntityRole));const form=document.getElementById('modal-role-form');form.elements.role_navigation_mode.value='all';form.elements.role_navigation_mode.dispatchEvent(new Event('change',{bubbles:true}));if([...form.querySelectorAll('[name="role_navigation_entity"]')].some(control=>!control.disabled))throw Error('All-entity mode left independent controls enabled');form.requestSubmit();`);
 await waitUntil(`!document.getElementById('modal-role-form')&&roleEntityRole.navigation_entity_codes===null`);
 await evaluate(`if(innerWidth<=960)document.querySelector('.shared-page-menu-toggle').click();document.querySelector('summary[data-navigation-group="mairie"]').click();`);
 await waitUntil(`document.querySelector('details[data-navigation-group="mairie"]').open`);
 await evaluate(`document.querySelector('summary[data-navigation-group="ecole"]').click();`);
 await waitUntil(`document.querySelector('details[data-navigation-group="ecole"]').open&&!document.querySelector('details[data-navigation-group="mairie"]').open`);
 await capture('accordion');
 await evaluate(`if(innerWidth<=960&&document.querySelector('.shared-page-menu-toggle').getAttribute('aria-expanded')!=='true')document.querySelector('.shared-page-menu-toggle').click();const summary=document.querySelector('summary[data-navigation-group="mairie"]');if(!summary.textContent.includes('(1)'))throw Error('Entity count is missing');summary.focus();`);
 await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
 await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
 await waitUntil(`document.querySelector('details[data-navigation-group="mairie"]').open&&!document.querySelector('details[data-navigation-group="ecole"]').open`);
 await evaluate(`if(document.querySelector('[data-overview-entity="mairie"]').getAttribute('aria-pressed')!=='true'||cardsGrid.hidden)throw Error('Keyboard entity disclosure did not open its filtered dashboard');`);
 await evaluate(`portalPageShell.closeNavigation();openModal('Role - edition',roleFormMarkup(roleEntityRole));const form=document.getElementById('modal-role-form');form.elements.role_navigation_mode.value='selected';form.elements.role_navigation_mode.dispatchEvent(new Event('change',{bubbles:true}));form.querySelectorAll('[name="role_navigation_entity"]').forEach(control=>control.checked=false);form.requestSubmit();`);
 await waitUntil(`!document.getElementById('modal-role-form')&&roleEntityRole.navigation_entity_codes?.length===0`);
 await evaluate(`if(document.querySelector('.shared-page-sidebar [data-navigation-group]')||document.querySelector('.shared-page-sidebar [data-navigation-id="service_demo"]'))throw Error('Empty selection exposed hidden entity modules');if(roleEntityRole.module_permissions.service_demo.join(',')!=='read,update')throw Error('Empty navigation selection removed data rights'); `);
 await evaluate(`
   state.noCodeServiceEditor={mode:'edit', label:'Classes Mobiles'};
   state.noCodeServiceEditorContext={source:'services'};
   await openRolesModal({inline:true});
   if(state.noCodeServiceEditor || state.noCodeServiceEditorContext) throw Error('Stale editor retained');
   openModal('Role - edition',roleFormMarkup(roleEntityRole));
   const form=document.getElementById('modal-role-form');
   const level=form.elements.role_module_profile_network_equipment;
   level.value='administrator';
   level.dispatchEvent(new Event('change',{bubbles:true}));
   const checks=[...form.querySelectorAll('input[name="role_permission_network_equipment"]')];
   if(!checks.some(c=>c.value==='ssh_connect')||checks.some(c=>!c.checked))throw Error('Incomplete inventory rights');
   form.requestSubmit();
 `);
 await waitUntil(`!document.getElementById('modal-role-form') && roleEntityRole.module_permissions.network_equipment?.includes('ssh_deploy_keys')`);
 await evaluate(`
   openModal('Role - edition',roleFormMarkup(roleEntityRole));
   const form=document.getElementById('modal-role-form');
   if(form.elements.role_module_profile_network_equipment.value!=='administrator')throw Error('Full profile not restored');
   const ssh=form.querySelector('input[value="ssh_connect"]');
   ssh.click();
   if(form.elements.role_module_profile_network_equipment.value!=='custom')throw Error('Manual exception lost');
   form.elements.role_template.value='administrator';
   form.elements.role_template.dispatchEvent(new Event('change',{bubbles:true}));
   if(!ssh.checked||form.elements.role_module_profile_monitoring.value!=='none')throw Error('Global template scope changed');
   form.requestSubmit();
 `);
 await waitUntil(`!document.getElementById('modal-role-form') && roleEntityRole.module_permissions.service_demo?.includes('delete')`);
 await evaluate(`
   await closeModalWithContextBack();
   if(!appModal.hidden)throw Error('Roles workspace still open');
   const editor=state.noCodeServiceEditor={mode:'edit',label:'Classes Mobiles'};
   openModal('Classes Mobiles','<form data-shared-surface="workspace" id="modal-service-form"></form>',{inlineHost:'portal'});
   const cancel=leaveNoCodeServiceEditor();
   document.querySelector('[data-itops-confirm-cancel]').click();
   if(await cancel || state.noCodeServiceEditor!==editor)throw Error('Cancelled navigation lost editor');
   const accept=leaveNoCodeServiceEditor();
   document.querySelector('[data-itops-confirm-ok]').click();
   if(!await accept || state.noCodeServiceEditor)throw Error('Confirmed navigation kept editor');
   closeModal({workspace:true});
   requestJson=roleEntityApi;loadAdministrationData=roleEntityLoader;
 `);
 return {fullProfile:true,rolesClose:true,roleFormSelection:true,roleSaveRefreshesNavigation:true,independentDataPermissions:true,allAndEmptyModes:true,hiddenModulesStayOutOfOtherModules:true,accordionSingleGroup:true,accessibleCounts:true,keyboardDisclosure:true};
};
