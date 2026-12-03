const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture(requestJson) {
    const window = {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_admin_store.js'), 'utf8'), {window});
    const adminStore = window.NMPSharedAdminStore.createAdminStore({requestJson});
    const scope = {adminStore, state: {}, normalizeErrorMessage: message => message};
    const source = fs.readFileSync(path.join(__dirname, '../web/portal.js'), 'utf8');
    const start = source.indexOf('async function loadAdministrationData(');
    vm.runInNewContext(source.slice(start, source.indexOf('\n}', start) + 2), scope);
    return {...scope, load: scope.loadAdministrationData};
}
const listsOnly = {includeModules:false, includeRoles:false, includeUsers:false, includeSharedLists:true};

test('a failed shared catalogue is retried and never cached as an empty success', async () => {
    let failed = true, calls = 0;
    const api = fixture(async () => {
        calls++;
        if (failed) throw Error('Accès refusé');
        return [{code:'system_navigation_entities'}];
    });
    await api.load(listsOnly);
    assert.equal(api.adminStore.loaded.sharedLists, false);
    assert.match(api.state.noCodeSharedListsWarning, /Accès refusé/);
    failed = false;
    await api.load(listsOnly);
    assert.equal(calls, 2);
    assert.equal(api.adminStore.data.sharedLists[0].code, 'system_navigation_entities');
    assert.equal(api.state.noCodeSharedListsWarning, '');
});

test('an unrelated module loading error is propagated instead of blamed on shared lists', async () => {
    const api = fixture(async path => {
        if (path === '/admin/custom-services') throw Error('Module indisponible');
        return [];
    });
    await assert.rejects(api.load({...listsOnly, includeServices:true}), /Module indisponible/);
    assert.equal(api.state.noCodeSharedListsWarning, undefined);
});

test('opening settings can refresh a catalogue cached before an update', async () => {
    let rows = [];
    const api = fixture(async () => rows);
    await api.load(listsOnly);
    rows = [{code:'system_navigation_entities'}];
    await api.load({...listsOnly, forceRefresh:true});
    assert.equal(api.adminStore.data.sharedLists[0].code, 'system_navigation_entities');
});
