/* Isolated visual fixtures: serves repository assets on loopback, never the real API. */
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const os = require('node:os');
const { spawn, execFileSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');
const ctmAvailable=fs.existsSync(path.join(root,'Inter/interventions/public/index.html'));
const stage = process.argv[2] || 'before';
const scenarioFilter = process.argv[3];
const finalStage = ['phase5', 'sheets', 'phase6', 'ux', 'icons', 'layout'].includes(stage);
const baselineRevision = process.env.ITOPS_REFERENCE_REV || 'fb355a2a43d80db9594dae4f04b1c9fe6b2b41dd';
if (!['before', 'after', 'phase2', 'phase3', 'phase4', 'phase5', 'sheets', 'phase6', 'ux', 'icons', 'layout', 'mail', 'mail-config', 'entities', 'role-entities', 'interface', 'native-tiles', 'tile-titles', 'interface-polish', 'loading', 'tree-ergonomics', 'consolidation', 'forms'].includes(stage)) throw Error('Unknown reference stage');
const output = process.env.ITOPS_REFERENCE_OUTPUT_DIR || path.join(root, 'docs/interface-reference', stage);
fs.mkdirSync(output, { recursive: true });
const capturedFiles=new Set();
const writeCapture=(filename,data)=>{fs.writeFileSync(filename,data);capturedFiles.add(path.basename(filename));};
const startedAt=new Date().toISOString();
const writeMetadata=(status,details={})=>fs.writeFileSync(path.join(output,'metadata.json'),JSON.stringify({stage,baselineRevision,startedAt,status,fixtureServer:'loopback, GET only, no production session',captures:[...capturedFiles],...details},null,2));
const referenceFiles = new Set(['monitoring/shared/theme_manager.py','monitoring/web/app.css','monitoring/web/shared_ui.js']);
const readReference = relative => stage==='before' && referenceFiles.has(relative)
 ? execFileSync('git',['show',`${baselineRevision}:${relative}`],{cwd:root}) : fs.readFileSync(path.join(root,relative));
const source = readReference('monitoring/shared/theme_manager.py').toString();
const palettes = JSON.parse(source.match(/THEME_PALETTES[^=]*= (\{[\s\S]*?\n\})/)[1].replace(/,\s*([}\]])/g, '$1'));
const mime = { '.html':'text/html', '.js':'text/javascript', '.css':'text/css', '.png':'image/png', '.svg':'image/svg+xml', '.woff2':'font/woff2' };
let fixturePreferences = {};
const server = http.createServer((req, res) => {
  if (req.method !== 'GET') { res.writeHead(405); return res.end('Read only fixture server'); }
  const url = new URL(req.url, 'http://localhost');
  if (finalStage&&url.pathname==='/setup/status') {res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({setup_required:true,has_setup_token:false,app_version:'demo'}));}
  if (url.pathname === '/network-equipment') url.pathname = '/web/index.html';
  if (url.pathname === '/dashboard-preferences/portal') { res.setHeader('Content-Type','application/json'); return res.end(JSON.stringify(fixturePreferences)); }
  if (!path.extname(url.pathname)) { res.setHeader('Content-Type', 'application/json'); return res.end('{}'); }
  const ctm = url.pathname.startsWith('/ctm/');
  const filename = path.resolve(root, ctm ? 'Inter/interventions/public' : 'monitoring/web', url.pathname.replace(ctm ? /^\/ctm\// : /^\/web\//, ''));
  const base = path.resolve(root, ctm ? 'Inter/interventions/public' : 'monitoring/web') + path.sep;
  if (!filename.startsWith(base) || !fs.existsSync(filename)) { res.writeHead(404); return res.end(); }
  let body = readReference(path.relative(root,filename).split(path.sep).join('/'));
  if (filename.endsWith('portal.js')) body = Buffer.from(body.toString().replace(/boot\(\)\.catch\(\(error\) => \{[\s\S]*?\}\);\s*$/, ''));
  if (!ctm && filename.endsWith(path.sep+'app.js')) body = Buffer.from(body.toString().replace(/boot\(\)\.catch\(\(error\) => \{[\s\S]*?\}\);\s*$/, ''));
  if (!finalStage&&filename.endsWith('setup.js')) body = Buffer.from(''); // Static form: no installation calls.
  if (ctm && filename.endsWith('index.html')) body = Buffer.from(body.toString().replaceAll('href="/', 'href="/ctm/').replaceAll('src="/', 'src="/ctm/'));
  if (ctm && filename.endsWith('styles.css')) body = Buffer.from(body.toString().replaceAll('url(/fonts/', 'url(/ctm/fonts/'));
  if (ctm && filename.endsWith('app.js')) body = Buffer.from(body.toString().replace(/boot\(\);\s*\}\)\(\);\s*$/, `window.referenceCTM = (scenario) => {
    if(scenario==='login'){me=null;render();return;}
    me={id:1,nom:'Camille Exemple',role:'directeur',secteurs:[],email:'demo@example.invalid'};
    setSecteurs([{id:1,nom:'Bâtiments',couleur:'#1F5FAE',actif:1}]);
    items=[{id:1,numero:'DEMO-001',photos:[],updated_by:'Camille Exemple',demandeur:'Alex Exemple',objet:'Éclairage salle de réunion',titre:'Éclairage salle de réunion',lieu:'Bâtiment de démonstration',description:'Vérifier le luminaire.',secteur:1,statut:'a_faire',etape:'validee',priorite:'normale',updated_at:'2026-11-30T09:00:00Z',created_at:'2026-11-30T08:00:00Z'}];
    ui={...UI0,page:'home'};render();
    if(scenario==='inventory'){ui.sector=1;render();}
    if(scenario==='form')openPanel('Action de démonstration',h('div',{class:'drawer-b'},field('Objet','demo_objet',inp({value:'Éclairage salle de réunion'})),h('button',{class:'btn primary',text:'Enregistrer'})));
  };})();`));
  res.setHeader('Content-Type', mime[path.extname(filename)] || 'application/octet-stream'); res.end(body);
});

