(function () {
    function normalizeText(value) {
        return String(value || "").trim();
    }

    function normalizeLower(value) {
        return normalizeText(value).toLowerCase();
    }

    function feedbackNode(documentRef, id) {
        if (!documentRef || typeof documentRef.getElementById !== "function") {
            return null;
        }
        const node = documentRef.getElementById(id);
        if (!(node instanceof HTMLElement)) {
            return null;
        }
        return node;
    }

    function setFeedback(documentRef, id, message) {
        const node = feedbackNode(documentRef, id);
        if (node) {
            window.NMPSharedUi.formControls.setFeedbackState(node, { kind: "error", message });
        }
    }

    function fallbackParseRoleForm(form) {
        const formData = new window.FormData(form);
        return {
            editCode: normalizeLower(form?.dataset?.editCode),
            payload: {
                code: normalizeText(formData.get("role_code")),
                label: normalizeText(formData.get("role_label")),
                module_codes: Array.from(form.querySelectorAll('input[name="role_modules"]:checked')).map((node) => String(node.value || "")),
                module_permissions: {},
                is_system: false,
                sort_order: 100,
                version_token: normalizeText(form?.dataset?.versionToken),
            },
        };
    }

    function fallbackParseUserForm(form) {
        const formData = new window.FormData(form);
        const editSubject = normalizeLower(form?.dataset?.editSubject);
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
        return { editSubject, payload };
    }

    function findRoleByCode(adminData, roleCode) {
        const rows = Array.isArray(adminData?.roles) ? adminData.roles : [];
        const wanted = normalizeLower(roleCode);
        if (!wanted) {
            return null;
        }
        return rows.find((row) => normalizeLower(row?.code) === wanted) || null;
    }

    function findUserBySubject(adminData, subject) {
        const rows = Array.isArray(adminData?.users) ? adminData.users : [];
        const wanted = normalizeLower(subject);
        if (!wanted) {
            return null;
        }
        return rows.find((row) => normalizeLower(row?.subject) === wanted) || null;
    }

    async function handleModalClick(actionButton, options = {}) {
        if (!(actionButton instanceof HTMLElement)) {
            return false;
        }
        const action = String(actionButton.dataset.action || "");
        if (!action.startsWith("admin-")) {
            return false;
        }
        const documentRef = options.documentRef || document;
        const normalizeErrorMessage = typeof options.normalizeErrorMessage === "function"
            ? options.normalizeErrorMessage
            : (value) => String(value || "");
        const confirmFn = typeof options.confirmFn === "function" ? options.confirmFn : (message) => window.NMPSharedUi.dialogs.showConfirm({ title: "Confirmation", message, danger: true });
        const roleFormMarkup = typeof options.roleFormMarkup === "function" ? options.roleFormMarkup : () => "";
        const userFormMarkup = typeof options.userFormMarkup === "function" ? options.userFormMarkup : () => "";
        const openModal = typeof options.openModal === "function" ? options.openModal : () => {};
        const requestJson = typeof options.requestJson === "function" ? options.requestJson : null;
        const invalidateAdminData = typeof options.invalidateAdminData === "function" ? options.invalidateAdminData : () => {};
        const openRolesModal = typeof options.openRolesModal === "function" ? options.openRolesModal : async () => {};
        const openUsersModal = typeof options.openUsersModal === "function" ? options.openUsersModal : async () => {};
        const adminData = options.adminData || {};
        const resolveModalOptions = typeof options.resolveModalOptions === "function"
            ? options.resolveModalOptions
            : () => ({});

        function openUserDialog(user) {
            const child = window.NMPSharedUi.shell.createChildModal({
                title: user ? "Utilisateur - Edition" : "Utilisateur - Creation",
                bodyMarkup: userFormMarkup(user), width: "min(620px, calc(100vw - 40px))",
            });
            const form = child.body.querySelector("form");
            const documentRef = { getElementById: id => Array.from(child.body.querySelectorAll("[id]")).find(node => node.id === id) || null };
            form.addEventListener("submit", async event => {
                event.preventDefault(); event.stopPropagation();
                await handleModalSubmit(form, { ...options, documentRef, openUsersModal: async () => {
                    child.close("saved");
                    try { await openUsersModal(); } catch (error) { window.NMPSharedUi.dialogs.reportActionError(error); }
                } });
            });
            child.body.addEventListener("click", event => {
                if (event.target.closest?.('[data-action="admin-back-users"]')) { event.preventDefault(); child.close("cancel"); }
            });
        }

        if (action === "admin-role-create") {
            openModal("Role - Creation", roleFormMarkup(null), {
                width: "min(980px, calc(100vw - 40px))",
                ...resolveModalOptions(action),
            });
            return true;
        }
        if (action === "admin-role-edit") {
            const code = normalizeLower(actionButton.dataset.roleCode);
            const role = findRoleByCode(adminData, code);
            openModal("Role - Edition", roleFormMarkup(role), {
                width: "min(980px, calc(100vw - 40px))",
                ...resolveModalOptions(action),
            });
            return true;
        }
        if (action === "admin-role-delete") {
            if (!requestJson) {
                return true;
            }
            const code = normalizeLower(actionButton.dataset.roleCode);
            const versionToken = normalizeText(actionButton.dataset.roleVersionToken);
            if (!code) {
                return true;
            }
            if (!await confirmFn(`Supprimer le role '${code}' ?`)) {
                return true;
            }
            try {
                const path = versionToken
                    ? `/admin/roles/${encodeURIComponent(code)}?version_token=${encodeURIComponent(versionToken)}`
                    : `/admin/roles/${encodeURIComponent(code)}`;
                await requestJson(path, { method: "DELETE", errorPresentation: "inline" });
                invalidateAdminData(["roles", "users"]);
                await openRolesModal();
            } catch (error) {
                setFeedback(documentRef, "modal-admin-feedback", normalizeErrorMessage(error.message));
            }
            return true;
        }
        if (action === "admin-user-create") {
            openUserDialog(null);
            return true;
        }
        if (action === "admin-user-edit") {
            const subject = normalizeLower(actionButton.dataset.userSubject);
            const user = findUserBySubject(adminData, subject);
            openUserDialog(user);
            return true;
        }
        if (action === "admin-user-delete") {
            if (!requestJson) {
                return true;
            }
            const subject = normalizeLower(actionButton.dataset.userSubject);
            const versionToken = normalizeText(actionButton.dataset.userVersionToken);
            if (!subject) {
                return true;
            }
            if (!await confirmFn(`Supprimer l'utilisateur '${subject}' ?`)) {
                return true;
            }
            try {
                const path = versionToken
                    ? `/admin/users/${encodeURIComponent(subject)}?version_token=${encodeURIComponent(versionToken)}`
                    : `/admin/users/${encodeURIComponent(subject)}`;
                await requestJson(path, { method: "DELETE", errorPresentation: "inline" });
                invalidateAdminData(["users"]);
                await openUsersModal();
            } catch (error) {
                setFeedback(documentRef, "modal-admin-feedback", normalizeErrorMessage(error.message));
            }
            return true;
        }
        if (action === "admin-back-roles") {
            await openRolesModal();
            return true;
        }
        if (action === "admin-back-users") {
            await openUsersModal();
            return true;
        }
        return false;
    }

    async function saveRole(requestJson, invalidateAdminData, editCode, payload) {
        await requestJson(editCode ? `/admin/roles/${encodeURIComponent(editCode)}` : "/admin/roles", {
            method:editCode ? "PUT" : "POST", errorPresentation:"inline",
            body:JSON.stringify({...payload, code:editCode || payload.code}),
        });
        invalidateAdminData(["roles","users"]);
    }

    function openPermissionGrant({role, moduleCode, moduleLabel, missing, requestJson, invalidateAdminData, active, onSaved}) {
        const ui = window.NMPSharedUi;
        const controls = ui.formControls;
        const escape = window.NMPSharedApi.escapeHtml;
        const current = role.module_permissions?.[moduleCode] || [];
        const pending = missing.filter(([code]) => !current.includes(code));
        if (!pending.length) throw Error("Le rôle possède déjà ces droits. Vérifiez le rôle affecté au compte et l’activation du module.");
        const modal = ui.shell.createChildModal({
            title:"Configurer les permissions · " + moduleLabel,
            bodyMarkup:`<form class="modal-form">
                <p>Les droits sélectionnés seront accordés à tous les membres du rôle <strong>${escape(role.code)}</strong>.</p>
                <p class="muted">Les droits accordés impliquent la lecture du module.${pending.some(([code])=>code==="credentials_manage") ? " La gestion des identifiants inclut la consultation des secrets." : ""}</p>
                ${pending.map(([,label],i)=>ui.createFieldMarkup({key:"grant_"+i,label,inputType:"checkbox",uncheckedValue:null})).join("")}
                ${controls.createFeedbackMarkup({data:{feedback:""}})}
                ${controls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}
            </form>`,
        });
        const form=modal.body.querySelector("form");
        controls.createController({form,onSubmit:async()=>{
            if(!active())throw Error("La session ou la page a changé.");
            const additions=pending.filter((_,i)=>form.elements["grant_"+i].checked).map(([code])=>code);
            if(!additions.length)throw Error("Sélectionnez au moins un droit.");
            await saveRole(requestJson,invalidateAdminData,role.code,{
                label:role.label, version_token:role.version_token, sort_order:role.sort_order,
                module_codes:[...new Set([...role.module_codes,moduleCode])],
                module_permissions:{...role.module_permissions,[moduleCode]:[...new Set([...current,...additions])]},
            });
            modal.close("saved");
            if(active())await onSaved();
        }});
    }

    async function handleModalSubmit(form, options = {}) {
        if (!(form instanceof HTMLFormElement)) {
            return false;
        }
        const requestJson = typeof options.requestJson === "function" ? options.requestJson : null;
        if (!requestJson) {
            return false;
        }
        const documentRef = options.documentRef || document;
        const normalizeErrorMessage = typeof options.normalizeErrorMessage === "function"
            ? options.normalizeErrorMessage
            : (value) => String(value || "");
        const invalidateAdminData = typeof options.invalidateAdminData === "function" ? options.invalidateAdminData : () => {};
        const openRolesModal = typeof options.openRolesModal === "function" ? options.openRolesModal : async () => {};
        const openUsersModal = typeof options.openUsersModal === "function" ? options.openUsersModal : async () => {};
        const parseRoleForm = typeof options.parseRoleForm === "function" ? options.parseRoleForm : fallbackParseRoleForm;
        const parseUserForm = typeof options.parseUserForm === "function" ? options.parseUserForm : fallbackParseUserForm;

        if (form.id === "modal-role-form") {
            await window.NMPSharedUi.formControls.runSubmission(form, async () => {
                const parsed = parseRoleForm(form);
                const editCode = normalizeLower(parsed?.editCode);
                const payload = parsed?.payload || fallbackParseRoleForm(form).payload;
                await saveRole(requestJson, invalidateAdminData, editCode, payload);
                await openRolesModal();
            }, { feedback: feedbackNode(documentRef, "modal-role-feedback"), normalizeErrorMessage });
            return true;
        }

        if (form.id === "modal-user-form") {
            await window.NMPSharedUi.formControls.runSubmission(form, async () => {
                const parsed = parseUserForm(form);
                const validationError = normalizeText(parsed?.error);
                if (validationError) {
                    throw new Error(validationError);
                }
                const editSubject = normalizeLower(parsed?.editSubject);
                const payload = parsed?.payload || fallbackParseUserForm(form).payload;
                await requestJson(editSubject ? `/admin/users/${encodeURIComponent(editSubject)}` : "/admin/users", {
                    method: editSubject ? "PUT" : "POST",
                    errorPresentation: "inline",
                    body: JSON.stringify({
                        ...payload,
                        subject: editSubject || payload.subject,
                    }),
                });
                invalidateAdminData(["users"]);
                await openUsersModal();
            }, { feedback: feedbackNode(documentRef, "modal-user-feedback"), normalizeErrorMessage });
            return true;
        }

        return false;
    }

    window.NMPSharedAdminController = {
        openPermissionGrant,
        handleModalClick,
        handleModalSubmit,
    };
})();
