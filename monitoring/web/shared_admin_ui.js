(function () {
    function normalizeText(value) {
        return String(value || "").trim();
    }

    const ROLE_PERMISSION_TEMPLATES = Object.freeze({
        none: Object.freeze([]),
        business_manager: Object.freeze(["read", "create", "update", "delete", "import", "export"]),
        technician: Object.freeze(["read", "create", "update", "credentials_view", "credentials_manage"]),
        reader: Object.freeze(["read"]),
    });
    const ROLE_PERMISSION_COLUMNS = Object.freeze([
        ["read", "Lecture"], ["create", "Creer"], ["update", "Modifier"], ["delete", "Supprimer"],
        ["import", "Importer"], ["export", "Exporter"], ["credentials_view", "Voir secrets"],
        ["credentials_manage", "Gerer secrets"], ["configure", "Configurer"],
        ["notifications_followup", "Recevoir les notifications de suivi"],
    ]);
    const INVENTORY_PERMISSION_COLUMNS = Object.freeze([
        ...ROLE_PERMISSION_COLUMNS,
        ["ssh_connect", "Ouvrir un terminal SSH"],
        ["ssh_elevate", "Passer administrateur dans le terminal SSH"],
        ["ssh_role_admin", "Élévation sur tout le périmètre du rôle"],
        ["ssh_manage_privileges", "Configurer les accès nominatifs et sudo"],
        ["ssh_manage_keys", "Gerer les cles SSH"],
        ["ssh_deploy_keys", "Deployer les cles SSH"],
        ["ssh_verify_hosts", "Valider les empreintes SSH"],
    ]);
    const SSH_LEVELS = [
        {value:"none", label:"Aucun accès SSH", rights:[]},
        {value:"ssh_connect", label:"Standard · sans élévation", rights:["ssh_connect"]},
        {value:"ssh_role_admin", label:"Avec privilèges sur les serveurs autorisés", rights:["ssh_connect","ssh_elevate","ssh_role_admin"]},
        {value:"ssh_elevate", label:"Élévation selon les politiques des équipements", rights:["ssh_connect","ssh_elevate"]},
    ];
    const sshLevelRights = new Set(SSH_LEVELS.flatMap(level=>level.rights));
    function sshLevelFor(permissions) {
        const rights = new Set(permissions);
        return SSH_LEVELS.find(level=>Array.from(sshLevelRights).every(code=>rights.has(code)===level.rights.includes(code)))?.value || "legacy";
    }
    function permissionColumns(moduleCode) {
        if (moduleCode === "module_builder") return CUSTOM_MODULE_PERMISSION_COLUMNS;
        if (moduleCode === "network_equipment") return INVENTORY_PERMISSION_COLUMNS;
        return ROLE_PERMISSION_COLUMNS;
    }
    const CUSTOM_MODULE_PERMISSION_COLUMNS = Object.freeze([
        ["create", "Créer des modules personnalisés"],
        ["update", "Modifier ses modules personnalisés"],
        ["delete", "Supprimer ses modules personnalisés"],
    ]);

    function permissionsForProfile(moduleCode, profile) {
        const supported = permissionColumns(moduleCode).map(([code]) => code);
        if (profile === "administrator") return supported;
        if (!Object.hasOwn(ROLE_PERMISSION_TEMPLATES, profile)) return null;
        return ROLE_PERMISSION_TEMPLATES[profile].filter(code => supported.includes(code));
    }

    function asArray(value) {
        return Array.isArray(value) ? value : [];
    }

    function htmlEscapeFactory(escapeHtml) {
        if (typeof escapeHtml === "function") {
            return escapeHtml;
        }
        return window.NMPSharedApi.escapeHtml;
    }

    function fieldMarkupFactory(createFieldMarkup, escapeHtml) {
        return typeof createFieldMarkup === "function" ? createFieldMarkup : (key, label, value, wide = false) => window.NMPSharedUi.createFieldMarkup({ key, label, value, wide, escapeHtml });
    }

    function actionButtonFactory(escapeHtml) {
        return (options = {}) => window.NMPSharedUi.formControls.createActionButtonMarkup({ ...options, escapeHtml, escapeAttribute: escapeHtml });
    }

    function iconActionButtonFactory(escapeHtml) {
        return (options = {}) => window.NMPSharedUi.formControls.createIconActionButtonMarkup({ ...options, escapeHtml, escapeAttribute: escapeHtml });
    }

    function modalActionsFactory(escapeHtml) {
        return (options = {}) => window.NMPSharedUi.formControls.createModalActionsMarkup({ ...options, escapeHtml, escapeAttribute: escapeHtml });
    }

    function buildRolesModalMarkup(options = {}) {
        const escapeHtml = htmlEscapeFactory(options.escapeHtml);
        const createActionButton = actionButtonFactory(escapeHtml);
        return `
            <section class="modal-section">
                <div class="section-head">
                    <h3>Roles</h3>
                    ${createActionButton({
                        preset: "add",
                        type: "button",
                        action: "admin-role-create",
                        label: "Creer role",
                    })}
                </div>
                <div class="inventory-controls">
                    <label class="modal-inline-search">
                        <span>Recherche</span>
                        <input id="modal-admin-roles-search" type="search" placeholder="Code, libelle, modules">
                    </label>
                </div>
                <div class="table-wrap">
                    <table class="device-table">
                        <thead id="admin-roles-head">
                            <tr>
                                <th data-admin-roles-col="code">Code</th>
                                <th data-admin-roles-col="label">Libelle</th>
                                <th data-admin-roles-col="modules">Modules</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody id="admin-roles-body"></tbody>
                    </table>
                </div>
                <p id="modal-admin-feedback" class="muted inventory-feedback"></p>
            </section>
        `;
    }

    function buildUsersModalMarkup(options = {}) {
        const escapeHtml = htmlEscapeFactory(options.escapeHtml);
        const createActionButton = actionButtonFactory(escapeHtml);
        return `
            <section class="modal-section">
                <div class="section-head">
                    <h3>Comptes applicatifs</h3>
                    ${createActionButton({
                        preset: "add",
                        type: "button",
                        action: "admin-user-create",
                        label: "Creer un compte",
                    })}
                </div>
                <div class="inventory-controls">
                    <label class="modal-inline-search">
                        <span>Recherche</span>
                        <input id="modal-admin-users-search" type="search" placeholder="Identifiant, libelle, role">
                    </label>
                </div>
                <div class="table-wrap">
                    <table class="device-table">
                        <thead id="admin-users-head">
                            <tr>
                                <th data-admin-users-col="subject">Identifiant</th>
                                <th data-admin-users-col="label">Libelle</th>
                                <th data-admin-users-col="role">Role</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody id="admin-users-body"></tbody>
                    </table>
                </div>
                <p id="modal-admin-feedback" class="muted inventory-feedback"></p>
            </section>
        `;
    }

    function buildRoleFormMarkup(options = {}) {
        const escapeHtml = htmlEscapeFactory(options.escapeHtml);
        const createFieldMarkup = fieldMarkupFactory(options.createFieldMarkup, escapeHtml);
        const createModalActions = modalActionsFactory(escapeHtml);
        const field = window.NMPSharedUi.createFieldMarkup;
        const controls = window.NMPSharedUi.formControls;
        const role = options.role || null;
        const modules = asArray(options.modules).filter((module) => normalizeText(module?.code).toLowerCase() !== "admin");
        const selected = new Set(Array.isArray(role?.module_codes) ? role.module_codes : []);
        const permissionsByModule = role?.module_permissions && typeof role.module_permissions === "object" ? role.module_permissions : {};
        const moduleProfiles = [
            ["none", "Aucun acces"],
            ["reader", "Lecture"],
            ["business_manager", "Gestion"],
            ["technician", "Technique"],
            ["administrator", "Complet"],
        ];
        const samePermissions = (left, right) => left.length === right.length && left.every((value) => right.includes(value));
        const moduleCards = modules.map((module) => {
            const active = Boolean(module?.is_active);
            const suffix = active ? "" : " (desactive)";
            const modulePermissions = new Set(Array.isArray(permissionsByModule[module.code]) ? permissionsByModule[module.code] : []);
            const hasModule = selected.has(module.code);
            const full = permissionsForProfile(module.code, "administrator");
            const currentPermissions = full.filter(code => modulePermissions.has(code));
            // The server adds implicit read access, including for the module builder.
            const profile = !hasModule ? "none" : currentPermissions.length === full.length ? "administrator"
                : moduleProfiles.find(([key]) => key !== "none" &&
                    samePermissions(currentPermissions, permissionsForProfile(module.code, key)))?.[0] || "custom";
            const profileOptions = [...moduleProfiles.map(([value, label]) => ({ value, label })), {value:"custom",label:"Personnalise"}];
            const columns = permissionColumns(module.code);
            const sshLevel = sshLevelFor(hasModule ? modulePermissions : []);
            const sshControl = module.code !== "network_equipment" ? "" : field({
                key:"role_ssh_level", label:"Niveau SSH du rôle", inputType:"select", value:sshLevel,
                options:sshLevel==="legacy" ? [...SSH_LEVELS, {value:"legacy",label:"Conserver les droits existants"}] : SSH_LEVELS,
            }) + '<p class="muted">Avec privilèges autorise le passage administrateur même sur les accès nominatifs standard. Les interdictions restent prioritaires. Le serveur doit permettre l’élévation. Les comptes partagés conservent leurs droits Linux.</p>';
            const permissionChecks = columns.filter(([code])=>sshLevel==="legacy" || !sshLevelRights.has(code)).map(([code, label]) => field({
                key: 'role_permission_'+module.code, label, inputType: "checkbox", checked: modulePermissions.has(code), checkedValue: code, uncheckedValue: null,
            })).join("");
            return `<section class="role-module-card"><div class="role-module-summary"><div><strong>${escapeHtml(`${module.label || ""}${suffix}`)}</strong><code>${escapeHtml(module.code)}</code></div>${field({key:'role_module_profile_'+module.code,label:"Niveau d'acces",inputType:"select",value:profile,options:profileOptions})}</div>${sshControl}<details class="role-module-details"><summary>Droits detailles</summary><div class="role-permission-grid">${permissionChecks}</div></details></section>`;
        }).join("");
        return `
            <form id="modal-role-form" class="modal-form" data-edit-code="${escapeHtml(role?.code || "")}" data-version-token="${escapeHtml(role?.version_token || "")}">
                <div class="modal-settings-grid">
                    ${field({key:"role_code",label:"Code role",value:role?.code||"",readOnly:Boolean(role?.code),required:true})}
                    ${createFieldMarkup("role_label", "Libelle role", role?.label || "")}
                    ${field({key:"role_template",label:"Modele global",inputType:"select",options:[{value:"",label:"Conserver les niveaux choisis"},...moduleProfiles.filter(([value])=>value!=="none").map(([value,label])=>({value,label}))]})}
                </div>
                <section class="role-access-intro"><strong>Acces aux modules</strong><p class="muted">Choisis un niveau par module. Complet inclut tous les droits affichés, y compris les droits SSH pour les équipements réseau. Le modèle global s’applique aux modules déjà accessibles. Une lecture ajoute automatiquement la lecture des modules relies, afin de consulter une fiche complete sans ouvrir de droits de modification. Le suivi reste propre au module : il exige la lecture et n'ajoute aucun droit de modification. Les administrateurs et proprietaires ne sont abonnes que par une case de suivi explicitement activee dans un role.</p></section>
                ${buildRoleNavigationSection(options,role,modules)}
                <div class="role-module-list">${moduleCards}</div>
                ${createModalActions({
                    buttons: [
                        { preset: "back", action: "admin-back-roles" },
                        { preset: role ? "save" : "add", label: role ? "Enregistrer" : "Creer" },
                    ],
                })}
                ${controls.createFeedbackMarkup({id:"modal-role-feedback",data:{feedback:""}})}
            </form>
        `;
    }
    function buildRoleNavigationSection(options, role, modules) {
        const ui = window.NMPSharedUi;
        const field = ui.createFieldMarkup;
        const all = Boolean(role && role.navigation_entity_codes == null);
        const selected = new Set(role?.navigation_entity_codes || []);
        const fields = Array.isArray(options.navigationEntities) ? [
            field({key:'role_navigation_mode',label:'Entités visibles dans le menu',inputType:'select',value:all?'all':'selected',options:[{value:'selected',label:'Choisir les entités de ce rôle'},{value:'all',label:'Toutes les entités autorisées par les modules'}]}),
            ...options.navigationEntities.map(entity=>field({key:'role_navigation_entity',label:entity.label,inputType:'checkbox',checkedValue:entity.code,checked:selected.has(entity.code),disabled:all,uncheckedValue:null,
                help:(entity.modules || []).map(view=>modules.find(module=>module.code===view.module_code)?.label || view.module_code).join(', ') || 'Aucun module affecté'})),
            '<p class="muted">Seuls les modules déjà autorisés apparaissent dans ces entités. Les droits des modules et l’accès aux fiches restent inchangés. Les sélections de plusieurs rôles se cumulent ; « Toutes les entités » conserve la visibilité globale.</p>',
        ] : ['<p class="error-text" role="status">La liste des entités n’a pas pu être chargée. Rouvrez la liste des rôles pour réessayer ; les sélections existantes seront conservées.</p>',...(!role ? ['<input type="hidden" name="role_navigation_mode" value="selected">'] : [])];
        return ui.formControls.createFormSectionMarkup({title:'Entités visibles pour ce rôle',fields});
    }

    function syncRoleNavigationMode(form) {
        const all = form?.querySelector('[name="role_navigation_mode"]')?.value === 'all';
        form?.querySelectorAll('[name="role_navigation_entity"]').forEach(control=>{control.disabled=all;});
    }

    function buildUserFormMarkup(options = {}) {
        const escapeHtml = htmlEscapeFactory(options.escapeHtml);
        const user = options.user || null;
        const ui = window.NMPSharedUi;
        const field = ui.createFieldMarkup;
        const controls = ui.formControls;
        const fields = [
            field({ key: "user_subject", label: "Identifiant", value: user?.subject || "", readOnly: Boolean(user?.subject), required: !user?.subject }),
            field({ key: "user_label", label: "Libelle", value: user?.label || "" }),
            field({ key: "user_password", label: "Mot de passe", inputType: "password", autocomplete: "new-password", value: "" }),
            field({ key: "user_role_code", label: "Role", inputType: "select", required: true, value: (user?.role_codes || [])[0] || "", options: [{value:"",label:"Choisir un role"}, ...asArray(options.roles).map(role => ({value:role.code,label:role.label}))] }),
        ];
        return `<form id="modal-user-form" class="modal-form" data-edit-subject="${escapeHtml(user?.subject || "")}" data-version-token="${escapeHtml(user?.version_token || "")}">
            ${controls.createFormSectionMarkup({ title: "Compte utilisateur", fields })}
            ${controls.createModalActionsMarkup({ buttons: [{preset:"back",action:"admin-back-users"},{preset:user?"save":"add",label:user?"Enregistrer":"Creer"}] })}
            ${controls.createFeedbackMarkup({id:"modal-user-feedback",data:{feedback:""}})}
        </form>`;
    }

    function parseRoleForm(form) {
        const formData = new window.FormData(form);
        const profileInputs = Array.from(form.querySelectorAll('select[name^="role_module_profile_"]'));
        const profileByModule = Object.fromEntries(profileInputs.map((node) => [
            String(node.name || "").replace("role_module_profile_", ""),
            String(node.value || "none"),
        ]));
        const moduleCodes = Object.entries(profileByModule)
            .filter(([, profile]) => profile !== "none")
            .map(([moduleCode]) => moduleCode);
        const template = normalizeText(formData.get("role_template"));
        const modulePermissions = Object.fromEntries(moduleCodes.map((moduleCode) => {
            const permissions = permissionsForProfile(moduleCode, template || profileByModule[moduleCode]);
            if (permissions) return [moduleCode, permissions];
            const customPermissions = Array.from(form.querySelectorAll(`input[name="role_permission_${CSS.escape(moduleCode)}"]:checked`))
                .map((node) => String(node.value || ""));
            const supported = permissionColumns(moduleCode);
            const level = moduleCode === "network_equipment" && SSH_LEVELS.find(item=>item.value===formData.get("role_ssh_level"));
            const selected = level ? [...customPermissions.filter(code=>!sshLevelRights.has(code)), ...level.rights] : customPermissions;
            return [moduleCode, selected.filter(code => supported.some(([key]) => key === code))];
        }));
        const editCode = normalizeText(form?.dataset?.editCode).toLowerCase();
        return {
            editCode,
            payload: {
                code: normalizeText(formData.get("role_code")),
                label: normalizeText(formData.get("role_label")),
                module_codes: moduleCodes,
                module_permissions: modulePermissions,
                ...(formData.get('role_navigation_mode') ? {navigation_entity_codes:formData.get('role_navigation_mode') === 'all' ? null : Array.from(form.querySelectorAll('input[name="role_navigation_entity"]:checked'),control=>control.value)} : {}),
                is_system: false,
                sort_order: 100,
                version_token: normalizeText(form?.dataset?.versionToken),
            },
        };
    }

    function syncRolePermissionProfile(form, profileInput) {
        if (!(form instanceof HTMLFormElement) || !(profileInput instanceof HTMLSelectElement)) {
            return;
        }
        const moduleCode = String(profileInput.name || "").replace("role_module_profile_", "");
        if (!moduleCode) {
            return;
        }
        const permissions = permissionsForProfile(moduleCode, profileInput.value);
        if (!permissions) {
            return;
        }
        form.querySelectorAll(`input[name="role_permission_${CSS.escape(moduleCode)}"]`).forEach((node) => {
            node.checked = permissions.includes(String(node.value || ""));
        });
        const ssh = form.elements?.role_ssh_level;
        if (moduleCode === "network_equipment" && ssh) ssh.value = sshLevelFor(permissions);
        const details = profileInput.closest(".role-module-card")?.querySelector("details");
        if (details instanceof HTMLDetailsElement) {
            details.open = false;
        }
    }
    function syncRolePermissionCheckbox(form, input) {
        const card = input.closest(".role-module-card");
        const checks = Array.from(card?.querySelectorAll('input[name^="role_permission_"]') || []);
        const read = checks.find(node => node.value === "read");
        const ssh = form.elements?.role_ssh_level;
        if (ssh && ssh.closest(".role-module-card") === card) {
            if (input === ssh && ssh.value !== "none" && read) read.checked = true;
            if (input === read && !read.checked) ssh.value = "none";
        }
        if (read && input.value === "read" && !input.checked) {
            checks.forEach(node => { node.checked = false; });
            const feedback = form.querySelector("#modal-role-feedback");
            if (feedback) feedback.textContent = "La lecture et les droits qui en dependent, dont les notifications, ont ete retires. Un autre module lie peut toutefois necessiter la lecture de ce module.";
        } else if (read && input.checked) {
            read.checked = true;
        }
        const view = checks.find(node => node.value === "credentials_view");
        const manage = checks.find(node => node.value === "credentials_manage");
        if (input.value === "credentials_manage" && input.checked && view) view.checked = true;
        if (input.value === "credentials_view" && !input.checked && manage) manage.checked = false;
        const profile = card?.querySelector('select[name^="role_module_profile_"]');
        if (profile) profile.value = checks.some(node => node.checked) ? "custom" : "none";
        const template = form.querySelector('[name="role_template"]');
        if (template) template.value = "";
    }

    function syncRoleTemplate(form, input) {
        if (input.value !== "administrator" && !ROLE_PERMISSION_TEMPLATES[input.value]) return;
        form.querySelectorAll('select[name^="role_module_profile_"]').forEach(profile => {
            if (profile.value === "none") return;
            profile.value = input.value;
            syncRolePermissionProfile(form, profile);
        });
    }
    function parseUserForm(form) {
        const formData = new window.FormData(form);
        const editSubject = normalizeText(form?.dataset?.editSubject).toLowerCase();
        const selectedRole = normalizeText(formData.get("user_role_code"));
        if (!selectedRole) {
            return { error: "Selectionne un role." };
        }
        const payload = {
            subject: normalizeText(formData.get("user_subject")),
            label: normalizeText(formData.get("user_label")),
            password: String(formData.get("user_password") || ""),
            role_codes: [selectedRole],
            is_active: true,
            must_change_password: false,
            version_token: normalizeText(form?.dataset?.versionToken),
        };
        if (!editSubject && !payload.subject) {
            return { error: "Identifiant requis." };
        }
        return {
            editSubject,
            payload,
        };
    }

    window.NMPSharedAdminUi = {
        buildRolesModalMarkup,
        buildUsersModalMarkup,
        buildRoleFormMarkup,
        buildUserFormMarkup,
        parseRoleForm,
        syncRolePermissionProfile,
        syncRolePermissionCheckbox,
        syncRoleTemplate,
        syncRoleNavigationMode,
        parseUserForm,
    };
})();