const service = { code:'demo', label:'Matériel de démonstration', is_active:true, fields:[
  {field_key:'nom',label:'Désignation',field_kind:'text',show_in_list:true},
  {field_key:'site',label:'Site',field_kind:'text',show_in_list:true}
] };
const rows = [{id:1,label:'Poste de démonstration',values:{nom:'Poste de démonstration',site:'Bâtiment A'}},{id:2,label:'Écran de démonstration',values:{nom:'Écran de démonstration',site:'Bâtiment B'}}];
const fixtureModules = [
 {code:'monitoring',label:'Monitoring',granted:true,is_active:true,route_path:'/monitoring'},
 {code:'network_equipment',label:'Équipements réseau',granted:true,is_active:true,route_path:'/network-equipment'},
 {code:'service_demo',label:'Matériel',granted:true,is_active:true,route_path:'#service=demo',permissions:['read','create','update','delete','import','export']},
 {code:'denied',label:'Module non autorisé',granted:false,is_active:true,route_path:'#service=denied'},
 {code:'inactive',label:'Module désactivé',granted:true,is_active:false,route_path:'#service=inactive'},
];
const portalSeed = `state.sessionSubject='demo'; state.sessionLabel='Camille Exemple'; state.moduleAccessLoaded=true;
state.moduleAccess=${JSON.stringify(fixtureModules)};
state.adminData.services=[${JSON.stringify(service)}]; state.adminDataLoaded.services=true;
showPortal(); renderModuleCards(state.moduleAccess);renderSessionProfile();`;
const controls = `const u=window.NMPSharedUi; openModal('Contrôles partagés', '<form class="modal-form"><div class="modal-grid">'+
u.createFieldMarkup({key:'name',label:'Désignation',value:'Poste de démonstration'})+
u.createFieldMarkup({key:'site',label:'Site',inputType:'select',value:'a',options:[{value:'a',label:'Bâtiment A'}]})+
u.createFieldMarkup({key:'notes',label:'Description',value:'Exemple sans données réelles',multiline:true,wide:true})+
'</div><p class="error-text" role="alert">Exemple de validation : renseignez le numéro de série.</p>'+u.createModalActionsMarkup({buttons:[{preset:'cancel'},{preset:'save'}]})+'</form>');`;
const scenarios = {
 login: '',
 portal: portalSeed,
 inventory: portalSeed + `state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(${JSON.stringify(service)},null,{recordsPage:{items:${JSON.stringify(rows)},total:2,limit:50,offset:0},relations:[]});renderNoCodeServiceRecordsModal({inline:true});`,
 controls: portalSeed + controls,
 child: portalSeed + controls + `window.referenceChild=window.NMPSharedUi.shell.createChildModal({title:'Action compacte',bodyMarkup:window.NMPSharedUi.createFieldMarkup({key:'child_name',label:'Libellé',value:'Exemple'})});`,
 network: `state.moduleAccess=${JSON.stringify(fixtureModules)};showDashboard();state.deviceTypes=[{code:'computer',label:'Ordinateurs',sort_order:1}];state.inventory=[{id:1,device_type:'computer',name:'Poste de démonstration',ip:'192.0.2.10',description:'Données fictives',notify:true,custom_data:{}}];state.currentSection='inventory';renderSection();renderInventoryList();if(!inventoryBody.getBoundingClientRect().height)throw Error('Network inventory not visible');`,
 editor: portalSeed + `openModal('Équipement de démonstration',window.NMPSharedDeviceEditor.markup({name:'Poste de démonstration',ip:'192.0.2.10',device_type:'computer',description:'Données fictives'}, {fields:[]},{}));`,
 monitoring: portalSeed + `openModal('Monitoring','<div id="reference-monitoring"></div>'); window.referenceMonitoring=window.NMPMonitoringModule.create({root:document.getElementById('reference-monitoring'), requestJson:async()=>({summary:{running_any:false},types:[{type_code:'computer',label:'Ordinateurs',total:1,online:1,offline:0}],devices:{computer:[{id:1,name:'Poste de démonstration',ip:'192.0.2.10',status:'online',description:'Données fictives'}]}})}); await window.referenceMonitoring.mount();`,
 empty: portalSeed + `state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(${JSON.stringify(service)},null,{recordsPage:{items:[],total:0,limit:50,offset:0},relations:[]});renderNoCodeServiceRecordsModal({inline:true});`,
 setup: ''
};
scenarios['scan-layout'] = portalSeed + require('./interface_network_scan_reference.cjs').seed;
scenarios['environment-banner'] = scenarios.inventory + `
const ui=NMPSharedUi,root=document.documentElement;
const theme=root.dataset.uiTheme;
const config={ui_theme:theme,environment_label:'Serveur de développement — recette'};
ui.applyThemeConfig(config);
ui.applyThemeConfig(config);
if(document.querySelectorAll('#runtime-environment-banner').length!==1)throw Error('Environment banner must be unique');
const banner=document.getElementById('runtime-environment-banner');
if(banner.textContent!==config.environment_label||banner.getBoundingClientRect().top!==0)throw Error('Environment label must be visible at the top');
const sidebar=document.querySelector('.shared-page-sidebar');
if(sidebar&&sidebar.getBoundingClientRect().top<banner.getBoundingClientRect().bottom)throw Error('Environment banner overlaps the sidebar');
openModal('Fiche de recette',ui.formControls.createFieldMarkup({key:'name',label:'Nom',value:'Exemple'}));
if(document.querySelector('.app-modal-panel').getBoundingClientRect().top<banner.getBoundingClientRect().bottom)throw Error('Environment banner overlaps a form');
ui.applyThemeConfig({...config,environment_label:'<img onerror=alert(1)>'});
if(banner.querySelector('img')||banner.textContent!=='<img onerror=alert(1)>')throw Error('Environment label must remain plain text');
ui.applyThemeConfig({ui_theme:theme});
if(document.getElementById('runtime-environment-banner')||root.hasAttribute('data-runtime-environment'))throw Error('Production configuration must remove the environment banner');
ui.applyThemeConfig(config);
`;
scenarios['scan-child-layout'] = portalSeed + 'window.referenceScanChild=true;' + require('./interface_network_scan_reference.cjs').seed;
scenarios['template-sender'] = portalSeed + `
const template={code:'monitoring-custom',label:'Alerte switch',module_code:'monitoring',task_type:'monitoring:status_change',
 subject_template:'Alerte',body_template:'Etat du switch',sender_address:'monitoring@example.org',cc:'supervision@example.org',is_active:true};
openNotificationTemplateEditor(template);
const form=document.getElementById('modal-notification-template-form'),sender=form.elements.sender_address;
if(sender.type!=='email'||sender.required||sender.value!=='monitoring@example.org')throw Error('Template editor must expose an optional sender address');
sender.value='switches@example.org';
if(form.elements.cc.required||form.elements.cc.value!=='supervision@example.org')throw Error('Template copies must be optional and preserve the saved addresses');
form.elements.cc.value='supervision@example.org;support@example.org';
let saved;
const original=requestJson;
requestJson=async(path,options={})=>{
 if(path==='/notifications/templates/monitoring-custom'&&options.method==='PUT'){saved=JSON.parse(options.body);return saved;}
 if(path==='/notifications/templates')return [saved || template];
 return original(path,options);
};
await submitNotificationTemplate(form,{managed:true});
if(saved?.sender_address!=='switches@example.org')throw Error('Template sender must be included in the existing save flow');
if(saved?.cc!=='supervision@example.org;support@example.org')throw Error('Template copies must be included in the existing save flow');
openNotificationTemplateEditor(saved);
`;
scenarios['mail-cc-settings'] = portalSeed + `
const settings={smtp_host:'smtp.example.org',provider_recipient:'provider@example.org',provider_cc:'suivi@example.org'};
openModal('Paramètres des mails',buildNotificationSettingsMarkup(settings));
let form=document.getElementById('modal-notification-form');
if(form.elements.provider_cc.required||form.elements.provider_cc.value!=='suivi@example.org')throw Error('Provider copies must be optional and loaded from settings');
form.elements.provider_cc.value='suivi@example.org;support@example.org';
const saved=buildNotificationPatchFromForm(form);
if(saved.provider_cc!=='suivi@example.org;support@example.org')throw Error('Settings submission lost the provider copies');
openProviderRequestForm('create',null,{pushBack:false});
form=document.getElementById('provider-request-form');form.elements.target_value.value='new@example.org';
const original=requestJson;
requestJson=async(path,options)=>path==='/provider-requests/preview'
 ? {recipient:settings.provider_recipient,cc:saved.provider_cc,subject:'Demande de création',body:'Bonjour'} : original(path,options);
await previewProviderRequest(form);
if(!document.getElementById('provider-request-preview').textContent.includes(saved.provider_cc))throw Error('Request preview must display the resolved copies before sending');
openModal('Paramètres des mails',buildNotificationSettingsMarkup({...settings,...saved}));
if(document.querySelector('[name="provider_cc"]').value!==saved.provider_cc)throw Error('Reopening settings lost provider copies');
`;
scenarios['monitoring-settings'] = portalSeed + `
openModal('Monitoring','<div id="settings-monitoring"></div>');
let action='';
const module=window.NMPMonitoringModule.create({root:document.getElementById('settings-monitoring'),onAction:value=>{action=value;},
 requestJson:async()=>({types:[],devices:{}})});
await module.mount();
const button=document.querySelector('[data-monitoring-native-action="engine"]');
if(!button?.querySelector('svg[data-icon="settings"]')||button.querySelector('.ui-action-btn-label')||button.getAttribute('aria-label')!=='Paramètres du monitoring')throw Error('Monitoring settings must use the accessible shared gear');
button.click();await new Promise(requestAnimationFrame);
if(action!=='engine')throw Error('Shared gear must preserve the monitoring settings action');
`;
scenarios['indicator-values'] = portalSeed + `
const fields=[{field_key:'status',label:'Statut',field_kind:'list',quick_filter:true,options:'ready,waiting',option_labels:{ready:'Fonctionnel',waiting:'En attente'}},
 {field_key:'site',label:'Site',field_kind:'list',quick_filter:true,options:'school,hall',option_labels:{school:'Ecole',hall:'Mairie'}},
 {field_key:'description',label:'Description',field_kind:'text',quick_filter:true}];
openModal('Indicateurs de la tuile','<form id="indicator-values-form">'+window.NMPSharedUi.dashboard.createIndicatorEditorMarkup(fields,[{field:'status',value:'ready',label:'Fonctionnels'},{field:'site',value:'school',label:'Ecole'}])+'</form>');
const form=document.getElementById('indicator-values-form'),control=name=>form.elements.namedItem(name);
if(control('dashboard_indicator_0_value').tagName!=='SELECT'||control('dashboard_indicator_0_value').selectedOptions[0].textContent!=='Fonctionnel')throw Error('Indicator must offer selected list values and labels');
control('dashboard_indicator_0_field').value='site';control('dashboard_indicator_0_field').dispatchEvent(new Event('change',{bubbles:true}));
if(control('dashboard_indicator_0_value').value!==''||control('dashboard_indicator_0_value').options[1].value!=='school'||control('dashboard_indicator_1_value').value!=='school')throw Error('Changing filter must reset only its own choices');
control('dashboard_indicator_0_value').value='hall';
if(window.NMPSharedUi.dashboard.readIndicators(form)[0].value!=='hall')throw Error('Indicator must persist the stable source value');
control('dashboard_indicator_0_field').value='description';control('dashboard_indicator_0_field').dispatchEvent(new Event('change',{bubbles:true}));
if(control('dashboard_indicator_0_value').tagName!=='INPUT')throw Error('Free filters must keep text entry');
control('dashboard_indicator_0_field').value='';control('dashboard_indicator_0_field').dispatchEvent(new Event('change',{bubbles:true}));
if(!control('dashboard_indicator_0_value').disabled||window.NMPSharedUi.dashboard.readIndicators(form).length!==1)throw Error('Unused indicator must disable its value');
control('dashboard_indicator_0_field').value='status';control('dashboard_indicator_0_field').dispatchEvent(new Event('change',{bubbles:true}));
control('dashboard_indicator_0_value').value='ready';
`;
scenarios['system-inventory'] = portalSeed + `
const agents={...${JSON.stringify(service)},code:'utilisateurs',label:'Agents',is_system:true};
const access={code:'directory_agents',label:'Agents',granted:true,is_active:true,route_path:'#directory=agents',permissions:['read','create','import','export']};
state.moduleAccess.push(access);state.portalModules.push(access);state.adminData.services.push(agents);
state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(agents,null,{recordsPage:{items:[],total:0,limit:50,offset:0},relations:[]});
renderNoCodeServiceRecordsModal({inline:true});
const toolbar=document.querySelector('.shared-inventory-actions');
if(toolbar?.firstElementChild?.dataset.action!=='service:record:add'||!toolbar.firstElementChild.classList.contains('primary-btn'))throw Error('System creation must inherit primary action presentation');
toolbar.querySelector('[data-action="service:records:transfer"]').click();
await new Promise(requestAnimationFrame);
if(!document.querySelector('#top-menu-panel [data-action="service:records:import"]')||!document.querySelector('#top-menu-panel [data-action="service:records:export"]'))throw Error('System transfer menu must expose permitted import and export');
const originalImport=window.NMPSharedImport;let exportChoices=0;
window.NMPSharedImport={...originalImport,selectExportMode:async()=>{exportChoices++;return null;}};
document.querySelector('#top-menu-panel [data-action="service:records:export"]').click();
await new Promise(requestAnimationFrame);
window.NMPSharedImport=originalImport;
if(exportChoices!==1)throw Error('System export must use the existing export workflow without an active module header');
`;
scenarios['color-picker'] = portalSeed + `
const legacy=document.createElement('form');
legacy.innerHTML='<label class="field"><span>Couleur historique</span><input name="legacy_color" type="color" value="#123456"></label>';
const legacyInput=legacy.querySelector('input');
window.NMPSharedUi.formControls.enhanceFormControls(legacy);
if(legacy.querySelector('input')!==legacyInput||!legacyInput.classList.contains('shared-color-native')||legacyInput.tabIndex!==-1||legacyInput.getAttribute('aria-hidden')!=='true')throw Error('Legacy color enhancement must retain the native control and hide its duplicate preview');
window.NMPSharedUi.formControls.setReadOnly(legacy,true);
if([...legacy.querySelectorAll('button')].some(button=>!button.disabled))throw Error('Readonly must disable every color action');
window.NMPSharedUi.formControls.setReadOnly(legacy,false);
if([...legacy.querySelectorAll('button')].some(button=>button.disabled))throw Error('Restoring an editable color must restore its actions');
openModal('Choisir une couleur', '<form class="modal-form">'+window.NMPSharedUi.formControls.createIconPickerMarkup({value:'settings',color:'#4f46e5',colorName:'service_color'})+'</form>');
const picker=document.querySelector('[data-shared-color-picker]');
const preview=picker.querySelector('[data-color-preview]'),palette=picker.querySelector('[popover]'),input=picker.querySelector('input[type="color"]');
if(palette.matches(':popover-open'))throw Error('Palette must start closed');
preview.click();
if(!palette.matches(':popover-open'))throw Error('Preview must open the palette');
let changes=0;input.addEventListener('change',()=>changes++);
palette.querySelector('[data-color-preset="#2563eb"]').click();
if(input.value!=='#2563eb'||changes!==1||palette.matches(':popover-open')||preview.style.getPropertyValue('--swatch-color')!=='#2563eb')throw Error('Preset must update the original field and preview, emit change and close');
let custom=0;input.showPicker=()=>custom++;
preview.click();palette.querySelector('[data-color-custom]').click();
if(custom!==1||palette.matches(':popover-open'))throw Error('Custom link must close palette and open native picker');
preview.click();await new Promise(requestAnimationFrame);
if(!palette.matches(':popover-open')||!picker.contains(palette)||!palette.getBoundingClientRect().height)throw Error('Palette must remain visible and attached to its field after positioning');
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
await Promise.resolve();
if(palette.matches(':popover-open')||document.getElementById('app-modal').hidden)throw Error('Escape must close only the palette');
preview.click();await new Promise(requestAnimationFrame);
`;
scenarios['mail-toolbar'] = portalSeed + `
const emails={...${JSON.stringify(service)},code:'emails',label:'Emails',is_system:true};
const access={code:'service_emails',label:'Emails',granted:true,is_active:true,route_path:'#service=emails',permissions:['read','create','import','export']};
state.moduleAccess.push(access);state.portalModules.push(access);state.adminData.services.push(emails);
state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(emails,null,{recordsPage:{items:[],total:0,limit:50,offset:0},relations:[]});
renderNoCodeServiceRecordsModal({inline:true});
const toolbar=document.querySelector('.shared-inventory-actions');
if(toolbar.firstElementChild.dataset.action!=='service:record:add'||toolbar.lastElementChild.dataset.action!=='provider:request:create')throw Error('Mail creation must come first and provider request last');
`;
if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))) {
 scenarios.inventory=portalSeed+`setActiveModuleMenuContext({kind:'service',code:'service_demo',serviceCode:'demo',label:'Matériel'});`+scenarios.inventory.slice(portalSeed.length);
 scenarios.empty=portalSeed+`setActiveModuleMenuContext({kind:'service',code:'service_demo',serviceCode:'demo',label:'Matériel'});`+scenarios.empty.slice(portalSeed.length);
 scenarios['portal-sidebar-left']=portalSeed;
 scenarios['portal-sidebar-right']=portalSeed;
 scenarios['portal-buttons']=portalSeed;
 scenarios.embedded=scenarios.network;
}

