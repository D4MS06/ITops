(function () {
    "use strict";
    const ui = window.NMPSharedUi;
    const entries = new Map();
    const keyOf = d => JSON.stringify([d.device_type, d.id]);
    let workspace, tabs, indicator, current, observer;
    const notify = message => ui.notifications.show({ key: "ssh-terminal", kind: "error", message });
    function button(parent, label, click) {
        const template = document.createElement("template");
        template.innerHTML = ui.createActionButtonMarkup({ type: "button", label });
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
        observer.observe(workspace);
        document.addEventListener("click", event => {
            if (event.target.closest("[data-top-menu-button], #top-menu-panel, #cards-grid")) hide();
        }, true);
    }

    function select(entry) {
        if (!entry || entries.get(entry.key) !== entry) return;
        current = entry;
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
        indicator.textContent = "SSH (" + entries.size + ")";
    }

    function remove(entry, explicit = true) {
        if (entries.get(entry.key) !== entry) return;
        entries.delete(entry.key);
        const ws = entry.socket;
        if (explicit && ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ close: true }));
        ws?.close();
        entry.term.dispose();
        entry.container.remove();
        entry.tab.remove();
        entry.close.remove();
        count();
        if (current === entry) {
            current = entries.values().next().value;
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

    async function connect(entry, request, resume = false) {
        const issue = confirmed => request(entry.device, { confirmed, resume });
        let result = await issue([]);
        if (entries.get(entry.key) !== entry) return;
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
                entry.ready = JSON.parse(event.data).ready === true;
                entry.tab.textContent = entry.name;
                if (current === entry) fit();
            } else entry.term.write(new Uint8Array(event.data));
        };
        ws.onclose = async event => {
            if (entries.get(entry.key) !== entry) return;
            const connected = entry.ready;
            entry.ready = false;
            if (connected && event.code === 1006) {
                entry.tab.textContent = entry.name + " …";
                try { await connect(entry, request, true); return; } catch { /* report below */ }
            }
            remove(entry, false);
            if (event.code === 4409) return notify("Alerte SSH : empreinte du serveur non reconnue. Connexion bloquée.");
            if (!event.wasClean || event.code !== 1000)
                notify("Connexion SSH interrompue ou refusée. Vérifiez les droits et la clé de l’hôte.");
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

    async function prepare(entry, setup, repo) {
        const payload = {};
        const progress = "ssh-setup-" + entry.key;
        while (entries.get(entry.key) === entry) {
            ui.notifications.show({key:progress,kind:"loading",message:"Préparation de l’accès SSH à " + entry.name});
            let reply;
            try { reply = await setup(entry.device, payload); }
            finally { ui.notifications.dismiss(progress); }
            if (entries.get(entry.key) !== entry) return false;
            if (reply.step === "ready") {
                if (reply.method === "key") ui.notifications.show({key:progress,kind:"success",message:"Clé SSH installée et testée."});
                return true;
            }
            if (["credentials","role"].includes(reply.step)) {
                const values = await setupFields(reply);
                if (!values) return false;
                Object.assign(payload, values);
                continue;
            }
            const trust = reply.step === "trust";
            if (trust && reply.mode_version && repo) {
                const choice = await configureTrust(repo, {...entry.device, name:entry.name}, reply);
                if (choice === "saved") continue;
                if (choice !== "confirm" || entries.get(entry.key) !== entry) return false;
            }
            const shared = reply.step === "shared";
            if (!trust && !shared && reply.step !== "manual") throw new Error("Étape SSH inconnue.");
            const accepted = await ui.dialogs.showConfirm({
                title:trust ? "Vérifier l’identité de " + entry.name : shared ? "Accès partagé Proxmox" : "Installation manuelle requise",
                message:trust ? "Comparez cette empreinte avec une source indépendante. La confirmation autorise le rôle indiqué et la configuration automatique de la clé."
                    : shared ? "La clé de root sera ajoutée à /etc/pve/priv/authorized_keys. Elle peut donner accès à tous les nœuds du cluster. Autoriser cet ajout ?"
                    : "L’installation automatique est indisponible sur cette cible. Ouvrir la console avec le compte du coffre ?",
                details:trust ? [reply.login + " @ " + reply.address + ":" + reply.port, reply.fingerprint, "Rôle : " + reply.roles.join(", ")]
                    : [reply.login + " @ " + reply.address],
                danger:shared, confirmLabel:trust ? "Empreinte vérifiée" : shared ? "Autoriser pour le cluster" : "Utiliser le mot de passe",
            });
            if (!accepted) return false;
            payload[trust ? "trust" : "scope"] = reply.token;
        }
        return false;
    }

    async function open(device, request, resume = false, setup = null, repo = null) {
        const key = keyOf(device);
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
        const entry = { key, name, device: {device_type: device.device_type, id: device.id}, container, term, fit: fitAddon };
        entries.set(key, entry);
        entry.tab = button(tabs, name + " …", () => select(entry));
        entry.close = button(tabs, "×", () => remove(entry));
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
        catch (error) { remove(entry); notify(error.message || "Connexion SSH impossible."); }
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
        const devices = [...entries.values()].filter(e => e.ready).map(e => e.device);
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
            void open({ ...d, name: d.device_type + " " + d.id }, repository().terminalTicket, true);
        }
    }
    window.NMPSharedTerminal = Object.freeze({ open, openDevice, actions, hide, clear, restore, configureTrust });
}());
