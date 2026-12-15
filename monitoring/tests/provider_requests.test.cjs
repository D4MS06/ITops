const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const {loadSharedUi} = require("./shared_ui_test_helpers.cjs");

function suggestionInput(value) {
    const list = { replaceChildren() { this.innerHTML = ""; } };
    const help = {textContent:"Adresse principale"};
    return {
        value, list, getAttribute: () => "account-suggestions",
        ownerDocument: {getElementById: () => list},
        closest: () => ({querySelector: () => help}),
        addEventListener(event, callback) { this[event] = callback; },
    };
}

test("Les suggestions partagées filtrent dès la première lettre et échappent les valeurs", () => {
    const controls = loadSharedUi().formControls;
    const markup = controls.createFieldMarkup({id:"account", key:"account", inputType:"email", suggestions:true});
    assert.match(markup, /aria-controls="account-suggestions"/);
    assert.match(markup, /id="account-suggestions" class="shared-field-suggestions"/);
    const input = suggestionInput("A");
    const values = ['a"><b>@example.org', "bob@example.org"];
    controls.setFieldSuggestions(input, values);
    assert.match(input.list.innerHTML, /&lt;b&gt;/);
    assert.doesNotMatch(input.list.innerHTML, /bob|<b>/);
    input.value = "";
    controls.setFieldSuggestions(input, values);
    assert.equal(input.list.innerHTML, "");
});

test("Les comptes proposés suivent l’action et la saisie sans recharger l’inventaire", async () => {
    const source = fs.readFileSync(path.join(__dirname, "..", "web", "portal.js"), "utf8");
    const code = source.slice(source.indexOf("function providerAccountChoices("), source.indexOf("const providerSelections ="));
    const input = suggestionInput("AL");
    const form = {elements:{account_address:input}, dataset:{actionCode:"delete"}, isConnected:true};
    const items = [
        ["alice", "Actif"], ["alex", "A supprimer"], ["alan", "Supprime"], ["cal", "Actif"],
        ["albert", "Actif"], ["ALBERT", "Actif"],
    ].map(([name, status]) => ({values:{address:name+"@example.org", status, alias:"alias@example.org"}}));
    let loads = 0;
    const context = {
        window: {NMPSharedUi:loadSharedUi()}, hasNoCodeServicePermission: () => true,
        fetchAllNoCodeServiceRecords: async () => { loads++; return {items}; },
    };
    vm.runInNewContext(code, context);
    const refresh = context.bindProviderAccountSuggestions(form);
    refresh();
    await new Promise(resolve => setImmediate(resolve));
    assert.match(input.list.innerHTML, /alex@example.org/);
    assert.match(input.list.innerHTML, /alice@example.org/);
    assert.doesNotMatch(input.list.innerHTML, /alan|alias|albert|cal/);
    for (const action of ["reset_password", "add_alias"]) {
        form.dataset.actionCode = action;
        refresh();
        assert.match(input.list.innerHTML, /<button .*value="alice@example.org"/);
        assert.doesNotMatch(input.list.innerHTML, /alex@example.org/);
    }
    input.value = "B";
    input.input();
    assert.match(input.list.innerHTML, /Aucune correspondance/);
    input.value = "alice@example.org";
    input.input();
    assert.equal(input.list.hidden, true);
    assert.equal(loads, 1);
});

test("Une nouvelle saisie relance les suggestions après une erreur réseau", async () => {
    const source = fs.readFileSync(path.join(__dirname, "..", "web", "portal.js"), "utf8");
    const code = source.slice(source.indexOf("function providerAccountChoices("), source.indexOf("const providerSelections ="));
    const input = suggestionInput("a");
    const form = {elements:{account_address:input}, dataset:{actionCode:"delete"}, isConnected:true};
    let attempts = 0;
    const context = {
        window: {NMPSharedUi:loadSharedUi()}, hasNoCodeServicePermission: () => true,
        fetchAllNoCodeServiceRecords: async () => {
            if (++attempts === 1) throw new Error("offline");
            return {items:[{values:{address:"alice@example.org", status:"Actif"}}]};
        },
    };
    vm.runInNewContext(code, context);
    context.bindProviderAccountSuggestions(form)();
    await new Promise(resolve => setImmediate(resolve));
    input.value = "al";
    input.input();
    await new Promise(resolve => setImmediate(resolve));
    assert.match(input.list.innerHTML, /alice@example.org/);
    assert.equal(attempts, 2);
});

