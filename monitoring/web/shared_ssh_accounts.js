(function () {
    "use strict";
    const ui = window.NMPSharedUi;
    const field = ui.createFieldMarkup;
    const labels = { removed: "Absente de authorized_keys", pending: "À déployer", active: "Active", retired: "À retirer de la cible", revoked: "Révoquée localement" };

    async function mount(root, repo) {
        let rows = [];
        root.innerHTML = `<section class="inset-panel" data-shared-surface="workspace">
            <p>Pour ajouter un équipement, configurez le terminal depuis sa fiche, dans Identifiants par accès.</p>
            ${ui.createActionButtonMarkup({action:"ssh-trust",label:"Vérification des empreintes SSH",type:"button"})}
            ${field({ key: "sshSearch", label: "Rechercher un équipement, un compte ou une empreinte", inputType: "search" })}
            <p data-empty hidden>Aucun compte SSH configuré.</p>
            <table class="device-table inventory-table"><thead></thead><tbody></tbody></table>
        </section>`;
        const panel = root.firstElementChild;
        const feedback = (message, kind = "success") => ui.notifications.show({key:"ssh-keys", message, kind});
        panel.querySelector('[data-action="ssh-trust"]').addEventListener("click", async () => {
            try {
                const devices = await repo.loadAll();
                await Promise.all([...new Set(devices.map(d=>d.device_type))].map(type=>repo.loadSchema(type)));
                const remote = window.NMPRemoteActions;
                const targets = devices.filter(d=>remote.builtinTargets(remote.actionsForDevice(repo.getSchema(d.device_type),d)).has("ssh"));
                if (!targets.length) return feedback("Aucun équipement compatible SSH.", "info");
                const modal = ui.shell.createChildModal({
                    title:"Vérification des empreintes SSH",
                    bodyMarkup:`<form class="modal-form">
                        ${field({key:"device",label:"Équipement",inputType:"select",
                            options:targets.map((d,i)=>({value:String(i),label:d.name+" · "+d.ip}))})}
                        ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                        ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{type:"submit",label:"Configurer"}]})}
                    </form>`,
                });
                const form = modal.body.querySelector("form");
                ui.formControls.createController({form,onSubmit:async()=>{
                    const device = targets[Number(form.elements.device.value)];
                    modal.close("saved");
                    await window.NMPSharedTerminal.configureTrust(repo, device).catch(e=>feedback(e.message,"error"));
                }});
            } catch (error) { feedback(error.message, "error"); }
        });
        class Accounts extends ui.treeView.SharedTreeView {}
        function renewal(key) {
            if (key?.state !== "active" || !key.due) return "-";
            const remaining = key.remaining;
            if (remaining <= 0) return key.due + " (renouvellement requis)";
            if (remaining <= 7) return key.due + " (urgent, " + remaining + " j)";
            if (remaining <= 15) return key.due + " (moins de 16 jours)";
            if (remaining <= 30) return key.due + " (dans les 30 jours)";
            return key.due;
        }
        const tree = new Accounts({
            headElement: panel.querySelector("thead"), bodyElement: panel.querySelector("tbody"),
            searchInput: panel.querySelector("[name=sshSearch]"), columnVisibility: false,
            getRows: () => rows, getRowKey: row => row.account_id + ":" + (row.key?.id || ""),
            getColumns: () => [
                {key:"name",label:"Équipement",value:r=>r.name},
                {key:"login",label:"Compte",value:r=>r.login || "À renseigner"},
                {key:"roles",label:"Rôles",value:r=>r.roles.join(", ") || "Aucun"},
                {key:"access",label:"Accès",value:r=>r.enabled && r.host_enabled ? "Activé" : "Désactivé"},
                {key:"state",label:"Clé",value:r=>labels[r.key?.state] || "Mot de passe"},
                {key:"fingerprint",label:"Empreinte",value:r=>r.key?.fingerprint || "—"},
                {key:"due",label:"Renouvellement",value:r=>renewal(r.key)},
                {key:"actions",label:"Actions",actions:true,sortable:false},
            ],
            rowActions: [
                {id:"add",icon:"add",title:"Ajouter un compte existant sur la cible"},
                {id:"assign",icon:"edit",title:"Modifier les rôles"},
                {id:"generate",icon:"settings",title:"Générer ou renouveler",visible:([r])=>!r.keys.some(k=>k.state==="pending")},
                {id:"copy",icon:"copy",title:"Copier la clé publique",visible:([r])=>Boolean(r.key)},
                {id:"wizard",icon:"screen",title:"Assistant de déploiement",visible:([r])=>r.key?.state==="pending"},
                {id:"check_removed",icon:"settings",title:"Vérifier le retrait sur OpenSSH",visible:([r])=>r.key?.state==="retired"},
                {id:"revoke",icon:"delete",title:"Révoquer localement",danger:true,visible:([r])=>r.key && !["revoked","removed"].includes(r.key.state)},
            ],
            onTreeAction: ({actionId, rows}) => action(actionId, rows[0]).catch(e => feedback(e.message,"error")),
        });

        async function reload() {
            const accounts = await repo.sshAccounts();
            if (!panel.isConnected) return;
            rows = accounts.flatMap(a => (a.keys.length ? a.keys : [null]).map(key => ({...a,key})));
            panel.querySelector("[data-empty]").hidden = Boolean(rows.length);
            tree.render();
        }

        async function save(row, payload) {
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title:"Confirmer la modification SSH",submit:"Confirmer",help:"Saisissez votre mot de passe de session."},
                request:session_password=>repo.changeSshAccount(row,{...payload, session_password,
                    account_id:row.account_id,version_token:row.version_token,key_id:row.key?.id || ""}),
            });
            if (!result) return false;
            feedback(["activate","deploy"].includes(payload.action)
                ? "Connexion vérifiée. Retirez les anciennes clés publiques de la cible." : "Modification SSH enregistrée.");
            await reload();
            return true;
        }

        async function action(id, row) {
            if (id === "copy") {
                await navigator.clipboard.writeText(row.key.public_key);
                return feedback("Clé publique copiée.");
            }
            if (id === "check_removed") {
                if (await ui.dialogs.showConfirm({
                    title:"Vérifier le retrait sur " + row.name,
                    message:"Retirez uniquement la ligne de cette ancienne clé. ITops vérifiera son absence dans authorized_keys avec la nouvelle clé. Sur Proxmox, ce fichier peut être partagé par tout le cluster.",
                    details:[row.login,row.key.fingerprint,row.key.public_key],confirmLabel:"Vérifier",
                })) await save(row,{action:id});
                return;
            }
            if (id === "revoke") {
                if (await ui.dialogs.showConfirm({title:"Révoquer la clé de " + row.login,
                    message:"ITops cessera de l’utiliser. Supprimez également cette clé sur la cible.",
                    details:[row.name,row.key.fingerprint],danger:true})) await save(row,{action:id});
                return;
            }
            const assign = ["add","assign"].includes(id);
            const roles = assign ? (await repo.terminalConfig(row.dtype,row.device_id)).eligible_roles : [];
            const controls = [];
            if (id === "add") {
                controls.push(field({key:"login",label:"Compte existant sur la cible",required:true}),
                    field({key:"password",label:"Mot de passe SSH",inputType:"password",required:true}));
            }
            if (assign) {
                controls.push(...roles.map((role,i)=>field({key:"role"+i,label:role,inputType:"checkbox",
                    checked:id==="assign" && row.roles.includes(role),uncheckedValue:null})));
                controls.push("<p>Sans rôle, le compte est désactivé. Un rôle ne peut utiliser qu’un compte sur cet équipement.</p>");
            }
            if (id === "generate") {
                controls.push(field({key:"algorithm",label:"Algorithme",inputType:"select",value:"ssh-ed25519",
                    options:["ssh-ed25519","rsa-3072","rsa-4096"].map(value=>({value,label:value}))}),
                    field({key:"days",label:"Renouvellement en jours",inputType:"number",value:365,required:true}));
            }
            if (id === "wizard") {
                controls.push(field({key:"publicKey",label:"1. Installez cette clé publique sur le compte distant",
                    readOnly:true,multiline:true,value:row.key.public_key}),
                    field({key:"deploy",label:"Ajouter automatiquement au fichier .ssh/authorized_keys existant via SFTP",
                        inputType:"checkbox",uncheckedValue:null,help:"Réservé aux comptes OpenSSH compatibles. Sinon, installez la clé manuellement."}),
                    "<p>2. Enregistrer teste une connexion indépendante puis active la clé en cas de succès. En cas d’échec, vérifiez la cible avant de réessayer.</p>");
            }
            const modal = ui.shell.createChildModal({
                title: ({add:"Ajouter un compte",assign:"Rôles",generate:"Générer une clé",wizard:"Déployer et tester"})[id]
                    + " · " + row.name + (id==="add" ? "" : " / " + row.login),
                bodyMarkup:`<form class="modal-form">${controls.join("")}
                    ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                    ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}</form>`,
            });
            const form = modal.body.querySelector("form");
            if (id==="add") form.elements.password.autocomplete="new-password";
            ui.formControls.createController({form,onSubmit:async()=>{
                const items = form.elements;
                const payload = {action:id};
                if (assign) payload.roles = roles.filter((_,i)=>items["role"+i].checked);
                if (id==="add") Object.assign(payload,{login:items.login.value,password:items.password.value});
                if (id==="generate") Object.assign(payload,{algorithm:items.algorithm.value,days:Number(items.days.value)});
                if (id==="wizard") payload.action=items.deploy.checked ? "deploy" : "activate";
                if (await save(row,payload)) modal.close("saved");
            }});
        }
        await reload();
    }
    window.NMPSharedSSHAccounts = Object.freeze({mount});
}());
