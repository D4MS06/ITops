(function () {
    "use strict";
    const ui = window.NMPSharedUi;
    const field = ui.createFieldMarkup;
    const fields = {dtype:"Type", os:"OS", site:"Site", vlan:"VLAN", group:"Groupe"};
    const levels = {deny:"Interdit", user:"Standard", admin:"Administrateur"};
    const scope = row => Object.entries(fields).filter(([key]) => row[key])
        .map(([key,label]) => label + " · " + row[key]).join(" / ");
    const matches = (rule,device) => Object.keys(fields).every(key => !rule[key] || device[key] === rule[key]);
    class PolicyTree extends ui.treeView.SharedTreeView {}

    async function withdraw({row,repo,workspace,feedback,reload,reinitialize=false}) {
        const info = await repo.sshWithdrawal(row);
        const reset = info.phase === "withdrawn";
        if (!workspace.isConnected || info.address !== row.ip || info.phase !== (row.withdrawal || "")) {
            await reload();
            throw new Error("La configuration SSH a changé. Vérifiez la cible.");
        }
        const title = (reinitialize ? "Réinitialiser l’accès SSH" : reset ? "Réautoriser la première connexion" : "Supprimer l’accès SSH") + " · " + row.name;
        const accepted = await ui.dialogs.showConfirm({
            title, danger:!reset, confirmLabel:reinitialize ? "Continuer la réinitialisation" : reset ? "Réautoriser" : "Continuer le retrait",
            message:reset ? "Un administrateur pourra relancer la configuration SSH depuis Terminal. Aucune clé ne sera installée maintenant."
                : info.local_only ? "Aucune clé SSH n’est associée à cet équipement dans ITops. Le terminal sera bloqué. Le compte de secours et ses identifiants dans le coffre seront conservés. Le serveur restera inchangé."
                : "Toutes les consoles ITops de cette cible seront fermées. ITops retirera ses clés et ses comptes Linux dédiés vides. Seuls les identifiants des comptes SSH secondaires seront effacés du coffre. Le compte de secours et ses identifiants SSH principaux seront conservés.",
            details:[...(reinitialize ? ["Après nettoyage complet, une première connexion sera immédiatement autorisée. Aucune clé ne sera installée automatiquement par cette action."] : []),
                info.address + ":" + info.port, info.accounts + " compte(s) configuré(s) · " + info.keys + " clé(s)",
                "L’empreinte du serveur, les données utilisateur et les journaux sont conservés."],
        });
        if (!accepted || !workspace.isConnected) return;
        try {
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title,help:reset || info.local_only ? "Confirmez avec le mot de passe de votre session ITops." :
                    "Le nettoyage peut utiliser le compte de préparation du coffre. Si la vérification échoue, l’accès reste bloqué et le retrait est à reprendre ici.",
                    submit:reinitialize ? "Réinitialiser l’accès SSH" : reset ? "Réautoriser la connexion" : "Supprimer l’accès SSH"},
                request:async session_password=>{
                    const root_password = info.needs_su ? await ui.credentialDialogs.promptSessionPassword("", {
                        title, passwordLabel:"Mot de passe root Linux",
                        help:"Utilisé uniquement pour retirer les accès nominatifs via su.", submit:"Nettoyer avec su",
                    }) : "";
                    if (!workspace.isConnected || (info.needs_su && !root_password)) return null;
                    feedback(reset ? "Réactivation…" : "Retrait et vérification des accès SSH…", "loading");
                    return repo.sshWithdrawal(row, {action:reinitialize ? "reinitialize" : reset ? "reset" : "withdraw",
                        version_token:info.version_token, session_password, root_password});
                },
            });
            if (result?.ok && result.report && reinitialize && workspace.isConnected) {
                const report = result.report;
                const modal = ui.shell.createChildModal({
                    presentation:"dialog",width:"min(560px, calc(100vw - 32px))",
                    title:"Réinitialisation SSH terminée · " + row.name,
                    bodyMarkup:"<h3>Serveur</h3><p data-server></p><h3>ITops</h3><p data-local></p><p>Le compte de secours et l’empreinte du serveur sont conservés. Une première connexion est autorisée depuis Terminal.</p>",
                });
                modal.body.querySelector("[data-server]").textContent = report.resumed
                    ? "Nettoyage distant déjà validé lors du retrait précédent."
                    : [report.checked ? report.checked + " clé(s) de compte retirée(s) ou déjà absente(s) de la liste des clés autorisées." : "",
                        report.personal ? "Accès nominatifs et inscription nettoyés." : "",
                        report.rejected ? report.rejected + " ancienne(s) clé(s) active(s) testée(s) et refusée(s)." :
                        report.checked ? "Aucune clé active à tester pour confirmer son refus." : ""].filter(Boolean).join(" ") || "Aucune clé à retirer sur le serveur.";
                modal.body.querySelector("[data-local]").textContent = report.accounts + " association(s) de compte et " +
                    report.keys + " référence(s) de clé supprimées. Les clés privées associées ont été effacées ou étaient déjà absentes.";
            }
            if (result?.ok) feedback(reinitialize ? "Accès SSH réinitialisé pour " + row.name + ". Première connexion autorisée." : reset ? "Première connexion réautorisée." : "Accès SSH retiré pour " + row.name + ".");
        } finally {
            if (workspace.isConnected) await reload();
        }
    }

    async function mount(root, repo) {
        const initial = root.firstElementChild;
        let state;
        let compatible;
        async function load() {
            const next = await repo.sshPolicies();
            const inventory = next.devices.map(d=>({id:d.id,device_type:d.dtype,device_subtype:d.os}));
            const targets = await window.NMPRemoteActions.sshTargets(repo,inventory);
            compatible = new Set(targets.map(d=>d.id));
            state = next;
        }
        const available = r=>compatible.has(r.id) || r.configured || r.pinned_only || r.withdrawal || r.removals;
        function connection(r) {
            if (r.withdrawal) return r.withdrawal==="withdrawn" ? "SSH retiré" : "Retrait en attente";
            if (!compatible.has(r.id)) return "SSH hors profil";
            if (!r.enabled) return r.configured ? "Désactivée" : "À configurer";
            if (r.verified_key) return r.primary_enabled ? "Clé vérifiée" : "Clé vérifiée · partage désactivé";
            if (!r.primary_enabled) return "Partage désactivé";
            return r.primary_method==="password" ? "Mot de passe" : "Clé à vérifier";
        }
        function personal(r, elevation) {
            if (!r.linux_server || !r.enabled || r.withdrawal) return "—";
            const roles = Object.entries({...r.inherited,...r.overrides}).filter(([,mode])=>mode!=="deny");
            if (r.pending_roles?.length) return "À revalider";
            if (!roles.length) return elevation ? "Non configurée" : "Non configuré";
            if (elevation && !roles.some(([role,mode])=>state.admin_eligible.includes(role) &&
                (mode==="admin" || state.role_admin?.includes(role)))) return "Non autorisée";
            if (!r.managed_keys && !r.native_su) return "À finaliser";
            if (!elevation) return r.managed_keys ? "Géré" : "Comptes locaux";
            return r.root_keys ? "Clé root" : r.native_su ? "su" : "sudo";
        }
        try {
            await load();
        } catch (error) {
            if (initial && root.firstElementChild === initial) {
                initial.textContent = "Vérifiez les droits de gestion des identifiants, des clés, des empreintes et le droit « Configurer les accès nominatifs et sudo » dans Équipements réseau.";
            }
            throw error;
        }
        if (root.firstElementChild !== initial) return;
        const levelLabel = (role,mode) => mode === "user" && state.role_admin?.includes(role)
            ? "Standard avec élévation par le rôle" : levels[mode];
        const describe = modes => Object.entries(modes).map(([role,mode]) =>
            role + " · " + levelLabel(role,mode)).join(", ") || "—";
        const feedback = (message, kind="success") => ui.notifications.show({key:"ssh-policies",message,kind});
        const list = (key,label) => `<section class="inset-panel" data-shared-surface="workspace">
            ${field({key,label,inputType:"search"})}
            <table class="device-table inventory-table"><thead></thead><tbody></tbody></table>
        </section>`;
        root.innerHTML = `<p>Les critères se cumulent. Pour chaque rôle, une exception prime sur les règles.
            Une interdiction reste prioritaire. Le niveau SSH du rôle peut autoriser l’élévation sur un accès standard. Sans règle ni exception, les comptes partagés restent disponibles selon leurs droits.</p>
            ${ui.createActionButtonMarkup({action:"new-policy",label:"Ajouter une politique",type:"button"})}
            ${list("rules","Rechercher une politique")}
            <p>Les politiques couvrent tout l’inventaire. La liste affiche les équipements compatibles SSH et les accès à gérer.
            « Clé vérifiée » indique la dernière validation du compte principal dans ITops.</p>
            ${field({key:"showAll",label:"Afficher tous les équipements",inputType:"checkbox",uncheckedValue:null})}
            ${list("devices","Rechercher un équipement, une IP, un rôle ou un état SSH")}`;

        const workspace = root.firstElementChild;
        const showAll = root.querySelector('[name="showAll"]');
        function tree(key, columns, rowActions, action) {
            const searchInput = root.querySelector('[name="'+key+'"]');
            const panel = searchInput.closest("section");
            return new PolicyTree({
                headElement:panel.querySelector("thead"), bodyElement:panel.querySelector("tbody"),
                searchInput, searchThreshold:1, columnVisibility:false,
                searchText:row=>columns.map(column=>column.value(row)).join(" "),
                getRows:()=>key==="devices" && !showAll.checked ? state.devices.filter(available) : state[key], getRowKey:r=>r.id,
                getColumns:()=>[...columns,{key:"actions",label:"Actions",actions:true,sortable:false}],
                rowActions, onTreeAction:async ({actionId,rows})=>{
                    try { await action(rows[0],actionId); }
                    catch (e) { feedback(e.message,"error"); }
                },
            });
        }
        const rules = tree("rules", [
            {key:"name",label:"Politique",value:r=>r.name},
            {key:"role",label:"Rôle",value:r=>r.role},
            {key:"level",label:"Accès",value:r=>levelLabel(r.role,r.level)},
            {key:"scope",label:"Critères",value:scope},
            {key:"count",label:"Équipements",value:r=>state.devices.filter(d=>matches(r,d)).length},
        ], [
            {id:"edit",icon:"edit",title:"Modifier et prévisualiser"},
            {id:"delete",icon:"delete",title:"Supprimer la politique",danger:true},
        ], (row,action)=>action==="delete" ? save({id:row.id,action},"Supprimer « "+row.name+" »") : edit(row));
        const devices = tree("devices", [
            {key:"name",label:"Équipement",value:r=>r.name+" · "+r.ip},
            {key:"scope",label:"Périmètre",value:scope},
            {key:"inherited",label:"Héritage",value:r=>describe(r.inherited)},
            {key:"overrides",label:"Exceptions",value:r=>describe(r.overrides)},
            {key:"pending",label:"À revalider",value:r=>r.pending_roles?.join(", ") || "—"},
            {key:"connection",label:"Connexion SSH",value:connection},
            {key:"personal",label:"Accès nominatif",value:r=>personal(r,false)},
            {key:"elevation",label:"Élévation",value:r=>personal(r,true)},
            {key:"removals",label:"Retraits de clés",value:r=>r.removals ? r.removals + " en attente" : "—"},
        ], [
            {id:"configureSSH",icon:"settings",title:"Configurer l’accès SSH",
                visible:([r])=>compatible.has(r.id) && !r.withdrawal},
            {id:"withdrawSSH",icon:"trash",title:"Supprimer l’accès SSH",danger:true,
                visible:([r])=>r.configured && !r.withdrawal},
            {id:"withdrawLocalSSH",icon:"ban",title:"Bloquer le terminal SSH",danger:true,
                visible:([r])=>r.pinned_only && !r.withdrawal},
            {id:"retryWithdrawal",icon:"play",title:"Reprendre le retrait SSH",danger:true,
                visible:([r])=>["pending","verified"].includes(r.withdrawal)},
            {id:"resetSSH",icon:"shield",title:"Réautoriser la première connexion",
                visible:([r])=>r.withdrawal==="withdrawn"},
        ], (row,action)=>action==="configureSSH" ? configure(row) : withdraw({row,repo,workspace,feedback,reload}));
        showAll.addEventListener("change",()=>devices.render());
        async function configure(row) {
            const active = ()=>workspace.isConnected;
            const device = {device_type:row.dtype,id:row.id,name:row.name,ip:row.ip};
            const options = {form:workspace,credentialRepository:repo,typeCode:row.dtype,id:row.id,name:row.name};
            const refresh = async()=> {
                if (!active()) return;
                await reload();
                const current = state.devices.find(d=>d.id===row.id && d.dtype===row.dtype && d.ip===row.ip);
                if (!active() || !current?.enabled || current.withdrawal || !compatible.has(row.id)) return;
                return current;
            };
            async function roles(current) {
                if (!current?.linux_server) return;
                await window.NMPDeviceEditorController.openPersonalSSH({...options,wizard:true,
                    managed:current.managed_keys, onSaved:reload, onPrepare:async()=>{
                        try { await window.NMPSharedTerminal.repairEnrollment(repo,device,active); }
                        catch(error) { feedback(error.message,"error"); }
                        finally { if (active()) await reload(); }
                    }});
            }
            if (!row.configured && !Object.keys(row.inherited).length) {
                let ready, current;
                try { ready = await window.NMPSharedTerminal.configureDevice(repo,device,active); }
                finally { current = await refresh(); }
                if (ready && !current && active()) throw new Error("Accès non configuré. Vérifiez vos droits de connexion et de déploiement SSH.");
                if (ready) await roles(current);
            } else if (!row.enabled || !row.linux_server) {
                await window.NMPDeviceEditorController.openTerminalConfig({...options,onSaved:async()=>{
                    await roles(await refresh());
                }});
            } else {
                await roles(row);
            }
        }
        async function reload() {
            await load();
            if (workspace.isConnected) {
                rules.render();
                devices.render();
            }
        }
        async function save(change,title,modal) {
            const version_token = state.version_token;
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title,help:"Le changement peut fermer des sessions ou rétablir un compte partagé. Confirmez avec votre mot de passe ITops.",
                    submit:change.action==="delete" ? "Supprimer" : "Enregistrer"},
                request:session_password=>repo.changeSSHPolicy({...change,version_token,session_password}),
            });
            if (!result) return;
            modal?.close("saved");
            feedback("Politiques SSH mises à jour.");
            await reload();
        }
        function edit(row={}) {
            if (row.role && !state.eligible_roles.includes(row.role))
                return feedback("Ce rôle a perdu son droit de connexion. Rétablissez le droit ou supprimez la règle.","error");
            if (!state.eligible_roles.length) return feedback("Aucun rôle ne dispose du droit de connexion SSH.","error");
            const options = values=>values.map(value=>({value,label:value}));
            const modal = ui.shell.createChildModal({
                title:row.id ? "Modifier la politique SSH" : "Ajouter une politique SSH",
                bodyMarkup:`<form class="modal-form">
                    ${field({key:"policyName",label:"Nom",value:row.name || "",required:true})}
                    ${field({key:"role",label:"Rôle",inputType:"select",options:options(state.eligible_roles),value:row.role || state.eligible_roles[0]})}
                    ${field({key:"level",label:"Accès",inputType:"select",value:row.level || "user",
                        options:Object.entries(levels).map(([value,label])=>({value,label}))})}
                    <p>Renseignez au moins un critère exact. Les champs vides sont ignorés.
                    Site, VLAN et groupe utilisent les champs d’inventaire site, vlan et groupe ou group.</p>
                    ${Object.entries(fields).map(([key,label])=>field({key,label,value:row[key] || ""})).join("")}
                    <p data-preview></p>
                    ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                    ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}
                </form>`,
            });
            const form = modal.body.querySelector("form");
            const criteria = ()=>Object.fromEntries(Object.keys(fields).map(key=>[key,form.elements[key].value.trim()]));
            function preview() {
                const rule = criteria();
                const role = form.elements.role.value;
                const targets = state.devices.filter(d=>matches(rule,d));
                const admin = form.elements.level.querySelector('option[value="admin"]');
                admin.disabled = !state.admin_eligible.includes(role);
                form.querySelector("[data-preview]").textContent = !scope(rule) ? "Aucun critère renseigné." :
                    targets.length+" équipement(s) correspondant(s) · "+targets.map(d=>d.name+
                        (Object.hasOwn(d.overrides,role) ? " (exception)" : "")).join(", ");
            }
            preview();
            form.addEventListener("input",preview);
            ui.formControls.createController({form,onSubmit:async()=>{
                const change = {...criteria(),action:"save",id:row.id || "",name:form.elements.policyName.value.trim(),
                    role:form.elements.role.value,level:form.elements.level.value};
                if (!scope(change)) throw new Error("Indiquez au moins un critère.");
                if (change.level==="admin" && !state.admin_eligible.includes(change.role))
                    throw new Error("Ce rôle ne dispose pas du droit d’élévation.");
                await save(change,"Confirmer la politique SSH",modal);
            }});
        }
        root.querySelector('[data-action="new-policy"]').addEventListener("click",()=>edit());
        rules.render();
        devices.render();
    }
    window.NMPSharedSSHPolicies = Object.freeze({mount,withdraw});
}());