function providerForm(requestJson, options = {}) {
    const source = fs.readFileSync(path.join(__dirname, "..", "web", "portal.js"), "utf8");
    const code = source.slice(source.indexOf("function providerRequestPayload("), source.indexOf("const providerSelections ="))
        + source.slice(source.indexOf("function selectedProviderPayload("),
        source.indexOf("async function handleProviderRequestDecision("));
    const send = { disabled: true }, feedback = {}, preview = {};
    const form = {
        dataset: {actionCode:"delete"}, fields: {}, isConnected: true, reportValidity: () => true,
        elements: { template_code: { value: "template" } },
        querySelector: key => key.includes("submit") ? send : key.includes("feedback") ? feedback : preview,
    };
    const context = {
        requestJson, providerSelections: new WeakMap(),
        FormData: class {
            constructor(form) { this.fields = form.fields; }
            get(name) { return this.fields[name]; }
        },
        PROVIDER_MAIL_ACTION_LABELS: {delete: "Suppression"},
        confirmBatchAction: async () => true, escapeHtml: String, normalizeErrorMessage: String,
        openProviderRequestsModal: async () => { throw new Error("refresh failed"); },
        showAppSaveFeedback: result => { feedback.textContent = result.message; },
        markModalImpactedViewsDirty: () => {},
        closeModalWithContextBack: async () => {},
        showItopsConfirm: async () => true,
        ...options,
    };
    vm.runInNewContext(code, context);
    return { form, send, feedback, preview, ...context };
}

test("La saisie manuelle conserve la fiche identifiée par l’aperçu jusqu’à une modification", async () => {
    const calls = [];
    const ui = providerForm(async (url, options) => {
        calls.push(JSON.parse(options.body));
        return { record_id: "mail-1" };
    });
    ui.form.fields.account_address = "alice@example.org";
    await ui.previewProviderRequest(ui.form);
    assert.match(ui.preview.innerHTML, /alice@example.org/);
    assert.match(ui.preview.innerHTML, /À supprimer/);
    ui.invalidateProviderPreview(ui.form);
    assert.equal(ui.form.dataset.matchedId, undefined);
    await ui.submitProviderRequest(ui.form);
    assert.equal(calls.length, 1);
    await ui.previewProviderRequest(ui.form);
    await ui.submitProviderRequest(ui.form);
    assert.equal(calls[2].record_id, "mail-1");
    assert.equal(calls[2].account_address, "alice@example.org");
});

test("Une sélection donne un aperçu et une demande unique pour toutes les adresses", async () => {
    const calls = [];
    const ui = providerForm(async (url, options) => {
        const payload = JSON.parse(options.body);
        calls.push([url, payload.targets]);
        return { body: payload.targets.map(item => item.target_value).join("\n") };
    });
    const targets = ["1", "2", "3"].map(id => ({record_id:id, target_value:id + "@example.org"}));
    ui.providerSelections.set(ui.form, targets);
    await ui.previewProviderRequest(ui.form);
    assert.match(ui.preview.innerHTML, /3@example.org/);
    await ui.submitProviderRequest(ui.form);
    await ui.submitProviderRequest(ui.form);
    assert.deepEqual(calls, [["/provider-requests/preview", targets], ["/provider-requests", targets]]);
    assert.equal(ui.send.disabled, true);
});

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

test("OK revient à la liste sans ouvrir le suivi après confirmation nominative", async () => {
    const events = [];
    const ui = providerForm(async () => ({provider_name:"Prestataire A"}), {
        showItopsConfirm: async options => { events.push(options.message, options.confirmLabel, options.linkLabel); return true; },
        closeModalWithContextBack: async () => events.push("retour"),
    });
    await ui.previewProviderRequest(ui.form);
    assert.deepEqual(events, []);
    await ui.submitProviderRequest(ui.form);
    assert.deepEqual(events, ["Votre demande a bien été envoyée au prestataire Prestataire A.", "OK", "Voir le suivi", "retour"]);
});

test("Voir le suivi cible uniquement les demandes envoyées", async () => {
    for (const grouped of [false, true]) {
        let message, focus;
        const ui = providerForm(async () => ({id:"r1", followup_ids:["r1","r2"], recipient:"support@example.org"}), {
            showItopsConfirm: async options => { message = options.message; return "link"; },
            openProviderRequestsModal: async (_, options) => { focus = options; },
        });
        if (grouped) ui.providerSelections.set(ui.form, ["a", "b"].map(record_id => ({record_id, target_value:record_id+"@example.org"})));
        await ui.previewProviderRequest(ui.form);
        await ui.submitProviderRequest(ui.form);
        assert.match(message, /support@example.org/);
        assert.equal(focus.focusRequestId, grouped ? "" : "r1");
        assert.deepEqual([...focus.focusRequestIds], grouped ? ["r1","r2"] : []);
    }
});

test("Un échec d’envoi ne déclenche aucune confirmation", async () => {
    let confirmed = false;
    const ui = providerForm(async url => {
        if (url === "/provider-requests") throw new Error("SMTP");
        return {};
    }, {showItopsConfirm: async () => { confirmed = true; }});
    await ui.previewProviderRequest(ui.form);
    await ui.submitProviderRequest(ui.form);
    assert.equal(confirmed, false);
    assert.equal(ui.feedback.textContent, "SMTP");
});

test("Un suivi indisponible après envoi ne permet pas une seconde transmission", async () => {
    const calls = [];
    const ui = providerForm(async url => { calls.push(url); return {id:"r1"}; }, {
        showItopsConfirm: async () => "link",
    });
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