const migrationReference=require('./interface_migration_reference.cjs');
const entityReference=require('./interface_entity_reference.cjs');
const roleEntityReference=require('./interface_role_entity_reference.cjs');
const dashboardReference=require('./interface_dashboard_reference.cjs');
const nativeTileReference=require('./interface_native_tile_reference.cjs');
const tileTitleReference=require('./interface_tile_title_reference.cjs');
const polishReference=require('./interface_polish_reference.cjs');
const loadingReference=require('./interface_loading_reference.cjs');
const consolidationReference=require('./interface_consolidation_reference.cjs');
if(stage==='consolidation')scenarios.consolidation=portalSeed+consolidationReference.seed;
const treeErgonomicsReference=require('./interface_tree_ergonomics_reference.cjs');
if(stage==='tree-ergonomics')scenarios['tree-ergonomics']=portalSeed+treeErgonomicsReference.seed;
if(stage==='loading')scenarios.loading=loadingReference.seed;
if(stage==='interface-polish')scenarios['interface-polish']=portalSeed+entityReference.seed+polishReference.seed;
if(stage==='tile-titles')scenarios['tile-titles']=portalSeed+entityReference.seed+tileTitleReference.seed;
if(stage==='native-tiles')scenarios['native-tiles']=portalSeed+entityReference.seed+nativeTileReference.seed;
if(stage==='interface')scenarios.interface=portalSeed+entityReference.seed+dashboardReference.seed;
if(stage==='role-entities')scenarios['role-entities']=portalSeed+roleEntityReference.seed;
if(stage==='entities')scenarios.entities=portalSeed+entityReference.seed;
const recordMailReference=require('./interface_record_mail_reference.cjs');
if(stage==='mail-config')scenarios['module-mail']=portalSeed+migrationReference.record+recordMailReference.seed;
if(stage==='mail')scenarios['mail-visibility']=portalSeed+migrationReference.record+`
window.mailPermission=hasNoCodeServicePermission;window.mailReader=false;
hasNoCodeServicePermission=(code,permission)=>['demandes_de_devis','personnel_scolaire'].includes(code)?!mailReader||permission==='read':mailPermission(code,permission);
window.assertMailButton=expected=>{renderNoCodeRecordEditor();if(!!appModalBody.querySelector('[data-action="service:record:mail-preview"]')!==expected)throw Error('Incorrect record mail visibility for '+state.noCodeServiceRecordContext.service.code);};
state.noCodeServiceRecordContext.service.code='demandes_de_devis';state.noCodeServiceRecordContext.service.tile_config={record_mail:{enabled:true}};assertMailButton(true);
mailReader=true;assertMailButton(false);mailReader=false;
state.noCodeRecordEditor.mode='create';assertMailButton(false);state.noCodeRecordEditor.mode='edit';
state.noCodeServiceRecordContext.service.code='personnel_scolaire';state.noCodeServiceRecordContext.service.tile_config={record_mail:{enabled:false}};assertMailButton(false);
state.noCodeServiceRecordContext.service.code='demo';assertMailButton(false);
hasNoCodeServicePermission=mailPermission;
`;
const sheetReference=require('./interface_sheet_reference.cjs');
const acceptanceReference=require('./interface_acceptance_reference.cjs');
const uxReference=require('./interface_ux_reference.cjs');
const iconReference=require('./interface_icon_reference.cjs');
const layoutReference=require('./interface_layout_reference.cjs');
if(stage==='layout'||stage==='forms')scenarios['adaptive-sheet']=portalSeed+layoutReference.sheet;
if((stage==='icons'||stage==='layout'))scenarios.icons=portalSeed+iconReference.overview;
const formReference=require('./interface_form_reference.cjs');
if(finalStage)scenarios['monitoring-device-edit']=portalSeed+formReference.monitoringDevice;
const formLayoutReference=require('./interface_form_layout_reference.cjs');
if(stage==='forms')scenarios['form-layout']=portalSeed+formLayoutReference.seed;
if(stage==='forms')scenarios['database-maintenance']=portalSeed+`
state.sessionRoleCode='admin';
state.portalModules=state.moduleAccess;
NMPSharedDownload.downloadBinary=async options=>{
 if(!JSON.parse(options.body).maintenance)throw Error("Missing backup plan");
 return {filename:'archive.itops-backup',size:7};
};
NMPSharedApi.requestJson=async(path,options)=>{
 if(path.startsWith('/admin/database/maintenance/records?'))return window.manualUpdated?[]:[{id:'one',label:'Journal de test',record_version:'a'.repeat(64),value:''}];
 if(path==='/admin/custom-services/demo/records/one'){
  if(options?.method==='PUT')window.manualUpdated=JSON.parse(options.body).values.site==='Centre';
  return {id:'one',service_code:'demo',label:'Journal de test',values:{nom:'Journal de test',site:window.manualUpdated?'Centre':''},children:[],version_token:'v1'};
 }
 if(path.startsWith('/admin/custom-services/demo/'))return [];
 if(path.endsWith('/maintenance/preview'))return {version:'v',count:22};
 if(path.endsWith('/maintenance/apply')){
   const body=JSON.parse(options.body);
   if(body.version!=='v'||body.backup_sha256.length!==64)throw Error('Missing file proof');
   window.maintenanceApplied=true;
   return {updated:22};
 }
 if(path!=='/admin/database/maintenance/audit' ||options.method!=='POST')throw Error('Incorrect audit request');
 return {completed_at:'2026-12-16T12:00:00Z',modules:13,stats:{records:1200,links:1778,external_links:1020,invalid_records:0},
  tables:[{name:'custom_service_records',data:123456,indexes:65536}],
  findings:[{records:{module:'demo',kind:'missing',field:'site'},action:{kind:'legacy_gps'},area:'Cartographie',scope:'Panneaux municipaux',level:'info',count:22,title:'Champ obligatoire vide · Site (site)',advice:'Vérifier la source <script> avant tout nettoyage.'}]};
};
menuConfiguration.click();
const maintenanceEntries=topMenuPanel.querySelectorAll('[data-action="menu:database:maintenance"]');
if(maintenanceEntries.length!==1 || maintenanceEntries[0].disabled)throw Error('Missing maintenance entry');
const database=maintenanceEntries[0].closest('.context-menu-submenu');
if(!database?.querySelector('[data-action="menu:database:backup"]'))throw Error('Maintenance outside database submenu');
database.querySelector('.context-menu-summary').click();
`;
if(stage==='forms')scenarios['module-settings']=portalSeed+formLayoutReference.settingsSeed;
const rowFormattingReference=require('./interface_row_formatting_reference.cjs');
if(stage==='forms')scenarios['row-formatting']=portalSeed+rowFormattingReference.seed;
const moduleViewsReference=require('./interface_module_views_reference.cjs');
if(stage==='forms'){
 scenarios['module-internal-import']=portalSeed+moduleViewsReference.importSeed;
 scenarios['module-views-settings']=portalSeed+moduleViewsReference.editorSeed;
 scenarios['module-views-audits']=portalSeed+moduleViewsReference.readerSeed;
 scenarios['module-views-records']=portalSeed+moduleViewsReference.recordsSeed;
}
if(stage==='phase3'||stage==='forms'||(stage==='phase4'||finalStage)){scenarios['device-form']=portalSeed+formReference.device;scenarios['admin-form']=portalSeed+formReference.admin;scenarios['form-states']=portalSeed+formReference.states;}

