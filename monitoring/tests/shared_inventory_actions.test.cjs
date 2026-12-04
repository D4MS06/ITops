const assert = require('node:assert/strict');
const test = require('node:test');
const {loadSharedUi} = require('./shared_ui_test_helpers.cjs');

test('inventory actions share creation, transfer and secondary presentation', () => {
    const ui = loadSharedUi();
    for (const code of ['custom', 'agents', 'services', 'network']) {
        const markup = ui.inventory.createActionsMarkup({
            create:{action:`${code}:add`,label:'Ajouter <element>',id:'add'},
            transfers:{action:`${code}:transfer`},
            actions:[null,{action:`${code}:reset`,label:'Reinitialiser',disabled:true}],
        });
        assert.match(markup,/class="toolbar-btn primary-btn"/);
        assert.match(markup,/Ajouter &lt;element&gt;/);
        assert.ok(markup.indexOf(`${code}:add`) < markup.indexOf(`${code}:transfer`));
        assert.ok(markup.indexOf(`${code}:transfer`) < markup.indexOf(`${code}:reset`));
        assert.equal((markup.match(/Importer \/ Exporter/g) || []).length,1);
        assert.match(markup,/aria-haspopup="menu" aria-expanded="false"/);
        assert.match(markup,/data-action="[^"]+:reset"[^>]*disabled/);
    }
});

test('inventory sections render permitted capabilities once before search and filters', () => {
    const ui = loadSharedUi();
    const markup = ui.treeView.buildSectionMarkup({title:'Agents',searchId:'search',filtersMarkup:'<div id="filters"></div>',
        inventoryActions:{create:{action:'add',label:'Ajouter'},transfers:{action:'transfer'}},
        titleActionsMarkup:'<span>Compteur</span>',
    });
    assert.equal((markup.match(/data-action="add"/g) || []).length,1);
    assert.ok(markup.indexOf('data-action="add"') < markup.indexOf('id="search"'));
    assert.ok(markup.indexOf('data-action="add"') < markup.indexOf('id="filters"'));
    assert.match(markup,/shared-inventory-actions/);
    assert.match(markup,/Compteur/);
    assert.equal(ui.inventory.createActionsMarkup({}),'');
    const readOnly = ui.inventory.createActionsMarkup({transfers:{action:'export-menu'},actions:[{action:'reset',label:'Reset'}]});
    assert.doesNotMatch(readOnly,/primary-btn/);
    assert.match(readOnly,/export-menu/);
});
