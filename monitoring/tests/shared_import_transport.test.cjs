const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture(fetch) {
    let alerts = 0;
    const window = {
        NMPSharedUi: { dialogs: { reportActionError: () => alerts++ } },
        FileReader: class {
            readAsDataURL() { this.result = 'data:text/csv;base64,bm9t'; this.onload(); }
        },
    };
    const context = { window, fetch };
    for (const file of ['shared_api.js', 'shared_import.js']) vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web', file), 'utf8'), context);
    return { api: window.NMPSharedImport, alerts: () => alerts };
}
const options = { file: { name: 'demo.csv' }, candidatePaths: ['/records/import', '/legacy/import'], headersFactory: () => ({ Authorization: 'Bearer fixture' }) };

test('import : les routes historiques ne sont essayées que sur 404/405 et le transport conserve le payload', async () => {
    const calls = [];
    const f = fixture(async (url, request) => {
        calls.push({ url, request });
        return calls.length === 1 ? { ok: false, status: 404, json: async () => ({ detail: 'Route absente' }) }
            : { ok: true, status: 200, json: async () => ({ created: 2 }) };
    });
    assert.equal((await f.api.postImport(options)).created, 2);
    assert.deepEqual(calls.map(c => c.url), options.candidatePaths);
    assert.equal(calls[1].request.headers.Authorization, 'Bearer fixture');
    assert.deepEqual(JSON.parse(calls[1].request.body), { filename: 'demo.csv', content_base64: 'bm9t' });
    assert.equal(f.alerts(), 0);
});

for (const status of [403, 413, 422, 500]) test(`import : un refus ${status} conserve son statut et ne rejoue aucune mutation`, async () => {
    let calls = 0;
    const f = fixture(async () => { calls++; return { ok: false, status, json: async () => ({ detail: status === 422 ? [{ loc: ['body', 'name'], msg: 'Nom requis' }] : 'Refus de démonstration' }) }; });
    await assert.rejects(f.api.postImport(options), error => {
        assert.equal(error.status, status);
        if (status === 422) assert.equal(error.fieldErrors.name, 'Nom requis');
        if (status === 413) assert.match(error.message, /volumineux/);
        return true;
    });
    assert.equal(calls, 1);
    assert.equal(f.alerts(), 0);
});

test('export : un refus serveur bloque la lecture et la génération du fichier', async () => {
    const f = fixture(async () => ({ ok: false, status: 403, json: async () => ({ detail: 'Export interdit' }) }));
    const forbidden = () => { throw Error('Les données ne doivent pas être lues'); };
    await assert.rejects(f.api.downloadTreeViewExport({ resourceCode: 'demo', tree: { getVisibleRows: forbidden, getVisibleColumns: forbidden } }), error => error.status === 403);
});
