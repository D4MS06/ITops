const assert=require('node:assert/strict');
const test=require('node:test');
const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');

test('entity overview shares a module while excluding technical and role-hidden menu assignments',()=>{
 const dashboard=loadSharedUi().dashboard;
 const copier={code:'copier',granted:true,is_active:true};
 const result=dashboard.entityViews([copier,{code:'monitoring',granted:true},{code:'codes',granted:true,is_technical:true},{code:'denied',granted:false}],
 [{code:'school',label:'School',modules:[{module_code:'copier',filters:{site:'School'}},{module_code:'codes'},{module_code:'denied'}]}],['copier']);
 assert.deepEqual(Array.from(result.views,row=>row.id),['entity:school:copier','monitoring']);
 assert.equal(result.views[0].row,copier);assert.equal(result.views[0].view.filters.site,'School');
 assert.equal(dashboard.entityViews([copier],[],['copier']).views.length,0);
 const markup=dashboard.createIndicatorEditorMarkup([{field_key:'status',label:'<Status>',quick_filter:true}],[]);
 assert.match(markup,/&lt;Status&gt;/);assert.match(markup,/dashboard_indicator_1_label/);
});

test('les indicateurs du tableau de bord distinguent zéro, absence et chargement',()=>{
 const metrics=loadSharedUi().dashboard;
 assert.equal(metrics.normalizeMetric({value:0}).text,'0');
 for(const value of [undefined,null,'',NaN]) assert.equal(metrics.normalizeMetric({value}).text,'Indisponible');
 assert.equal(metrics.normalizeMetric({value:0,status:'loading'}).text,'Chargement…');
 const markup=metrics.createCardMarkup({id:'demo',title:'<Module>',metrics:[{label:'éléments',value:null}],actions:[{id:'open',label:'Ouvrir'}],disabled:true});
 assert.match(markup,/&lt;Module&gt;/);assert.match(markup,/Indisponible/);
 assert.match(markup,/data-dashboard-card-action="open"[^>]*disabled/);
 assert.doesNotMatch(markup,/<strong>0<\/strong>/);
});

test('a tile can expose accessible primary navigation without a redundant open button',()=>{
 const ui=loadSharedUi().dashboard;
 const markup=ui.createCardMarkup({id:'agents',title:'Agents',primaryAction:{id:'open',label:'Ouvrir Agents'},metrics:[{label:'Actifs',value:12,action:'active'}]});
 assert.match(markup,/data-dashboard-primary-action="open" role="link" tabindex="0"/);
 assert.match(markup,/aria-label="Ouvrir Agents"/);
 assert.match(markup,/data-dashboard-card-action="active"/);
 assert.doesNotMatch(markup,/data-dashboard-card-action="open"/);
 assert.match(ui.createCardMarkup({id:'off',primaryAction:{id:'open'},disabled:true}),/tabindex="-1" aria-disabled="true"/);
});

test('une préférence chargée avec une ancienne session ne modifie pas la nouvelle session',async()=>{
 let token='alice',resolve;let renders=0;
 const window={localStorage:{getItem:()=>token}};
 const ui=loadSharedUi(window);
 window.NMPSharedApi.requestJson=()=>new Promise(done=>resolve=done);
 const tree=Object.assign(Object.create(ui.treeView.SharedTreeView.prototype),{columnVisibilityStorageKey:'demo',render:()=>renders++});
 const loading=tree._loadRemoteColumnPreferences();token='bob';
 resolve({has_preference:true,column_order:['old'],hidden_columns:['name']});await loading;
 assert.equal(renders,0);assert.equal(tree.hiddenColumnKeys,undefined);
 const theme=ui.theme.restorePreference();token='charlie';resolve({theme:'dark'});await theme;
 assert.equal(ui.theme.getLocalUiTheme({ui_theme:'light'}),'light');
});

test('une écriture différée de colonnes ne fuit pas vers le compte reconnecté',()=>{
 let token='alice',flush,writes=0;
 const window={localStorage:{getItem:()=>token},clearTimeout(){},setTimeout:callback=>{flush=callback;return 1;}};
 const ui=loadSharedUi(window);window.NMPSharedApi.requestJson=async()=>{writes++;};
 const tree=Object.assign(Object.create(ui.treeView.SharedTreeView.prototype),{columnVisibilityStorageKey:'demo',columnOrder:['name'],hiddenColumnKeys:new Set(['site'])});
 tree._saveRemoteColumnPreferences();token='bob';flush();
 assert.equal(writes,0);assert.equal(tree._flushColumnPreferences,null);
});

