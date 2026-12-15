const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../web/portal.js"), "utf8").replaceAll("\r\n", "\n");

function load(name, context) {
    const match = source.match(new RegExp("(?:async )?function " + name + "\\([\\s\\S]*?\\r?\\n}\\r?\\n"));
    assert.ok(match, name);
    vm.runInNewContext(match[0], context);
}

test("les libellés de relance gardent leurs accents dans le résumé, les choix et les préréglages", () => {
    const fields = [];
    const context = {
        window: { NMPSharedUi: { createFieldMarkup: options => { fields.push(options); return options.label; } } },
        escapeHtml: value => String(value ?? ""),
        createActionButtonMarkup: options => options.label || "",
        createIconActionButtonMarkup: () => "",
        noCodeRelationDrafts: () => [],
        normalizeNoCodeKind: value => value || "text",
    };
    for (const name of ["triggerLabels", "actionLabels"]) {
        vm.runInNewContext(source.match(new RegExp("^const " + name + " = .*;", "m"))[0], context);
    }
    for (const name of ["noCodeAutomationMailTemplates", "noCodeReminderTemplateOptions", "noCodeAutomationTriggerSettings",
        "noCodeRecordDocumentEntries", "noCodeServiceDocumentFieldKey", "noCodeAutomationTriggerFieldOptions", "describeAutomationRule", "buildCompactNoCodeServiceAutomationsStepMarkup"]) {
        load(name, context);
    }
    const editor = { code: "quotes", fields: [], notificationTemplates: [], tile_config: { documents: {
        enabled: true, entries: [{ field_key: "quote", label: "Devis reçu", storage_root_id: "test" }],
    } }, automation_rules: [{ id: "reminder", trigger: { type: "mail_followup", offset_days: 7, calendar: "fr_national" },
        conditions: [], actions: [{ type: "request_mail_reminder", document_field_key: "quote" }] }] };
    const markup = context.buildCompactNoCodeServiceAutomationsStepMarkup(editor);
    assert.match(markup, /Suivi après un courrier envoyé/);
    assert.match(markup, /Proposer une relance à valider/);
    assert.match(markup, /J\+7 ouvrés, hors jours fériés français/);
    assert.doesNotMatch(markup, /apr\?s|envoy\?|relance \? valider|concern\?s|r\?gle|d\?j\?/);
    const scope = fields.find(field => field.key === "reminder_scope");
    assert.equal(scope.label, "Courriers concernés");
    assert.equal(scope.options[0].label, "Depuis l’activation de la règle");
    assert.equal(scope.options[1].label, "Inclure aussi les courriers déjà envoyés");
    const triggerOptions = () => fields.find(field => field.data?.automation_trigger).options;
    assert.equal(triggerOptions().some(option => option.value === "provider_creation_sent"), false);
    assert.match(markup, /Ajouter une action/);
    fields.length = 0;
    const email = context.buildCompactNoCodeServiceAutomationsStepMarkup({
        code: "emails", fields: [], automation_rules: [{id:"provider", enabled:true,
            trigger:{type:"provider_creation_sent"}, actions:[{type:"ensure_request_record"}]}],
    });
    assert.match(email, /Demande de création envoyée au prestataire/);
    assert.match(email, /Créer ou rattacher la fiche en attente/);
    assert.match(email, /Règle active/);
    assert.equal(triggerOptions().some(option => option.value === "provider_creation_sent"), true);
    assert.doesNotMatch(email, /Ajouter une action/);
});

