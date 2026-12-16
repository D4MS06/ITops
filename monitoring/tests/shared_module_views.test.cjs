const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');

function api(setup=()=>{}){
 const window={},document={addEventListener(){}};
 loadSharedUi(window,document);
 setup(window.NMPSharedUi);
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_module_views.js'),'utf8'),{window,document,crypto:require("node:crypto")});
 return window.NMPModuleViews;
}

test('view editor offers tracked fields and never copies sensitive field definitions or defaults',()=>{
 const html=api().editorMarkup([
  {field_key:'status',label:'Etat <test>',field_kind:'list',track_history:true,default_value:'INTERNAL-DEFAULT'},
  {field_key:'api_token',label:'Secret',field_kind:'list',track_history:true,options:'NEVER-EXPOSE'},
  {field_key:'untracked',label:'Not tracked',field_kind:'list',track_history:false},
 ],[{id:'weekly',label:'Audit <weekly>',source:'audits',field_key:'status'}]);
 assert.match(html,/Etat &lt;test&gt;/);
 assert.match(html,/Activité 1/);
 assert.match(html,/Nom de l’activité/);
 assert.match(html,/Afficher cette activité dans le module/);
 assert.match(html,/Retirer cette activité/);
 assert.match(html,/Ajouter une activité liée/);
 assert.doesNotMatch(html,/\bvues?\b/i);
 assert.match(html,/value="untracked"/);
 const history=api().editorMarkup([{field_key:'not_tracked',label:'Simple',field_kind:'list',track_history:false}],
    [{id:'changes',label:'Historique',source:'history'}]);
 assert.doesNotMatch(history,/value="not_tracked"/);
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

test('audit table requires write access and creation enabled',()=>{
 const views=api(), view={source:'audits',allow_create:true};
 assert.match(views.markup(view,{canUpdate:true}),/data-audit-feedback/);
 assert.doesNotMatch(views.markup(view),/data-audit-work/);
 assert.doesNotMatch(views.markup({...view,allow_create:false},{canUpdate:true}),/data-audit-work/);
});

test('one batch includes unchanged records, modified statuses and comments, preserving drafts on cancel and conflict',async()=>{
 const trees=[],listeners={},writes=[];
 const notices=[];
 const views=api(ui=>{
   ui.notifications={show:spec=>notices.push(spec),dismiss(){}};
   ui.treeView.SharedTreeView=class {
     constructor(options){trees.push(options);}
     render(){} setFilters(){} destroy(){}
   };
   ui.shell.registerViewDisposer=()=>()=>{};
   ui.formControls.setFeedbackState=()=>{};
 });
 const root={querySelector:()=>root,value:'',scrollIntoView(){},
   addEventListener:(name,fn)=>{listeners[name]=fn;},removeEventListener(){}};
 const service={fields:[{field_key:'status',label:'Statut',options:'OK,HS'}]};
 const view={id:'audit',source:'audits',field_key:'status',allow_create:true};
 let decision='cancel',conflict=true;
 const controller=views.createController({root,service,view,canUpdate:true,
   createRecordTree:options=>{trees.push({...options,getColumns:()=>options.adaptColumns([])});return {render(){},destroy(){}};},
   loadAuditRecords:async()=>['a','b','c'].map(id=>({id,label:id,version_token:'v1',history_summary:{status:{last_audit_date:'2025-12-03'}},values:{status:'OK'}})),
   formatDate:value=>value,
   confirmAudit:async()=>({decision,changedAt:'2026-01-01T10:00:00Z'}),
   saveBatch:async data=>{
     writes.push(data);
     if(conflict)throw Error('Conflit');
     return {items:data.items.map(item=>({id:item.record_id,value:item.value,version_token:'v2'}))};
   },
   load:async()=>({items:[],groups:[],total:0})});
 await controller.openAudit();
 const tree=trees.at(-1),[a,b,c]=tree.getRows();
 assert.equal(c.lastAuditDate,'2025-12-03');
 const save=async()=>{
   listeners.click({target:{closest:key=>key==='[data-mv-runtime]'?{dataset:{mvRuntime:'save-audit'}}:null}});
   await new Promise(resolve=>setImmediate(resolve));
 };
 assert.equal(tree.rowActions,undefined);
 assert.equal(a.value,'OK');
 assert.match(tree.getColumns()[1].renderCell(a),/data-audit-id="a"/);
 listeners.input({target:{dataset:{auditId:'b',auditPart:'note'},value:'test'}});
 listeners.change({type:'change',target:{dataset:{auditId:'a',auditPart:'value'},value:'HS'}});
 await save();
 assert.equal(writes.length,0);
 decision='history';
 await save();
 assert.equal(writes.length,1);
 assert.equal(a.initial,'OK');
 assert.deepEqual(notices.map(item=>item.kind),['loading','error']);
 assert.equal(notices.at(-1).message,'Conflit');
 assert.equal(b.note,'test');
 conflict=false;
 await save();
 assert.equal(writes.length,2);
 assert.equal(writes[1].history_changed_at,'2026-01-01T10:00:00Z');
 assert.equal(writes[1].items.length,3);
 assert.equal(writes[1].items[2].record_id,'c');
 assert.equal(writes[1].items[2].value,'OK');
 assert.equal(c.lastAuditDate,'2026-01-01');
 assert.equal(writes[1].items[0].value,'HS');
 assert.equal(writes[1].items[1].comment,'test');
 assert.equal(a.initial,'HS');
 assert.equal(notices.at(-1).kind,'success');
 assert.match(notices.at(-1).message,/3 fiches contrôlées · 2 modifiées · 1 inchangée/);
 assert.ok(notices.every(item=>item.key===notices[0].key));
 assert.equal(a.version_token,'v2');
 assert.equal(b.note,'');
 await save();
 assert.equal(writes.length,3);
 assert.equal(writes[2].items.length,3);
 assert.notEqual(writes[2].items[2].request_id,writes[1].items[2].request_id);
 controller.destroy();
});
