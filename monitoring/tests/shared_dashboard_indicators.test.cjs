const assert = require('node:assert/strict');
const test = require('node:test');
const {loadSharedUi} = require('./shared_ui_test_helpers.cjs');

test('indicator lists use the source choices and submit stable values with escaped labels', () => {
    const ui = loadSharedUi();
    const fields = [{field_key:'status',label:'Statut',field_kind:'list',quick_filter:true,
        options:'ready; waiting\nready',option_labels:{ready:'Fonctionnel <OK>',waiting:'En attente'}}];
    const markup = ui.dashboard.createIndicatorEditorMarkup(fields,[{field:'status',value:'ready',label:'Fonctionnels'}]);
    assert.match(markup, /<select[^>]*name="dashboard_indicator_0_value"/);
    assert.match(markup, /value="ready" selected>Fonctionnel &lt;OK&gt;/);
    assert.match(markup, /value="waiting">En attente/);
    assert.doesNotMatch(markup, /<OK>/);
    assert.equal(ui.listValues.options(fields[0]).length,2);
});

test('indicator lists retain unavailable saved values without selecting a different value', () => {
    const markup = loadSharedUi().dashboard.createIndicatorEditorMarkup([
        {field_key:'status',field_kind:'list',quick_filter:true,options:'Actif,Inactif'},
    ],[{field:'status',value:'Ancien',label:'Anciens'}]);
    assert.match(markup, /value="Ancien" selected>Ancien \(valeur indisponible\)/);
    assert.match(markup, /value="Actif">Actif/);
});

test('free fields retain text and zero while an unused indicator has a disabled value', () => {
    const ui = loadSharedUi();
    const markup = ui.dashboard.createIndicatorEditorMarkup([
        {field_key:'quantity',field_kind:'number',quick_filter:true},
        {field_key:'password',field_kind:'list',quick_filter:true,options:'secret'},
    ],[{field:'quantity',value:0,label:'Sans stock'}]);
    assert.match(markup, /type="text"[^>]*name="dashboard_indicator_0_value"[^>]*value="0"/);
    assert.match(markup, /name="dashboard_indicator_1_value"[^>]*disabled/);
    assert.doesNotMatch(markup, /secret/);
    const values = {dashboard_indicator_0_field:'quantity',dashboard_indicator_0_value:'0',dashboard_indicator_0_label:'Sans stock'};
    const result = ui.dashboard.readIndicators({querySelector:selector=>selector === '[data-dashboard-indicator-editor]'
        ? {} : {value:values[selector.match(/name="([^"]+)"/)[1]] || ''}});
    assert.equal(result.length,1);
    assert.equal(result[0].value,'0');
});
