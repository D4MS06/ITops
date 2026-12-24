(function () {
    "use strict";
    const ui = window.NMPSharedUi;
    const entries = new Map();
    const keyOf = d => JSON.stringify([d.device_type, d.id]);
    let workspace, tabs, indicator, current, observer, privilegeButton, identity;
    const notify = message => ui.notifications.show({ key: "ssh-terminal", kind: "error", message });
    function button(parent, label, click, icon) {
        const template = document.createElement("template");
        template.innerHTML = ui.createActionButtonMarkup({ type: "button", label, icon });
        const node = template.content.firstElementChild;
        node.addEventListener("click", click);
        parent.append(node);
        return node;
    }

    function hide() {
        if (workspace && document.fullscreenElement === workspace) void document.exitFullscreen();
        if (workspace) workspace.hidden = true;
    }

    function fit() {
        if (!current || workspace.hidden || !current.container.clientWidth) return;
        current.fit.fit();
        if (current.ready && current.socket.readyState === WebSocket.OPEN) current.socket.send(JSON.stringify({ cols: current.term.cols, rows: current.term.rows }));
    }

    const palettes = {
        graphite: { background: "#10141a", foreground: "#ecf1f7" },
        black: { background: "#000000", foreground: "#e7e7e7" },
        green: { background: "#06150f", foreground: "#8ffaad" },
        light: { background: "#f7fafc", foreground: "#19212b" },
    };
    const storage = () => "itops.ssh.preferences." + ui.treeView.getUserScope();
    function preferences() {
        let saved;
        try { saved = JSON.parse(localStorage.getItem(storage())); } catch { saved = null; }
        return {
            palette: Object.hasOwn(palettes, saved?.palette) ? saved.palette : "graphite",
            fontSize: Number.isInteger(saved?.fontSize) && saved.fontSize >= 10 && saved.fontSize <= 32 ? saved.fontSize : 15,
            cursorStyle: ["block","underline","bar"].includes(saved?.cursorStyle) ? saved.cursorStyle : "block",
            cursorBlink: saved?.cursorBlink !== false,
            fontFamily: ["Consolas","monospace","Courier New"].includes(saved?.fontFamily) ? saved.fontFamily : "monospace",
        };
    }
    function appearance() {
        const {palette, ...options} = preferences();
        return {...options, theme:palettes[palette]};
    }
    function customize() {
        const prefs = preferences();
        const choice = (key,label,values) => ui.createFieldMarkup({key,label,inputType:"select",value:prefs[key],
            options:Object.entries(values).map(([value,label])=>({value,label}))});
        const modal = ui.shell.createChildModal({
            title:"Affichage des terminaux",
            bodyMarkup:`<form class="modal-form">
                ${choice("palette","Couleurs",{graphite:"Graphite",black:"Noir",green:"Vert",light:"Clair"})}
                ${choice("fontFamily","Police",{monospace:"Système",Consolas:"Consolas","Courier New":"Courier New"})}
                ${ui.createFieldMarkup({key:"fontSize",label:"Taille (10 à 32 px)",inputType:"number",value:prefs.fontSize})}
                ${choice("cursorStyle","Curseur",{block:"Bloc",underline:"Souligné",bar:"Barre"})}
                ${ui.createFieldMarkup({key:"cursorBlink",label:"Clignotement",inputType:"checkbox",
                    checked:prefs.cursorBlink,uncheckedValue:null})}
                ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}</form>`,
        });
        const form = modal.body.querySelector("form");
        ui.formControls.createController({form,onSubmit:async()=>{
            const f = form.elements;
            const fontSize = Number(f.fontSize.value);
            if (!Number.isInteger(fontSize) || fontSize < 10 || fontSize > 32) throw new Error("Choisissez une taille de 10 à 32 px.");
            localStorage.setItem(storage(), JSON.stringify({fontSize,palette:f.palette.value,fontFamily:f.fontFamily.value,
                cursorStyle:f.cursorStyle.value,cursorBlink:f.cursorBlink.checked}));
            for (const {term} of entries.values()) term.options = appearance();
            modal.close("saved");
            fit();
            ui.notifications.show({kind:"success",message:"Affichage enregistré pour ce navigateur."});
        }});
    }
    function mount() {
        if (workspace) return;
        workspace = document.createElement("section");
        workspace.className = "ssh-workspace panel";
        workspace.hidden = true;
        workspace.dataset.sharedSurface = "workspace";
        workspace.setAttribute("aria-label", "Terminal SSH");
        tabs = document.createElement("div");
        tabs.className = "ssh-tabs";
        workspace.append(tabs);
        document.getElementById("cards-grid").before(workspace);
        button(tabs, "Retour", hide);
        identity = document.createElement("span");
        tabs.append(identity);
        privilegeButton = button(tabs, "Passer administrateur", () => changePrivileges(current));
        privilegeButton.hidden = true;
        button(tabs, "Affichage", async () => {
            if (document.fullscreenElement === workspace) await document.exitFullscreen();
            customize();
        });
        button(tabs, "Plein écran", async () => {
            try {
                if (document.fullscreenElement) await document.exitFullscreen();
                else await workspace.requestFullscreen();
            } catch { notify("Plein écran indisponible."); }
        });
        indicator = button(document.querySelector(".nav-actions"), "SSH", () => select(current));
        indicator.hidden = true;
        observer = new ResizeObserver(fit);
        document.addEventListener("click", event => {
            if (event.target.closest("[data-top-menu-button], #top-menu-panel, #cards-grid")) hide();
        }, true);
    }

    function updatePrivileges() {
        const admin = Boolean(current?.rootConfirmed);
        const pending = current?.parent && !admin;
        workspace.classList.toggle("ssh-admin", admin);
        const label = admin ? "root via " : pending ? "Authentification " + (current.method || "") + " · " : "Compte · ";
        identity.textContent = current?.login ? label + current.login : "";
        privilegeButton.hidden = !current?.parent && !(current?.ready && current.canElevate && current.repo?.elevateTerminal);
        privilegeButton.textContent = admin ? "Quitter le mode administrateur" : pending ? "Annuler l’élévation" : "Passer administrateur";
        const active = [...entries.values()].some(e => e.rootConfirmed);
        indicator.classList.toggle("ssh-admin-active", active);
        indicator.textContent = "SSH (" + entries.size + ")" + (active ? " · ADMIN" : "");
    }

    async function changePrivileges(entry) {
        if (!entry || entry.pending) return;
        if (entry.parent) return remove(entry);
        if (entry.child) return select(entry.child);
        if (!entry.canElevate || !entry.ready) return;
        entry.pending = true;
        try {
            if (document.fullscreenElement === workspace) await document.exitFullscreen();
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title:"Accès administrateur · " + entry.name,
                    help:entry.interactiveLinux
                        ? "Confirmez votre session ITops. Linux vérifiera ensuite vos droits dans un onglet séparé. ITops sélectionnera automatiquement sudo ou su. Linux peut demander un mot de passe."
                        : entry.su ? "Confirmez votre session ITops. Linux demandera ensuite le mot de passe root dans le nouvel onglet su." : "Confirmez votre mot de passe ITops pour ouvrir une console root séparée. Elle pourra modifier tout le serveur.",
                    submit:"Passer administrateur"},
                request:password => entry.repo.elevateTerminal(entry.device, password),
            });
            if (!result?.ticket || current !== entry || entries.get(entry.key) !== entry || !entry.ready) return;
            await open({...entry.device, name:"Élévation · " + entry.name}, async () => result, false, null, entry.repo, entry);
        } catch (error) {
            notify(error.message || "Élévation refusée.");
        } finally { entry.pending = false; }
    }

    function select(entry) {
        if (!entry || entries.get(entry.key) !== entry) return;
        observer.disconnect();
        current = entry;
        observer.observe(entry.container);
        updatePrivileges();
        workspace.hidden = false;
        for (const item of entries.values()) {
            item.container.hidden = item !== entry;
            item.tab.setAttribute("aria-pressed", String(item === entry));
        }
        fit();
        entry.term.focus();
    }

    function count() {
        indicator.hidden = !entries.size;
        updatePrivileges();
    }

    function remove(entry, explicit = true) {
        if (entries.get(entry.key) !== entry) return;
        if (entry.child) remove(entry.child, explicit);
        if (entry.parent) entry.parent.child = null;
        entry.progress?.close();
        entries.delete(entry.key);
        const ws = entry.socket;
        if (explicit && ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ close: true }));
        ws?.close();
        observer.unobserve(entry.container);
        entry.term.dispose();
        entry.container.remove();
        entry.tab.remove();
        entry.close.remove();
        count();
        if (current === entry) {
            current = entry.parent || entries.values().next().value;
            updatePrivileges();
            if (!current) hide();
            else if (!workspace.hidden) select(current);
        }
    }

    async function paste(entry, value) {
        if (!entry.ready || !value) return;
        if (new TextEncoder().encode(value).length > 60000) return notify("Collage trop volumineux.");
        if (/[\x00-\x1f\x7f-\x9f\u2028\u2029]/.test(value)) {
            if (document.fullscreenElement === workspace) await document.exitFullscreen();
            const ok = await ui.dialogs.showConfirm({
                title: "Collage dans " + entry.name,
                message: "Cette saisie contient des caractères de contrôle et peut exécuter des commandes.",
                details: [JSON.stringify(value)], confirmLabel: "Coller", danger: true,
            });
            if (!ok) return;
        }
        if (current === entry && !workspace.hidden && entry.ready) {
            entry.term.paste(value);
            entry.term.focus();
        }
    }

    function clipboard(entry) {
        const { term, container } = entry;
        term.onSelectionChange(() => {
            const value = term.getSelection();
            if (value) navigator.clipboard?.writeText(value).catch(() => notify("Copie refusée par le navigateur."));
        });
        container.addEventListener("paste", event => {
            event.preventDefault();
            event.stopImmediatePropagation();
            void paste(entry, event.clipboardData?.getData("text/plain"));
        }, true);
        async function read() {
            try { await paste(entry, await navigator.clipboard.readText()); }
            catch { notify("Presse-papiers inaccessible. Utilisez Ctrl+V."); }
        }
        container.addEventListener("contextmenu", event => {
            event.preventDefault();
            event.stopImmediatePropagation();
            void read();
        }, true);
        term.attachCustomKeyEventHandler(event => {
            const key = event.key.toLowerCase();
            if ((event.ctrlKey && key === "v") || (event.shiftKey && key === "insert")) {
                if (event.ctrlKey && !event.shiftKey) return false;
                event.preventDefault();
                if (event.type === "keydown") void read();
                return false;
            }
            if (event.ctrlKey && event.shiftKey && key === "c") {
                if (event.type === "keydown" && term.hasSelection()) {
                    navigator.clipboard?.writeText(term.getSelection()).catch(() => notify("Copie refusée."));
                }
                return false;
            }
            return true;
        });
    }

    async function repairEnrollment(repo, device, active, connectAfter=false) {
        const setup = repo.prepareTerminal;
        const preview = await setup(device, {enrollment:"preview"});
        if (!active()) return false;
        if (preview.step !== "enrollment") {
            if (!connectAfter) throw new Error("Droits de préparation SSH insuffisants pour cette cible.");
            return false;
        }
        if (workspace && document.fullscreenElement === workspace) await document.exitFullscreen();
        const key = "ssh-setup-" + keyOf(device);
        const account = preview.sudo ? preview.login + " avec sudo ou su" : "root";
        const result = await ui.credentialDialogs.requestWithSessionPassword({
            prompt:{
                title:"Préparer ou réparer SSH · " + device.name,
                help:"ITops utilisera le compte " + account + " du coffre sur " + preview.address + ":" + preview.port
                    + " pour détecter les outils Linux et préparer les comptes nominatifs. Avec sudo, ITops installe ou répare itops-enroll et sa clé publique"
                    + (preview.allow_admin ? " et autoriser l’élévation sudo des administrateurs." : ".")
                    + " Le mode géré retire automatiquement les clés nominatives après perte des droits. Confirmez avec votre mot de passe ITops.",
                submit:connectAfter ? "Installer et se connecter" : "Réparer et vérifier",
            },
            request:async session_password=>{
                if (!active()) return null;
                ui.notifications.show({key,kind:"loading",message:"Installation et vérification de la clé d’inscription…"});
                try {
                    const response = await setup(device, {enrollment:"install",scope:preview.token,session_password});
                    if (response.step === "native") {
                        ui.notifications.dismiss(key);
                        if (!active() || !preview.allow_admin || !response.token || !response.users?.length ||
                            response.address !== preview.address || response.port !== preview.port) {
                            throw new Error("La cible ou les autorisations ont changé. Recommencez.");
                        }
                        if (response.root_token && !preview.sudo) {
                            const authorized = await ui.dialogs.showConfirm({
                                title:"Deux clés nominatives · " + device.name,
                                message:"Autoriser ITops à gérer les clés SSH de ce serveur autonome ? Une clé d’inscription limitée à l’adresse source ITops pourra ajouter et retirer des accès, y compris root. Les administrateurs autorisés utiliseront une seconde clé après confirmation ITops.",
                                details:[preview.address + ":" + preview.port,
                                    "Accès nominatif · " + response.users.join(", "),
                                    "Les clés sont créées au premier usage et retirées après perte des droits. Les clusters Proxmox sont exclus."],
                                danger:true, confirmLabel:"Activer les deux clés",
                            });
                            if (!active()) return null;
                            if (authorized) {
                                ui.notifications.show({key,kind:"loading",message:"Vérification de la gestion des clés…"});
                                return await setup(device, {enrollment:"install",scope:response.root_token,session_password,
                                    native_accounts:true,root_keys:true,su_path:response.su_path});
                            }
                            if (preview.root_keys) return null;
                        }
                        const accepted = await ui.dialogs.showConfirm({
                            title:"Préparer les comptes sans sudo · " + device.name,
                            message:"ITops créera ou vérifiera les comptes standard et leurs clés. L’action administrateur utilisera su avec authentification Linux. Aucun paquet ne sera installé.",
                            details:[preview.address + ":" + preview.port, "Utilisateurs autorisés · " + response.users.join(", ")],
                            confirmLabel:"Préparer les comptes",
                        });
                        if (!accepted || !active()) return null;
                        const password = preview.sudo ? await ui.credentialDialogs.promptSessionPassword("", {
                            title:"Préparation avec su · " + device.name, passwordLabel:"Mot de passe root Linux",
                            help:"Utilisé uniquement pour cette préparation sur " + preview.address + ". Ne saisissez pas votre mot de passe ITops.",
                            submit:"Préparer avec su",
                        }) : "";
                        if (!active() || (preview.sudo && !password)) return null;
                        ui.notifications.show({key,kind:"loading",message:"Préparation des comptes standard…"});
                        return await setup(device, {enrollment:"install",scope:response.token,session_password,
                            native_accounts:true,su_path:response.su_path,password});
                    }
                    if (response.step !== "sudo_required") return response;
                    ui.notifications.dismiss(key);
                    if (!active() || !preview.allow_admin || preview.sudo || !response.token ||
                        response.address !== preview.address || response.port !== preview.port) {
                        throw new Error("La cible ou les autorisations ont changé. Recommencez.");
                    }
                    const accepted = await ui.dialogs.showConfirm({
                        title:"Installer sudo sur " + device.name + " ?",
                        message:"sudo et visudo sont absents. ITops actualisera l’index APT et vérifiera que seul le paquet sudo doit être installé avant de poursuivre la préparation SSH.",
                        details:[preview.address + ":" + preview.port,
                            "L’installation peut activer des règles sudo existantes. Aucun dépôt ne sera ajouté."],
                        danger:true, confirmLabel:"Installer sudo et continuer",
                    });
                    if (!accepted || !active()) return null;
                    ui.notifications.show({key,kind:"loading",message:"Installation de sudo et vérification de l’accès SSH…"});
                    return await setup(device, {enrollment:"install",scope:response.token,install_sudo:true,session_password});
                } finally { ui.notifications.dismiss(key); }
            },
        });
        if (!result || !active()) return null;
        if (result.method !== "personal") throw new Error("Installation SSH non confirmée.");
        ui.notifications.show({key,kind:"success",message:connectAfter
            ? "Accès vérifié. Ouverture du compte nominatif…"
            : "Inscription et accès nominatif vérifiés."});
        return true;
    }

    async function offerEnrollment(entry, request) {
        const active = () => entries.get(entry.key) === entry && current === entry;
        if (!entry.repo?.prepareTerminal || !active() || entry.parent || entry.installAttempted) return false;
        entry.installAttempted = true;
        const installed = await repairEnrollment(entry.repo, {...entry.device,name:entry.name}, active, true);
        if (installed === false) return false;
        if (!installed || !active()) {
            if (entries.get(entry.key) === entry) remove(entry, false);
            return true;
        }
        await connect(entry, request);
        return true;
    }

    async function connect(entry, request, resume = false) {
        let passwordRescue = Boolean(entry.passwordRescue);
        entry.passwordRescue = false;
        const issue = confirmed => request(entry.device, { confirmed, resume, password_rescue:passwordRescue });
        let result = await issue([]);
        if (entries.get(entry.key) !== entry) return;
        if (result.password_rescue_required) {
            passwordRescue = await ui.dialogs.showConfirm({
                title:"Accès SSH de secours · " + entry.name,
                message:"Aucune clé active pour ce compte. Utiliser le mot de passe du coffre pour cette session uniquement ?",
                danger:true, confirmLabel:"Utiliser le mot de passe",
            });
            if (!passwordRescue || entries.get(entry.key) !== entry) return remove(entry);
            result = await issue([]);
            if (entries.get(entry.key) !== entry) return;
        }
        if (result.confirm) {
            const ok = await ui.dialogs.showConfirm({ title: "Connexion simultanée",
                message: "Déjà connecté à cet équipement : " + result.confirm.join(", "), confirmLabel: "Continuer" });
            if (!ok || entries.get(entry.key) !== entry) return remove(entry);
            result = await issue(result.confirm);
        }
        if (entries.get(entry.key) !== entry) return;
        if (!result.ticket) throw new Error("Les connexions ont changé. Recommencez.");
        const url = new URL("/terminal/ws", location.href);
        url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
        const ws = entry.socket = new WebSocket(url);
        ws.binaryType = "arraybuffer";
        ws.onopen = () => ws.send(result.ticket);
        ws.onmessage = event => {
            if (entries.get(entry.key) !== entry) return;
            if (typeof event.data === "string") {
                const status = JSON.parse(event.data);
                if (Boolean(status.elevated) !== Boolean(entry.parent)) return remove(entry);
                entry.ready = status.ready === true;
                if (entry.ready && entry.steps) {
                    entry.progress?.update(entry.steps,"Terminal connecté.",true);
                    entry.steps = null;
                }
                entry.canElevate = status.can_elevate;
                entry.su = Boolean(status.su);
                entry.interactiveLinux = Boolean(status.interactive_linux);
                entry.login = status.login;
                entry.method = status.method;
                entry.rootConfirmed = Boolean(entry.parent && entry.ready && status.root_confirmed === true);
                const title = entry.rootConfirmed ? "ADMIN · " + entry.parent.name : entry.name;
                entry.tab.title = entry.login || entry.name;
                entry.tab.textContent = title;
                entry.tab.classList.toggle("ssh-admin-active", entry.rootConfirmed);
                if (entry.rootConfirmed) {
                    const badge = document.createElement("span");
                    badge.className = "ssh-root-confirmed";
                    badge.textContent = "root confirmé";
                    entry.tab.append(badge);
                    entry.tab.setAttribute("aria-label", title);
                    entry.tab.title = "root confirmé · " + entry.login;
                }
                entry.close.setAttribute("aria-label", "Déconnecter " + title);
                updatePrivileges();
                if (current === entry) fit();
            } else entry.term.write(new Uint8Array(event.data));
        };
        ws.onclose = async event => {
            if (entries.get(entry.key) !== entry) return;
            const connected = entry.ready;
            entry.ready = false;
            if (entry.child) remove(entry.child, false);
            if (connected && !entry.parent && event.code === 1006) {
                entry.tab.textContent = entry.name + " …";
                try { await connect(entry, request, true); return; } catch { /* report below */ }
            }
            if (event.code === 4410) {
                try {
                    if (await offerEnrollment(entry, request)) return;
                    notify("Inscription Linux refusée. Dans Coffre de secrets → Politiques d’accès SSH, un administrateur peut ouvrir l’engrenage de l’équipement et relancer la préparation ou la réparation.");
                } catch (error) {
                    notify(error.message || "Installation SSH impossible.");
                }
                if (entries.get(entry.key) === entry) remove(entry, false);
                return;
            }
            remove(entry, false);
            if (event.code === 4411) return notify("Élévation Linux indisponible. Demandez à un administrateur de vérifier la préparation Linux via l’engrenage dans Politiques d’accès SSH.");
            if (connected && entry.parent && !entry.rootConfirmed)
                return notify("Élévation interrompue ou refusée. Les droits root n’ont pas été confirmés.");
            if (event.code === 4409) return notify("Connexion bloquée. Faites vérifier l’empreinte sur la console du serveur avant de modifier le coffre.");
            if (!event.wasClean || event.code !== 1000)
                notify("Connexion SSH interrompue ou refusée. Relancez le terminal. Si le problème persiste, faites vérifier le compte et sa clé dans Coffre de secrets → Comptes et clés SSH.");
        };
    }

    async function configureTrust(repo, device, challenge = null) {
        const field = ui.createFieldMarkup;
        const config = challenge || await repo.terminalConfig(device.device_type, device.id);
        let finish, outcome = "saved";
        const closed = new Promise(resolve => { finish = resolve; });
        const pinned = Boolean(config.approved_key || config.reference);
        const configuredMode = config.trust_mode || "trusted";
        // Only preselect the option. The server requires an explicit save before trusting a new host.
        const initialMode = !pinned && !config.trust_configured && configuredMode === "trusted" ? "tofu" : configuredMode;
        const modal = ui.shell.createChildModal({
            title:(challenge ? "Première connexion SSH · " : "Vérification SSH · ") + device.name,
            onClose:reason => finish(reason === "saved" ? outcome : null),
            bodyMarkup:`<form class="modal-form">
                ${field({key:"target",label:"Équipement",readOnly:true,value:config.address + ":" + config.port})}
                ${challenge ? field({key:"observed",label:"Empreinte présentée par le serveur",readOnly:true,value:challenge.fingerprint,
                    help:"Compte " + challenge.login + " · Rôle " + challenge.roles.join(", ")}) : ""}
                ${field({key:"mode",label:"Mode de vérification",inputType:"select",value:initialMode,
                    options:[{value:"trusted",label:"Automatique avec référence fiable"},
                        {value:"manual",label:"Vérification manuelle"},
                        {value:"tofu",label:"Faire confiance à la première connexion"}],
                    help:"Sans référence, le mode automatique demande une vérification manuelle. Le mode manuel demande confirmation même si la référence correspond."})}
                ${field({key:"reference",label:"Empreinte SHA256 de confiance",value:config.reference || config.pinned_fingerprint || "",
                    readOnly:pinned,help:"Copiez l’empreinte publique vérifiée dans PuTTY ou sur le serveur. Ne saisissez aucune clé privée."})}
                <p>Si vous choisissez de faire confiance à la première connexion, ITops mémorise l’empreinte du premier serveur qui répond sans vérifier son identité. Dans tous les modes, ITops bloque la connexion si l’empreinte change.</p>
                ${config.approved_key ? "<p>L’identité est déjà vérifiée. Le choix du mode ne réinitialise pas la clé enregistrée.</p>" : ""}
                ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},challenge ? {type:"submit",label:"Continuer"} : {preset:"save"}]})}
            </form>`,
        });
        const form = modal.body.querySelector("form");
        function syncReference() {
            form.elements.reference.disabled = !pinned && form.elements.mode.value === "tofu";
        }
        form.elements.mode.addEventListener("change", syncReference);
        syncReference();
        ui.formControls.createController({form,onSubmit:async()=>{
            const mode = form.elements.mode.value;
            let reference = form.elements.reference.disabled ? "" : form.elements.reference.value.trim();
            if (challenge && mode === "trusted" && !reference) {
                outcome = "confirm";
                return modal.close("saved");
            }
            if (mode === "tofu" && !pinned && !reference && !await ui.dialogs.showConfirm({
                title:"Accepter la première empreinte sans vérification ?",
                message:"Un serveur qui usurpe cette adresse lors du premier accès pourrait recevoir le mot de passe SSH.",
                details:[device.name,config.address],confirmLabel:"Accepter la première empreinte",danger:true,
            })) return;
            if (challenge && mode === "tofu") reference = challenge.fingerprint;
            const result = await ui.credentialDialogs.requestWithSessionPassword({
                prompt:{title:"Modifier la vérification SSH",help:"Confirmez votre mot de passe de session.",submit:"Enregistrer"},
                request:session_password=>repo.saveHostTrust(device.device_type,device.id,
                    {mode,reference,session_password,observed:challenge?.fingerprint,version_token:challenge ? challenge.mode_version : config.version_token}),
            });
            if (!result) return;
            modal.close("saved");
            ui.notifications.show({kind:"success",message:"Vérification SSH enregistrée pour " + device.name});
        }});
        return closed;
    }

    function setupFields(reply) {
        return new Promise(resolve => {
            const field = ui.createFieldMarkup;
            const role = reply.step === "role";
            const fields = role
                ? field({key:"role",label:"Rôle à autoriser",inputType:"select",options:reply.roles.map(value=>({value,label:value}))})
                : field({key:"login",label:"Identifiant SSH",value:reply.login,readOnly:Boolean(reply.login),required:true})
                    + field({key:"password",label:"Mot de passe SSH à enregistrer dans le coffre",inputType:"password",required:true});
            const modal = ui.shell.createChildModal({
                title:"Première connexion SSH", onClose:()=>resolve(null),
                bodyMarkup:`<form class="modal-form">${fields}
                    ${ui.formControls.createFeedbackMarkup({data:{feedback:""}})}
                    ${ui.formControls.createModalActionsMarkup({buttons:[{preset:"cancel"},{preset:"save"}]})}</form>`,
            });
            const form = modal.body.querySelector("form");
            if (!role) form.elements.password.autocomplete = "new-password";
            ui.formControls.createController({form,onSubmit:async()=>{
                resolve(role ? {role:form.elements.role.value} : {login:form.elements.login.value,password:form.elements.password.value});
                modal.close("saved");
            }});
        });
    }

    function setupReport(entry, pending) {
        const modal = ui.progress.createModal({
            width:"min(540px, calc(100vw - 32px))",
            title:"Préparation SSH · " + entry.name,
        });
        const render = modal.track(pending);
        return {
            close:()=>modal.close("saved"),
            update(lines, message, done=false) {
                render({label:done ? message : entry.name,steps:done ? lines : [...lines,message],completed:lines.length});
            },
        };
    }

    async function prepare(entry, setup, repo, active = () => entries.get(entry.key) === entry, configureOnly=false) {
        const payload = {preview_progress:true};
        const progress = entry.feedbackKey || "ssh-setup-" + entry.key;
        while (active()) {
            if (!entry.progress) ui.notifications.show({key:progress,kind:"loading",message:"Préparation de l’accès SSH à " + entry.name});
            let reply;
            try { reply = await setup(entry.device, payload); }
            finally { ui.notifications.dismiss(progress); }
            if (!active()) return false;
            if (reply.step === "preparing") {
                payload.preview_progress = false;
                entry.progress = setupReport(entry,"Vérification de l’identité du serveur, connexion de préparation et contrôle de la configuration SSH…");
                continue;
            }
            if (reply.step !== "ready") {
                entry.progress?.close();
                entry.progress = null;
            }
            if (reply.step === "ready") {
                if (reply.method === "key" && typeof reply.generated === "boolean") {
                    entry.steps = ["Identité du serveur vérifiée", "Connexion au compte de préparation réussie",
                        "Configuration des clés SSH contrôlée",reply.generated ? "Nouvelle clé générée" : "Clé en attente réutilisée",
                        "Clé publique déployée", "Connexion par clé testée et validée"];
                    entry.progress?.update(entry.steps,configureOnly ? "Accès préparé. Aucune console ouverte." : "Ouverture du terminal…",configureOnly);
                } else {
                    entry.progress?.close();
                    entry.progress = null;
                }
                entry.passwordRescue = reply.method === "password" && Boolean(payload.scope);
                if (reply.method === "key") ui.notifications.show({key:progress,kind:"success",message:"Clé SSH installée et testée."});
                return true;
            }
            if (["credentials","role"].includes(reply.step)) {
                const values = await setupFields(reply);
                if (!values) return false;
                Object.assign(payload, values);
                if (reply.step === "credentials") entry.progress = setupReport(entry,"Vérification du serveur et du compte de préparation…");
                continue;
            }
            if (configureOnly && reply.step === "manual") {
                throw new Error("Clé non déployée. Vérifiez le compte SSH dans Comptes et clés SSH.");
            }
            const trust = reply.step === "trust";
            if (trust && reply.mode_version && repo) {
                const choice = await configureTrust(repo, {...entry.device, name:entry.name}, reply);
                if (choice === "saved") {
                    if (!active()) return false;
                    entry.progress = setupReport(entry,"Contrôle du serveur et préparation de la clé SSH…");
                    continue;
                }
                if (choice !== "confirm" || !active()) return false;
            }
            const shared = reply.step === "shared";
            if (!trust && !shared && reply.step !== "manual") throw new Error("Étape SSH inconnue.");
            const accepted = await ui.dialogs.showConfirm({
                title:trust ? "Vérifier l’identité de " + entry.name : shared ? "Accès partagé Proxmox" : "Accès SSH de secours",
                message:trust ? "Comparez cette empreinte avec une source indépendante. La confirmation autorise le rôle indiqué et la configuration automatique de la clé."
                    : shared ? "La clé de root sera ajoutée à /etc/pve/priv/authorized_keys. Elle peut donner accès à tous les nœuds du cluster. Autoriser cet ajout ?"
                    : "L’installation automatique de la clé est indisponible. Utiliser le mot de passe du coffre pour cette session uniquement ?",
                details:trust ? [reply.login + " @ " + reply.address + ":" + reply.port, reply.fingerprint, "Rôle : " + reply.roles.join(", ")]
                    : [reply.login + " @ " + reply.address],
                danger:shared, confirmLabel:trust ? "Empreinte vérifiée" : shared ? "Autoriser pour le cluster" : "Utiliser le mot de passe",
            });
            if (!accepted) return false;
            payload[trust ? "trust" : "scope"] = reply.token;
            if (trust || shared) entry.progress = setupReport(entry,trust
                ? "Connexion de préparation et contrôle des accès SSH…"
                : "Déploiement et test de la clé SSH…");
        }
        return false;
    }

    function chooseSudoSource(repo,device,response,active){
        const target=response.target;
        const system=[target.distribution,target.version,target.codename,target.arch].join(" · ");
        const controls=ui.formControls;
        return new Promise(resolve=>{
            const modal=ui.shell.createChildModal({
                title:"Prérequis Linux · "+device.name,
                onClose:()=>resolve(null),
                bodyMarkup:'<form class="modal-form">'+controls.createFieldMarkup({
                    key:"bundle",label:"Installer sudo · "+system,
                    options:[...response.bundles.map(id=>({value:id,label:"Catalogue local · "+id.slice(0,12)})),
                        {value:"import",label:"Importer un lot hors ligne (.zip)"},
                        {value:"online",label:"Dépôts APT configurés sur le serveur"}],
                    value:response.bundles[0]||"import",
                    help:"Le mode hors ligne vérifie la signature avec le trousseau du serveur. Aucun dépôt réseau ne sera consulté."})+
                    controls.createFieldMarkup({key:"command",label:"Commande sur le poste connecté · Python 3.11+",readOnly:true,
                        value:["python","prepare_sudo_bundle.py",target.distribution,target.codename,target.arch].join(" ")})+
                    controls.createFeedbackMarkup({data:{feedback:""}})+
                    controls.createModalActionsMarkup({buttons:[{name:"builder",type:"button",label:"Télécharger le préparateur"},
                        {name:"cancel",type:"button",label:"Annuler"},
                        {type:"submit",className:"primary-btn",label:"Continuer"}]})+'</form>'
            });
            const form=modal.body.querySelector("form");
            form.elements.cancel.onclick=()=>modal.close();
            form.elements.builder.onclick=async()=>{
                try{
                    const {source}=await repo.sudoBuilder();
                    await window.NMPSharedDownload.saveBlob(new Blob([source],{type:"text/plain"}),"prepare_sudo_bundle.py");
                }catch(error){form.querySelector("[data-feedback]").textContent=error.message;}
            };
            form.onsubmit=event=>{
                event.preventDefault();
                return controls.runSubmission(form,async()=>{
                    const feedback=form.querySelector("[data-feedback]");
                    try{
                        let id=form.elements.bundle.value;
                        const live=()=>active()&&form.isConnected;
                        if(id==="import"){
                            const file=await window.NMPSharedImport.pickFile({accept:".zip"});
                            if(!file||!live())return;
                            if(file.size>32*1024*1024)throw Error("Le lot dépasse 32 Mio.");
                            const entry=await repo.importPrerequisite(device,file);
                            if(!["distribution","codename","arch"].every(k=>entry[k]===target[k]))
                                throw Error("Lot enregistré pour une autre distribution ou architecture.");
                            id=entry.id;
                        }
                        if(!live())return;
                        const online=id==="online";
                        if(!online&&!/^[a-f0-9]{64}$/.test(id))throw Error("Lot incorrect.");
                        const ok=await ui.dialogs.showConfirm({title:"Installer sudo · "+device.name,
                            message:online?"Actualiser les dépôts APT configurés et installer sudo ?":
                                "Installer uniquement sudo après contrôle de la signature et des dépendances ?",
                            details:[system,online?"Accès aux dépôts requis":"Lot local · "+id.slice(0,12),
                                "L’installation peut activer des droits locaux."],
                            danger:true,confirmLabel:"Installer sudo et continuer"});
                        if(ok&&live()){
                            resolve(online?"":id);
                            modal.close("saved");
                        }
                    }catch(error){feedback.textContent=error.message;}
                });
            };
        });
    }

    async function prepareCollection(repo, device, active, progress=()=>{}) {
        const login=await ui.dialogs.showPrompt({
            title:"Préparer Linux · "+device.name,label:"Compte temporaire avec sudo ou root",
            message:"Vérifiez votre accès de secours sur "+device.ip+". Le mot de passe de préparation ne sera pas enregistré. Les comptes existants seront conservés.",
            confirmLabel:"Vérifier la cible"
        });
        if(!login||!active())return false;
        const params={restricted_setup:true,login};
        const preview=await repo.prepareTerminal(device,{...params,enrollment:"preview"});
        if(!active())return false;
        if(preview.step!=="enrollment"||preview.address!==device.ip||!preview.allow_admin)
            throw new Error("Vérifiez la politique SSH nominative et la clé de cet hôte.");
        progress(1,"Identité enregistrée vérifiée. La connexion sera testée lors de la préparation.");
        const password=await ui.credentialDialogs.promptSessionPassword("",{
            title:"Accès temporaire · "+preview.address+":"+preview.port,passwordLabel:"Mot de passe Linux de "+login,
            help:"ITops installera les clés nominatives et le programme sudo limité aux opérations de collecte. Retirez les droits temporaires après vérification.",
            submit:"Continuer"
        });
        if(!password||!active())return false;
        const result=await ui.credentialDialogs.requestWithSessionPassword({
            prompt:{title:"Préparer "+device.name,help:"Confirmez votre mot de passe ITops pour installer et tester les accès sur "+device.ip+".",submit:"Préparer"},
            request:async session_password=>{
                if(!active())return null;
                progress(1,"Vérification des prérequis, préparation et tests des deux accès…");
                const install={...params,enrollment:"install",password,session_password};
                const response=await repo.prepareTerminal(device,{...install,scope:preview.token});
                if(response.step!=="sudo_required")return response;
                if(!active()||!response.token||response.address!==preview.address||response.port!==preview.port)return null;
                const offline_bundle=await chooseSudoSource(repo,device,response,active);
                if(offline_bundle===null||!active())return null;
                progress(1,offline_bundle?"Contrôle du lot hors ligne et installation locale…":"Contrôle des dépôts APT…");
                return repo.prepareTerminal(device,{...install,scope:response.token,install_sudo:true,offline_bundle});
            }
        });
        if(!result||!active())return false;
        if(result.step!=="ready"||result.method!=="personal")throw new Error("Préparation non confirmée.");
        ui.notifications.show({key:"deploy-ssh",kind:"success",message:"Accès nominatif et sudo restreint vérifiés. Retirez les droits temporaires de préparation."});
        return true;
    }

    async function configureDevice(repo, device, active, feedbackKey) {
        const accepted = await ui.dialogs.showConfirm({
            title:"Configurer l’accès SSH · " + device.name,
            message:"ITops vérifiera l’identité du serveur et préparera le compte SSH principal avec les identifiants du coffre. Une clé sera déployée et testée si le serveur le permet.",
            details:[device.ip],confirmLabel:"Préparer la connexion",
        });
        if (!accepted || !active()) return false;
        const entry = {key:keyOf(device),name:device.name,device,feedbackKey};
        try { return await prepare(entry,repo.prepareTerminal,repo,active,true); }
        finally { if (!active() || !entry.steps) entry.progress?.close(); }
    }

    async function open(device, request, resume = false, setup = null, repo = null, parent = null) {
        const key = keyOf(device) + (parent ? ":admin" : "");
        if (entries.has(key)) return select(entries.get(key));
        if (location.protocol !== "https:" && !["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)) {
            return notify("HTTPS est requis pour la console SSH.");
        }
        mount();
        const name = device.name || device.ip || device.id;
        const container = document.createElement("div");
        container.className = "ssh-screen";
        workspace.append(container);
        const term = new window.Terminal({ scrollback: 10000, ...appearance() });
        const fitAddon = new window.FitAddon.FitAddon();
        term.loadAddon(fitAddon);
        const entry = { key, name, parent, repo, device: {device_type: device.device_type, id: device.id}, container, term, fit: fitAddon };
        if (parent) parent.child = entry;
        entries.set(key, entry);
        entry.tab = button(tabs, name + " …", () => select(entry));
        entry.close = button(tabs, "", () => remove(entry), "close");
        entry.close.setAttribute("aria-label", "Déconnecter " + name);
        count();
        workspace.hidden = false;
        term.open(container);
        clipboard(entry);
        term.onData(data => {
            if (entry.ready && entry.socket.readyState === WebSocket.OPEN) entry.socket.send(new TextEncoder().encode(data));
        });
        select(entry);
        try {
            if (setup && !resume && !await prepare(entry, setup, repo)) return remove(entry);
            await connect(entry, request, resume);
        }
        catch (error) { remove(entry); notify(entry.name + " · " + (error.message || "Connexion SSH impossible. Vérifiez la disponibilité du serveur SSH.")); }
    }

    function openDevice(device, repo) {
        return open(device, repo.terminalTicket, false, repo.prepareTerminal, repo);
    }

    function actions(actions, modules) {
        if (!modules?.some(m => m.code === "network_equipment" && m.granted && m.permissions?.includes("ssh_connect"))) return [];
        return window.NMPRemoteActions.builtinTargets(actions).has("ssh")
            ? [{ id: "ssh-terminal", label: "Terminal SSH", title: "Terminal SSH", icon: "ssh-terminal", rowAction: true }]
            : [];
    }
    function clear() { for (const entry of entries.values()) remove(entry); }
    const storageKey = "itops.ssh.resume";
    window.addEventListener("pagehide", () => {
        if (!entries.size) return;
        const devices = [...entries.values()].filter(e => e.ready && !e.parent).map(e => e.device);
        try { sessionStorage.setItem(storageKey, JSON.stringify(devices)); }
        catch { /* Storage may be disabled. Always release the sockets. */ }
        for (const entry of [...entries.values()]) remove(entry, false);
    });
    function restore(repository) {
        let devices;
        try {
            const saved = sessionStorage.getItem(storageKey);
            sessionStorage.removeItem(storageKey);
            devices = JSON.parse(saved);
        } catch { return; }
        if (!Array.isArray(devices)) return;
        for (const d of devices) {
            if (typeof d?.device_type !== "string" || typeof d.id !== "string") continue;
            void open({ ...d, name: d.device_type + " " + d.id }, repository().terminalTicket, true, null, repository());
        }
    }
    window.NMPSharedTerminal = Object.freeze({ open, openDevice, actions, hide, clear, restore, configureTrust, repairEnrollment, configureDevice, prepareCollection });
}());
