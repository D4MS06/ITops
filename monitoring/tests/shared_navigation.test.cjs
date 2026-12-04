const assert = require('node:assert/strict');
const test = require('node:test');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

function api() {
    const window = { location: { href: 'https://itops.example/portal', origin: 'https://itops.example' } };
    for (const file of ['shared_api.js','shared_icons.js']) vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web', file), 'utf8'), {window});
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_menu.js'), 'utf8'), { window, URL });
    return window.NMPSharedMenu;
}

test('menu factories escape configurable labels, hints and actions once',()=>{
 const shared=api();
 const markup=shared.renderTopMenuGroup([{label:'<img src=x onerror=alert(1)> & École',items:[{label:'<script>bad</script>',action:'x" onclick="bad'}]}]);
 assert.doesNotMatch(markup,/<img|<script|data-action="x" onclick=/);
 assert.match(markup,/&lt;img/);assert.match(markup,/&amp; École/);assert.match(markup,/&quot;/);
 assert.doesNotMatch(markup,/&amp;lt;/);
 assert.match(shared.createMenuButton('A & B','copy','<hint>'),/A &amp; B/);
 assert.match(shared.createMenuButton('A','copy','<hint>'),/&lt;hint&gt;/);
});

test('workspace menus expose a single action directly and retain real menus',()=>{
 const shared=api();
 const refresh={action:'refresh',label:'Actualiser les donnees',compactLabel:'Actualiser'};
 const single=shared.workspaceMenuActions([{id:'data',label:'Donnees',items:[refresh]}]);
 assert.equal(single[0].id,'refresh');assert.equal(single[0].label,'Actualiser');
 const menu=shared.workspaceMenuActions([{id:'data',label:'Donnees',items:[refresh,{action:'export',label:'Exporter'}]}]);
 assert.equal(menu[0].id,'data');assert.equal(menu[0].label,'Donnees');
 assert.equal(shared.workspaceMenuActions([{id:'data',items:[]}]).length,0);
 assert.equal(shared.workspaceMenuActions([{id:'data',items:[{...refresh,disabled:true}]}])[0].disabled,true);
});

test('personal order moves groups and entries without changing access or destinations',()=>{
 const shared=api();
 const rows=[{id:'home'}, {id:'m:a',group:'Mairie',groupId:'mairie'}, {id:'m:b',group:'Mairie',groupId:'mairie'},
 {id:'e:a',group:'School',groupId:'school'},{id:'hidden',group:'Mairie',groupId:'mairie',hiddenFromMenu:true}];
 const order={groups:['unknown','school','mairie'],entries:['m:b','m:a']};
 assert.deepEqual(Array.from(shared.orderNavigationEntries(rows,order),row=>row.id),['home','e:a','m:b','m:a','hidden']);
 assert.deepEqual(Array.from(shared.moveNavigationItem(['a','b','c'],'c','a')),['c','a','b']);
 assert.deepEqual(Array.from(shared.moveNavigationItem(['a','b','c'],'a','b',true)),['b','a','c']);
 assert.deepEqual(Array.from(shared.moveNavigationItem(['a','b'],'unknown','b')),['a','b']);
 assert.equal(rows[1].id,'m:a');
 assert.deepEqual(Array.from(shared.normalizeNavigationOrder({groups:['a','a',null,7],entries:'invalid'}).groups),['a']);
});

test('one module has independent entity views and retains its canonical route',()=>{
 const row={code:'service_copieur',label:'Copieurs',route_path:'#service=copieur',granted:true,is_active:true};
 let selected;
 const entries=api().moduleNavigationEntries([row],{entities:[
  {code:'mairie',label:'Mairie',modules:[{module_code:row.code,filters:{site:'Mairie'}}]},
  {code:'ecole',label:'Ecole',modules:[{module_code:row.code,filters:{site:'Ecole'}},{module_code:'denied',filters:{}}]},
 ],onSelect:(_row,view)=>{selected=view;}});
 assert.deepEqual(Array.from(entries,entry=>entry.id),['entity:mairie:service_copieur','entity:ecole:service_copieur','service_copieur']);
 assert.equal(entries[0].collapsibleGroup,true);
 assert.equal(entries[2].hiddenFromMenu,true);
 assert.match(entries[1].href,/entity=ecole/);
 entries[1].onSelect();assert.equal(selected.filters.site,'Ecole');
 entries[0].onSelect();assert.equal(selected.filters.site,'Mairie');
});

test('modules assigned to hidden entities do not reappear as unassigned menu entries',()=>{
 const entries=api().moduleNavigationEntries([{code:'copier',label:'Copiers',route_path:'/copiers',granted:true,is_active:true}],{entities:[],assignedModuleCodes:['copier']});
 assert.equal(entries.length,1);assert.equal(entries[0].hiddenFromMenu,true);
 assert.equal(entries[0].id,'copier'); // Canonical navigation remains available to permitted global views.
});

