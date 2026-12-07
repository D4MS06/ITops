/* Real shared editor and module inventory, with an in-memory API only. */
exports.seed = require('./interface_form_layout_reference.cjs').settingsSeed + `
state.noCodeServiceEditor.fields.push(
 {field_key:'status',label:'Statut',field_kind:'list',options:'Actif,Arrêté,Sans couleur',show_in_list:true},
 {field_key:'entity',label:'Entité',field_kind:'list',list_source_kind:'shared',shared_list_code:'system_navigation_entities',options:'mairie,ecole',option_labels:{mairie:'Mairie',ecole:'École communale'},show_in_list:true}
);
state.noCodeServiceEditor.tile_config.row_formatting={enabled:false,field_key:'status',colors:{}};
renderNoCodeServiceEditorShell();
state.noCodeServiceEditor.wizardStep=2;renderNoCodeServiceEditorShell();startNoCodeFieldEditor('status');
document.querySelector('#service-field-formatting').open=true;
document.querySelector('[data-list-color-editor]').scrollIntoView();
`;

exports.check = async ({evaluate,send,capture}) => {
 await evaluate(`(()=>{
  const editor=document.querySelector('[data-list-color-editor]');
  const enable=editor.querySelector('input[name="service_field_row_formatting_enabled"]');
  const conditional=enable.closest('.modal-grid').querySelector('[data-shared-condition]');
  if(!conditional.hidden)throw Error('Disabled row formatting shows its settings');
  enable.click();
  if(conditional.hidden)throw Error('Enabled row formatting remains hidden');
  const first=editor.querySelector('[data-list-color-value="Actif"]');
  first.querySelector('[data-list-color-use]').click();
  const picker=first.querySelector('[data-shared-color-picker]');
  picker.querySelector('[data-color-preview]').click();
  const native=picker.querySelector('input[type="color"]');
  const nativeRect=native.getBoundingClientRect();
  if(document.elementFromPoint(nativeRect.x+nativeRect.width/2,nativeRect.y+nativeRect.height/2)!==native)throw Error('Custom colour does not receive pointer clicks');
  native.focus();
  if(document.activeElement!==native)throw Error('Custom colour cannot receive keyboard focus');
  native.value='#123456';native.dispatchEvent(new Event('input',{bubbles:true}));native.dispatchEvent(new Event('change',{bubbles:true}));
  if(picker.querySelector('[data-color-preview]').style.getPropertyValue('--swatch-color')!=='#123456')throw Error('Custom colour did not update preview');
  picker.querySelector('[data-color-preset="#22c55e"]').click();
  if(picker.querySelector('input[type="color"]').value!=='#22c55e')throw Error('Common colour picker not applied');
  document.querySelector('input[name="service_field_row_formatting_enabled"]').click();if(!saveNoCodeFieldDraft().ok)throw Error("Field save failed");startNoCodeFieldEditor("status");
  let config=state.noCodeServiceEditor.tile_config.row_formatting;
  if(config.enabled||config.colors.Actif!=='#22c55e'||Object.keys(config.colors).length!==1)throw Error('Disabling lost colours or coloured optional values');
  document.querySelector('input[name="service_field_row_formatting_enabled"]').click();if(!saveNoCodeFieldDraft().ok)throw Error("Field save failed");startNoCodeFieldEditor("status");
  state.noCodeServiceEditor.wizardStep=2;renderNoCodeServiceEditorShell();
  state.noCodeServiceEditor.wizardStep=1;renderNoCodeServiceEditorShell();
  state.noCodeServiceEditor.wizardStep=2;renderNoCodeServiceEditorShell();startNoCodeFieldEditor('status');document.querySelector('#service-field-formatting').open=true;
  const restored=document.querySelector('[data-list-color-value="Actif"]');
  if(!restored.querySelector('[data-list-color-use]').checked||restored.querySelector('input[type="color"]').value!=='#22c55e')throw Error('Wizard navigation lost the saved draft');
  restored.scrollIntoView();
 })()`);
 await capture('configured');
 await evaluate(`(()=>{
  const source=state.noCodeServiceEditor;
  window.rowColorService={...state.adminData.services[0],fields:[{field_key:'name',label:'Nom',field_kind:'text',show_in_list:true},{field_key:'status',label:'Statut',field_kind:'list',options:'Actif,Arrêté,Sans couleur',show_in_list:true}],tile_config:{row_formatting:source.tile_config.row_formatting}};
  window.rowColorRows=[{id:'color-1',values:{name:'Équipement actif',status:'Actif'}},{id:'color-2',values:{name:'Équipement sans couleur',status:'Sans couleur'}},{id:'color-3',values:{name:'Équipement inconnu',status:'Ancienne valeur'}}];
  state.noCodeServiceRecordContext=createNoCodeServiceRecordContext(rowColorService,null,{recordsPage:{items:rowColorRows,total:3,limit:50,offset:0},relations:[]});
  renderNoCodeServiceRecordsModal({inline:true});
  const rows=[...document.querySelectorAll('#service-records-body tr')];
  const colored=rows.find(row=>row.dataset.treeRowKey==='color-1');
  if(!colored||colored.style.getPropertyValue('--tree-row-color')!=='#22c55e')throw Error('Module did not pass row formatting to the shared TreeView');
  if(rows.filter(row=>row.classList.contains('shared-treeview-row-colored')).length!==1)throw Error('Unconfigured values have been coloured');
  colored.scrollIntoView();
  window.rowColorBackground=getComputedStyle(colored.cells[0]).backgroundColor;
 })()`);
 await capture('rows');
 const rect=await evaluate(`(()=>{const row=document.querySelector('[data-tree-row-key="color-1"]');const r=row.cells[0].getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',...rect});
 await evaluate(`if(getComputedStyle(document.querySelector('[data-tree-row-key="color-1"]').cells[0]).backgroundColor===rowColorBackground)throw Error('Conditional colour hides the hover state');`);
 await evaluate(`document.querySelector('[data-tree-row-key="color-1"] input[type="checkbox"]').click();`);
 await evaluate(`if(!document.querySelector('[data-tree-row-key="color-1"]').classList.contains('shared-treeview-row-selected'))throw Error('Conditional colour prevents selection');`);
 await capture('selection');
 await evaluate(`(()=>{
  const context=state.noCodeServiceRecordContext;
  context.service.tile_config.row_formatting.enabled=false;
  context._recordsTreeView.render();
  if(document.querySelector('.shared-treeview-row-colored'))throw Error('Disabled conditional formatting still applies');
  context.service.tile_config.row_formatting.enabled=true;
  context.records=rowColorRows.map(row=>row.id==='color-1'?{...row,values:{...row.values,status:'Sans couleur'}}:row);
  context._recordsTreeView.render();
  if(document.querySelector('.shared-treeview-row-colored'))throw Error('Updated list value kept stale colouring');
 })()`);
 return {commonPicker:true,optionalValues:true,draftPreserved:true,inventoryRows:true,hover:true,selection:true,refresh:true};
};
