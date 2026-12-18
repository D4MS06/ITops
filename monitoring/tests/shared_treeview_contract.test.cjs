const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { loadSharedUi } = require('./shared_ui_test_helpers.cjs');

const ui = loadSharedUi();
test('les couleurs de listes respectent les valeurs, la désactivation et la sécurité CSS', () => {
    const resolve=ui.treeView.resolveListValueColor;
    const config={enabled:true,field_key:'status',colors:{Actif:'#22C55E'}};
    assert.equal(resolve(config,{status:' actif '}),'#22c55e');
    assert.equal(resolve(config,{status:'Autre'}),'');
    assert.equal(resolve(config,{status:''}),'');
    assert.equal(resolve({...config,enabled:false},{status:'Actif'}),'');
    assert.equal(resolve({...config,colors:{Actif:'red;background:url(x)'}},{status:'Actif'}),'');
    assert.equal(resolve(undefined,{status:'Actif'}),'');
});
function treeFor(rows, extra = {}) {
    return Object.assign(Object.create(ui.treeView.SharedTreeView.prototype), {
        getRows: () => rows, getColumns: () => [], getRowKey: row => String(row.id),
        rowActions: [], batchActions: [], contextActions: [], backgroundActions: [],
        columnOrder: [], hiddenColumnKeys: new Set(), selectedRowKeys: new Set(),
        sortState: { column: 'name', direction: 'asc' }, searchText: row => row.name,
        escapeHtml: value => String(value), escapeAttribute: value => String(value),
        ...extra,
    });
}

