const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

function providerForm(requestJson) {
    const source = fs.readFileSync(path.join(__dirname, "..", "web", "portal.js"), "utf8");
    const code = source.slice(source.indexOf("function invalidateProviderPreview("),
        source.indexOf("async function handleProviderRequestDecision("));
    const send = { disabled: true }, feedback = {}, preview = {};
    const form = {
        dataset: {}, isConnected: true, reportValidity: () => true,
        elements: { template_code: { value: "template" } },
        querySelector: key => key.includes("submit") ? send : key.includes("feedback") ? feedback : preview,
    };
    const context = {
        requestJson, providerRequestPayload: () => ({}), escapeHtml: String, normalizeErrorMessage: String,
        openProviderRequestsModal: async () => { throw new Error("refresh failed"); },
        showAppSaveFeedback: result => { feedback.textContent = result.message; },
    };
    vm.runInNewContext(code, context);
    return { form, send, feedback, preview, ...context };
}

test("Une modification invalide aussi les erreurs des aperçus en attente", async () => {
    let reject;
    const ui = providerForm(() => new Promise((_, fail) => { reject = fail; }));
    const pending = ui.previewProviderRequest(ui.form);
    ui.invalidateProviderPreview(ui.form);
    reject(new Error("ancienne erreur"));
    await pending;
    assert.equal(ui.feedback.textContent, "");
    assert.equal(ui.send.disabled, true);
    assert.equal(ui.preview.hidden, true);
});

test("Un suivi indisponible après envoi ne permet pas une seconde transmission", async () => {
    const calls = [];
    const ui = providerForm(async url => { calls.push(url); return {}; });
    await ui.submitProviderRequest(ui.form);
    await ui.previewProviderRequest(ui.form);
    assert.equal(ui.send.disabled, false);
    await ui.submitProviderRequest(ui.form);
    await ui.previewProviderRequest(ui.form);
    await ui.submitProviderRequest(ui.form);
    assert.deepEqual(calls, ["/provider-requests/preview", "/provider-requests"]);
    assert.match(ui.feedback.textContent, /Demande envoyée/);
    assert.equal(ui.send.disabled, true);
});