test('entity overview destinations reuse navigation callbacks and exclude unavailable groups',()=>{
 const row={code:'copier',granted:true,is_active:true,route_path:'/copier'};let selected;
 const entries=api().moduleNavigationEntries([row],{entities:[{code:'school',label:'School',modules:[{module_code:'copier'}]},
 {code:'denied',label:'Denied',modules:[{module_code:'missing'}]}],onSelectEntity:entity=>{selected=entity.code;}});
 const overview=entries.find(entry=>entry.id==='entity-home:school');
 assert.equal(overview.hiddenFromMenu,true);assert.equal(overview.href,'/portal#entity=school');
 overview.onSelect();assert.equal(selected,'school');
 assert.equal(entries.find(entry=>entry.id==='entity:school:copier').groupOverviewId,overview.id);
 assert.equal(entries.some(entry=>entry.id==='entity-home:denied'),false);
});

test('module icons and colors flow through the common identity contract',()=>{
 const row={code:'service_demo',route_path:'#service=demo',is_active:true,granted:true,icon:'copier',color:'#FF8800'};
 const [entry]=api().moduleNavigationEntries([row]);
 assert.equal(entry.icon,'print'); assert.equal(entry.color,'#ff8800');
 const [adapted]=api().moduleNavigationEntries([row],{identityForRow:()=>({icon:'users',color:'#123456'})});
 assert.equal(adapted.icon,'users'); assert.equal(adapted.color,'#123456');
});

test('technical modules stay out of entity and quick menus while retaining permitted direct navigation',()=>{
 const shared=api();
 const technical={code:'codes',label:'Code copieur',route_path:'#service=codes',granted:true,is_active:true,is_technical:true};
 const business={code:'copiers',label:'Copieurs',route_path:'#service=copiers',granted:true,is_active:true,is_technical:false};
 let selected;
 const options={entities:[{code:'school',label:'School',modules:[{module_code:'codes'},{module_code:'copiers'}]}],onSelect:row=>{selected=row;}};
 const entries=shared.moduleNavigationEntries([technical,business],options);
 assert.deepEqual(Array.from(entries.filter(entry=>!entry.hiddenFromMenu),entry=>entry.id),['entity:school:copiers']);
 const canonical=entries.find(entry=>entry.id==='codes');
 assert.equal(canonical.hiddenFromMenu,true);
 canonical.onSelect();assert.equal(selected,technical);
 assert.equal(technical.granted,true);
 assert.equal(shared.moduleNavigationEntries([technical])[0].hiddenFromMenu,true);
 assert.equal(shared.moduleNavigationEntries([{...technical,granted:false}]).length,0);
 assert.equal(shared.moduleNavigationEntries([{...technical,is_technical:false}])[0].hiddenFromMenu,false);
});

test('la navigation filtre les entrées indisponibles et les identifiants dupliqués', () => {
    const entries = api().navigationEntries([
        { id: 'one', label: 'Premier' }, { id: 'one', label: 'Copie' },
        { id: 'two', label: 'Interdit', available: false }, { id: '', label: 'Invalide' },
        { id: 'three', label: 'Désactivé', disabled: true },
    ]);
    assert.deepEqual(Array.from(entries, entry => entry.id), ['one', 'three']);
    assert.equal(entries[1].disabled, true);
});

test('les modules ne créent aucune autorisation implicite', () => {
    const entries = api().moduleNavigationEntries([
        { code: 'monitoring', label: 'Monitoring', route_path: '/monitoring', is_active: true, granted: false },
        { code: 'inactive', label: 'Arrêté', route_path: '#service=inactive', is_active: false, granted: true },
        { code: 'empty', label: 'Sans route', is_active: true, granted: true },
        { code: 'service_demo', label: 'Matériel', route_path: '#service=demo', is_active: true, granted: true },
    ]);
    assert.deepEqual(Array.from(entries, entry => entry.id), ['service_demo']);
    assert.equal(entries[0].href, '/portal#module=service_demo');
    assert.equal(entries[0].onSelect, undefined);
});

test('les destinations restent internes et les callbacks reçoivent le module source', () => {
    const shared = api();
    for (const href of ['javascript:alert(1)', '//external.example/path', 'https://external.example/', 'data:text/html,test']) {
        assert.equal(shared.navigationHref(href), '');
    }
    assert.equal(shared.navigationHref('#module=monitoring'), '/portal#module=monitoring');
    let selected;
    const row = { code: 'network_equipment', label: '<b>Réseau</b>', route_path: '/network-equipment', granted: true, is_active: true };
    const [entry] = shared.moduleNavigationEntries([row], { onSelect: value => { selected = value; } });
    entry.onSelect();
    assert.equal(selected, row);
    assert.equal(entry.label, '<b>Réseau</b>'); // Renderer inserts labels with textContent.
});


test('import/export menus preserve allowed choices and the import availability',()=>{
 const shared=api();
 assert.equal(shared.importExportEntries({}).length,0);
 const items=shared.importExportEntries({importAction:'import',exportAction:'export',importDisabled:true});
 assert.deepEqual(Array.from(items,item=>item.action),['import','export']);
 assert.equal(items[0].disabled,true);
 assert.equal(shared.importExportEntries({exportAction:'export'})[0].action,'export');
 const gear={id:'configure',label:'Configure',icon:'settings',iconOnly:true};
 const actions=shared.workspaceMenuActions([gear,{id:'data',label:'Data',items}]);
 assert.equal(actions[0].iconOnly,true);assert.equal(actions[0].icon,'settings');
 assert.equal(actions[1].id,'data');
});