test('les actions de ligne restent iconiques et gardent leurs noms accessibles',()=>{
 const row={id:1};
 const tree=treeFor([row],{rowActions:[{id:'edit',icon:'edit',label:'Modifier dans Equipements reseau'},{id:'logs',icon:'list',label:'Afficher les journaux',disabled:true}]});
 const markup=tree.renderRowActions(row,0);
 assert.match(markup,/shared-treeview-row-actions/);
 assert.doesNotMatch(markup,/ui-action-btn-label/);
 assert.match(markup,/aria-label="Modifier dans Equipements reseau"/);
 assert.match(markup,/title="Afficher les journaux"/);
 assert.match(markup,/data-tree-action="logs"[^>]*disabled|disabled[^>]*data-tree-action="logs"/);
 tree.rowActions=[{id:'open',presentation:'text',label:'Consulter',columnOnly:true}];
 assert.match(tree.renderRowActions(row,0,['open']),/ui-action-btn-label">Consulter/);
});

test('une action relit la fiche courante et bloque les doublons pendant son execution', async () => {
    const rows = [{ id: 1, name: 'Avant' }];
    let finish, received;
    const tree = treeFor(rows, { rowActions: [{ id: 'edit' }], onTreeAction: ({ rows }) => {
        received = rows[0]; return new Promise(resolve => { finish = resolve; });
    } });
    const previous = rows[0]; rows[0] = { id: 1, name: 'Apres' };
    const pending = tree._runTreeAction('edit', [previous]);
    assert.equal(received, rows[0]);
    assert.equal(await tree._runTreeAction('edit', [previous]), false);
    finish(); assert.equal(await pending, true);
});

test('une action indisponible ou une fiche retiree ne declenche aucun callback', async () => {
    const rows = [{ id: 1, locked: true }]; let calls = 0;
    const tree = treeFor(rows, { rowActions: [{ id: 'delete', disabled: rows => rows[0].locked }, { id: 'hidden', visible: false }], onTreeAction: () => { calls++; } });
    await tree._runTreeAction('delete', [{ id: 1, locked: false }]);
    await tree._runTreeAction('hidden', rows);
    rows.length = 0;
    await tree._runTreeAction('delete', [{ id: 1 }]);
    assert.equal(calls, 0);
});

test('une action annulee libere son verrou et peut reprendre', async () => {
    let attempts = 0;
    const rows = [{ id: 1 }];
    const tree = treeFor(rows, { rowActions: [{ id: 'save' }], onTreeAction: () => {
        if (++attempts === 1) throw Object.assign(new Error('Annule'), { name: 'AbortError' });
    } });
    assert.equal(await tree._runTreeAction('save', rows), false);
    assert.equal(await tree._runTreeAction('save', rows), true);
    assert.equal(attempts, 2);
});

test('ajouter depuis le fond du tableau ne requiert aucune fiche selectionnee', async () => {
    let calls = 0;
    const tree = treeFor([], {
        rowActions: ([row]) => { assert.ok(row); return [{ id: 'edit' }]; },
        backgroundActions: [{ id: 'add' }], onTreeAction: ({ rows }) => { assert.equal(rows.length, 0); calls++; },
    });
    assert.equal(await tree._runTreeAction('add', []), true);
    assert.equal(await tree._runTreeAction('edit', []), false);
    assert.equal(calls, 1);
});

test('une ligne dont la cle historique est un index garde sa cible dans une action de document', async () => {
    const rows = [{ value: 'premier' }, { value: 'second' }];
    let selected;
    const tree = treeFor(rows, {getRowKey: (_row, index) => String(index),rowActions:[{id:'edit'}],onTreeAction:({rows})=>{selected=rows[0];}});
    await tree._runTreeAction('edit', [rows[1]]);
    assert.equal(selected, rows[1]);
});

test('une action adaptee transmet la version courante au traitement existant', async () => {
    const rows = [{id:1,version:'nouvelle'}], attributes={};
    const trigger={dataset:{},setAttribute:(key,value)=>{attributes[key]=value;}};
    let invocation;
    const tree=treeFor(rows,{rowActions:([row])=>[{action:'legacy:edit',data:{version_token:row.version}}],onTreeAction:packet=>{invocation=packet;}});
    await tree._runTreeAction('legacy:edit',[{id:1,version:'ancienne'}],trigger);
    assert.equal(trigger.dataset.action,'legacy:edit');
    assert.equal(attributes['data-version-token'],'nouvelle');
    assert.equal(invocation.trigger,trigger);
});

test('tri, recherche et selection conservent les identifiants des fiches', () => {
    const rows = [{ id: 1, name: 'Ecran' }, { id: 2, name: 'Poste' }, { id: 3, name: 'Poste B' }];
    const tree = treeFor(rows, { selectedRowKeys: new Set(['1', '3']), getSearchQuery: () => 'poste',
        compareRows: (_column, direction, a, b) => a.name.localeCompare(b.name) * (direction === 'desc' ? -1 : 1),
        sortState: { column: 'name', direction: 'desc' },
    });
    assert.deepEqual(Array.from(tree.getVisibleRows(), row => row.id), [3, 2]);
    assert.deepEqual(tree.getSelectedRows().map(row => row.id), [1, 3]);
    assert.deepEqual(Array.from(tree.getSelectedRows({ visibleOnly: true }), row => row.id), [3]);
});

test('les preferences de colonnes restent independantes du repli mobile', () => {
    const columns = [{ key: 'name', label: 'Nom', priority: 'primary' }, { key: 'site', label: 'Site' }, { key: 'actions', label: 'Actions', actions: true, hideable: false }];
    const tree = treeFor([], { getColumns: () => columns, columnOrder: ['site', 'name', 'actions'], responsive: true, showAllColumns: false });
    assert.deepEqual(Array.from(tree.getVisibleColumns(), column => column.key), ['site', 'name', 'actions']);
    tree.hiddenColumnKeys.add('site');
    assert.deepEqual(Array.from(tree.getVisibleColumns(), column => column.key), ['name', 'actions']);
});

test('un changement de contexte recharge les preferences du bon inventaire', () => {
    let loads = 0, renders = 0;
    const tree = treeFor([], {
        columnPreferenceBaseKey: 'nmp:tree:demo', columnContext: '',
        loadRemoteColumnPreferences: true,
        _loadRemoteColumnPreferences: () => { loads++; }, render: () => { renders++; },
    });
    tree.setColumnContext('Computer');
    assert.equal(tree.columnVisibilityStorageKey, 'nmp:tree:demo:computer');
    tree.setColumnContext('computer');
    assert.equal(loads, 1);
    assert.equal(renders, 1);
    tree.loadRemoteColumnPreferences = false;
    tree.setColumnContext('switch');
    assert.equal(loads, 1);
});

function noCodeActions(permissions) {
    const source = fs.readFileSync(path.join(__dirname, '../web/portal.js'), 'utf8');
    const functions = source.slice(source.indexOf('function noCodeSnmpEnabled('), source.indexOf('async function handleNoCodeRecordTreeAction('));
    const scope = {
        isSystemNoCodeService: service => service.is_system || service.code === 'emails',
        hasNoCodeServicePermission: (_code, permission) => permissions.includes(permission),
        noCodeRecordHasStoredCredentialPassword: row => Boolean(row.password),
        noCodeRecordColumns: () => [{ field_key: 'site', kind: 'list', batch_editable: true }],
        noCodeRecordEditableRelationsForContext: () => [{ id: 1 }],
    };
    vm.runInNewContext(functions, scope);
    return scope;
}

test('un annuaire systeme conserve la consultation et retire seulement les mutations interdites', () => {
    const api = noCodeActions(['read', 'export']);
    const context = { service: { code: 'agents', is_system: true, credentials_enabled: true } };
    assert.deepEqual(Array.from(api.noCodeRecordRowActions(context, { id: 1, password: true }), action => action.id), ['edit']);
    assert.equal(api.noCodeRecordRowActions(context, { id: 1 })[0].title, 'Consulter');
    assert.equal(api.noCodeRecordBatchActions(context, [{ id: 1 }]).length, 0);
});

test('les statuts de devis proteges gardent la fiche et proposent seulement l annulation autorisee', () => {
    const api = noCodeActions(['read', 'update', 'delete']);
    const context = { service: { code: 'demandes_de_devis' } };
    const sent = { id: 1, values: { date_envoi: '2026-12-01', statut: 'Envoyee' } };
    const draft = { id: 2, values: { statut: 'Brouillon' } };
    assert.deepEqual(Array.from(api.noCodeRecordRowActions(context, sent), action => action.id), ['edit', 'cancel-quote']);
    assert.ok(api.noCodeRecordRowActions(context, draft).some(action => action.id === 'delete'));
    assert.equal(api.noCodeRecordBatchActions(context, [sent, draft]).some(action => action.id === 'delete'), false);
});

test('SNMP requires an explicit custom module setting and excludes technical accounts', () => {
    const api = noCodeActions(['read']);
    api.NMPCollectors = {detailActions: () => [{id:'snmp:details'}], actions: () => [{id:'snmp:refresh'}]};
    for (const [code, enabled, expected] of [['copieur',true,true],['copieur',false,false],
        ['copieur',undefined,false],['technical_accounts',true,false],['emails',true,false]]) {
        const context = {service:{code,tile_config:{snmp_enabled:enabled}}};
        assert.equal(api.noCodeRecordRowActions(context,{id:'x'}).some(a=>a.id==='snmp:details'),expected);
        assert.equal(api.noCodeRecordBatchActions(context,[{id:'x'}]).some(a=>a.id==='snmp:refresh'),expected);
    }
});
