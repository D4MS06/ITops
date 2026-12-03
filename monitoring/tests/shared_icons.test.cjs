const assert = require('node:assert/strict');
const test = require('node:test');
const {loadSharedUi} = require('./shared_ui_test_helpers.cjs');
function api() { const window={}; const ui=loadSharedUi(window); return {icons:window.NMPSharedIcons,ui}; }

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
