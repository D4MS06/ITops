const assert=require('node:assert/strict');
const test=require('node:test');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');
function api(){
 const window={FormData:class{constructor(form){this.form=form;}get(key){return this.form.values[key] ?? '';}}};
 loadSharedUi(window);
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_admin_ui.js'),'utf8'),{window,CSS:{escape:value=>value}});
 return window.NMPSharedAdminUi;
}
test('entity selections serialize independently from module permissions',()=>{
 const ui=api();
 const form={values:{role_code:'school',role_label:'School',role_navigation_mode:'selected'},dataset:{editCode:'school',versionToken:'version'},
  querySelectorAll:selector=>selector.startsWith('select')?[{name:'role_module_profile_copier',value:'reader'}]:selector.includes('role_navigation_entity')?[{value:'ecole'}]:[{value:'read'}]};
 const chosen=ui.parseRoleForm(form).payload;
 assert.deepEqual(Array.from(chosen.navigation_entity_codes),['ecole']);
 assert.deepEqual(Array.from(chosen.module_permissions.copier),['read']);
 form.values.role_navigation_mode='all';
 const all=ui.parseRoleForm(form).payload;
 assert.equal(all.navigation_entity_codes,null);
 assert.deepEqual(Array.from(all.module_permissions.copier),['read']);
 delete form.values.role_navigation_mode;
 assert.equal(Object.hasOwn(ui.parseRoleForm(form).payload,'navigation_entity_codes'),false);
});
test('shared role form escapes entity names and keeps legacy visibility explicit',()=>{
 const ui=api();
 const html=ui.buildRoleFormMarkup({role:{code:'old',module_codes:[],navigation_entity_codes:null},modules:[],navigationEntities:[{code:'ecole',label:'<script>School</script>',modules:[]}]});
 assert.match(html,/value="all" selected/);
 assert.match(html,/&lt;script&gt;School/);assert.doesNotMatch(html,/<script>/);
 assert.match(html,/name="role_navigation_entity"[^>]*disabled/);
 const fresh=ui.buildRoleFormMarkup({modules:[],navigationEntities:[]});
 assert.match(fresh,/value="selected" selected/);
});
