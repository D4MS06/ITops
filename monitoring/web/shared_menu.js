(function () {
    const escapeText=value=>window.NMPSharedApi.escapeHtml(String(value ?? ''));
    const TOP_MENU_LAYOUTS = Object.freeze({
        monitoring: Object.freeze([
            Object.freeze({ key: "modules", label: "Services" }),
            Object.freeze({ key: "supervision", label: "Supervision" }),
            Object.freeze({ key: "tools", label: "Outils" }),
            Object.freeze({ key: "help", label: "Aide" }),
        ]),
        network_equipment: Object.freeze([
            Object.freeze({ key: "modules", label: "Services" }),
            Object.freeze({ key: "equipments", label: "Equipements" }),
            Object.freeze({ key: "help", label: "Aide" }),
        ]),
        portal: Object.freeze([
            Object.freeze({ key: "supervision", label: "Gestion" }),
            Object.freeze({ key: "configuration", label: "Configuration" }),
            Object.freeze({ key: "help", label: "Aide" }),
        ]),
        module: Object.freeze([
            Object.freeze({ key: "services", label: "Services" }),
            Object.freeze({ key: "data", label: "Données" }),
            Object.freeze({ key: "help", label: "Aide" }),
        ]),
    });

    function workspaceMenuActions(entries = []) {
        return entries.flatMap(entry=>{
            if(!Array.isArray(entry.items))return [entry];
            const items=entry.items.filter(Boolean);
            if(!items.length)return [];
            if(items.length===1 && items[0].action){
                const item=items[0];
                return [{id:item.action,label:item.compactLabel || item.label,disabled:Boolean(entry.disabled || item.disabled)}];
            }
            const {items:ignored,...menu}=entry;
            return [menu];
        });
    }

    function importExportEntries({importAction, exportAction, importLabel = "Importer", exportLabel = "Exporter", importDisabled = false} = {}) {
        return [
            ...(importAction ? [{label:importLabel,action:importAction,disabled:importDisabled}] : []),
            ...(exportAction ? [{label:exportLabel,action:exportAction}] : []),
        ];
    }

    function topMenuLayout(name = "portal") {
        const normalizedName = String(name || "").trim().toLowerCase();
        const layout = TOP_MENU_LAYOUTS[normalizedName] || TOP_MENU_LAYOUTS.portal;
        return layout.map((entry) => ({ ...entry }));
    }

    function applyTopMenuLayout(menuBar, name = "portal") {
        if (!(menuBar instanceof HTMLElement)) {
            return [];
        }
        const layout = topMenuLayout(name);
        const buttons = Array.from(menuBar.querySelectorAll("[data-top-menu-button]"));
        buttons.forEach((button, index) => {
            const entry = layout[index];
            button.hidden = !entry;
            if (!entry) {
                button.dataset.menuKey = "";
                return;
            }
            button.dataset.menuKey = entry.key;
            button.textContent = entry.label;
            button.setAttribute("aria-haspopup", "true");
            if (!button.hasAttribute("aria-expanded")) button.setAttribute("aria-expanded", "false");
        });
        return layout;
    }

    function createMenuButton(label, action, hint, disabled) {
        return `
        <button
            class="context-menu-item"
            type="button"
            data-action="${escapeText(action)}"
            ${disabled ? "disabled" : ""}
        >
            <span>${escapeText(label)}</span>
            <span class="context-menu-hint">${escapeText(hint)}</span>
        </button>
    `;
    }

    function createSubmenu(label, itemsMarkup, disabled) {
        return `
        <div class="context-menu-submenu">
            <button class="context-menu-summary" type="button" aria-expanded="false" ${disabled ? "disabled" : ""}>
                <span>${escapeText(label)}</span>
                <span class="context-menu-hint">${disabled ? "Indisponible" : ">"}</span>
            </button>
            ${disabled ? "" : `<div class="context-menu-submenu-panel">${itemsMarkup}</div>`}
        </div>
    `;
    }

    function buildDeviceConfigSubmenu(options = {}) {
        const createButtonForContext = typeof options.createButton === "function"
            ? options.createButton
            : createMenuButton;
        const configEnabled = Boolean(options.configEnabled);
        const hasConfigFiles = Boolean(options.hasConfigFiles);
        const manageRequiresFiles = options.manageRequiresFiles !== false;
        const actions = options.actions || {};
        return createSubmenu(
            "Fichiers de configuration",
            [
                createButtonForContext("Telecharger", String(actions.download || ""), "", !configEnabled || !hasConfigFiles),
                createButtonForContext("Importer un fichier de conf", String(actions.import || ""), "", !configEnabled),
                createButtonForContext("Gestion des fichiers", String(actions.manage || ""), "", !configEnabled || (manageRequiresFiles && !hasConfigFiles)),
            ].join(""),
            !configEnabled,
        );
    }

    function renderMenuEntry(entry) {
        if (Array.isArray(entry?.items) && entry.items.length) {
            const itemsMarkup = entry.items
                .map((item) => renderMenuEntry(item))
                .join("");
            return createSubmenu(entry.label, itemsMarkup, Boolean(entry.disabled));
        }
        return createMenuButton(entry?.label || "", entry?.action || "", "", Boolean(entry?.disabled));
    }

    function renderTopMenuEntry(entry) {
        return renderMenuEntry(entry);
    }

    function renderTopMenuGroup(entries) {
        return `
        <div class="context-menu-group">
            ${(entries || []).map((entry) => renderTopMenuEntry(entry)).join("")}
        </div>
    `;
    }

    function commonDefinitions() {
        return {
            supervision: [
                {
                    label: "Serveur web",
                    items: [
                        { label: "Parametres...", action: "menu:web" },
                        { label: "Export certificat HTTPS...", action: "menu:cert" },
                    ],
                },
            ],
            display: [],
            help: [
                { label: "A propos...", action: "menu:about" },
            ],
        };
    }

    function buildCommonActions(ctx) {
        return {
            "menu:portal": () => ctx.navigatePortal(),
            "menu:web": () => ctx.openWebServerSettingsModal(),
            "menu:cert": async () => {
                try {
                    await ctx.downloadHttpsRootCertificate();
                    ctx.openModal(
                        "Certificat HTTPS",
                        `
                        <section class="modal-section">
                            <p>Certificat racine telecharge.</p>
                            <p class="muted">Importe ce certificat uniquement sur les postes autorises (Trusted Root).</p>
                        </section>
                    `,
                        { width: "min(560px, calc(100vw - 40px))" },
                    );
                } catch (error) {
                    ctx.openModal(
                        "Certificat HTTPS",
                        `
                        <section class="modal-section">
                            <p class="error-text">${ctx.escapeHtml(ctx.normalizeErrorMessage(error.message))}</p>
                        </section>
                    `,
                        { width: "min(560px, calc(100vw - 40px))" },
                    );
                }
            },
            "menu:about": () => ctx.openModal(
                "A propos",
                `
                <section class="modal-section">
                    <h3>ITops</h3>
                    <p class="muted">Version web: ${ctx.escapeHtml(ctx.getAppVersionText())}</p>
                    <p class="muted">${ctx.aboutText || "Interface web alignee au runtime desktop."}</p>
                </section>
            `,
                { width: "min(560px, calc(100vw - 40px))" },
            ),
        };
    }

    function portalRouteForModuleRoute(routePath) {
        const route = String(routePath || "").trim();
        // Module routes beginning with a hash are handled by the portal.  A
        // standalone module such as Monitoring must therefore navigate back
        // to the portal document before applying that hash.
        return route.startsWith("#") ? `/${route}` : route;
    }

    function navigationEntries(entries = []) {
        const ids = new Set();
        return (Array.isArray(entries) ? entries : []).filter((entry) => entry && entry.available !== false)
            .map((entry) => ({ ...entry, id: String(entry.id || "").trim(), label: String(entry.label || "").trim() }))
            .filter((entry) => {
                if (!entry.id || !entry.label || ids.has(entry.id)) return false;
                ids.add(entry.id);
                return true;
            });
    }

    function navigationHref(value) {
        const raw = String(value || "").trim();
        if (!raw) return "";
        try {
            const url = new URL(raw, window.location.href);
            return url.origin === window.location.origin && ["http:", "https:"].includes(url.protocol)
                ? `${url.pathname}${url.search}${url.hash}` : "";
        } catch (_error) { return ""; }
    }

    function moduleNavigationEntries(rows = [], options = {}) {
        const allowed = (Array.isArray(rows) ? rows : []).filter(row => row?.granted && row.is_active && String(row.route_path || "").trim());
        const entities = Array.isArray(options.entities) ? options.entities : [];
        const assigned = new Set(options.assignedModuleCodes || entities.flatMap(entity => (entity.modules || []).map(view=>view.module_code)));
        const entryFor = (row, view = null) => ({
                id: String(row.code || "").trim().toLowerCase(),
                label: row.label || row.code,
                ...(options.identityForRow ? options.identityForRow(row) : window.NMPSharedIcons.moduleIdentity(row)),
                group: entities.length ? "Autres modules" : "Modules",
                groupId: '__common',
                href: options.hrefForRow ? options.hrefForRow(row, view) : `/portal#module=${encodeURIComponent(row.code)}${view ? `&entity=${encodeURIComponent(view.entityCode)}` : ""}`,
                onSelect: typeof options.onSelect === "function" ? () => options.onSelect(row, view) : undefined,
            });
        const entries = [];
        const entityOverviews=typeof options.onSelectEntity==='function' || typeof options.entityOverviewHref==='function';
        if(entityOverviews)for(const entity of entities){
            if(!(entity.modules || []).some(view=>allowed.some(row=>row.code===view.module_code && !row.is_technical)))continue;
            entries.push({id:`entity-home:${entity.code}`,label:entity.label,hiddenFromMenu:true,
                href:options.entityOverviewHref?.(entity) || `/portal#entity=${encodeURIComponent(entity.code)}`,
                onSelect:typeof options.onSelectEntity==='function'?()=>options.onSelectEntity(entity):undefined});
        }
        for (const entity of entities) for (const assignment of entity.modules || []) {
            const row = allowed.find(module=>module.code === assignment.module_code);
            if (!row || row.is_technical) continue;
            const view = {id:`entity:${entity.code}:${row.code}`,moduleCode:row.code,entityCode:entity.code,label:entity.label,filters:assignment.filters || {}};
            entries.push({...entryFor(row,view),id:view.id,group:entity.label,groupId:entity.code,groupColor:window.NMPSharedIcons.color(entity.color),collapsibleGroup:true,
                groupOverviewId:entityOverviews?`entity-home:${entity.code}`:''});
        }
        // Technical modules retain their canonical destination for administration
        // and existing links, but never appear in sidebar or quick navigation.
        entries.push(...allowed.map(row=>({...entryFor(row),hiddenFromMenu:Boolean(row.is_technical) || assigned.has(row.code)})));
        return navigationEntries(entries);
    }

    function normalizeNavigationOrder(value = {}) {
        const ids = rows => Array.isArray(rows) ? [...new Set(rows.filter(id=>typeof id === "string" && id.length<=255))].slice(0,2000) : [];
        return {groups:ids(value.groups),entries:ids(value.entries)};
    }

    function orderNavigationEntries(rows, preference = {}) {
        const order = normalizeNavigationOrder(preference);
        const rank = (ids,id) => {const index=ids.indexOf(id);return index<0?1e9:index;};
        const groups = [...new Set(rows.filter(row=>!row.hiddenFromMenu && row.group).map(row=>row.groupId || row.group))];
        groups.sort((a,b)=>rank(order.groups,a)-rank(order.groups,b));
        return [...rows].sort((a,b)=>{
            if (Boolean(a.hiddenFromMenu) !== Boolean(b.hiddenFromMenu)) return Number(Boolean(a.hiddenFromMenu))-Number(Boolean(b.hiddenFromMenu));
            const ga=a.groupId || a.group, gb=b.groupId || b.group;
            if (!ga || !gb) return Number(Boolean(ga))-Number(Boolean(gb));
            return groups.indexOf(ga)-groups.indexOf(gb) || rank(order.entries,a.id)-rank(order.entries,b.id);
        });
    }

    function moveNavigationItem(ids, source, target, after = false) {
        if (source===target || !ids.includes(source) || !ids.includes(target)) return [...ids];
        const next=ids.filter(id=>id!==source);next.splice(next.indexOf(target)+(after?1:0),0,source);return next;
    }

    function createNavigationController(options = {}) {
        const host = options.host;
        const quickHost = options.quickHost;
        let entries = [], activeId = "", destroyed = false, navigating = false;
        const groupStates = new Map();
        let editing=false, dragging=null, preference=normalizeNavigationOrder(), preferenceSubject=null, preferenceLoad=null, saveQueue=Promise.resolve();
        const subject=()=>String(options.getSubject?.() || "");
        const request=options.requestJson;
        async function refreshPreferences() {
            const current=subject();
            if (current===preferenceSubject) return preferenceLoad;
            preferenceSubject=current;preference=normalizeNavigationOrder();editing=false;
            preferenceLoad=(async()=>{
                if (!current || !request) return;
                let loaded;
                try {loaded=await request('/user-preferences/interface/navigation-order',{cache:'no-store',showGlobalLoading:false,errorPresentation:'inline'});}
                catch(error){if(current===subject())preferenceSubject=null;throw error;}
                if (!destroyed && current===subject()) {preference=normalizeNavigationOrder(loaded);entries=orderNavigationEntries(entries,preference);render();options.onOrderChanged?.();}
            })();
            return preferenceLoad;
        }
        async function reorder(kind,source,target,after=false) {
            if (!editing) return;
            const visible=entries.filter(row=>!row.hiddenFromMenu && row.group);
            if (kind==='entries') {
                const from=visible.find(row=>row.id===source),to=visible.find(row=>row.id===target);
                if (!from || !to || (from.groupId || from.group)!==(to.groupId || to.group)) return;
            }
            const ids=kind==='groups'?[...new Set(visible.map(row=>row.groupId || row.group))]:visible.map(row=>row.id);
            const previous=preference,previousEntries=[...entries];
            preference={...preference,[kind]:[...moveNavigationItem(ids,source,target,after),...preference[kind].filter(id=>!ids.includes(id))]};
            entries=orderNavigationEntries(entries,preference);render();options.onOrderChanged?.();
            const current=subject(),next=preference;
            saveQueue=saveQueue.catch(()=>{}).then(async()=>{
                if (destroyed || current!==subject() || !request || !current) return;
                try {await request('/user-preferences/interface/navigation-order',{method:'PUT',body:JSON.stringify(next),showGlobalLoading:false});}
                catch(error) {if(current===subject() && preference===next){preference=previous;entries=orderNavigationEntries(previousEntries,preference);render();options.onOrderChanged?.();}throw error;}
            });
            await saveQueue;
        }
        function reorderHandle(node,kind,id) {
            if (!editing) return;
            node.draggable=true;node.dataset.reorderKind=kind;node.dataset.reorderId=id;
            node.title=`${node.title || node.textContent} — Glisser pour déplacer ; Alt + flèches pour réordonner`;
            const grip=document.createElement('span');grip.className='shared-navigation-grip';grip.textContent='⠿';grip.setAttribute('aria-hidden','true');node.append(grip);
        }
        let lastMarkedActive = "";
        let lastUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
        const historyScope = `${window.location.pathname}${window.location.search}`;
        const historyState = (index) => ({
            ...(window.history.state && typeof window.history.state === "object" ? window.history.state : {}),
            itopsNavigation: { scope: historyScope, index },
        });
        const initialHistory = window.history.state?.itopsNavigation;
        let historyIndex = initialHistory?.scope === historyScope ? Number(initialHistory.index || 0) : 0;
        let restoringHistory = false;
        if (options.history) window.history.replaceState(historyState(historyIndex), "", lastUrl);
        const onError = typeof options.onError === "function" ? options.onError : () => {};
        function record(entry, mode = "push") {
            const href = navigationHref(entry?.href);
            if (!options.history || !href || mode === "none") return;
            const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
            if (href !== current && mode !== "replace") {
                historyIndex += 1;
                window.history.pushState(historyState(historyIndex), "", href);
            } else window.history.replaceState(historyState(historyIndex), "", href);
            lastUrl = href;
        }
        function button(entry, quick = false) {
            const href = navigationHref(entry.href);
            const node = document.createElement(href ? "a" : "button");
            if (href) node.href = href; else node.type = "button";
            node.className = "shared-navigation-entry";
            node.dataset.navigationId = entry.id;
            const contextualLabel = entry.collapsibleGroup ? `${entry.label} · ${entry.group}` : entry.label;
            node.title = contextualLabel;
            node.setAttribute("aria-label",contextualLabel);
            if (entry.disabled) { node.setAttribute("aria-disabled", "true"); if (!href) node.disabled = true; }
            const icon = document.createElement("span");
            icon.className = "shared-navigation-mark";
            icon.innerHTML = window.NMPSharedIcons.mark({icon:entry.icon || "grid",color:entry.color});
            const label = document.createElement("span"); label.textContent = quick ? contextualLabel : entry.label;
            node.append(icon, label);
            if (!quick && entry.group) reorderHandle(node,'entries',entry.id);
            return node;
        }
        function markActive() {
            const changed = activeId !== lastMarkedActive;
            for (const container of [host, quickHost]) container?.querySelectorAll("[data-navigation-id]").forEach((node) => {
                const active = node.dataset.navigationId === activeId;
                node.classList.toggle("is-active", active);
                if (active && changed && node.closest("details")) node.closest("details").open = true;
                if (active) node.setAttribute("aria-current", "page"); else node.removeAttribute("aria-current");
            });
            host.querySelectorAll('summary[data-navigation-overview-id]').forEach(node=>{
                const active=node.dataset.navigationOverviewId===activeId;
                node.classList.toggle('is-active',active);
                if(active){node.setAttribute('aria-current','page');if(changed)node.parentElement.open=true;}
                else node.removeAttribute('aria-current');
            });
            lastMarkedActive = activeId;
        }
        function render() {
            const focusId = document.activeElement?.dataset?.navigationId;
            const reorderFocus=document.activeElement?.dataset?.reorderId;
            const reorderKind=document.activeElement?.dataset?.reorderKind;
            const focusGroup = document.activeElement?.matches?.("summary[data-navigation-group]") ? document.activeElement.dataset.navigationGroup : "";
            const focusHost = quickHost?.contains(document.activeElement) ? quickHost : host;
            host.querySelectorAll("details[data-navigation-group]").forEach(node=>groupStates.set(node.dataset.navigationGroup,node.open));
            host.replaceChildren();
            host.classList.toggle('is-interface-editing',editing);
            let group = "";
            let groupHost = host;
            for (const entry of entries.filter(entry=>!entry.hiddenFromMenu)) {
                if (entry.group && (entry.groupId || entry.group) !== group) {
                    group = entry.groupId || entry.group;
                    if (entry.collapsibleGroup) {
                        const details = document.createElement("details"); details.className = "shared-navigation-entity"; details.dataset.navigationGroup = entry.groupId;
                        if(entry.groupColor)details.style.setProperty('--entity-color',entry.groupColor);
                        details.open = Boolean(groupStates.get(entry.groupId));
                        const count = entries.filter(row=>row.groupId===entry.groupId && !row.hiddenFromMenu).length;
                        const summary = document.createElement("summary"); summary.textContent = `${entry.group} (${count})`;
                        summary.dataset.navigationGroup = entry.groupId;
                        if(entry.groupOverviewId)summary.dataset.navigationOverviewId=entry.groupOverviewId;
                        reorderHandle(summary,'groups',entry.groupId);
                        details.addEventListener("toggle",()=>{
                            if (!details.isConnected || !host.contains(details)) return;
                            groupStates.set(entry.groupId,details.open);
                            if (details.open) host.querySelectorAll('details[data-navigation-group]').forEach(other=>{if(other!==details)other.open=false;});
                        });
                        details.append(summary); host.append(details); groupHost = details;
                    } else {
                        const heading = document.createElement("p"); heading.className = "shared-navigation-group"; heading.textContent = entry.group;
                        reorderHandle(heading,'groups',entry.groupId || entry.group);if(editing)heading.tabIndex=0;
                        const container=document.createElement('div');container.className='shared-navigation-module-group';container.append(heading);
                        host.append(container); groupHost = container;
                    }
                }
                if (!entry.group) groupHost = host;
                groupHost.append(button(entry));
            }
            if (quickHost) quickHost.replaceChildren(...entries.filter(entry=>!entry.hiddenFromMenu).slice(0, 3).map(entry=>button(entry,true)));
            markActive();
            if (focusId) Array.from(focusHost.querySelectorAll("[data-navigation-id]")).find(node => node.dataset.navigationId === focusId)?.focus();
            else if (focusGroup) Array.from(host.querySelectorAll("summary[data-navigation-group]")).find(node=>node.dataset.navigationGroup === focusGroup)?.focus();
            else if(reorderFocus)Array.from(host.querySelectorAll('[data-reorder-id]')).find(node=>node.dataset.reorderId===reorderFocus && node.dataset.reorderKind===reorderKind)?.focus();
        }
        async function navigate(id, settings = {}) {
            const entry = entries.find(item => item.id === id);
            if (destroyed || navigating || !entry || entry.disabled) return false;
            if (entry.id === activeId && !settings.force && !entry.reselect) { options.onSelected?.(entry); return true; }
            navigating = true;
            try {
                if (await options.onBeforeNavigate?.(entry) === false) return false;
                const handler = settings.onSelect || entry.onSelect || options.onSelect;
                if (typeof handler !== "function") {
                    const href = navigationHref(entry.href);
                    if (!href) return false;
                    window.location.assign(href);
                    return true;
                }
                if (typeof handler === "function" && await handler(entry) === false) return false;
                if (destroyed) return false;
                activeId = entry.id; markActive(); record(entry, settings.history || "push");
                options.onSelected?.(entry);
                return true;
            } finally { navigating = false; }
        }
        function click(event) {
            const summary=event.target.closest?.('summary[data-navigation-overview-id]');
            if(summary && host.contains(summary) && !editing && !summary.parentElement.open){
                event.preventDefault();
                navigate(summary.dataset.navigationOverviewId,{force:true}).then(opened=>{
                    if(opened && summary.isConnected)summary.parentElement.open=true;
                }).catch(onError);return;
            }
            if(editing && event.target.closest?.('[data-reorder-kind="entries"]')) {event.preventDefault();return;}
            const target = event.target instanceof Element ? event.target.closest("[data-navigation-id]") : null;
            if (!target || (!host.contains(target) && !quickHost?.contains(target))) return;
            if (target.getAttribute("aria-disabled") === "true") { event.preventDefault(); return; }
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button > 0) return;
            event.preventDefault();
            navigate(target.dataset.navigationId).catch(onError);
        }
        function keys(event) {
            if(editing && event.altKey && ['ArrowUp','ArrowDown'].includes(event.key)) {
                const node=event.target.closest?.('[data-reorder-id]');if(!node)return;
                const kind=node.dataset.reorderKind,id=node.dataset.reorderId;
                const peers=Array.from(host.querySelectorAll('[data-reorder-id]')).filter(item=>item.dataset.reorderKind===kind && (kind==='groups' || item.parentElement===node.parentElement));
                const index=peers.indexOf(node),target=peers[index+(event.key==='ArrowDown'?1:-1)];
                if(target){event.preventDefault();reorder(kind,id,target.dataset.reorderId,event.key==='ArrowDown').catch(onError);}
                return;
            }
            if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
            const nodes = Array.from(host.querySelectorAll("[data-navigation-id]")).filter(node => node.getAttribute("aria-disabled") !== "true");
            const index = nodes.indexOf(document.activeElement); if (index < 0 || !nodes.length) return;
            const next = event.key === "Home" ? 0 : event.key === "End" ? nodes.length - 1 : (index + (event.key === "ArrowDown" ? 1 : -1) + nodes.length) % nodes.length;
            event.preventDefault(); nodes[next].focus();
        }
        async function pop() {
            const href = `${window.location.pathname}${window.location.search}${window.location.hash}`;
            if (restoringHistory) { restoringHistory = false; return; }
            if (navigating || href === lastUrl) return;
            const entry = entries.find(item => navigationHref(item.href) === href);
            if (!entry) return;
            const target = window.history.state?.itopsNavigation;
            const targetIndex = target?.scope === historyScope ? Number(target.index) : null;
            function restore() {
                if (Number.isFinite(targetIndex) && targetIndex !== historyIndex) {
                    restoringHistory = true;
                    window.history.go(historyIndex - targetIndex);
                } else window.history.replaceState(historyState(historyIndex), "", lastUrl);
            }
            try {
                if (!await navigate(entry.id, { history: "none", force: true })) restore();
                else { lastUrl = href; if (Number.isFinite(targetIndex)) historyIndex = targetIndex; }
            } catch (error) { restore(); onError(error); }
        }
        host.addEventListener("click", click); host.addEventListener("keydown", keys);
        function dragStart(event){const node=event.target.closest?.('[data-reorder-id]');if(!editing || !node)return;event.stopPropagation();dragging={kind:node.dataset.reorderKind,id:node.dataset.reorderId};event.dataTransfer?.setData('text/plain',dragging.id);if(event.dataTransfer)event.dataTransfer.effectAllowed='move';}
        function dragOver(event){const node=event.target.closest?.('[data-reorder-id]');if(dragging && node?.dataset.reorderKind===dragging.kind){event.preventDefault();if(event.dataTransfer)event.dataTransfer.dropEffect='move';}}
        function drop(event){const node=event.target.closest?.('[data-reorder-id]');if(!dragging || !node || node.dataset.reorderKind!==dragging.kind)return;event.preventDefault();const rect=node.getBoundingClientRect();const source=dragging;dragging=null;reorder(source.kind,source.id,node.dataset.reorderId,event.clientY>rect.top+rect.height/2).catch(onError);}
        function dragEnd(){dragging=null;}
        for(const [name,handler] of [['dragstart',dragStart],['dragover',dragOver],['drop',drop],['dragend',dragEnd]])host.addEventListener(name,handler);
        quickHost?.addEventListener("click", click);
        if (options.history) { window.addEventListener("popstate", pop); window.addEventListener("hashchange", pop); }
        return {
            update(nextEntries, selected = activeId) {
                if (destroyed) return;
                refreshPreferences()?.catch(onError);
                const next = orderNavigationEntries(navigationEntries(nextEntries),preference);
                // Preserve nodes and focus during background refreshes with identical definitions.
                const same = next.length === entries.length && next.every((entry, i) => ["id", "label", "href", "icon", "color", "group", "groupId", "groupColor", "groupOverviewId", "collapsibleGroup", "hiddenFromMenu", "disabled"].every(key => entry[key] === entries[i][key]));
                entries = next; activeId = selected;
                if (same) markActive(); else render();
            },
            setActive(id, settings = {}) {
                if (destroyed) return;
                activeId = id; markActive();
                if (!navigating) record(entries.find(entry => entry.id === id), settings.history || "none");
            },
            navigate,
            refreshPreferences,
            orderGroups(rows){return [...rows].sort((a,b)=>{const rank=id=>{const index=preference.groups.indexOf(id);return index<0?1e9:index;};return rank(a.id)-rank(b.id);});},
            async setEditing(value){if(value)await refreshPreferences();const next=Boolean(value);if(next===editing)return;editing=next;render();},
            destroy() {
                destroyed = true;
                host.removeEventListener("click", click); host.removeEventListener("keydown", keys); quickHost?.removeEventListener("click", click);
                for(const [name,handler] of [['dragstart',dragStart],['dragover',dragOver],['drop',drop],['dragend',dragEnd]])host.removeEventListener(name,handler);
                window.removeEventListener("popstate", pop); window.removeEventListener("hashchange", pop);
                host.replaceChildren(); quickHost?.replaceChildren();
            },
        };
    }

    window.NMPSharedMenu = {
        workspaceMenuActions,
        importExportEntries,
        navigationEntries,
        moduleNavigationEntries,
        normalizeNavigationOrder,
        orderNavigationEntries,
        moveNavigationItem,
        navigationHref,
        createNavigationController,
        topMenuLayout,
        applyTopMenuLayout,
        createMenuButton,
        createSubmenu,
        buildDeviceConfigSubmenu,
        renderTopMenuGroup,
        commonDefinitions,
        buildCommonActions,
        portalRouteForModuleRoute,
    };
})();