const treeReference=require('./interface_tree_reference.cjs');
const inventorySurfaceScenario=scenarios.inventory;
if((stage==='phase4'||finalStage)) {
 scenarios.network += treeReference.network;
 scenarios.inventory += treeReference.inventory;
}

if((stage==='ux'||(stage==='icons'||stage==='layout'))) {
 scenarios['ux-overview']=portalSeed+uxReference.overview;
 scenarios['ux-records']=inventorySurfaceScenario+uxReference.records;
}
if(finalStage) {
 if(['sheets','phase6','ux','icons','layout'].includes(stage)) {
  scenarios['sheet-context']=inventorySurfaceScenario+sheetReference.context;
  scenarios['database-import']=portalSeed+`openDatabaseImportModal();`;
  scenarios['profile-menu']=portalSeed+sheetReference.profile;
  scenarios['sidebar-submenu']=portalSeed+sheetReference.submenu;
 }
 if(['phase6','ux','icons','layout'].includes(stage)) {
  scenarios['acceptance-menu']=portalSeed+acceptanceReference.menu;
  scenarios['acceptance-date']=portalSeed+controls+acceptanceReference.date;
  scenarios['acceptance-volume']=portalSeed+acceptanceReference.volume;
  scenarios['acceptance-preferences']=portalSeed;
  scenarios['acceptance-downloads']=scenarios.network;
 }
 scenarios.consumers=portalSeed;
 scenarios['runtime-consumers']=scenarios.network;
 scenarios['role-permissions']=portalSeed+migrationReference.role;
 scenarios['conditional-record']=portalSeed+migrationReference.record;
 scenarios['monitoring-consumer']=portalSeed+migrationReference.monitoring;
 scenarios['help-relations']='';
 scenarios['document-consumers']=portalSeed+migrationReference.documents;
}

