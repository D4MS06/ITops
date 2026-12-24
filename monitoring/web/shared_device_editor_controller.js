(function () {
    "use strict";

    function text(value) {
        return String(value ?? "").trim();
    }

    async function openTerminalConfig({form, credentialRepository, typeCode, id, normalizeErrorMessage, onSaved}) {
        const config = await credentialRepository.terminalConfig(typeCode, id);
        if (!form.isConnected) return;
        const ui = window.NMPSharedUi;
        const field = ui.createFieldMarkup;
        const roles = config.eligible_roles;
        const modal = ui.shell.createChildModal({
            title: "Configurer le terminal SSH",
            width: "min(620px, calc(100vw - 40px))",
            bodyMarkup: `<form class="modal-form">
                ${field({ key: "address", label: "Adresse enregistrée", value: config.address, readOnly: true })}
                ${field({ key: "port", label: "Port SSH", inputType: "number", value: config.port, required: true })}
                ${field({ key: "hostKey", label: "Clé publique de l’hôte", value: config.approved_key, multiline: true,
                    help: "Utilisez la clé OpenSSH vérifiée par un canal indépendant. Ne collez jamais de clé privée." })}
                ${field({ key: "policy", label: "Autre technicien connecté", inputType: "select", value: config.policy,
                    options: [{ value: "confirm", label: "Demander confirmation" }, { value: "deny", label: "Refuser" },
                              { value: "allow", label: "Autoriser" }] })}
                ${roles.map((role, i) => field({ key: "role_" + i, label: "Autoriser le rôle " + role,
                    inputType: "checkbox", uncheckedValue: null, checked: config.roles.includes(role) })).join("")}
                ${field({ key: "enabled", label: "Activer avec le compte SSH enregistré", inputType: "checkbox", uncheckedValue: null,
                    checked: config.enabled, help: roles.length ? "Enregistrez le compte avant l’activation."
                        : "Aucun rôle ne dispose du droit Ouvrir un terminal SSH." })}
                ${ui.formControls.createFeedbackMarkup({ data: { feedback: "" } })}
                ${ui.formControls.createModalActionsMarkup({ buttons: [{ preset: "cancel" }, { preset: "save" }] })}
            </form>`,
        });
        const child = modal.body.querySelector("form");
        ui.formControls.createController({ form: child, normalizeErrorMessage, onSubmit: async () => {
            const inputs = child.elements;
            const values = {
                version_token: config.version_token, port: Number(inputs.port.value),
                policy: inputs.policy.value, approved_key: inputs.hostKey.value.trim(),
                enabled: inputs.enabled.checked, roles: roles.filter((_, i) => inputs["role_" + i].checked),
            };
            if (values.enabled && (!values.roles.length || !values.approved_key)) {
                throw new Error("Choisissez au moins un rôle et renseignez la clé publique de l’hôte.");
            }
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt: { title: "Confirmer la configuration SSH", submit: "Enregistrer",
                    help: "Confirmez votre mot de passe de session pour modifier les autorisations SSH." },
                request: password => credentialRepository.saveTerminalConfig(typeCode, id, { ...values, session_password: password }),
            });
            if (!result) return;
            modal.close("saved");
            ui.notifications.show({ kind: "success", message: "Configuration SSH enregistrée." });
            await onSaved?.(values);
        } });
    }

    async function openPersonalSSH({form, credentialRepository, typeCode, id, name, normalizeErrorMessage, onSaved, wizard=false, managed=false, onPrepare, collectionAddress}) {
        const config = await credentialRepository.terminalConfig(typeCode, id);
        if (!form.isConnected) return;
        const ui = window.NMPSharedUi;
        const field = ui.createFieldMarkup;
        if (collectionAddress && config.address !== collectionAddress)
            throw Error("Adresse SSH modifiée. Actualisez les affectations.");
        const roles = config.eligible_roles;
        const levels = {deny:"interdit",user:"standard",admin:"administrateur"};
        const needsKey = !config.enrollment_key && roles.some(role =>
            ["user","admin"].includes(config.inherited?.[role]));
        const modal = ui.shell.createChildModal({
            title: (wizard ? "Configurer l’accès SSH · " : "Comptes nominatifs Linux et élévation · ") + name,
            bodyMarkup: `<form class="modal-form">
                ${config.pending_roles?.length ? "<p>Changement de périmètre. Enregistrer valide les nouvelles règles héritées pour cet équipement.</p>" : ""}
                ${config.scope ? field({key:"sshScope",label:"Type / OS / site / VLAN / groupe",readOnly:true,
                    value:["dtype","os","site","vlan","group"].map(key=>config.scope[key] || "—").join(" / ")}) : ""}
                <p>Choisissez les rôles qui auront un compte Linux individuel à leur première connexion. Un rôle nominatif ne peut pas partager un compte sur cette cible.</p>
                ${roles.map((role, i) => field({key:"personal_" + i, label:config.role_admin?.includes(role) ? role + " · élévation par le rôle si autorisé" : role,inputType:"select",
                    options:[{value:"none",label:"Hériter · " + (levels[config.inherited?.[role]] || "aucune règle")},{value:"deny",label:"Interdit"},{value:"user",label:"Compte standard"},
                        ...(config.admin_eligible.includes(role) || config.personal_roles[role] === true ? [{value:"admin",label:"Compte standard et élévation administrateur"}] : [])],
                    value:config.denied_roles?.includes(role) ? "deny" : config.personal_roles[role] === true ? "admin" :
                        config.personal_roles[role] === false ? "user" : "none"})).join("")}
                ${wizard ? field({key:"prepareLinux",label:managed ? "Réparer et vérifier les accès Linux" : "Préparer et vérifier les accès Linux",
                    inputType:"checkbox",uncheckedValue:null,checked:!managed,
                    help:collectionAddress ? "Pour la collecte, votre rôle doit autoriser l’élévation. La préparation vérifie sudo restreint et conserve les accès de secours." :
                        "Avec un rôle nominatif, ITops proposera la préparation après enregistrement. L’activation de l’accès root par clé reste à confirmer."})
                    : field({key:"publicKey",label:"Clé publique d’inscription",readOnly:true,
                        multiline:true,value:config.enrollment_key || "Disponible après le premier enregistrement."})}
                <p>Interdit bloque l’accès par ITops. Hériter réapplique les politiques ou, en leur absence, les accès partagés. Les comptes déjà créés restent sur le serveur.</p>
                ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}
            </form>`,
        });
        const child = modal.body.querySelector("form");
        ui.formControls.createController({form:child, normalizeErrorMessage, onSubmit:async()=>{
            const selected = roles.map((role,i)=>[role,child.elements["personal_"+i].value]);
            const assignments = Object.fromEntries(selected.filter(([,mode])=>mode==="user" || mode==="admin")
                .map(([role,mode])=>[role,mode==="admin"]));
            const denied_roles = selected.filter(([,mode])=>mode==="deny").map(([role])=>role);
            const prepare = needsKey && selected.some(([role,mode])=>mode==="none" &&
                ["user","admin"].includes(config.inherited?.[role]));
            const transfer = wizard ? Object.keys(assignments).filter(role=>config.roles?.includes(role)) : [];
            const run = wizard && child.elements.prepareLinux.checked && selected.some(([role,mode])=>
                ["admin","user"].includes(mode==="none" ? config.inherited?.[role] : mode));
            const unchanged = selected.every(([role,mode])=>mode===(config.denied_roles?.includes(role) ? "deny" :
                config.personal_roles[role] === true ? "admin" : config.personal_roles[role] === false ? "user" : "none"));
            if (run && unchanged && config.enrollment_key && !config.pending_roles?.length && !transfer.length) {
                modal.close("saved");
                return onPrepare();
            }
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title:"Confirmer les accès nominatifs",help:transfer.length
                    ? "Retirer du compte partagé principal les rôles " + transfer.join(", ") + " et les passer en accès nominatif ? Le compte de secours et ses identifiants sont conservés. L’accès nominatif peut rester indisponible jusqu’à la fin de la préparation."
                    : "Saisissez votre mot de passe ITops.",submit:transfer.length ? "Transférer et enregistrer" : "Enregistrer"},
                request:session_password=>credentialRepository.savePersonalSSH(typeCode,id,{
                    session_password,denied_roles,prepare,transfer_primary:Boolean(transfer.length),roles:assignments,version_token:config.version_token}),
            });
            if (!result) return;
            modal.close("saved");
            ui.notifications.show({kind:"success",message:"Accès nominatifs enregistrés."});
            if (!collectionAddress || !run) await onSaved?.();
            if (wizard) {
                if (run && form.isConnected) await onPrepare();
                return;
            }
            if (!config.enrollment_key && (prepare || Object.keys(assignments).length)) {
                await openPersonalSSH({form, credentialRepository, typeCode, id, name, normalizeErrorMessage, onSaved});
            }
        }});
    }

    function create({ repository, workflow, editor = window.NMPSharedDeviceEditor, normalizeErrorMessage = (message) => text(message) || "Erreur inconnue." } = {}) {
        if (!repository || typeof repository.load !== "function" || typeof repository.loadSchema !== "function") {
            throw new Error("Le repository d'équipements ne respecte pas le contrat de lecture.");
        }
        if (!workflow || typeof workflow.updateDevice !== "function") {
            throw new Error("Le workflow d'équipements ne respecte pas le contrat de mise à jour.");
        }
        if (!editor || typeof editor.markup !== "function" || typeof editor.payload !== "function") {
            throw new Error("L'éditeur d'équipements ne respecte pas le contrat partagé.");
        }
        async function mountCredentials({ form, schema, getCurrent, typeCode, id, feedbackId, credentialRepository = repository, onCredentialsSaved }) {
            let credentialState = null;
            const credentialsSection = form.querySelector("[data-device-access-credentials]");
            let accessTree = null;
            let accessRows = [];
            function renderCredentials() {
                if (!credentialsSection || !credentialState) return;
                const targets = window.NMPRemoteActions?.builtinTargets(window.NMPRemoteActions?.actionsForDevice(schema, getCurrent()) || []) || new Set();
                const selected = window.NMPRemoteActions?.configuredDefaultActionForDevice(schema, getCurrent());
                const defaultAccess = String(selected?.target_value || "").toLowerCase();
                const byAccess = new Map((credentialState.items || []).map((item) => [item.access, item]));
                accessRows = [...targets].filter((access) => ["web", "ssh", "remote_desktop", "teamviewer"].includes(access)).map((access) => ({ ...(byAccess.get(access) || { access, login: "", has_password: false }), active: true, isDefault: access === defaultAccess }));
                for (const item of credentialState.items || []) if (!targets.has(item.access) && (item.login || item.has_password)) accessRows.push({ ...item, active: false });
                for (const account of credentialState.ssh_accounts || []) {
                    accessRows.push({...account, access:"ssh", active:targets.has("ssh"), isDefault:false});
                }
                accessRows.sort((a, b) => Number(b.access === defaultAccess) - Number(a.access === defaultAccess));
                if (accessTree) { accessTree.render(); return; }
                credentialsSection.replaceChildren();
                const heading = document.createElement("h4");
                heading.className = "inset-panel";
                heading.textContent = "Identifiants par accès";
                credentialsSection.append(heading);
                const table = document.createElement("table");
                table.className = "device-table inventory-table";
                const head = document.createElement("thead");
                const body = document.createElement("tbody");
                table.append(head, body);
                credentialsSection.append(table);
                class AccessTreeView extends window.NMPSharedUi.treeView.SharedTreeView {
                    constructor() {
                        super({ headElement: head, bodyElement: body, columnVisibility: false,
                            getRows: () => accessRows, getRowKey: (row) => row.account_id || row.access,
                            getColumns: () => [
                                { key: "access", label: "Accès", value: (row) => `${window.NMPRemoteActions?.actionLabel(row.access) || row.access}${row.isDefault ? " (par défaut)" : ""}${row.active ? "" : " (indisponible)"}` },
                                { key: "login", label: "Identifiant", value: (row) => row.access === "teamviewer" ? getCurrent().id_Teamviewer || "—" : row.login || "—" },
                                { key: "password", label: "Mot de passe", renderCell: (row) => row.has_password ? "•••••••• " : "—", actionIds: ["reveal"] },
                                { key: "actions", label: "Actions", actions: true, sortable: false },
                            ],
                            rowActions: [
                                { id: "reveal", icon: "reveal-password", title: "Afficher le mot de passe", columnOnly: true, visible: ([row]) => row.has_password && credentialState.can_reveal !== false },
                                { id: "edit", icon: "edit", title: "Modifier les identifiants", visible: ([row]) => !row.protected && credentialState.can_manage && row.active && row.access !== "teamviewer" },
                                { id: "hostTrust", icon: "ssh-terminal", title: "Vérification des empreintes SSH",
                                    visible: ([row]) => row.active && row.access === "ssh" && !row.account_id && Boolean(credentialState.can_configure_ssh) },
                                { id: "personalSSH", icon: "shield", title: "Comptes nominatifs Linux et élévation",
                                    visible: ([row]) => row.active && row.access === "ssh" && !row.account_id && Boolean(credentialState.can_manage_privileges) },
                                { id: "terminalConfig", icon: "settings", title: "Configurer le terminal SSH",
                                    visible: ([row]) => row.active && row.access === "ssh" && !row.account_id && Boolean(credentialState.can_configure_ssh) },
                                { id: "copy", icon: "copy", title: "Reprendre les identifiants existants", visible: ([row]) => !row.protected && credentialState.can_manage && row.active && row.access !== "teamviewer" && !row.account_id && !row.login && !row.has_password && credentialState.has_legacy_credentials },
                            ],
                            onTreeAction: ({ actionId, rows }) => handleAccessAction(actionId, rows[0]),
                        });
                    }
                }
                accessTree = new AccessTreeView();
                accessTree.render();
            }
            async function refreshCredentials() {
                credentialState = await credentialRepository.accessCredentials(typeCode, id);
                renderCredentials();
                await onCredentialsSaved?.();
            }

            async function handleAccessAction(actionId, item) {
                if (!item) return;
                const dialogs = window.NMPSharedUi.credentialDialogs;
                const feedback = form.querySelector(`#${feedbackId}`);
                try {
                    if (actionId === "hostTrust") return await window.NMPSharedTerminal.configureTrust(
                        credentialRepository, {device_type:typeCode,id,name:getCurrent().name});
                    if (actionId === "personalSSH") return await openPersonalSSH({
                        form, credentialRepository, typeCode, id, name:getCurrent().name, normalizeErrorMessage});
                    if (actionId === "terminalConfig") return await openTerminalConfig({form, credentialRepository, typeCode, id, normalizeErrorMessage});
                    if (actionId === "reveal") {
                        const result = await dialogs.requestWithSessionPassword({
                            request: (password) => credentialRepository.revealAccessCredentials(typeCode, id, item.access, password),
                        });
                        if (result) await dialogs.showPassword(result.device_password);
                        return;
                    }
                    if (actionId === "copy") {
                        const result = await dialogs.requestWithSessionPassword({
                            request: (password) => credentialRepository.copyLegacyCredentials(typeCode, id, item.access, password),
                        });
                        if (result) await refreshCredentials();
                        return;
                    }
                    if (actionId !== "edit") return;
                    const label = window.NMPRemoteActions?.actionLabel(item.access) || item.access;
                    const ui = window.NMPSharedUi;
                    const modal = window.NMPSharedUi.shell.createChildModal({
                        title: `Identifiants ${label}`,
                        width: "min(560px, calc(100vw - 40px))",
                        bodyMarkup: `<form class="modal-form">
                            ${ui.createFieldMarkup({ key: "login", label: "Identifiant", value: item.login || "", readOnly: Boolean(item.account_id) })}
                            ${ui.createFieldMarkup({ key: "password", label: "Mot de passe", value: "", inputType: "password", help: item.account_id ? "Nouveau mot de passe du compte SSH." : "Laisser le mot de passe vide pour le conserver." })}
                            ${ui.formControls.createFeedbackMarkup({ data: { feedback: "" } })}
                            ${ui.formControls.createModalActionsMarkup({ buttons: [{ preset: "cancel" }, { preset: "save" }] })}
                        </form>`,
                    });
                    const childForm = modal.body.querySelector("form");
                    childForm.elements.login.autocomplete = "off";
                    childForm.elements.password.autocomplete = "new-password";
                    ui.formControls.createController({ form: childForm, normalizeErrorMessage, onSubmit: async () => {
                        const data = { login: childForm.elements.login.value };
                        if (childForm.elements.password.value) data.password = childForm.elements.password.value;
                        if (item.account_id) {
                            if (!data.password) throw new Error("Saisissez le nouveau mot de passe.");
                            const result = await dialogs.requestWithSessionPassword({
                                prompt:{title:"Modifier le mot de passe SSH",submit:"Confirmer",help:"Confirmez votre mot de passe de session."},
                                request:session_password => credentialRepository.changeSshAccount(
                                    {dtype:typeCode,device_id:id}, {action:"password", session_password,
                                        account_id:item.account_id,version_token:item.version_token,password:data.password}),
                            });
                            if (!result) return;
                        } else {
                            await credentialRepository.saveAccessCredentials(typeCode, id, item.access, data, {errorPresentation:"inline"});
                        }
                        await refreshCredentials();
                        modal.close("saved");
                    }, onError: error => {
                        if (childForm.isConnected === false) ui.formControls.setFeedbackState(feedback, { kind: "error", message: normalizeErrorMessage(error.message) });
                    } });
                } catch (error) {
                    window.NMPSharedUi.formControls.setFeedbackState(feedback, { kind: "error", message: normalizeErrorMessage(error?.message) });
                }
            }
            if (credentialsSection && typeof credentialRepository.accessCredentials === "function") {
                try { credentialState = await credentialRepository.accessCredentials(typeCode, id); await renderCredentials(); }
                catch (error) { credentialsSection.innerHTML = window.NMPSharedUi.formControls.createFeedbackMarkup({ kind: "error", message: normalizeErrorMessage(error?.message || "Chargement des identifiants impossible.") }); }
            }

            return { render: renderCredentials };
        }

        async function openEdit({
            device,
            deviceType = device?.device_type,
            deviceId = device?.id,
            loadDevice = false,
            requestOptions = {},
            present,
            title,
            formId = "shared-device-editor-form",
            feedbackId = "shared-device-editor-feedback",
            width = "min(980px, calc(100vw - 40px))",
            notificationsEnabled,
            onRemoteAction,
            onRevealPassword,
            onSaved,
        } = {}) {
            const typeCode = text(deviceType);
            const id = text(deviceId);
            if (!typeCode || !id) {
                throw new Error("Équipement introuvable.");
            }
            if (typeof present !== "function") {
                throw new Error("Le présentateur de formulaire est requis.");
            }

            const [loadedDevice, schema] = await Promise.all([
                loadDevice ? repository.load(typeCode, id, requestOptions) : Promise.resolve(device),
                repository.loadSchema(typeCode, { requestOptions }),
            ]);
            let current = loadedDevice || repository.get?.(typeCode, id);
            if (!current) {
                throw new Error("Équipement introuvable.");
            }
            const modal = present({
                title: title || `Modifier ${text(current.name || current.ip || "l’équipement")}`,
                bodyMarkup: editor.markup(current, schema, { formId, feedbackId, notificationsEnabled, remoteActionsEnabled: typeof onRemoteAction === "function", passwordRevealEnabled: typeof onRevealPassword === "function" }),
                width,
            });
            const root = modal?.body;
            window.NMPCollectors?.attach(root, "device", typeCode, id);
            const form = root?.querySelector?.(`#${formId}`);
            if (!form || typeof form.addEventListener !== "function") {
                throw new Error("Le formulaire d'équipement est indisponible.");
            }

            const snmp = await window.NMPCollectors?.deviceMode?.(form,typeCode,id,current);
            const credentials = await mountCredentials({
                form, schema, getCurrent: () => current, typeCode, id, feedbackId,
                onCredentialsSaved: async () => onSaved?.(await repository.load(typeCode, id, requestOptions), current),
            });

            form.addEventListener("change", (event) => {
                const name = text(event?.target?.getAttribute?.("name"));
                if (name === "action_double_click") {
                    current = { ...current, ...editor.payload(form, current) };
                    credentials.render();
                    return;
                }
                if (name !== "device_subtype") return;
                current = { ...current, ...editor.payload(form, current), action_double_click: "" };
                editor.refreshFields(form, current, schema, { passwordRevealEnabled: typeof onRevealPassword === "function" });
                snmp?.render();
                credentials.render();
            });
            if (typeof onRemoteAction === "function") {
                form.addEventListener("click", async (event) => {
                    const button = event?.target?.closest?.("[data-device-remote-action]");
                    if (!button || button.disabled) return;
                    const draft = editor.payload(form, current);
                    const safeCurrent = { ...current };
                    delete safeCurrent.device_password;
                    const remoteDevice = {
                        ...safeCurrent,
                        name: draft.name,
                        ip: draft.ip,
                        device_subtype: draft.device_subtype,
                        id_Teamviewer: draft.id_Teamviewer,
                        web_url: draft.web_url,
                        ssh_user: draft.ssh_user,
                        custom_data: draft.custom_data,
                    };
                    try {
                        await onRemoteAction(remoteDevice, button.getAttribute("data-device-remote-action"), schema);
                    } catch (error) {
                        const feedback = form.querySelector(`#${feedbackId}`);
                        window.NMPSharedUi.formControls.setFeedbackState(feedback, { kind: "error", message: normalizeErrorMessage(error?.message || String(error || "")) });
                    }
                });
            }
            window.NMPSharedUi.formControls.createController({ form, feedback: form.querySelector(`#${feedbackId}`), normalizeErrorMessage,
                onSubmit: async () => {
                    const saved = await workflow.updateDevice(typeCode, id, editor.payload(form, current), { errorPresentation: "inline" });
                    await snmp?.save(id);
                    await onSaved?.(saved, current);
                    modal?.close?.("saved");
                },
            });
            return modal;
        }

        async function openCreate({
            device = {},
            deviceType = device?.device_type,
            deviceTypes = [],
            requestOptions = {},
            present,
            title = "Ajouter un équipement",
            canManageCredentials = false,
            formId = "shared-device-create-form",
            feedbackId = "shared-device-create-feedback",
            width = "min(980px, calc(100vw - 40px))",
            onSaved,
        } = {}) {
            if (typeof workflow.createDevice !== "function") {
                throw new Error("Le workflow d'équipements ne permet pas la création.");
            }
            if (typeof present !== "function") {
                throw new Error("Le présentateur de formulaire est requis.");
            }
            let current = { ...device, device_type: text(deviceType) };
            if (!current.device_type) {
                throw new Error("Type d'équipement manquant.");
            }

            const draftsByType = new Map();
            let drafts = new Map();
            draftsByType.set(current.device_type, drafts);
            let createdDevice = null;
            let draftMode;
            function draftItems() {
                return Array.from(drafts, ([access, values]) => ({
                    access, login: values.login, has_password: Boolean(values.password),
                }));
            }
            const draftRepository = {
                accessCredentials: async () => ({
                    items: draftItems(), can_manage: canManageCredentials, can_reveal: false,
                    has_legacy_credentials: false,
                }),
                saveAccessCredentials: async (_type, _id, access, values) => {
                    drafts.set(access, { ...drafts.get(access), ...values });
                },
            };

            async function render() {
                const schema = await repository.loadSchema(current.device_type, { requestOptions });
                const typeDefinition = (Array.isArray(deviceTypes) ? deviceTypes : [])
                    .find((item) => text(item?.code) === current.device_type);
                const notificationsEnabled = typeDefinition
                    ? Boolean(typeDefinition.monitoring_enabled)
                    : undefined;
                const modal = present({
                    title,
                    bodyMarkup: editor.markup(current, schema, { formId, feedbackId, mode: "create", deviceTypes, notificationsEnabled }),
                    width,
                });
                const form = modal?.body?.querySelector?.(`#${formId}`);
                if (!form || typeof form.addEventListener !== "function") {
                    throw new Error("Le formulaire d'équipement est indisponible.");
                }
                const snmp = await window.NMPCollectors?.deviceMode?.(form,current.device_type,"",current,draftMode);
                const credentialsEnabled = ["device_login", "device_password"].every((key) =>
                    (schema.fields || []).some((field) => field.field_key === key));
                const credentials = credentialsEnabled ? await mountCredentials({
                    form, schema, getCurrent: () => current, typeCode: current.device_type,
                    id: "", feedbackId, credentialRepository: draftRepository,
                }) : null;
                form.addEventListener("change", async (event) => {
                    if (form.dataset?.sharedFormBusy === "true" || createdDevice) return;
                    const field = text(event?.target?.getAttribute?.("name"));
                    if (field === "action_double_click" || field === "id_Teamviewer") {
                        current = { ...current, ...editor.payload(form, current) };
                        credentials?.render();
                        return;
                    }
                    if (!["device_type", "device_subtype"].includes(field)) return;
                    draftMode=snmp?.value;
                    const nextType = field === "device_type"
                        ? text(event.target.value)
                        : text(form.querySelector('[name="device_type"]')?.value || current.device_type);
                    if (!nextType) return;
                    const draft = editor.payload(form, current);
                    if (nextType !== current.device_type) {
                        if (!draftsByType.has(nextType)) draftsByType.set(nextType, new Map());
                        drafts = draftsByType.get(nextType);
                    }
                    current = {
                        ...current,
                        ...draft,
                        device_type: nextType,
                        action_double_click: field === "device_subtype" ? "" : draft.action_double_click,
                        custom_data: field === "device_type" ? {} : draft.custom_data,
                    };
                    await render();
                });
                window.NMPSharedUi.formControls.createController({ form, feedback: form.querySelector(`#${feedbackId}`), normalizeErrorMessage,
                    onSubmit: async () => {
                        createdDevice = createdDevice || await workflow.createDevice({
                            ...editor.payload(form, current),
                            device_type: current.device_type,
                        }, { errorPresentation: "inline" });
                        const targets = window.NMPRemoteActions?.builtinTargets(window.NMPRemoteActions?.actionsForDevice(schema, current) || []) || new Set();
                        for (const [access, values] of drafts) {
                            if (!targets.has(access)) continue;
                            await repository.saveAccessCredentials(createdDevice.device_type, createdDevice.id, access, values, { errorPresentation: "inline" });
                            drafts.delete(access);
                        }
                        await snmp?.save(createdDevice.id);
                        await onSaved?.(createdDevice, current);
                        draftsByType.clear();
                        modal?.close?.("saved");
                    }, onError: error => {
                        window.NMPSharedUi.formControls.setFeedbackState(form.querySelector(`#${feedbackId}`), { kind: "error", message: (createdDevice ? "Équipement créé. Réessayez pour terminer l’enregistrement des identifiants. " : "") + normalizeErrorMessage(error?.message || String(error || "")) });
                        if (createdDevice) {
                            for (const input of form.querySelectorAll("[data-shared-device-fields] input, [data-shared-device-fields] select, [data-shared-device-fields] textarea, [name=notify]")) input.disabled = true;
                        }
                    },
                });
                return modal;
            }

            return render();
        }

        return Object.freeze({ openEdit, openCreate });
    }

    window.NMPDeviceEditorController = Object.freeze({ create, openPersonalSSH, openTerminalConfig });
}());
