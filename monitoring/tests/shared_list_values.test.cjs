const assert = require('node:assert/strict');
const test = require('node:test');
const { loadSharedUi } = require('./shared_ui_test_helpers.cjs');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

test('list labels follow the current source while values remain stable', () => {
    const ui = loadSharedUi();
    const field = { option_labels: { ecole: 'École, primaire' } };
    assert.equal(ui.listValues.label(field, 'ecole'), 'École, primaire');
    field.option_labels.ecole = 'Écoles municipales';
    assert.equal(ui.listValues.label(field, 'ecole'), 'Écoles municipales');
    assert.equal(ui.listValues.label(field, 'missing'), 'missing');
    assert.equal(ui.listValues.label({}, 'Actif'), 'Actif');
    assert.equal(ui.listValues.label(field, ''), '');
});

test('inventory controls show escaped labels and submit stable entity codes', () => {
    const source = fs.readFileSync(path.join(__dirname, '../web/portal.js'), 'utf8');
    const scope = {
        window: { NMPSharedUi: loadSharedUi() },
        escapeHtml: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;'),
        normalizeNoCodeKind: value => value,
        createActionButtonMarkup: () => '',
    };
    for (const name of ['parseNoCodeOptions', 'formatNoCodeRecordDisplayValue', 'buildNoCodeInlineRecordControl', 'buildNoCodeBatchFieldUpdateMarkup']) {
        const start = source.indexOf(`function ${name}(`);
        const end = source.indexOf('\n}', start) + 2;
        vm.runInNewContext(source.slice(start, end), scope);
    }
    const column = { field_key: 'entite', kind: 'list', options: 'ecole,mairie', option_labels: { ecole: 'École <primaire>' } };
    const inline = scope.buildNoCodeInlineRecordControl({}, column, 'ecole');
    assert.match(inline, /value="ecole" selected>École &lt;primaire&gt;/);
    assert.doesNotMatch(inline, /<primaire>|shared-field-label|data-field-error/);
    assert.match(inline, /aria-label="Modifier entite"/);
    assert.match(inline, /data-no-code-inline-field="entite"/);
    assert.match(inline, /data-original-value="ecole"/);
    const batch = scope.buildNoCodeBatchFieldUpdateMarkup({ column, selectedRows: [{ id: 'one' }] });
    assert.match(batch, /value="ecole">École &lt;primaire>/);
    assert.equal(scope.formatNoCodeRecordDisplayValue('ecole', column), 'École <primaire>');
});

test('batch field editing opens with the tree selection and rejects an empty selection', async () => {
    const source = fs.readFileSync(path.join(__dirname, '../web/portal.js'), 'utf8');
    const context = {service:{code:'copieurs'}};
    const selected = [{id:'copieur-1'}, {id:'copieur-2'}];
    const scope = {
        state:{noCodeServiceRecordContext:context},
        noCodeRecordColumns:()=>[{field_key:'entite',label:'Entité',kind:'list',batch_editable:true}],
        noCodeSelectedRecordRows:()=>selected,
        buildNoCodeBatchFieldUpdateMarkup:()=>'<form></form>',
        openModal:()=>{},
    };
    const start = source.indexOf('async function openNoCodeBatchFieldUpdateModal(');
    vm.runInNewContext(source.slice(start, source.indexOf('\n}', start) + 2), scope);
    await scope.openNoCodeBatchFieldUpdateModal('entite');
    assert.equal(scope.state.noCodeBatchFieldUpdate.selectedRows, selected);
    const explicit = [{id:'copieur-3'}];
    await scope.openNoCodeBatchFieldUpdateModal('entite', explicit);
    assert.equal(scope.state.noCodeBatchFieldUpdate.selectedRows, explicit);
    await assert.rejects(scope.openNoCodeBatchFieldUpdateModal('entite', []), /introuvable/);
    await assert.rejects(scope.openNoCodeBatchFieldUpdateModal('inconnu'), /introuvable/);
    scope.noCodeSelectedRecordRows = ()=>[];
    await assert.rejects(scope.openNoCodeBatchFieldUpdateModal('entite'), /introuvable/);
});
