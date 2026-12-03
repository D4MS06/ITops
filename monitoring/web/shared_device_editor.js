(function () {
    "use strict";

    const RESERVED_FIELDS = new Set(["name", "ip", "description", "notify", "config_saved", "type", "device_subtype", "id_teamviewer", "action_double_click", "action_default_by_os", "web_url", "ssh_user", "device_login", "device_password", "web_direct_no_proxy"]);

    function text(value) { return String(value ?? ""); }
    function escapeHtml(value) { return text(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;"); }
    function field({ key, label, value = "", kind = "text", choices = [], wide = false, placeholder = "", uncheckedValue }) {
        return window.NMPSharedUi.createFieldMarkup({ key, label, value, inputType: kind, options: kind === "choice" ? choices : null, wide, placeholder, uncheckedValue, escapeHtml });
    }

    function schemaFieldKeys(schema) {
        return new Set((Array.isArray(schema?.fields) ? schema.fields : []).map((item) => text(item?.field_key).trim().toLowerCase()));
    }

    function actions(schema, device) {
        return window.NMPRemoteActions?.actionsForDevice(schema, device) || [];
    }

    function fieldsMarkup(device, schema, options = {}) {
        const current = device || {};
        const keys = schemaFieldKeys(schema);
        const remoteActions = actions(schema, current);
        const builtinTargets = window.NMPRemoteActions?.builtinTargets(remoteActions) || new Set();
        const defaultAction = text(window.NMPRemoteActions?.configuredDefaultActionForDevice(schema, current)?.action_key);
        const customFields = (Array.isArray(schema?.fields) ? schema.fields : []).filter((item) => !RESERVED_FIELDS.has(text(item?.field_key).trim().toLowerCase()));
        const fields = [];
        if (text(options.mode).trim().toLowerCase() === "create") {
            const types = Array.isArray(options.deviceTypes) ? options.deviceTypes : [];
            fields.push(field({
                key: "device_type",
                label: "Type",
                value: current.device_type,
                kind: "choice",
                choices: types.map((item) => ({ value: item?.code, label: item?.label || item?.code })),
                wide: true,
            }));
        }
        fields.push(
            field({ key: "name", label: "Nom", value: current.name }),
            field({ key: "ip", label: "IP", value: current.ip }),
            field({ key: "description", label: "Description", value: current.description, kind: "textarea", wide: true }),
        );
        if (keys.has("type") || keys.has("device_subtype")) {
            const definition = (schema?.fields || []).find((item) => ["type", "device_subtype"].includes(text(item?.field_key).trim().toLowerCase()));
            const choices = text(definition?.options).split(",").map((value) => value.trim()).filter(Boolean);
            fields.push(field({ key: "device_subtype", label: text(definition?.label) || "Type / système", value: current.device_subtype, kind: choices.length ? "choice" : "text", choices }));
        }
        if (remoteActions.length) fields.push(field({ key: "action_double_click", label: "Action par défaut", value: defaultAction, kind: "choice", choices: remoteActions.map((item) => ({ value: item.action_key, label: item.label || window.NMPRemoteActions?.actionLabel(item.action_key) || item.action_key })) }));
        if (builtinTargets.has("teamviewer")) fields.push(field({ key: "id_Teamviewer", label: "ID TeamViewer", value: current.id_Teamviewer }));
        if (builtinTargets.has("web")) fields.push(field({ key: "web_url", label: "Adresse web", value: current.web_url, kind: "url" }));
        if (builtinTargets.has("web") && text(current.device_type).trim().toLowerCase() === "switch") fields.push(field({ key: "custom:web_direct_no_proxy", label: "Acces web direct (sans proxy)", value: current.custom_data?.web_direct_no_proxy, kind: "checkbox", wide: true }));
        if (builtinTargets.has("ssh")) fields.push(field({ key: "ssh_user", label: "Utilisateur SSH", value: current.ssh_user }));
        customFields.forEach((definition) => {
            const key = text(definition?.field_key).trim();
            if (!key) return;
            const kind = text(definition?.field_kind || "text").trim().toLowerCase();
            const choices = text(definition?.options).split(",").map((value) => value.trim()).filter(Boolean);
            fields.push(field({ key: `custom:${key}`, label: text(definition?.label) || key, value: current.custom_data?.[key] ?? definition?.default_value ?? "", kind: kind === "choice" && choices.length ? "choice" : (kind === "textarea" ? "textarea" : "text"), choices, wide: kind === "textarea" }));
        });
        return `<section data-shared-device-fields="true">${window.NMPSharedUi.formControls.createFormSectionMarkup({ title: "Informations de l’équipement", fields })}</section>`;
    }

    function remotePluginButtonsMarkup(device, schema) {
        const remote = window.NMPRemoteActions;
        const actions = remote?.pluginActionsForDevice(schema, device) || [];
        return actions.map((action) => {
            const builtin = action.target_value;
            const plugin = remote.pluginDefinitions.find((item) => item.key === builtin);
            const status = remote.webStatus(device, action);
            const available = builtin === "ssh"
                ? Boolean(remote.builtinActionUrl(device, "ssh"))
                : status.ok;
            const label = text(action.label || plugin?.title || remote.actionLabel(builtin)).trim();
            const title = available ? `Se connecter avec ${label}`
                : (builtin === "ssh" ? "Adresse IP manquante pour ouvrir SSH." : status.message);
            return window.NMPSharedUi.formControls.createActionButtonMarkup({
                className: "type-schema-action-tile device-remote-plugin", type: "button", label, title,
                data: { device_remote_action: action.action_key }, attrs: { "aria-label": title }, disabled: !available,
                iconHtml: `<span class="type-schema-action-badge">${escapeHtml(plugin?.badge || builtin.toUpperCase())}</span>`,
            });
        }).join("");
    }

    function sshLaunchMarkup(device) {
        const url = window.NMPRemoteActions?.builtinActionUrl(device, "ssh") || "";
        if (!url) return "";
        const host = text(device?.ip).trim();
        const user = text(device?.ssh_user).trim();
        const commandUser = /^[a-z0-9_.-]+$/i.test(user) ? user : "";
        const command = `ssh ${commandUser ? `${commandUser}@` : ""}${host}`;
        return `<section class="modal-section">
            <p>Connexion SSH a <strong>${escapeHtml(device?.name || host)}</strong>.</p>
            <p class="muted">Ouvre le client SSH installe sur ce poste, ou utilise cette commande dans un terminal :</p>
            <p><code>${escapeHtml(command)}</code></p>
        </section>
        <div class="modal-actions">
            <a class="primary-btn" href="${escapeHtml(url)}">Ouvrir le client SSH</a>
            <button class="toolbar-btn" type="button" data-action="modal:close">Fermer</button>
        </div>`;
    }

    function markup(device, schema, options = {}) {
        const current = device || {};
        const formId = text(options.formId || "shared-device-editor-form");
        const feedbackId = text(options.feedbackId || "shared-device-editor-feedback");
        const submitLabel = text(options.submitLabel || (text(options.mode).trim().toLowerCase() === "create" ? "Ajouter" : "Enregistrer"));
        const schemaSupportsNotifications = (Array.isArray(schema?.fields) ? schema.fields : [])
            .some((item) => text(item?.field_key).toLowerCase() === "notify");
        const notificationsEnabled = options.notificationsEnabled === undefined
            ? schemaSupportsNotifications
            : Boolean(options.notificationsEnabled);
        const notifyMarkup = notificationsEnabled
            ? field({ key: "notify", label: "Alertes changement actives", kind: "checkbox", value: current.notify, uncheckedValue: null })
            : "";
        const pluginButtons = options.remoteActionsEnabled ? remotePluginButtonsMarkup(current, schema) : "";
        const pluginMarkup = options.remoteActionsEnabled
            ? `<section class="inventory-subsection" data-device-remote-plugins="true" ${pluginButtons ? "" : "hidden"}><h4>Prise en main a distance</h4><div class="type-schema-plugin-catalog" data-device-remote-plugin-list="true">${pluginButtons}</div></section>`
            : "";
        const controls = window.NMPSharedUi.formControls;
        return `<form id="${escapeHtml(formId)}" class="modal-form" data-shared-device-editor="true">${pluginMarkup}${fieldsMarkup(current, schema, options)}<section data-device-access-credentials></section>${notifyMarkup}${controls.createFeedbackMarkup({ id: feedbackId, data: { feedback: "" } })}${controls.createModalActionsMarkup({ buttons: [{ preset: "cancel" }, { preset: "save", label: submitLabel }] })}</form>`;
    }

    function refreshFields(form, current, schema, options = {}) {
        const container = form.querySelector('[data-shared-device-fields="true"]');
        if (!container) return;
        container.outerHTML = fieldsMarkup(current, schema, options);
        const pluginList = form.querySelector('[data-device-remote-plugin-list="true"]');
        if (pluginList) {
            pluginList.innerHTML = remotePluginButtonsMarkup(current, schema);
            pluginList.closest('[data-device-remote-plugins="true"]').hidden = !pluginList.innerHTML;
        }
    }

    function payload(form, current) {
        const formData = new FormData(form);
        const customData = { ...(current?.custom_data || {}) };
        for (const [key, value] of formData.entries()) if (text(key).startsWith("custom:")) customData[text(key).slice(7)] = text(value);
        const valueFor = (name, fallback = "") => form.querySelector(`[name="${name}"]`)
            ? text(formData.get(name)).trim()
            : text(current?.[name] ?? fallback).trim();
        const result = {
            name: valueFor("name"), ip: valueFor("ip"), description: valueFor("description"),
            id_Teamviewer: valueFor("id_Teamviewer"), device_subtype: valueFor("device_subtype", current?.type), action_double_click: valueFor("action_double_click"),
            web_url: valueFor("web_url"), ssh_user: valueFor("ssh_user"),
            custom_data: customData, notify: form.querySelector('[name="notify"]')?.checked ?? Boolean(current?.notify ?? true), version_token: text(current?.version_token),
        };
        return result;
    }

    window.NMPSharedDeviceEditor = Object.freeze({ fieldsMarkup, remotePluginButtonsMarkup, sshLaunchMarkup, markup, refreshFields, payload });
}());