test('une réponse de préférences arrivée en retard ne remplace pas la plus récente',async()=>{
 const pending=[];let renders=0;
 const window={localStorage:{getItem:()=> 'fixture'}};const ui=loadSharedUi(window);
 window.NMPSharedApi.requestJson=()=>new Promise(done=>pending.push(done));
 const tree=Object.assign(Object.create(ui.treeView.SharedTreeView.prototype),{columnVisibilityStorageKey:'demo',render:()=>renders++});
 const first=tree._loadRemoteColumnPreferences(),second=tree._loadRemoteColumnPreferences();
 pending[1]({has_preference:true,column_order:['latest'],hidden_columns:[]});await second;
 pending[0]({has_preference:true,column_order:['old'],hidden_columns:['name']});await first;
 assert.deepEqual(Array.from(tree.columnOrder),['latest']);assert.equal(renders,1);
});

test('les permissions nommees des roles utilisent le checkbox commun sans valeur cachee parasite',()=>{
 const ui=loadSharedUi();
 const markup=ui.createFieldMarkup({key:'rights',label:'Gerer les secrets',inputType:'checkbox',checked:true,checkedValue:'credentials_manage',uncheckedValue:null});
 assert.match(markup,/value="credentials_manage" checked/);
 assert.doesNotMatch(markup,/type="hidden"/);
});

test('une validation metier annulee conserve son erreur et libere la soumission',async()=>{
 const controls=loadSharedUi().formControls;
 const feedback={classList:{add(){}},setAttribute(){}};
 const form={dataset:{},querySelector:()=>feedback,querySelectorAll:()=>[],setAttribute(){},removeAttribute(){},reportValidity:()=>true,isConnected:true};
 const result=await controls.runSubmission(form,async()=>{controls.setFeedbackState(feedback,{kind:'error',message:'Confirmation manquante'});return false;});
 assert.equal(result,false);assert.equal(feedback.textContent,'Confirmation manquante');assert.equal(form.dataset.sharedFormBusy,undefined);
 await controls.runSubmission(form,async()=>{}, {successMessage:''});
 assert.equal(feedback.hidden,true);
});

test('la lecture seule restaure les etats natifs sans toucher aux valeurs',()=>{
 const controls=loadSharedUi().formControls;
 const nodes=[{tagName:'INPUT',type:'text',value:'Brouillon',readOnly:false,disabled:false},{tagName:'SELECT',value:'reader',disabled:true},{tagName:'INPUT',type:'checkbox',checked:true,disabled:false}];
 for(const node of nodes){node.attributes={};node.setAttribute=(key,value)=>{node.attributes[key]=value;};node.removeAttribute=key=>{delete node.attributes[key];};}
 const root={querySelectorAll:()=>nodes};
 controls.setReadOnly(root,true);
 assert.equal(nodes[0].readOnly,true);assert.equal(nodes[2].disabled,true);
 controls.setReadOnly(root,false);
 assert.equal(nodes[0].readOnly,false);assert.equal(nodes[1].disabled,true);assert.equal(nodes[2].disabled,false);
 assert.equal(nodes[0].value,'Brouillon');assert.equal(nodes[2].checked,true);
});

test('les preferences passent par le transport commun sans reecriture apres une lecture',async()=>{
 const window={localStorage:{getItem:()=> 'fixture-token'}};
 const ui=loadSharedUi(window),calls=[];
 window.NMPSharedApi.requestJson=async(path,options,context)=>{calls.push({path,options,context});return {has_preference:true,column_order:['b','a'],hidden_columns:['b']};};
 const tree=Object.assign(Object.create(ui.treeView.SharedTreeView.prototype),{columnVisibilityStorageKey:'fixture',render(){},_destroyed:false});
 await tree._loadRemoteColumnPreferences();
 assert.equal(calls.length,1);assert.equal(calls[0].path,'/user-preferences/treeviews/fixture');
 assert.equal(calls[0].options.errorPresentation,'inline');assert.equal(calls[0].context.token,'fixture-token');
 assert.deepEqual(Array.from(tree.columnOrder),['b','a']);assert.deepEqual(Array.from(tree.hiddenColumnKeys),['b']);
});