async function main() {
 writeMetadata('running');
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const origin=`http://127.0.0.1:${server.address().port}`;
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'itops-reference-'));
 const chrome=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--disable-gpu','--no-first-run',`--user-data-dir=${profile}`,'--remote-debugging-port=0','about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
 const endpoint=await new Promise((resolve,reject)=>{let log='';chrome.stderr.on('data',d=>{log+=d;const m=log.match(/DevTools listening on (ws:\/\/[^\s]+)/);if(m)resolve(m[1]);});chrome.on('error',reject);setTimeout(()=>reject(Error('Chrome did not start')),15000).unref();});
 const ws=new WebSocket(endpoint); await new Promise(r=>ws.addEventListener('open',r,{once:true}));
 let seq=0;const pending=new Map();let sessionId;let runtimeErrors=[];
 ws.addEventListener('message',e=>{const v=JSON.parse(e.data);if(v.method==='Runtime.exceptionThrown'&&v.sessionId===sessionId)runtimeErrors.push(v.params.exceptionDetails.exception?.description || v.params.exceptionDetails.text);if(v.id){const p=pending.get(v.id);if(p){pending.delete(v.id);v.error?p.reject(Error(v.error.message)):p.resolve(v.result);}}});
 const send=(method,params={},session=sessionId)=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params,...(session?{sessionId:session}:{})}));});
 const evaluate=async(expression)=>{const r=await send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text+': '+r.exceptionDetails.exception?.description);return r.result.value;};
 const report=[];
 const waitUntil=async(expression)=>{for(let i=0;i<100;i++){if(await evaluate(expression))return;await new Promise(r=>setTimeout(r,25));}throw Error('Browser condition not met: '+expression);};
 try {
  const {targetId}=await send('Target.createTarget',{url:'about:blank'},null);
  sessionId=(await send('Target.attachToTarget',{targetId,flatten:true},null)).sessionId;
  await send('Page.enable'); await send('Runtime.enable');
  for(const family of (ctmAvailable?['itops','ctm']:['itops'])) for(const scenario of (family==='itops'?Object.keys(scenarios):['login','portal','inventory','form'])) {
   if(scenarioFilter && (family!=='itops'||scenario!==scenarioFilter))continue;
   for(const theme of (family==='ctm'?['light']:['light','dark'])) for(const width of (stage==='forms'&&scenario!=='adaptive-sheet'?[390,768,1024,1440,1920]:scenario==='login'?[390,768,1440]:[390,1440])) {
    runtimeErrors=[];
    fixturePreferences = scenario==='portal-sidebar-left'?{layout_mode:'sidebar-left'}:scenario==='portal-sidebar-right'?{layout_mode:'sidebar-right'}:scenario==='portal-buttons'?{layout_mode:'sidebar-left',sidebar_display_mode:'buttons'}:{};
    await send('Emulation.setDeviceMetricsOverride',{width,height:1000,deviceScaleFactor:1,mobile:false});
    const url=origin+(family==='ctm'?'/ctm/index.html':scenario==='help-relations'?'/web/relation-parameters-help.html':scenario==='setup'?'/web/setup.html':['network','runtime-consumers','acceptance-downloads'].includes(scenario)?'/network-equipment':scenario==='embedded'?'/network-equipment?embed=portal':'/web/portal.html');
    await send('Page.navigate',{url});
    for(let attempt=0;attempt<100;attempt++){if(await evaluate(`document.readyState==='complete' && ${family==='ctm'?'typeof window.referenceCTM === "function"':scenario==='help-relations'?'true':'!!window.NMPSharedUi'}`))break; await new Promise(r=>setTimeout(r,50));}
    if(family==='ctm')await evaluate(`window.referenceCTM(${JSON.stringify(scenario==='portal'?'overview':scenario)});document.querySelectorAll('img[src="/mark.svg"]').forEach(i=>i.src='/ctm/mark.svg')`);
    else { if(scenario==='help-relations')await evaluate('window.NMPSharedHelpReady'); await evaluate(`(async()=>{window.NMPSharedUi.applyThemeConfig(${JSON.stringify({ui_theme:theme,theme_palettes:palettes})}); ${scenarios[scenario]}})()`); }
    if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'&&scenario.startsWith('portal')) await evaluate('ensurePortalDashboardEditor().refresh()');
    await evaluate('document.fonts.ready');
    await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
    await evaluate(`document.getAnimations().forEach(a=>{if(Number.isFinite(a.effect.getComputedTiming().endTime))a.finish();else a.pause();})`);
    const metrics=await evaluate(`({width:innerWidth,scroll:document.documentElement.scrollWidth,theme:document.documentElement.dataset.uiTheme,fields:document.querySelectorAll('input,select,textarea').length,rows:document.querySelectorAll('tbody tr').length,font:getComputedStyle(document.body).fontFamily, cssRules:[...document.styleSheets].reduce((n,s)=>n+s.cssRules.length,0)})`);
    if(metrics.scroll>metrics.width)metrics.overflowDetails=await evaluate(`Array.from(document.querySelectorAll('body *')).filter(node=>node.getBoundingClientRect().right>innerWidth+1 && node.getBoundingClientRect().width>0).slice(0,12).map(node=>{const style=getComputedStyle(node);return {tag:node.tagName,id:node.id,className:node.className,width:style.width,minWidth:style.minWidth,overflow:style.overflowX,columns:style.gridTemplateColumns};})`);
    const name=`${family}-${scenario}-${theme}-${width}`;
    writeCapture(path.join(output,name+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})).data,'base64'));
    report.push({name,...metrics});
    if(family==='itops'&&scenario==='controls'&&width===1440){
     await send('Emulation.setDeviceMetricsOverride',{width:720,height:500,deviceScaleFactor:2,mobile:false});
     writeCapture(path.join(output,`itops-controls-${theme}-zoom200.png`),Buffer.from((await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false})).data,'base64'));
    }
    if(stage!=='before'&&family==='itops'&&scenario==='controls'&&width===1440){
     const checks=await evaluate(`(()=>{
      const ui=window.NMPSharedUi,root=document.documentElement;
      ui.applyThemeConfig({ui_theme:'light',theme_colors:{accent_primary:'#663399'}});
      if(getComputedStyle(root).getPropertyValue('--accent').trim()!=='#663399')throw Error('Custom accent lost');
      ui.applyThemeConfig({ui_theme:'dark'});
      if(root.style.getPropertyValue('--accent'))throw Error('Previous override leaked');
      if(getComputedStyle(root).getPropertyValue('--bg').trim()!=='#081A30')throw Error('Dark CSS fallback missing');
      ui.applyThemeConfig(${JSON.stringify({ui_theme:theme,theme_palettes:palettes})});
      return {overridePreserved:true,overrideCleared:true,darkFallback:true,interLoaded:document.fonts.check('14px Inter')};
     })()`);
     report[report.length-1].checks=checks;
     const interactionChecks=await evaluate(`(()=>{
      const ui=window.NMPSharedUi;
      ui.applyThemeConfig({ui_theme:'light',theme_palettes:{light:{accent_primary:'#663399'},dark:{accent_primary:'#445566'}}});
      ui.theme.setLocalUiTheme('dark');
      if(document.documentElement.style.getPropertyValue('--accent')!=='#445566')throw Error('Preference lost configured palette');
      ui.applyThemeConfig(${JSON.stringify({ui_theme:theme,theme_palettes:palettes})});
      const input=document.querySelector('[name="name"]'),button=document.querySelector('#app-modal .primary-btn');
      input.focus();button.disabled=true;
      if(getComputedStyle(button).cursor!=='not-allowed')throw Error('Disabled action missing');button.disabled=false;
      const luminance=color=>{const rgb=color.match(/[\\d.]+/g).slice(0,3).map(Number).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb.reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);};
      const contrast=(a,b)=>{const values=[luminance(a),luminance(b)].sort((a,b)=>a-b);return (values[1]+.05)/(values[0]+.05);};
      const b=getComputedStyle(button),i=getComputedStyle(input),error=document.querySelector('#app-modal .error-text');
      const ratios={primary:contrast(b.color,b.backgroundColor),input:contrast(i.color,i.backgroundColor),error:contrast(getComputedStyle(error).color,getComputedStyle(document.querySelector('#app-modal .app-modal-panel')).backgroundColor)};
      if(Object.values(ratios).some(v=>v<4.5))throw Error('Insufficient default contrast '+JSON.stringify(ratios));
      return {configuredPreferencePreserved:true,disabledAction:true,contrast:ratios};
     })()`);
     await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
     await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
     if(!await evaluate(`document.activeElement.name==='site'`))throw Error('Keyboard traversal lost');
     Object.assign(report[report.length-1].checks,interactionChecks,{keyboardTraversal:true});
    }
    if(stage!=='before'&&family==='itops'&&scenario==='child'){
     const childCheck=await evaluate(`(()=>{const parent=document.getElementById('app-modal');const input=document.querySelector('[name="child_name"]');if(!input||parent.hidden)throw Error('Missing modal context');input.focus();return true;})()`);
     await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
     await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
     report[report.length-1].childClosesWithoutParent=await evaluate(`!document.querySelector('[data-shared-child-modal]')&&!document.getElementById('app-modal').hidden`);
     if(!childCheck||!report[report.length-1].childClosesWithoutParent)throw Error('Child modal lost its parent');
    }
    if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'&&scenario==='portal') {
     const navigationChecks=await evaluate(`(()=>{
      const shell=ensurePortalPageShell(),node=cardsGrid.firstElementChild;
      if(document.querySelectorAll('.shared-page-shell').length!==1)throw Error('Duplicate page shell');
      const ids=[...document.querySelectorAll('.shared-page-navigation [data-navigation-id]')].map(n=>n.dataset.navigationId);
      if(ids.join(',')!=='home,monitoring,network_equipment,service_demo')throw Error('Incorrect module grants: '+ids);
      updatePortalPageShell();updatePortalPageShell();
      if(node!==cardsGrid.firstElementChild)throw Error('Navigation rebuilt workspace');
      if(shell!==ensurePortalPageShell())throw Error('Shell mounted twice');
      return {grants:true,stableWorkspace:true,singleMount:true};
     })()`);
     report[report.length-1].navigationChecks=navigationChecks;
     if(width===390) {
      await evaluate(`document.querySelector('.shared-page-menu-toggle').click();if(!document.querySelector('.shared-page-content').inert)throw Error('Drawer background not inert');if(!document.activeElement.classList.contains('shared-page-menu-close'))throw Error('Drawer initial focus lost');`);
      writeCapture(path.join(output,`itops-navigation-drawer-${theme}.png`),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'));
      await send('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
      await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
      await evaluate(`if(document.querySelector('.shared-page-content').inert||!document.activeElement.classList.contains('shared-page-menu-toggle'))throw Error('Drawer did not restore focus');`);
      Object.assign(navigationChecks,{mobileDrawer:true,escapeFocus:true});
      await evaluate(`document.querySelector('.shared-page-more').click();menuHelp.click();const about=topMenuPanel.querySelector('[data-action="menu:about"]');if(!about)throw Error('Missing shared help action');about.click();if(document.querySelector('.is-navigation-open')||document.querySelector('.shared-page-content').inert)throw Error('Menu dialog blocked by drawer');`);
      Object.assign(navigationChecks,{menuDialogReleasesWorkspace:true});
      await evaluate(`closeModal();document.querySelector('.shared-page-menu-toggle').focus();window.referenceShell=ensurePortalPageShell();`);
      await send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
      await waitUntil(`!document.querySelector('.shared-page-sidebar').inert&&ensurePortalPageShell()===referenceShell&&document.activeElement.matches('[data-navigation-id]')`);
      await send('Emulation.setDeviceMetricsOverride',{width:390,height:1000,deviceScaleFactor:1,mobile:false});
      await waitUntil(`document.querySelector('.shared-page-sidebar').inert&&document.activeElement.classList.contains('shared-page-menu-toggle')`);
      Object.assign(navigationChecks,{resizePreservesControllerAndFocus:true});
     } else {
      await evaluate(`profileMenuButton.click();const r=profileMenuPanel.getBoundingClientRect();if(profileMenuPanel.hidden||r.bottom>innerHeight||r.right>innerWidth)throw Error('Profile menu outside viewport '+JSON.stringify({rect:r.toJSON(),hidden:profileMenuPanel.hidden,top:profileMenuPanel.style.top,left:profileMenuPanel.style.left}));`);
      writeCapture(path.join(output,`itops-navigation-profile-${theme}.png`),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'));
      await evaluate('closeProfileMenu()');
      await evaluate(`(async()=>{const nav=ensurePortalPageShell().navigation;if(await nav.navigate('denied'))throw Error('Forbidden module opened');await nav.navigate('monitoring');if(location.hash!=='#module=monitoring')throw Error('Module URL lost');window.referenceModule=nativeMonitoringModule;await nav.navigate('monitoring');if(referenceModule!==nativeMonitoringModule)throw Error('Repeated click remounted module');history.back();})()`);
      await waitUntil(`!activeModuleMenuContext()&&!nativeMonitoringModule&&!location.hash`);
      await evaluate('history.forward()');
      await waitUntil(`activeModuleMenuContext()?.code==='monitoring'&&location.hash==='#module=monitoring'`);
      await evaluate(`window.referenceConfirm=confirmAbortNoCodeServiceEditor;window.cancelledNavigation=false;window.referenceActiveModule=nativeMonitoringModule;confirmAbortNoCodeServiceEditor=async()=>{cancelledNavigation=true;return false;};state.noCodeServiceEditor={label:'Brouillon fictif'};history.back();`);
      await waitUntil(`cancelledNavigation&&location.hash==='#module=monitoring'&&nativeMonitoringModule===referenceActiveModule`);
      await evaluate(`confirmAbortNoCodeServiceEditor=referenceConfirm;state.noCodeServiceEditor=null;history.back();`);
      await waitUntil(`!activeModuleMenuContext()&&!location.hash`);
      await evaluate('history.forward()');
      await waitUntil(`activeModuleMenuContext()?.code==='monitoring'&&location.hash==='#module=monitoring'`);
      await evaluate(`consumeModuleHashNavigation()`);
      if(!await evaluate(`activeModuleMenuContext()?.code==='monitoring'`))throw Error('Direct module link lost');
      Object.assign(navigationChecks,{profileWithinViewport:true,historyBackForward:true,cancelledHistoryPreservesContext:true,directLink:true,noRepeatedMount:true});
      await evaluate(`(async()=>{const nav=ensurePortalPageShell().navigation;await nav.navigate('network_equipment');if(!getEmbeddedPortalModuleFrame('network-equipment'))throw Error('Full embedded module missing');await nav.navigate('home');if(embeddedPortalFrameLoaders.size||nativeMonitoringModule)throw Error('Previous module not released');})()`);
      Object.assign(navigationChecks,{embeddedFrameReleased:true});
      await evaluate(`(async()=>{
       const root=document.createElement('main'),menu=document.createElement('div'),action=document.createElement('button');
       root.append(menu,action);document.body.append(root);
       let calls=0,release;
       const options={root,menuBar:menu,profileButton:action,navigation:{onBeforeNavigate:entry=>entry.id!=='blocked',onSelect:async()=>{calls++;await new Promise(r=>release=r);}}};
       const shell=window.NMPSharedUi.shell.createPageShell(options);
       if(shell!==window.NMPSharedUi.shell.createPageShell(options))throw Error('Mount not idempotent');
       shell.update({entries:[{id:'one',label:'One'},{id:'two',label:'Two'},{id:'blocked',label:'Blocked'}],activeId:'one'});
       if(await shell.navigation.navigate('blocked'))throw Error('Navigation guard ignored');
       const pending=shell.navigation.navigate('two');await Promise.resolve();
       if(await shell.navigation.navigate('two'))throw Error('Concurrent navigation accepted');
       release();await pending;if(calls!==1)throw Error('Duplicate action');
       shell.destroy();shell.destroy();
       if(root.parentElement!==document.body||menu.parentElement!==root||action.parentElement!==root)throw Error('Original DOM not restored');
       if(await shell.navigation.navigate('one'))throw Error('Destroyed controller still responds');
       root.remove();
      })()`);
      Object.assign(navigationChecks,{lifecycleCleanup:true,asyncNavigationSerialized:true,cancellationGuard:true});
     }
    }
    if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'&&scenario==='inventory') {
     await evaluate(`const beforeNode=document.getElementById('service-records-body');const beforeTree=state.noCodeServiceRecordContext._recordsTreeView;const beforeSearch=document.getElementById('service-records-search');beforeSearch.value='Poste';beforeTree.selectedRowKeys.add('1');updatePortalPageShell();if(document.getElementById('service-records-body')!==beforeNode||beforeTree!==state.noCodeServiceRecordContext._recordsTreeView||beforeSearch.value!=='Poste'||!beforeTree.selectedRowKeys.has('1'))throw Error('Navigation reset inventory');`);
     report[report.length-1].inventoryContextPreserved=true;
    }
    if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'&&scenario.startsWith('portal-')) {
     const layout=await evaluate(`portalPanel.dataset.dashboardLayout`);
     if(layout!=='grid')throw Error('Home overview must use the full content width');
     report[report.length-1].layoutPreference=layout;
    }
    if((stage==='phase2'||stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'&&scenario==='embedded') {
     if(await evaluate(`!!document.querySelector('.shared-page-shell')`))throw Error('Embedded module has a duplicate shell');
     report[report.length-1].embeddedShellSuppressed=true;
    }
    if((stage==='phase3'||(stage==='phase4'||finalStage))&&family==='itops'){
     const checks=await formReference.check({scenario,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].formChecks=checks;
    }
    if((stage==='phase4'||finalStage)&&family==='itops') {
     const checks=await treeReference.check({scenario,width,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].treeChecks=checks;
    }
    if(['sheets','phase6','ux','icons','layout'].includes(stage)&&family==='itops') {
     const checks=await sheetReference.check({scenario,width,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].sheetChecks=checks;
    }
    if((stage==='phase6'||(stage==='ux'||(stage==='icons'||stage==='layout')))&&family==='itops') {
     const checks=await acceptanceReference.check({scenario,width,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].acceptanceChecks=checks;
    }
    if((stage==='ux'||(stage==='icons'||stage==='layout'))&&family==='itops') {
     const checks=await uxReference.check({scenario,width,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].uxChecks=checks;
    }
    if((stage==='icons'||stage==='layout')&&family==='itops') {
     const checks=await iconReference.check({scenario,evaluate,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].iconChecks=checks;
    }
    if((stage==='layout'||stage==='forms')&&family==='itops') {
     const checks=await layoutReference.check({scenario,width,evaluate,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].layoutChecks=checks;
    }
    if(stage==='mail-config'&&family==='itops') {
     const checks=await recordMailReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].recordMailChecks=checks;
    }
    if(stage==='entities'&&family==='itops') {
     const checks=await entityReference.check({scenario,evaluate,waitUntil,send,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].entityChecks=checks;
    }
    if(stage==='interface-polish'&&family==='itops') {
     const checks=await polishReference.check({scenario,evaluate,waitUntil,send,width,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].polishChecks=checks;
    }
    if(stage==='loading'&&family==='itops') {
     const checks=await loadingReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].loadingChecks=checks;
    }
    if(stage==='consolidation'&&family==='itops') {
     const checks=await consolidationReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].consolidationChecks=checks;
    }
    if(stage==='tree-ergonomics'&&family==='itops') {
     const checks=await treeErgonomicsReference.check({scenario,evaluate,waitUntil,send,width,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].treeErgonomicsChecks=checks;
    }
    if(stage==='tile-titles'&&family==='itops') {
     const checks=await tileTitleReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].titleChecks=checks;
    }
    if(stage==='native-tiles'&&family==='itops') {
     const checks=await nativeTileReference.check({scenario,evaluate,waitUntil,send,width,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].nativeTileChecks=checks;
    }
    if(stage==='interface'&&family==='itops') {
     const checks=await dashboardReference.check({scenario,evaluate,waitUntil,send,width,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].interfaceChecks=checks;
    }
    if(stage==='role-entities'&&family==='itops') {
     const checks=await roleEntityReference.check({scenario,evaluate,waitUntil,send,width,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].roleEntityChecks=checks;
    }
    if(stage==='forms'&&family==='itops') {
     if(scenario==='database-maintenance'){
       await waitUntil(`!topMenuPanel.hidden && !!topMenuPanel.querySelector('.context-menu-submenu [data-action="menu:database:maintenance"]')?.getClientRects().length`);
       await writeCapture(path.join(output,name+'-menu.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'));
       await evaluate(`topMenuPanel.querySelector('.context-menu-submenu [data-action="menu:database:maintenance"]').click()`);
       await waitUntil(`!!document.querySelector('[data-maintenance="run"]')`);
       await evaluate(`document.querySelector('[data-maintenance="run"]').click()`);
       await waitUntil(`!!document.querySelector('#maintenance-issues-body [data-tree-action="detail"]')`);
       await writeCapture(path.join(output,name+'-report.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'));
       await evaluate(`(()=>{
         if(!document.querySelector('#maintenance-sizes-body').textContent.includes('custom_service_records'))throw Error('Missing volume');
         document.querySelector('#maintenance-issues-body [data-tree-action="detail"]').click();
         const detail=document.querySelector('.app-modal-child');
         if(!detail?.textContent.includes('Vérifier la source <script>'))throw Error('Missing escaped recommendation');
       })()`);
       await waitUntil(`!!document.querySelector('#maintenance-records-body [data-tree-action="record"]')`);
       await evaluate(`(()=>{
         document.querySelector('#maintenance-records-body [data-tree-action="delete"]').click();
       })()`);
       await waitUntil(`!!document.querySelector('[name="repeat"]')`);
       await evaluate(`(()=>{
         const form=document.querySelector('[name="repeat"]').form;
         if(!form.textContent.includes('Journal de test')||!form.textContent.includes('définitivement')||window.maintenanceApplied)throw Error('Missing deletion safeguard');
         state.portalModules.find(row=>row.code==='service_demo').permissions=['read'];
         form.querySelector('[data-action="modal:close"]').click();
       })()`);
       await waitUntil(`!!document.querySelector('#maintenance-records-body [data-tree-action="record"]')`);
       await evaluate(`document.querySelector('#maintenance-records-body [data-tree-action="record"]').click()`);
       await waitUntil(`document.querySelector('.linked-record-view [data-maintenance-reminder]')?.textContent.includes('Champ obligatoire vide')`);
       await evaluate(`(()=>{
         const view=document.querySelector('.linked-record-view');
         if(!view.textContent.includes('Site · À vérifier')||view.querySelector('[data-action="service:record:focus-maintenance-field"]'))throw Error('Incorrect read-only reminder');
         state.portalModules.find(row=>row.code==='service_demo').permissions=['read','update','delete'];
         void closeModalWithContextBack();
       })()`);
       await waitUntil(`!!document.querySelector('#maintenance-records-body [data-tree-action="record"]')`);
       await evaluate(`(()=>{
         const search=document.querySelector('#maintenance-records-search');
         search.value='Journal';search.dispatchEvent(new Event('input',{bubbles:true}));
         document.querySelector('#maintenance-records-body [data-tree-action="record"]').click();
       })()`);
       await waitUntil(`!!document.querySelector('#modal-service-record-form')`);
       await evaluate(`(()=>{
         const form=document.querySelector('#modal-service-record-form');
         const message=form.querySelector('[data-maintenance-reminder]');
         if(!message?.textContent.includes('Champ obligatoire vide')||!message.textContent.includes('Vérifier la source <script>')||message.querySelector('script'))throw Error('Missing or unsafe audit reminder');
         if(!form.textContent.includes('Site · À vérifier'))throw Error('Missing field marker');
         form.querySelector('[data-action="service:record:focus-maintenance-field"]').click();
       })()`);
       await waitUntil(`document.activeElement?.name==='record_field_site'`);
       await writeCapture(path.join(output,name+'-reminder.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'));
       await evaluate(`void closeModalWithContextBack()`);
       await waitUntil(`document.querySelector('#maintenance-records-search')?.value==='Journal' && !!document.querySelector('#maintenance-records-body [data-tree-action="record"]')`);
       await evaluate(`document.querySelector('#maintenance-records-body [data-tree-action="record"]').click()`);
       await waitUntil(`!!document.querySelector('#modal-service-record-form')`);
       await evaluate(`(()=>{
          const form=document.querySelector('#modal-service-record-form');
          form.elements.record_field_site.value='Centre';
          form.requestSubmit();
       })()`);
       await waitUntil(`window.manualUpdated && document.querySelector('#maintenance-records-search')?.value==='Journal' && document.querySelector('.app-modal-child')?.textContent.includes('Aucune fiche ne correspond')`);
       await evaluate(`document.querySelector('[data-maintenance="prepare"]').click()`);
       await waitUntil(`!!document.querySelector('[name="repeat"]')`);
       await evaluate(`(()=>{
         const form=document.querySelector('[name="repeat"]').form;
         form.elements.password.value=form.elements.repeat.value="test-fixture-only";
         form.requestSubmit();
       })()`);
       await waitUntil(`!!document.querySelector('[name="archive"]')`);
       await evaluate(`(()=>{
         const form=document.querySelector('[name="archive"]').form;
         if(window.maintenanceApplied)throw Error('Applied without proof');
         const dt=new DataTransfer();
         dt.items.add(new File(['fixture'],'archive.itops-backup'));
         form.elements.archive.files=dt.files;
         form.elements.confirm.checked=true;
         form.requestSubmit();
       })()`);
       await waitUntil(`window.maintenanceApplied && !document.querySelector('.app-modal-child') && !!document.querySelector('[data-maintenance="run"]:enabled')`);
       await evaluate(`NMPSharedApi.requestJson=async()=>{throw Object.assign(Error('Not Found'),{status:404})};document.querySelector('[data-maintenance="run"]').click()`);
       await waitUntil(`document.querySelector('[data-maintenance-root] [data-feedback]')?.textContent.includes('redémarrez-le') && !!document.querySelector('[data-maintenance="run"]:enabled')`);
     }
     await moduleViewsReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(scenario==='row-formatting')report[report.length-1].rowFormattingChecks=await rowFormattingReference.check({evaluate,send,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     const checks=await formLayoutReference.check({scenario,evaluate,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].formLayoutChecks=checks;
    }
    if(finalStage&&family==='itops') {
     const checks=await migrationReference.check({scenario,width,evaluate,send,waitUntil,capture:async(label)=>writeCapture(path.join(output,name+'-'+label+'.png'),Buffer.from((await send('Page.captureScreenshot',{format:'png'})).data,'base64'))});
     if(checks)report[report.length-1].migrationChecks=checks;
    }
    report[report.length-1].runtimeErrors=[...runtimeErrors];
    if(runtimeErrors.length)throw Error('Unhandled browser errors in '+name+': '+runtimeErrors.join('\n'));
   }
  }
  fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2));
  const overflows=report.filter(r=>r.scroll>r.width).map(r=>r.name);
  console.log(JSON.stringify({stage,captures:capturedFiles.size,views:report.length,overflows},null,2));
  if(stage!=='before'&&overflows.length)throw Error('Document overflow');
  writeMetadata('passed',{zoom:'720 CSS pixels at scale 2 for a 1440 pixel image; layout equivalent to 200 percent',scenarios:[...new Set(report.map(row=>row.name.replace(/^itops-|^ctm-/,'').replace(/-(?:light|dark)-\d+$/,'')))]});
 } finally {await send('Browser.close',{},null).catch(()=>{});ws.close();server.close();}
}
main().catch(e=>{writeMetadata('failed',{error:e.message});console.error(e);server.close();process.exitCode=1;});
