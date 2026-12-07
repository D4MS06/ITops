const assert = require('node:assert/strict');
const test = require('node:test');
const {loadSharedUi} = require('./shared_ui_test_helpers.cjs');
function api() { const window={}; const ui=loadSharedUi(window); return {icons:window.NMPSharedIcons,ui}; }

test('module settings share an icon-only gear and retain their accessible action',()=>{
 const {ui}=api();
 const markup=ui.formControls.createSettingsActionButtonMarkup({label:'Paramètres du monitoring',
  data:{monitoring_native_action:'engine'},disabled:true});
 assert.match(markup,/class="toolbar-btn shared-settings-action"/);
 assert.match(markup,/data-icon="settings"/);
 assert.match(markup,/data-monitoring-native-action="engine"/);
 assert.match(markup,/aria-label="Paramètres du monitoring"/);
 assert.match(markup,/title="Paramètres du monitoring"/);
 assert.match(markup,/disabled/);
 assert.doesNotMatch(markup,/ui-action-btn-label/);
});

test('color fields offer standard presets while preserving custom and readonly values',()=>{
 const {ui}=api();
 const html=ui.createFieldMarkup({key:'accent',label:'Couleur',inputType:'color',value:'#4F46E5'});
 assert.equal((html.match(/data-color-preset=/g)||[]).length,20);
 assert.match(html,/data-color-preset="#4f46e5"[^>]*aria-pressed="true"/);
 assert.match(html,/type="color"[^>]*name="accent"/);
 const custom=ui.createFieldMarkup({key:'accent',inputType:'color',value:'#123456'});
 assert.match(custom,/value="#123456"/);
 assert.doesNotMatch(custom,/aria-pressed="true"/);
 const readonly=ui.createFieldMarkup({key:'accent',inputType:'color',value:'#123456',readOnly:true});
 assert.match(readonly, /<input class="shared-color-native"[^>]+ disabled/);
 assert.match(readonly, /data-color-preview[^>]+ disabled|disabled[^>]+data-color-preview/);
 assert.equal((readonly.match(/data-color-preset="[^"]+"/g)||[]).length,20);
 assert.match(html,/data-color-preview[^>]*popovertarget=/);
 assert.match(html,/data-color-palette popover="auto"/);
 assert.match(html,/<label class="shared-color-custom"[^>]*>[^<]+<input class="shared-color-native"/);
 assert.match(readonly,/type="hidden" name="accent" value="#123456"/);
});

test('color presets update the original field and emit its input and change events',()=>{
 const handlers={};
 loadSharedUi({}, {addEventListener:(name,handler)=>{(handlers[name] ||= []).push(handler);}});
 const emitted=[];
 const button={dataset:{colorPreset:'#2563eb'},setAttribute:(name,value)=>{button[name]=value;},closest:selector=>selector==='[popover]'?null:picker};
 const input={value:'#123456',closest:()=>picker,dispatchEvent:event=>emitted.push([event.type,event.bubbles])};
 const preview={style:{setProperty(){}},setAttribute(){},focus(){}};
 const picker={querySelector:selector=>selector==='[data-color-preview]'?preview:input,querySelectorAll:()=>[button]};
 const click=handlers.click.find(handler=>handler.toString().includes('[data-color-preset]'));
 click({target:{closest:()=>button}});
 assert.equal(input.value,'#2563eb');
 assert.equal(button['aria-pressed'],'true');
 assert.deepEqual(emitted,[['input',true],['change',true]]);
 input.disabled=true; input.value='#123456'; emitted.length=0;
 click({target:{closest:()=>button}});
 assert.equal(input.value,'#123456'); assert.equal(emitted.length,0);
 input.disabled=false; input.readOnly=true;
 click({target:{closest:()=>button}});
 assert.equal(input.value,'#123456'); assert.equal(emitted.length,0);
 input.readOnly=false; input.value='#abcdef';
 handlers.input.find(handler=>handler.toString().includes('syncColorPresets'))({target:Object.assign(input,{matches:()=>true})});
 assert.equal(button['aria-pressed'],'false');
});

test('readonly color fields disable their palette and restore each original state',()=>{
 const {ui}=api();
 const enabled={tagName:'BUTTON',disabled:false,readOnly:false,setAttribute(){},removeAttribute(){}};
 const disabled={...enabled,disabled:true};
 const input={tagName:'INPUT',type:'color',disabled:false,readOnly:false,
  closest:()=>({querySelectorAll:()=>[enabled,disabled]}),setAttribute(){},removeAttribute(){}};
 const root={querySelectorAll:()=>[input]};
 ui.formControls.setReadOnly(root,true);
 assert.equal(input.disabled,true);assert.equal(enabled.disabled,true);assert.equal(disabled.disabled,true);
 ui.formControls.setReadOnly(root,false);
 assert.equal(input.disabled,false);assert.equal(enabled.disabled,false);assert.equal(disabled.disabled,true);
});

test('Inter catalog and legacy aliases share one glyph without rewriting saved keys',()=>{
 const {icons}=api();
 assert.equal(icons.list().filter(icon=>icon.source==='inter').length,37);
 assert.equal(new Set(icons.list().map(icon=>icon.code)).size,icons.list().length);
 for(const [old,current] of [['copier','print'],['school-building','school'],['stock','package'],['electronic-news','report']]) {
  assert.equal(icons.normalize(old),old); assert.equal(icons.canonical(old),current);
  assert.equal(icons.markup(old),icons.markup(current));
 }
 for(const invalid of ['__proto__','constructor','<script>','bad']) {
  assert.equal(icons.canonical(invalid),''); assert.equal(icons.markup(invalid),'');
 }
 assert.equal(icons.moduleIdentity({code:'__proto__'}).icon,'grid');
});

test('shared icon action buttons resolve catalogue icons and the open action',()=>{
 const {ui}=api();
 const tree=Object.assign(Object.create(ui.treeView.SharedTreeView.prototype),{getRowKey:row=>row.id,rowActions:[{id:'remote',icon:'monitor',title:'Prise en main avec Remote Desktop'}]});
 const markup=tree.renderRowActions({id:'demo'},0);
 assert.match(markup,/data-icon="monitor"/);
 assert.match(markup,/aria-label="Prise en main avec Remote Desktop"/);
 assert.match(markup,/data-tree-action="remote"/);
 assert.match(ui.createIconActionButtonMarkup({icon:'open',title:'Consulter'}),/data-icon="out"/);
 assert.match(ui.createIconActionButtonMarkup({icon:'screen',title:'Prise en main'}),/data-icon="screen"/);
 assert.notEqual(api().icons.markup('screen'),api().icons.markup('monitor'));
 assert.match(ui.createIconActionButtonMarkup({icon:'monitor',iconHtml:'<span>Personnalise</span>',title:'Action'}),/Personnalise/);
});

test('configured module identity overrides defaults and rejects unsafe styles',()=>{
 const {icons}=api();
 const identity=icons.moduleIdentity({code:'utilisateurs',icon:'copier',color:'#AB12CD'});
 assert.equal(identity.icon,'print'); assert.equal(identity.color,'#ab12cd');
 assert.equal(icons.moduleIdentity({code:'utilisateurs'}).color,'#2563eb');
 assert.equal(icons.foreground('#ffffff'),'#000000');
 assert.equal(icons.foreground('#ffff00'),'#000000');
 assert.equal(icons.foreground('#000000'),'#ffffff');
 assert.equal(icons.foreground('#121212'),'#ffffff');
 assert.doesNotMatch(icons.mark({icon:'print',color:'#fff;position:fixed'}),/style=/);
 assert.doesNotMatch(icons.mark({icon:'<script>'}),/<script>/);
});

test('shared picker retains legacy form value, selects canonical glyph and exposes a native color field',()=>{
 const {ui}=api();
 const html=ui.formControls.createIconPickerMarkup({value:'copier',color:'#FFFFFF',name:'service_icon',colorName:'service_color'});
 assert.match(html,/name="service_icon" type="hidden" value="copier"/);
 assert.match(html,/type="color"[^>]*value="#ffffff"/);
 assert.match(html,/data-icon="print"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-icon="print"/);
 assert.match(html,/--module-ink:#000000/);
 const readonly=ui.createFieldMarkup({key:'accent',inputType:'color',value:'#ffffff',readOnly:true});
 assert.match(readonly,/type="color"[^>]*disabled/);
 assert.match(readonly,/type="hidden" name="accent" value="#ffffff"/);
});
