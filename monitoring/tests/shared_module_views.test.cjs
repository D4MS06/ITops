const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');

function api(){
 const window={},document={addEventListener(){}};
 loadSharedUi(window,document);
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_module_views.js'),'utf8'),{window,document});
 return window.NMPModuleViews;
}

test('view editor offers tracked fields and never copies sensitive field definitions or defaults',()=>{
 const html=api().editorMarkup([
  {field_key:'status',label:'Etat <test>',field_kind:'list',track_history:true,default_value:'INTERNAL-DEFAULT'},
  {field_key:'api_token',label:'Secret',field_kind:'list',track_history:true,options:'NEVER-EXPOSE'},
  {field_key:'untracked',label:'Not tracked',field_kind:'list',track_history:false},
 ],[{id:'weekly',label:'Audit <weekly>',source:'audits',field_key:'status'}]);
 assert.match(html,/Etat &lt;test&gt;/);
 assert.match(html,/Audit &lt;weekly&gt;/);
 assert.doesNotMatch(html,/NEVER-EXPOSE|INTERNAL-DEFAULT|api_token|<weekly>/);
 assert.match(html,/Par semaine et auteur/);
 assert.match(html,/shared-form-grid-1/);
 assert.match(html,/shared-form-grid-3/);
 assert.doesNotMatch(html,/Équipement|Technicien/);
});

test('record views offer module fields without tracking and no audit-only settings',()=>{
 const views=api();
 const html=views.editorMarkup([
  {field_key:'title',label:'Titre',field_kind:'text'},
  {field_key:'status',label:'Statut',field_kind:'list',track_history:true},
  {field_key:'device_password',label:'Secret',field_kind:'text'},
 ],[{id:'overview',label:'Synthèse',source:'records',columns:['field:title']}]);
 assert.match(html,/data-mv-column="field:title"/);
 assert.doesNotMatch(html,/device_password|data-mv="field_key"|data-mv="allow_create"|data-mv="group_by"/);
 const runtime=views.markup({source:'records',allow_create:false});
 assert.doesNotMatch(runtime,/name="mv_author"|name="mv_from"|mv-runtime="audit"/);
 assert.match(runtime,/Rechercher une fiche/);
});

test('view reader empty editor keeps existing configuration untouched',()=>{
 assert.equal(api().readEditor({querySelector:()=>null}),undefined);
});