test("les modèles de relance utilisent le catalogue approuvé sans devenir des e-mails automatiques", () => {
    const context = {};
    load("noCodeAutomationMailTemplates", context);
    load("noCodeReminderTemplateOptions", context);
    const editor = { code: "quotes", notificationTemplates: [
        { code: "letter", module_code: "quotes", task_type: "record:preview", is_active: true },
        { code: "other", module_code: "other", task_type: "record:preview", is_active: true },
        { code: "alert", module_code: "quotes", task_type: "generic:reminder", is_active: true },
    ] };
    assert.deepEqual(Array.from(context.noCodeAutomationMailTemplates(editor, { approval: true }), item => item.code), ["letter"]);
    assert.deepEqual(Array.from(context.noCodeAutomationMailTemplates(editor), item => item.code), ["alert"]);
    assert.ok(context.noCodeReminderTemplateOptions(editor, "unavailable").some(option => option.value === "unavailable"));
});

test("le TreeView partagé réserve les actions de relance aux utilisateurs qui peuvent modifier le module", async () => {
    let options, updated = true;
    const called = [];
    const context = {
        window: { NMPSharedUi: { treeView: { SharedTreeView: class { constructor(value) { options = value; } } } } },
        document: { getElementById: () => ({}) }, state: {},
        hasNoCodeServicePermission: () => updated,
        handleRecordReminderAction: async (...args) => called.push(args),
    };
    load("canUpdateRecordReminder", context);
    load("canUpdateEmailFollowup", context);
    const start = source.indexOf("class FollowupsTreeView extends");
    const end = source.indexOf("\nasync function openProviderRequestsModal", start);
    vm.runInNewContext(source.slice(start, end) + "\nnew FollowupsTreeView();", context);
    const row = { id: "reminder", module_code: "quotes", action_code: "record_mail_reminder", status: "awaiting_approval" };
    for (const id of ["reminder-prepare", "reminder-defer", "reminder-ignore"]) {
        const action = options.rowActions.find(action => action.id === id);
        assert.equal(action.visible([row]), true);
        updated = false;
        assert.equal(action.visible([row]), false);
        updated = true;
        assert.equal(action.visible([{ ...row, status: "sent" }]), false);
        assert.equal(action.visible([{ ...row, status: "deferred" }]), id !== "reminder-prepare");
    }
    await options.onTreeAction({ actionId: "reminder-prepare", rows: [row] });
    assert.equal(called[0][0], "prepare");
    assert.equal(called[0][1].id, "reminder");
    assert.equal(context.canUpdateEmailFollowup({ ...row, module_code: "emails", status: "sent" }), false);
});

test("l’éditeur conserve le calendrier, la date d’activation, la rubrique et le modèle de relance", () => {
    const start = source.indexOf("    const automationCards = Array.from(form.querySelectorAll");
    const end = source.indexOf("\n}\n\nfunction refreshNoCodeFieldDefaultChoices", start);
    assert.ok(start > 0 && end > start);
    const values = {
        "[data-automation-trigger]": "mail_followup", "[data-automation-offset]": "7",
        "[data-automation-calendar]": "fr_national", "[data-automation-scope]": "new",
        "[data-action-type]": "request_mail_reminder", "[data-reminder-document-field]": "quote",
        "[data-reminder-template]": "letter",
    };
    const control = selector => ({ value: values[selector] || "" });
    const card = {
        dataset: { automationRule: "r", edited: "true" }, querySelector: control,
        querySelectorAll: selector => selector === "[data-automation-action]" ? [{ querySelector: control }] : [],
    };
    const form = { querySelectorAll: selector => selector === "[data-automation-rule]" ? [card] : [] };
    const editor = { automation_rules: [{ id: "r", enabled: true, trigger: {
        type: "mail_followup", not_before: "2026-11-27T10:00:00+00:00",
    }, actions: [] }], validation_rules: [] };
    const context = { readLinkedRecordAction: () => ({}) };
    vm.runInNewContext("function sync(form, editor) {" + source.slice(start, end) + "\n}", context);
    context.sync(form, editor);
    const rule = editor.automation_rules[0];
    assert.equal(rule.trigger.calendar, "fr_national");
    assert.equal(rule.trigger.not_before, "2026-11-27T10:00:00+00:00");
    assert.equal(rule.actions[0].document_field_key, "quote");
    assert.equal(rule.actions[0].template_code, "letter");
});
