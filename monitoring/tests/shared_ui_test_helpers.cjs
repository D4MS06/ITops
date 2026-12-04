const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

exports.loadSharedUi = (window = {}, document = {}) => {
    document.addEventListener ||= () => {};
    window.addEventListener ||= () => {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_api.js'), 'utf8'), { window }, { filename: 'shared_api.js' });
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_icons.js'), 'utf8'), { window }, { filename: 'shared_icons.js' });
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_ui.js'), 'utf8'), {
        window, document, FormData, queueMicrotask, Event,
        HTMLElement: class {}, HTMLInputElement: class {}, HTMLFormElement: class {}, Element: class {},
    }, { filename: 'shared_ui.js' });
    return window.NMPSharedUi;
};
