(function () {
    function resolveSearchContainer(input) {
        if (!(input instanceof HTMLElement)) {
            return null;
        }
        return input.closest("label") || input.closest(".modal-inline-search") || input.parentElement;
    }

    function updateSearchVisibility(input, rowCount, threshold = 5) {
        if (!(input instanceof HTMLInputElement)) {
            return;
        }
        const container = resolveSearchContainer(input);
        if (!(container instanceof HTMLElement)) {
            return;
        }
        const show = Number(rowCount) >= Number(threshold) || String(input.value || "").trim().length > 0;
        container.hidden = !show;
    }

    function normalizeSearchText(value) {
        return String(value || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase()
            .trim();
    }

    function compareTreeViewValues(left, right, options = {}) {
        const a = String(left ?? "").trim();
        const b = String(right ?? "").trim();
        const direction = options.direction === "desc" ? -1 : 1;
        if (!a || !b) return a === b ? 0 : (!a ? 1 : -1);
        const numericPattern = /^[+-]?\d+(?:[.,]\d+)?$/;
        const aNumeric = numericPattern.test(a) && Number.isFinite(Number(a.replace(",", ".")));
        const bNumeric = numericPattern.test(b) && Number.isFinite(Number(b.replace(",", ".")));
        if (aNumeric !== bNumeric) return aNumeric ? -1 : 1;
        if ((options.numeric || (numericPattern.test(a) && numericPattern.test(b))) && numericPattern.test(a) && numericPattern.test(b)) {
            const first = Number(a.replace(",", "."));
            const second = Number(b.replace(",", "."));
            if (Number.isFinite(first) && Number.isFinite(second) && first !== second) return (first < second ? -1 : 1) * direction;
            if (Number.isFinite(first) && Number.isFinite(second)) return 0;
        }
        return a.localeCompare(b, undefined, { sensitivity: "base", numeric: true }) * direction;
    }

    function filterAndSortRows(rows, options = {}) {
        const source = Array.isArray(rows) ? rows.slice() : [];
        const query = normalizeSearchText(options.query);
        const searchText = typeof options.searchText === "function" ? options.searchText : () => "";
        const sortColumn = String(options.sortColumn || "").trim();
        const sortDirection = String(options.sortDirection || "asc").trim();
        const compare = typeof options.compare === "function" ? options.compare : null;

        const filtered = query
            ? source.filter((item) => normalizeSearchText(searchText(item)).includes(query))
            : source;
        if (compare) {
            filtered.sort((left, right) => compare(sortColumn, sortDirection, left, right));
        }
        return filtered;
    }

    function bindHeaderSort(headElement, options = {}) {
        if (!(headElement instanceof HTMLElement)) {
            return;
        }
        const sortState = options.sortState || { column: "", direction: "asc" };
        const columnAttr = String(options.columnAttr || "col");
        const onChanged = typeof options.onChanged === "function" ? options.onChanged : () => {};
        const change = (event) => {
            const target = event.target;
            if (!(target instanceof Element)) {
                return;
            }
            const th = target.closest(`th[data-${columnAttr}]`);
            if (!th) {
                return;
            }
            const col = String(th.getAttribute(`data-${columnAttr}`) || "").trim();
            if (!col) {
                return;
            }
            if (sortState.column === col) {
                sortState.direction = sortState.direction === "asc" ? "desc" : "asc";
            } else {
                sortState.column = col;
                sortState.direction = "asc";
            }
            onChanged();
        };
        const keydown = event => {
            if (!["Enter", " "].includes(event.key) || !event.target.matches?.(`th[data-${columnAttr}]`)) return;
            event.preventDefault(); change(event);
        };
        headElement.addEventListener("click", change);
        headElement.addEventListener("keydown", keydown);
        return () => { headElement.removeEventListener("click", change); headElement.removeEventListener("keydown", keydown); };
    }

    function defaultEscape(value) {
        return String(value ?? "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    let activeTreeViewColumnMenu = null;
    let activeSharedContextMenu = null;
    let treeViewUserScope = "";
    let userUiTheme = "";

    function closeSharedContextMenu(menu = activeSharedContextMenu) {
        menu?._treeMenuCleanup?.();
        if (activeTreeViewColumnMenu === menu) activeTreeViewColumnMenu = null;
        if (menu instanceof HTMLElement) {
            menu.remove();
        }
        if (activeSharedContextMenu === menu) {
            activeSharedContextMenu = null;
        }
    }

    function openSharedContextMenu(menu) {
        if (!(menu instanceof HTMLElement)) {
            return false;
        }
        if (activeSharedContextMenu && activeSharedContextMenu !== menu) {
            closeSharedContextMenu();
        }
        activeSharedContextMenu = menu;
        document.dispatchEvent(new CustomEvent("nmp:context-menu-open", { detail: { source: menu } }));
        return true;
    }

    document.addEventListener("nmp:context-menu-open", (event) => {
        if (activeSharedContextMenu && event.detail?.source !== activeSharedContextMenu) {
            closeSharedContextMenu();
        }
    });

    function closeTreeViewColumnMenu() {
        if (activeTreeViewColumnMenu instanceof HTMLElement) {
            closeSharedContextMenu(activeTreeViewColumnMenu);
        }
        activeTreeViewColumnMenu = null;
    }

    const sharedContextOwners = new WeakMap();
    function positionSharedContextMenu(menu, x, y) {
        if(menu.parentElement!==document.body)document.body.appendChild(menu);
        menu.hidden = false;
        const rect=menu.getBoundingClientRect();
        menu.style.left=Math.max(8,Math.min(Number(x||0),window.innerWidth-rect.width-8))+"px";
        menu.style.top=Math.max(8,Math.min(Number(y||0),window.innerHeight-rect.height-8))+"px";
        menu._submenuController?.position();
    }

    function bindFloatingSubmenus(menu) {
        if(menu.classList.contains('shared-treeview-column-menu'))return null;
        const groups=Array.from(menu.querySelectorAll('.context-menu-submenu'));
        if(!groups.length)return null;
        const cleanups=[];
        const parts=group=>[group.querySelector(':scope > .context-menu-summary'),group.querySelector(':scope > .context-menu-submenu-panel')];
        const close=group=>{const [summary]=parts(group);group.classList.remove('is-open');summary?.setAttribute('aria-expanded','false');};
        const position=()=>{
            for(const group of groups.filter(node=>node.classList.contains('is-open'))){
                const [summary,panel]=parts(group);if(!panel)continue;
                const anchor=summary.getBoundingClientRect(),size=panel.getBoundingClientRect();
                const right=window.innerWidth-anchor.right-8,left=anchor.left-8;
                const opensLeft=right<size.width && left>right;
                panel.dataset.side=opensLeft?'left':'right';
                panel.style.left=Math.max(8,Math.min(opensLeft?anchor.left-size.width:anchor.right,window.innerWidth-size.width-8))+'px';
                panel.style.top=Math.max(8,Math.min(anchor.top,window.innerHeight-size.height-8))+'px';
            }
        };
        const open=group=>{
            const [summary,panel]=parts(group);if(!panel || summary?.disabled)return;
            groups.filter(other=>other!==group && !other.contains(group) && !group.contains(other)).forEach(close);
            group.classList.add('is-open');summary.setAttribute('aria-expanded','true');position();
        };
        const listen=(node,type,handler,options)=>{node.addEventListener(type,handler,options);cleanups.push(()=>node.removeEventListener(type,handler,options));};
        for(const group of groups){
            const [summary,panel]=parts(group);if(!summary || !panel)continue;
            summary.setAttribute('aria-expanded','false');
            listen(group,'pointerenter',event=>{if(event.pointerType!=='touch')open(group);});
            listen(group,'pointerleave',()=>{if(panel.contains(document.activeElement))summary.focus();close(group);});
        }
        listen(menu,'click',event=>{
            const summary=event.target.closest?.('.context-menu-summary');if(!summary || summary.disabled)return;
            event.preventDefault();event.stopImmediatePropagation();
            const group=summary.parentElement;group.classList.contains('is-open')?close(group):open(group);
        },true);
        listen(menu,'keydown',event=>{
            const group=event.target.closest?.('.context-menu-submenu');if(!group)return;
            const [summary,panel]=parts(group);
            if(event.key==='ArrowRight' && event.target===summary){event.preventDefault();event.stopPropagation();open(group);panel?.querySelector('button:not(:disabled)')?.focus();}
            if(event.key==='ArrowLeft'){event.preventDefault();event.stopPropagation();close(group);summary.focus();}
        });
        const leaveSiblings=event=>{
            const group=event.target.closest?.('.context-menu-submenu');
            groups.filter(other=>other!==group && !other.contains(group)).forEach(close);
        };
        listen(menu,'pointerover',leaveSiblings);listen(menu,'focusin',leaveSiblings);
        listen(window,'resize',position);listen(menu,'scroll',position,true);
        return {position,close,destroy(){cleanups.forEach(cleanup=>cleanup());groups.forEach(close);}};
    }
    function showSharedContextMenu({panel,x,y}) {
        const owner=sharedContextOwners.get(panel)||{};
        owner.wrapElement=document.activeElement;
        sharedContextOwners.set(panel,owner);
        mountSharedContextMenu(owner,panel,x,y);
    }
    function mountSharedContextMenu(owner, menu, x, y, trigger = document.activeElement) {
            owner._menuCleanup?.();
            const close = () => closeSharedContextMenu(menu);
            menu._treeOwnerPanel = owner.wrapElement?.closest('[role="dialog"]') || null;
            menu._treeReturnFocus = trigger;
            menu.classList.add("shared-treeview-floating-menu");
            menu._submenuController=bindFloatingSubmenus(menu);
            const outside = event => { if (!menu.contains(event.target) && event.target !== trigger) close(); };
            const keydown = event => {
                if (!menu.isConnected) return;
                if (event.key === "Escape") {
                    const panel=document.activeElement?.closest('.context-menu-submenu-panel');
                    if(panel && menu.contains(panel) && menu._submenuController){
                        event.preventDefault();event.stopImmediatePropagation();menu._submenuController.close(panel.parentElement);
                        panel.parentElement.querySelector('.context-menu-summary')?.focus();return;
                    }
                    event.preventDefault(); event.stopImmediatePropagation(); close();
                    if (trigger?.isConnected && !trigger.closest("[inert]")) trigger.focus();
                } else if (event.key === "Tab") close();
                else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
                    const panel=menu._submenuController ? document.activeElement?.closest('.context-menu-submenu-panel') : null;
                    const nodes = Array.from((panel || menu).querySelectorAll('button:not(:disabled),input:not(:disabled)')).filter(node => node.getClientRects().length && (!menu._submenuController || node.closest('.context-menu-submenu-panel')===(panel || null)));
                    if (!nodes.length) return;
                    event.preventDefault();
                    const current = nodes.indexOf(document.activeElement);
                    const index = event.key === "Home" ? 0 : event.key === "End" ? nodes.length - 1 : (current + (event.key === "ArrowUp" ? -1 : 1) + nodes.length) % nodes.length;
                    nodes[index].focus();
                }
            };
            menu._treeMenuCleanup = () => {
                menu._submenuController?.destroy();delete menu._submenuController;
                document.removeEventListener("click", outside, true);
                document.removeEventListener("keydown", keydown, true);
                delete menu._treeMenuCleanup;
                if (owner._menuCleanup === close) owner._menuCleanup = null;
            };
            owner._menuCleanup = close;
            openSharedContextMenu(menu);
            positionSharedContextMenu(menu, x, y);
            document.addEventListener("click", outside, true);
            document.addEventListener("keydown", keydown, true);
            Array.from(menu.querySelectorAll('button:not(:disabled),input:not(:disabled)')).find(node => node.getClientRects().length)?.focus();
        }

    const treeViewOwners = new WeakMap();
    const viewDisposers = new WeakMap();
    function registerViewDisposer(root, dispose) {
        viewDisposers.get(root)?.();
        root.setAttribute("data-shared-disposable", "");
        viewDisposers.set(root, dispose);
        return () => { viewDisposers.delete(root); root.removeAttribute("data-shared-disposable"); };
    }
    function requestPreference(path, options = {}) {
        const token = String(window.localStorage?.getItem("nmp_token") || "").trim();
        return window.NMPSharedApi.requestJson(path, { ...options, credentials: "same-origin", errorPresentation: "inline" }, { token });
    }
    function disposeTreeViews(root) {
        if (!(root instanceof HTMLElement)) return;
        for (const node of [root, ...root.querySelectorAll("[data-shared-disposable]")]) {
            const dispose = viewDisposers.get(node);
            viewDisposers.delete(node);
            node.removeAttribute("data-shared-disposable");
            dispose?.();
        }
        for (const body of root.querySelectorAll(".shared-treeview-body")) treeViewOwners.get(body)?.destroy();
    }

    function replaceSharedContent(root, markup) {
        if (!(root instanceof HTMLElement)) return;
        if (activeSharedContextMenu?._treeOwnerPanel && root.closest('[role="dialog"]') === activeSharedContextMenu._treeOwnerPanel) closeSharedContextMenu();
        const previous = root.contains(document.activeElement) ? document.activeElement : null;
        const name = previous?.name, id = previous?.id;
        const selection = previous && typeof previous.selectionStart === "number" ? [previous.selectionStart, previous.selectionEnd] : null;
        disposeTreeViews(root);
        root.innerHTML = String(markup || "");
        enhanceFormControls(root);
        if (previous) {
            const controls = Array.from(root.querySelectorAll("input,select,textarea,button"));
            const next = controls.find(node => id && node.id === id) || controls.find(node => name && node.name === name);
            next?.focus({preventScroll:true});
            if (next && selection && ["text", "search", "password", "url", "tel"].includes(next.type)) next.setSelectionRange(...selection);
        }
    }
    function captureViewState(root, { draft = false } = {}) {
        if (!(root instanceof HTMLElement)) return null;
        const controls = Array.from(root.querySelectorAll("input[name],select[name],textarea[name],button[id]"));
        const focused = root.contains(document.activeElement) ? document.activeElement : null;
        return { scrollTop: root.scrollTop, scrollLeft: root.scrollLeft, pageX: window.scrollX, pageY: window.scrollY,
            focus: focused ? { id: focused.id, name: focused.name, start: focused.selectionStart, end: focused.selectionEnd } : null,
            tables: Array.from(root.querySelectorAll(".shared-treeview-body[id]")).map(body => {
                const wrap = body.closest(".table-wrap"); return {id:body.id,top:wrap?.scrollTop || 0,left:wrap?.scrollLeft || 0};
            }),
            fields: draft ? controls.filter(node => node.name && !["password", "file", "hidden"].includes(node.type)).map(node => ({
                name: node.name, type: node.type, value: node.value, checked: node.checked,
                index: controls.filter(other => other.name === node.name).indexOf(node),
            })) : [],
        };
    }

    function restoreViewState(root, state, { draft = false } = {}) {
        if (!(root instanceof HTMLElement) || !state) return;
        const controls = Array.from(root.querySelectorAll("input[name],select[name],textarea[name],button[id]"));
        if (draft) for (const field of state.fields || []) {
            const node = controls.filter(other => other.name === field.name)[field.index];
            if (!node || node.disabled || node.readOnly || node.type !== field.type || ["password", "file", "hidden"].includes(node.type)) continue;
            if (["checkbox", "radio"].includes(node.type)) node.checked = field.checked;
            else node.value = field.value;
        }
        for (const table of state.tables || []) {
            const body = Array.from(root.querySelectorAll(".shared-treeview-body[id]")).find(node => node.id === table.id);
            const wrap = body?.closest(".table-wrap"); if (wrap) {wrap.scrollTop=table.top;wrap.scrollLeft=table.left;}
        }
        const focus = state.focus;
        const next = focus && (controls.find(node => focus.id && node.id === focus.id) || controls.find(node => focus.name && node.name === focus.name));
        if (next && !next.disabled && !next.closest("[inert]")) {
            next.focus({preventScroll:true});
            if (typeof focus.start === "number" && ["text","search","url","tel","password"].includes(next.type)) next.setSelectionRange(focus.start,focus.end);
        }
        root.scrollTop = state.scrollTop || 0; root.scrollLeft = state.scrollLeft || 0;
        if (Number.isFinite(state.pageY)) window.scrollTo({left:state.pageX || 0,top:state.pageY,behavior:"instant"});
    }

    function fitTreeColumnWidths(columns = [], availableWidth = 0) {
        const bounds=columns.map(column=>{
            const natural=Math.max(1,Number(column.naturalWidth)||1);
            const min=Math.max(1,Number(column.minWidth)||Math.min(natural,72));
            const max=Math.max(min,Number(column.maxWidth)||Infinity);
            return {min,max,grow:column.fixed?0:Math.max(0,Number(column.grow ?? 1)),width:Math.max(min,Math.min(max,natural))};
        });
        const total=()=>bounds.reduce((sum,column)=>sum+column.width,0);
        const deficit=total()-Math.max(0,Number(availableWidth)||0);
        if(deficit>0){
            const capacity=bounds.reduce((sum,column)=>sum+(column.grow?column.width-column.min:0),0);
            if(capacity)for(const column of bounds)if(column.grow)column.width-=Math.min(1,deficit/capacity)*(column.width-column.min);
        }else{
            let remaining=-deficit;
            let growing=bounds.filter(column=>column.grow && column.width<column.max);
            while(remaining>.01 && growing.length){
                const weight=growing.reduce((sum,column)=>sum+column.grow*column.width,0);
                const spare=remaining;
                for(const column of growing){const add=Math.min(column.max-column.width,spare*column.grow*column.width/weight);column.width+=add;remaining-=add;}
                growing=growing.filter(column=>column.width<column.max);
            }
        }
        return bounds.map(column=>column.width);
    }

    function resolveListValueColor(config, values) {
        if (config?.enabled !== true || !config.field_key) return "";
        const value = String(values?.[config.field_key] ?? "").trim().toLowerCase();
        if (!value) return "";
        const match = Object.entries(config.colors || {}).find(([key]) => key.trim().toLowerCase() === value);
        return match && /^#[0-9a-f]{6}$/i.test(match[1]) ? match[1].toLowerCase() : "";
    }

    class SharedTreeView {
        constructor(options = {}) {
            if (options.bodyElement instanceof HTMLElement) treeViewOwners.get(options.bodyElement)?.destroy();
            this._destroyed = false;
            this._listeners = [];
            this._bindingNodes = new Set();
            this.responsive = options.responsive !== false;
            this.density = options.density === "comfortable" ? "comfortable" : "compact";
            this.showAllColumns = false;
            this.autoSizeColumns = options.autoSizeColumns !== false;
            this.loadRemoteColumnPreferences = options.loadRemoteColumnPreferences !== false;
            this._filterCleanups = [];
            this.onRowClick = typeof options.onRowClick === "function" ? options.onRowClick : null;
            this.prepareContext = options.prepareContext;
            this.onRowContextMenu = options.onRowContextMenu;
            this.getSearchQuery = typeof options.getSearchQuery === "function" ? options.getSearchQuery : null;
            this.headElement = options.headElement instanceof HTMLElement ? options.headElement : null;
            this.bodyElement = options.bodyElement instanceof HTMLElement ? options.bodyElement : null;
            this.searchInput = options.searchInput instanceof HTMLInputElement ? options.searchInput : null;
            this.sortState = options.sortState || { column: "", direction: "asc" };
            this.columnAttr = String(options.columnAttr || "col").trim() || "col";
            this.searchThreshold = Number(options.searchThreshold ?? 5);
            this.emptyMessage = String(options.emptyMessage || "Aucune donnee.").trim() || "Aucune donnee.";
            this.manageSortBinding = options.manageSortBinding !== false;
            this.manageSearchBinding = options.manageSearchBinding !== false;
            this.renderHeadEnabled = options.renderHead !== false;
            this.getRows = typeof options.getRows === "function" ? options.getRows : () => [];
            this.getColumns = typeof options.getColumns === "function" ? options.getColumns : () => [];
            this.searchText = typeof options.searchText === "function" ? options.searchText : () => "";
            this.compareRows = typeof options.compareRows === "function" ? options.compareRows : null;
            this.getRowKey = typeof options.getRowKey === "function" ? options.getRowKey : (_row, index) => String(index);
            this.getRowClassName = typeof options.getRowClassName === "function" ? options.getRowClassName : () => "";
            this.getRowAttributes = typeof options.getRowAttributes === "function" ? options.getRowAttributes : () => ({});
            this.getRowFormatting = typeof options.getRowFormatting === "function" ? options.getRowFormatting : () => options.rowFormatting;
            this.getRowValues = typeof options.getRowValues === "function" ? options.getRowValues : row => row?.values || row;
            this.renderRowCells = typeof options.renderRowCells === "function" ? options.renderRowCells : null;
            this.onRowDoubleClick = typeof options.onRowDoubleClick === "function" ? options.onRowDoubleClick : null;
            this.onSearchChanged = typeof options.onSearchChanged === "function" ? options.onSearchChanged : null;
            this.onSortChanged = typeof options.onSortChanged === "function" ? options.onSortChanged : null;
            this.onRowsRendered = typeof options.onRowsRendered === "function" ? options.onRowsRendered : null;
            this.onSelectionChanged = typeof options.onSelectionChanged === "function" ? options.onSelectionChanged : null;
            // Action capabilities belong to the shared TreeView.  A module only
            // declares the actions it authorizes and receives the selected rows.
            this.rowActions = options.rowActions || [];
            this.batchActions = options.batchActions || [];
            this.contextActions = options.contextActions || this.batchActions;
            this.backgroundActions = options.backgroundActions || [];
            this.onTreeAction = typeof options.onTreeAction === "function" ? options.onTreeAction : null;
            this.batchActionsElement = options.batchActionsElement instanceof HTMLElement ? options.batchActionsElement : null;
            this.pageSizeControlEnabled = Boolean(options.pageSizeControl);
            this.pageSizeOptions = this._normalizePageSizeOptions(options.pageSizeOptions);
            this.getPageSize = typeof options.getPageSize === "function" ? options.getPageSize : null;
            this.onPageSizeChanged = typeof options.onPageSizeChanged === "function" ? options.onPageSizeChanged : null;
            this.pageSizeControlSelector = String(options.pageSizeControlSelector || "").trim();
            this.pageSizeControlElements = Array.isArray(options.pageSizeControlElements)
                ? options.pageSizeControlElements.filter((element) => element instanceof HTMLElement)
                : [];
            this.onBackgroundContextMenu = typeof options.onBackgroundContextMenu === "function"
                ? options.onBackgroundContextMenu
                : null;
            this.getColumnMenuExtraMarkup = typeof options.getColumnMenuExtraMarkup === "function"
                ? options.getColumnMenuExtraMarkup
                : null;
            this.onColumnMenuExtraAction = typeof options.onColumnMenuExtraAction === "function"
                ? options.onColumnMenuExtraAction
                : null;
            this.isColumnQuickFilterable = typeof options.isColumnQuickFilterable === "function"
                ? options.isColumnQuickFilterable
                : (column) => String(column?.kind || "").toLowerCase() === "list";
            this.columnVisibilityEnabled = options.columnVisibility !== false;
            this.columnVisibilityStorageKey = String(options.columnVisibilityStorageKey || "").trim();
            this.columnOrderStorageKey = String(options.columnOrderStorageKey || "").trim();
            this.columnOrder = Array.isArray(options.columnOrder) ? options.columnOrder.slice() : [];
            this.hiddenColumnKeys = new Set(
                Array.isArray(options.hiddenColumnKeys)
                    ? options.hiddenColumnKeys.map((key) => String(key || "").trim()).filter(Boolean)
                    : [],
            );
            this.selectionEnabled = Boolean(options.selectable || options.selectionEnabled);
            this.selectedRowKeys = new Set(
                Array.isArray(options.selectedRowKeys)
                    ? options.selectedRowKeys.map((key) => String(key || "").trim()).filter(Boolean)
                    : [],
            );
            this.escapeHtml = typeof options.escapeHtml === "function" ? options.escapeHtml : defaultEscape;
            this.escapeAttribute = typeof options.escapeAttribute === "function" ? options.escapeAttribute : this.escapeHtml;
            this.tableElement = options.tableElement instanceof HTMLTableElement ? options.tableElement : this._resolveTableElement();
            this.wrapElement = options.wrapElement instanceof HTMLElement ? options.wrapElement : this._resolveWrapElement();
            if (this.bodyElement) treeViewOwners.set(this.bodyElement, this);
            if (!this.columnVisibilityStorageKey) {
                this.columnVisibilityStorageKey = this._resolveColumnVisibilityStorageKey();
            }
            if (!this.columnOrderStorageKey) this.columnOrderStorageKey = `${this.columnVisibilityStorageKey}:order`;
            this.columnPreferenceBaseKey = this.columnVisibilityStorageKey;
            this.columnContext = "";
            if (this.loadRemoteColumnPreferences) this._loadRemoteColumnPreferences();
            this._visibleRows = [];
            this._cellPreviewTimer = null;
            this._cellPreviewTooltip = null;
            this._cellPreviewTarget = null;
            this._cellPreviewAnchor = null;
            this._decorateStructure();
            this._observeColumnSizing();
            this._bindInteractions();
            this.setFilters(options.filters || []);
            this._bindPageSizeControls();
            this._renderPageSizeControls();
        }

        _listen(node, type, listener, options) {
            node.addEventListener(type, listener, options);
            this._bindingNodes.add(node);
            this._listeners.push(() => node.removeEventListener(type, listener, options));
        }

        setFilters(definitions = []) {
            for (const cleanup of this._filterCleanups) cleanup();
            this._filterCleanups = [];
            if (this._destroyed) return;
            this.filters = definitions;
            for (const definition of definitions) {
                const control = definition.element;
                if (!(control instanceof HTMLElement)) continue;
                let timer;
                const apply = () => Promise.resolve().then(() => {
                    if (!this._destroyed) return definition.onChange?.(control.value, { control, tree: this });
                }).then(() => { if (!this._destroyed) this.render(); }).catch(reportActionError);
                const eventName = definition.event || (control instanceof HTMLInputElement ? "input" : "change");
                const listener = () => {
                    window.clearTimeout(timer);
                    if (definition.debounceMs > 0) timer = window.setTimeout(apply, definition.debounceMs);
                    else apply();
                };
                control.addEventListener(eventName, listener);
                this._filterCleanups.push(() => { window.clearTimeout(timer); control.removeEventListener(eventName, listener); });
            }
        }

        _mountMenu(menu,x,y,trigger) { mountSharedContextMenu(this,menu,x,y,trigger); }

        destroy() {
            if (this._destroyed) return;
            this._destroyed = true;
            this._columnResizeObserver?.disconnect();
            if(this._columnSizingFrame)window.cancelAnimationFrame(this._columnSizingFrame);
            this._columnSizingFrame=0;
            this._autoColumnGroup?.remove();
            this.tableElement?.removeAttribute('data-tree-auto-columns');
            this.tableElement?.style.removeProperty('--treeview-table-width');
            for (const cleanup of this._filterCleanups) cleanup();
            this._filterCleanups = [];
            this._hideCellPreview();
            window.clearTimeout(this._remotePreferenceSaveTimer);
            this._flushColumnPreferences?.();
            this._menuCleanup?.();
            for (const remove of this._listeners) remove?.();
            this._listeners = [];
            for (const node of this._bindingNodes) {
                if(!node.dataset)continue;
                for (const key of ["treeColumnDragBound", "treeBound", "treeColumnMenuBound", "treeSelectionBound", "treeActionsBound", "treeRowDoubleClickBound", "treeRowClickBound", "treeBackgroundContextMenuBound", "treePageSizeBound"]) delete node.dataset[key];
            }
            this._bindingNodes.clear();
            this.viewTools?.remove();
            if (this.bodyElement && treeViewOwners.get(this.bodyElement) === this) treeViewOwners.delete(this.bodyElement);
        }

        _observeColumnSizing() {
            if(!this.autoSizeColumns || !this.tableElement || !this.wrapElement)return;
            this._columnSizingNeedsMeasure=true;
            const resize=()=>this._scheduleColumnSizing(false);
            if(window.ResizeObserver){
                let width=-1;
                this._columnResizeObserver=new window.ResizeObserver(entries=>{
                    const next=entries[0]?.contentRect.width;
                    if(next!==width){width=next;resize();}
                });
                this._columnResizeObserver.observe(this.wrapElement);
            }
            this._listen(window,'resize',resize);
            if(document.fonts?.addEventListener)this._listen(document.fonts,'loadingdone',()=>this._scheduleColumnSizing(true));
            document.fonts?.ready?.then(()=>{if(!this._destroyed)this._scheduleColumnSizing(true);});
        }

        _scheduleColumnSizing(measure = true) {
            if(!this.autoSizeColumns || this._destroyed || !this.tableElement || !this.wrapElement)return;
            this._columnSizingNeedsMeasure ||= measure;
            if(this._columnSizingFrame)return;
            this._columnSizingFrame=window.requestAnimationFrame(()=>{
                this._columnSizingFrame=0;
                this._fitColumnsToContent();
            });
        }

        _fitColumnsToContent() {
            const width=this.wrapElement.clientWidth;
            if(!width || !this.tableElement.isConnected || this._destroyed)return;
            const headers=Array.from(this.headElement?.querySelectorAll('tr:last-child > th') || []);
            const visible=headers.filter(header=>window.getComputedStyle(header).display!=='none');
            if(!visible.length || visible.some(header=>header.colSpan>1))return;
            const signature=JSON.stringify(visible.map(header=>header.dataset.treeColumnKey || '__selection'));
            if(this._columnSizingNeedsMeasure || signature!==this._columnSizingSignature){
                const measurement=this.tableElement.cloneNode(true);
                measurement.removeAttribute('id');measurement.removeAttribute('data-tree-auto-columns');
                measurement.querySelectorAll('[id]').forEach(node=>node.removeAttribute('id'));
                measurement.querySelectorAll('input,select,textarea,button').forEach(node=>{node.disabled=true;node.removeAttribute('name');node.removeAttribute('form');});
                measurement.querySelectorAll('colgroup').forEach(node=>node.remove());
                measurement.classList.add('shared-treeview-measure');measurement.inert=true;measurement.setAttribute('aria-hidden','true');
                // Keep responsive context and inherited fonts, without entering
                // normal flow or exposing duplicate interactive controls.
                this.wrapElement.appendChild(measurement);
                try{
                    const measured=Array.from(measurement.querySelectorAll('thead tr:last-child > th'));
                    const columns=this._resolveColumns();
                    this._columnMeasurements=visible.map(header=>{
                        const key=header.dataset.treeColumnKey;
                        const column=columns.find((item,index)=>this._columnKey(item,index)===key) || {};
                        const naturalWidth=Math.ceil(measured[headers.indexOf(header)]?.getBoundingClientRect().width || 1);
                        const fixed=!key || column.actions===true;
                        const minWidth=fixed?naturalWidth:Math.max(1,Number(column.minWidth)||Math.min(naturalWidth,column.priority==='primary'?140:72));
                        return {naturalWidth:fixed?naturalWidth:Math.min(naturalWidth,480),minWidth,maxWidth:fixed?naturalWidth:column.maxWidth,fixed,grow:column.grow};
                    });
                }finally{measurement.remove();}
                this._columnSizingSignature=signature;this._columnSizingNeedsMeasure=false;
            }
            const widths=fitTreeColumnWidths(this._columnMeasurements,width);
            if(!this._autoColumnGroup){this._autoColumnGroup=document.createElement('colgroup');this._autoColumnGroup.dataset.treeAutoColgroup='';this.tableElement.prepend(this._autoColumnGroup);}
            this._autoColumnGroup.replaceChildren(...widths.map(value=>{const col=document.createElement('col');col.style.width=value+'px';return col;}));
            this.tableElement.dataset.treeAutoColumns='true';
            this.tableElement.style.setProperty('--treeview-table-width',widths.reduce((sum,value)=>sum+value,0)+'px');
        }

        _decorateResponsiveColumns(columns) {
            if (!this.responsive || !this.tableElement) return;
            const visible = this._visibleColumns(columns);
            const primary = visible.find(column => column.priority === "primary") || visible.find(column => !column.actions);
            for (const node of this.tableElement.querySelectorAll("[data-tree-column-key]")) {
                const column = columns.find((item, index) => this._columnKey(item, index) === node.dataset.treeColumnKey);
                node.classList.toggle("shared-treeview-secondary", Boolean(column && column !== primary && column.priority !== "primary" && !column.actions));
                node.classList.toggle("shared-treeview-actions-cell", Boolean(column?.actions && node.tagName === "TD"));
            }
            this.tableElement.dataset.density = this.density;
            this.wrapElement.classList.add("shared-treeview-responsive");
            this.wrapElement.classList.toggle("shared-treeview-all-columns", this.showAllColumns);
            if (!this.viewTools) {
                const tools = document.createElement("div");
                tools.className = "shared-treeview-view-tools";
                tools.innerHTML = createActionButtonMarkup({ label: "Colonnes", data: { tree_view: "columns" } })
                    + createActionButtonMarkup({ label: "Vue compacte", data: { tree_view: "density" } })
                    + createActionButtonMarkup({ label: "Toutes les colonnes", data: { tree_view: "all" }, className: "toolbar-btn shared-treeview-mobile-toggle" });
                this.wrapElement.before(tools);
                this.viewTools = tools;
                this._listen(tools, "click", event => {
                    const button = event.target.closest("[data-tree-view]");
                    if (!button) return;
                    if (button.dataset.treeView === "columns") {
                        const rect = button.getBoundingClientRect();
                        this._openColumnVisibilityMenu({ target: button, clientX: rect.left, clientY: rect.bottom, preventDefault() {}, stopPropagation() {} });
                    } else {
                        if (button.dataset.treeView === "density") this.density = this.density === "compact" ? "comfortable" : "compact";
                        else this.showAllColumns = !this.showAllColumns;
                        this.render();
                    }
                });
            }
            this.viewTools.querySelector('[data-tree-view="columns"]').hidden = !this.columnVisibilityEnabled;
            this.viewTools.querySelector('[data-tree-view="density"]').setAttribute("aria-pressed", String(this.density === "compact"));
            const all = this.viewTools.querySelector('[data-tree-view="all"]');
            all.setAttribute("aria-pressed", String(this.showAllColumns));
            all.textContent = this.showAllColumns ? "Colonnes essentielles" : "Toutes les colonnes";
        }

        _resolveTableElement() {
            if (this.bodyElement instanceof HTMLElement) {
                const fromBody = this.bodyElement.closest("table");
                if (fromBody instanceof HTMLTableElement) {
                    return fromBody;
                }
            }
            if (this.headElement instanceof HTMLElement) {
                const fromHead = this.headElement.closest("table");
                if (fromHead instanceof HTMLTableElement) {
                    return fromHead;
                }
            }
            return null;
        }

        _resolveWrapElement() {
            if (this.tableElement instanceof HTMLElement) {
                const tableWrap = this.tableElement.closest(".table-wrap");
                if (tableWrap instanceof HTMLElement) {
                    return tableWrap;
                }
                if (this.tableElement.parentElement instanceof HTMLElement) {
                    return this.tableElement.parentElement;
                }
            }
            return null;
        }

        _resolveColumnVisibilityStorageKey() {
            const tableId = String(this.tableElement?.id || "").trim();
            if (tableId) {
                return `nmp:treeview:columns:${treeViewUserScope || "anonymous"}:${tableId}`;
            }
            const headId = String(this.headElement?.id || "").trim();
            if (headId) {
                return `nmp:treeview:columns:${treeViewUserScope || "anonymous"}:${headId}`;
            }
            const bodyId = String(this.bodyElement?.id || "").trim();
            if (bodyId) {
                return `nmp:treeview:columns:${treeViewUserScope || "anonymous"}:${bodyId}`;
            }
            return "";
        }

        _loadColumnVisibility() {
            // Kept as a compatibility no-op for consumers of the shared component.
        }

        _saveColumnVisibility() {
            this._saveRemoteColumnPreferences();
        }

        _decorateStructure() {
            if (this.wrapElement instanceof HTMLElement) {
                this.wrapElement.classList.add("shared-treeview-wrap");
            }
            if (this.tableElement instanceof HTMLTableElement) {
                this.tableElement.classList.add("shared-treeview-table");
                if (!this.tableElement.classList.contains("device-table")) {
                    this.tableElement.classList.add("device-table");
                }
            }
            if (this.headElement instanceof HTMLElement) {
                this.headElement.classList.add("shared-treeview-head");
                this.headElement.title = this.columnVisibilityEnabled
                    ? (this.getColumnMenuExtraMarkup
                        ? "Clic droit: gerer les colonnes et ajouter des informations liees"
                        : "Clic droit: afficher ou masquer les colonnes")
                    : this.headElement.title;
            }
            if (this.bodyElement instanceof HTMLElement) {
                this.bodyElement.classList.add("shared-treeview-body");
            }
            this._syncSortableHeadState();
        }

        _syncSortableHeadState() {
            if (!(this.headElement instanceof HTMLElement)) {
                return;
            }
            const targetColumn = String(this.sortState?.column || "").trim();
            const targetDirection = String(this.sortState?.direction || "asc").trim() === "desc" ? "desc" : "asc";
            const sortAttr = `data-${this.columnAttr}`;
            const headers = Array.from(this.headElement.querySelectorAll("th"));
            headers.forEach((th) => {
                const rawColumn = String(th.getAttribute(sortAttr) || "").trim();
                const sortable = Boolean(rawColumn);
                th.classList.remove("shared-treeview-sortable", "shared-treeview-sort-asc", "shared-treeview-sort-desc");
                if (!sortable) {
                    th.removeAttribute("aria-sort");
                    return;
                }
                th.classList.add("shared-treeview-sortable");
                th.setAttribute("tabindex", "0");
                if (rawColumn === targetColumn) {
                    th.classList.add(targetDirection === "desc" ? "shared-treeview-sort-desc" : "shared-treeview-sort-asc");
                    th.setAttribute("aria-sort", targetDirection === "desc" ? "descending" : "ascending");
                } else {
                    th.setAttribute("aria-sort", "none");
                }
            });
        }

        _columnKey(column, index) {
            return String(column?.key || column?.generatedKey || `column:${index}`).trim();
        }

        _columnLabel(column, index) {
            return String(column?.label || column?.title || this._columnKey(column, index) || `Colonne ${index + 1}`).trim();
        }

        _columnHideable(column, index) {
            if (column?.hideable === false) {
                return false;
            }
            const key = this._columnKey(column, index);
            const label = this._columnLabel(column, index).toLowerCase();
            if (!key) {
                return false;
            }
            if (label === "actions" || label === "action") {
                return false;
            }
            return true;
        }

        _isColumnVisible(column, index) {
            if (!this._columnHideable(column, index)) {
                return true;
            }
            return !this.hiddenColumnKeys.has(this._columnKey(column, index));
        }

        _resolveColumnsFromHead() {
            if (!(this.headElement instanceof HTMLElement)) {
                return [];
            }
            const sortAttr = `data-${this.columnAttr}`;
            return Array.from(this.headElement.querySelectorAll("th"))
                .filter((th) => !th.matches(".shared-treeview-select-col"))
                .map((th, index) => {
                    const key = String(th.getAttribute(sortAttr) || th.getAttribute("data-tree-column-key") || "").trim();
                    const label = String(th.textContent || "").trim() || `Colonne ${index + 1}`;
                    const generatedKey = key || `head:${index}:${label.toLowerCase().replace(/\s+/g, "-")}`;
                    return {
                        key,
                        generatedKey,
                        label,
                        sortable: Boolean(key),
                        hideable: label.toLowerCase() === "actions" ? false : undefined,
                        actions: label.toLowerCase() === "actions",
                    };
                });
        }

        _resolveColumns() {
            const columns = this.getColumns();
            const safeColumns = Array.isArray(columns) ? columns.filter(Boolean) : [];
            const source = safeColumns.length ? safeColumns : this._resolveColumnsFromHead();
            const rank = new Map(this.columnOrder.map((key, index) => [key, index]));
            return source.slice().sort((left, right) => (rank.get(this._columnKey(left, source.indexOf(left))) ?? Number.MAX_SAFE_INTEGER) - (rank.get(this._columnKey(right, source.indexOf(right))) ?? Number.MAX_SAFE_INTEGER));
        }

        _visibleColumns(columns) {
            return (Array.isArray(columns) ? columns : []).filter((column, index) => this._isColumnVisible(column, index));
        }

        _hideableColumns(columns) {
            return (Array.isArray(columns) ? columns : []).filter((column, index) => this._columnHideable(column, index));
        }

        _visibleHideableColumnCount(columns) {
            return this._hideableColumns(columns).filter((column, index) => {
                const originalIndex = columns.indexOf(column);
                return this._isColumnVisible(column, originalIndex >= 0 ? originalIndex : index);
            }).length;
        }

        _loadColumnOrder() {
            // Kept as a compatibility no-op for consumers of the shared component.
        }

        _saveColumnOrder() {
            this._saveRemoteColumnPreferences();
        }

        _remotePreferenceKey() {
            const key = String(this.columnVisibilityStorageKey || "").trim();
            return key.length <= 255 ? key : "";
        }

        async _loadRemoteColumnPreferences() {
            const viewKey = this._remotePreferenceKey();
            const token = String(window.localStorage?.getItem("nmp_token") || "").trim();
            const sequence = this._preferenceLoadSequence = (this._preferenceLoadSequence || 0) + 1;
            if (!viewKey || !token) return;
            try {
                const payload = await requestPreference(`/user-preferences/treeviews/${encodeURIComponent(viewKey)}`);
                if (!this._destroyed && this._preferenceLoadSequence === sequence
                    && String(window.localStorage?.getItem("nmp_token") || "").trim() === token
                    && this._remotePreferenceKey() === viewKey && payload?.has_preference) {
                    this.columnOrder = Array.isArray(payload.column_order) ? payload.column_order.map((key) => String(key || "").trim()).filter(Boolean) : [];
                    this.hiddenColumnKeys = new Set(Array.isArray(payload.hidden_columns) ? payload.hidden_columns.map((key) => String(key || "").trim()).filter(Boolean) : []);
                    this.render();
                }
            } catch (_error) {}
        }

        _saveRemoteColumnPreferences() {
            this._preferenceLoadSequence = (this._preferenceLoadSequence || 0) + 1;
            const viewKey = this._remotePreferenceKey();
            const token = String(window.localStorage?.getItem("nmp_token") || "").trim();
            if (!viewKey || !token) return;
            window.clearTimeout(this._remotePreferenceSaveTimer);
            const payload = JSON.stringify({ column_order: this.columnOrder, hidden_columns: Array.from(this.hiddenColumnKeys) });
            this._flushColumnPreferences = () => {
                this._flushColumnPreferences = null;
                if (String(window.localStorage?.getItem("nmp_token") || "").trim() !== token) return;
                requestPreference(`/user-preferences/treeviews/${encodeURIComponent(viewKey)}`, {
                    method: "PUT",
                    body: payload,
                }).catch(() => {});
            };
            this._remotePreferenceSaveTimer = window.setTimeout(() => this._flushColumnPreferences?.(), 150);
        }

        _moveColumn(key, direction) {
            const columns = this._resolveColumns();
            const keys = columns.map((column, index) => this._columnKey(column, index));
            const index = keys.indexOf(key);
            const target = index + direction;
            if (index < 0 || target < 0 || target >= keys.length) return;
            [keys[index], keys[target]] = [keys[target], keys[index]];
            this.columnOrder = keys;
            this._saveColumnOrder();
            this.render();
        }

        _normalizePageSizeOptions(values) {
            const defaults = [10, 25, 50, 100, 200, 500];
            const source = Array.isArray(values) && values.length ? values : defaults;
            const seen = new Set();
            return source
                .map((value) => Math.trunc(Number(value || 0)))
                .filter((value) => (value === 0 && source.includes(0)) || (value > 0 && value <= 5000))
                .filter((value) => {
                    if (seen.has(value)) {
                        return false;
                    }
                    seen.add(value);
                    return true;
                });
        }

        _resolvePageSize() {
            const rawValue = this.getPageSize ? this.getPageSize() : 0;
            const value = Math.trunc(Number(rawValue || 0));
            if (value === 0 && this.pageSizeOptions.includes(0)) return 0;
            return value > 0 ? value : (this.pageSizeOptions[0] || 50);
        }

        _resolvePageSizeControlElements() {
            const explicit = this.pageSizeControlElements.filter((element) => element instanceof HTMLElement);
            if (explicit.length) {
                return explicit;
            }
            if (this.pageSizeControlSelector) {
                return Array.from(document.querySelectorAll(this.pageSizeControlSelector))
                    .filter((element) => element instanceof HTMLElement);
            }
            if (this.wrapElement instanceof HTMLElement) {
                const container = this.wrapElement.parentElement;
                if (container instanceof HTMLElement) {
                    return Array.from(container.querySelectorAll("[data-tree-page-size-control]"))
                        .filter((element) => element instanceof HTMLElement);
                }
            }
            return [];
        }

        _renderPageSizeControls() {
            if (!this.pageSizeControlEnabled) {
                return;
            }
            const elements = this._resolvePageSizeControlElements();
            if (!elements.length) {
                return;
            }
            const current = this._resolvePageSize();
            const options = this.pageSizeOptions.includes(current)
                ? this.pageSizeOptions
                : [...this.pageSizeOptions, current].sort((left, right) => left - right);
            const markup = `
                <label class="shared-treeview-page-size">
                    <span>Afficher</span>
                    <select data-tree-page-size-select>
                        ${options.map((value) => `<option value="${this.escapeAttribute(String(value))}" ${value === current ? "selected" : ""}>${value === 0 ? "Tout" : this.escapeHtml(String(value))}</option>`).join("")}
                    </select>
                    <span>elements</span>
                </label>
            `;
            elements.forEach((element) => {
                element.innerHTML = markup;
            });
        }

        _bindPageSizeControls() {
            if (!this.pageSizeControlEnabled) {
                return;
            }
            this._resolvePageSizeControlElements().forEach((element) => {
                if (!(element instanceof HTMLElement) || element.dataset.treePageSizeBound === "1") {
                    return;
                }
                element.dataset.treePageSizeBound = "1";
                this._listen(element, "change", (event) => {
                    const target = event.target;
                    if (!(target instanceof HTMLSelectElement) || !target.matches("[data-tree-page-size-select]")) {
                        return;
                    }
                    const nextSize = target.value === "0" && this.pageSizeOptions.includes(0)
                        ? 0
                        : Math.max(1, Math.trunc(Number(target.value || 0)));
                    if (typeof this.onPageSizeChanged === "function") {
                        this.onPageSizeChanged(nextSize, { tree: this });
                    }
                    this._renderPageSizeControls();
                });
            });
        }

        _setColumnHidden(column, index, hidden) {
            const key = this._columnKey(column, index);
            if (!key || !this._columnHideable(column, index)) {
                return;
            }
            if (hidden) {
                this.hiddenColumnKeys.add(key);
            } else {
                this.hiddenColumnKeys.delete(key);
            }
            this._saveColumnVisibility();
            this.render();
        }

        _resetColumnVisibility() {
            this.hiddenColumnKeys.clear();
            this._saveColumnVisibility();
            this.render();
        }

        _applyColumnVisibilityToHead(columns) {
            if (!(this.headElement instanceof HTMLElement)) {
                return;
            }
            const headerCells = Array.from(this.headElement.querySelectorAll("th"))
                .filter((th) => !th.matches(".shared-treeview-select-col"));
            headerCells.forEach((th, index) => {
                const column = columns[index];
                const hidden = column ? !this._isColumnVisible(column, index) : false;
                th.classList.toggle("shared-treeview-col-hidden", hidden);
                th.setAttribute("aria-hidden", hidden ? "true" : "false");
                if (column) {
                    th.setAttribute("data-tree-column-key", this._columnKey(column, index));
                    th.setAttribute("draggable", "true");
                }
            });
        }

        _applyColumnVisibilityToRenderedCells(columns) {
            if (!(this.bodyElement instanceof HTMLElement)) {
                return;
            }
            const selectionOffset = this.selectionEnabled ? 1 : 0;
            for (const row of Array.from(this.bodyElement.querySelectorAll("tr"))) {
                const cells = Array.from(row.children).filter((cell) => cell instanceof HTMLTableCellElement);
                columns.forEach((column, index) => {
                    const cell = cells[index + selectionOffset];
                    if (!(cell instanceof HTMLElement)) {
                        return;
                    }
                    const hidden = !this._isColumnVisible(column, index);
                    cell.classList.toggle("shared-treeview-col-hidden", hidden);
                    cell.setAttribute("aria-hidden", hidden ? "true" : "false");
                    cell.setAttribute("data-tree-column-key", this._columnKey(column, index));
                });
            }
        }

        _reorderCustomRenderedCells(columns) {
            // A custom renderer may still emit its cells in the module's
            // declaration order.  The shared tree owns the displayed order,
            // so move those cells after rendering to keep each row aligned
            // with the reordered header.
            if (!this.renderRowCells || !(this.bodyElement instanceof HTMLElement)) {
                return;
            }
            const sourceColumns = this.getColumns();
            const baseColumns = Array.isArray(sourceColumns) ? sourceColumns.filter(Boolean) : [];
            const orderedColumns = Array.isArray(columns) ? columns : [];
            if (!baseColumns.length || baseColumns.length !== orderedColumns.length) {
                return;
            }
            const baseKeys = baseColumns.map((column, index) => this._columnKey(column, index));
            const orderedKeys = orderedColumns.map((column, index) => this._columnKey(column, index));
            if (new Set(baseKeys).size !== baseKeys.length || new Set(orderedKeys).size !== orderedKeys.length) {
                return;
            }
            const selectionOffset = this.selectionEnabled ? 1 : 0;
            for (const row of this.bodyElement.querySelectorAll("tr")) {
                const cells = Array.from(row.children).filter((cell) => cell instanceof HTMLTableCellElement);
                if (cells.length !== baseColumns.length + selectionOffset) {
                    continue;
                }
                const cellsByKey = new Map(baseKeys.map((key, index) => [key, cells[index + selectionOffset]]));
                orderedKeys.forEach((key) => {
                    const cell = cellsByKey.get(key);
                    if (cell) {
                        row.appendChild(cell);
                    }
                });
            }
        }

        _positionColumnMenu(menu, x, y) {
            document.body.appendChild(menu);
            const rect = menu.getBoundingClientRect();
            const left = Math.max(8, Math.min(Number(x || 0), window.innerWidth - rect.width - 8));
            const top = Math.max(8, Math.min(Number(y || 0), window.innerHeight - rect.height - 8));
            menu.style.left = `${left}px`;
            menu.style.top = `${top}px`;
        }

        _openColumnVisibilityMenu(event) {
            const columns = this._resolveColumns();
            const hideableColumns = this._hideableColumns(columns);
            if (!this.columnVisibilityEnabled || !hideableColumns.length) {
                return false;
            }
            event.preventDefault();
            event.stopPropagation();
            const header = event.target instanceof Element ? event.target.closest("[data-tree-column-key]") : null;
            const activeKey = String(header?.getAttribute("data-tree-column-key") || "").trim();
            const activeColumn = columns.find((column, index) => this._columnKey(column, index) === activeKey) || null;
            closeTreeViewColumnMenu();
            const menu = document.createElement("div");
            menu.className = "context-menu shared-treeview-column-menu";
            const extraMarkup = this.getColumnMenuExtraMarkup
                ? String(this.getColumnMenuExtraMarkup({ columns, tree: this, activeColumn }) || "")
                : "";
            menu.innerHTML = `
                ${activeColumn && activeKey && this.onColumnMenuExtraAction && this.isColumnQuickFilterable(activeColumn) ? `
                    <div class="context-menu-group">
                        <div class="context-menu-label">Colonne sélectionnée</div>
                        <div class="context-menu-title">${this.escapeHtml(this._columnLabel(activeColumn, columns.indexOf(activeColumn)))}</div>
                        <button class="context-menu-item" type="button" data-tree-column-extra-action="column:filter">
                            <span>Configurer un filtre rapide</span>
                        </button>
                    </div>
                ` : ""}
                ${activeColumn && activeKey ? `<div class="context-menu-group"><div class="context-menu-label">Ordre</div><button class="context-menu-item" type="button" data-tree-column-move="-1">Deplacer a gauche</button><button class="context-menu-item" type="button" data-tree-column-move="1">Deplacer a droite</button></div>` : ""}
                <div class="context-menu-group">
                    <div class="context-menu-label">Affichage</div>
                    <div class="context-menu-submenu">
                        <button class="context-menu-summary" type="button"><span>Colonnes affichées</span><span class="context-menu-hint">›</span></button>
                        <div class="context-menu-submenu-panel shared-treeview-columns-submenu">
                    ${hideableColumns.map((column) => {
                        const index = columns.indexOf(column);
                        const safeIndex = index >= 0 ? index : 0;
                        const key = this._columnKey(column, safeIndex);
                        const checked = this._isColumnVisible(column, safeIndex) ? "checked" : "";
                        return `
                            <label class="context-menu-item shared-treeview-column-menu-item">
                                <span>${this.escapeHtml(this._columnLabel(column, safeIndex))}</span>
                                <input type="checkbox" data-tree-column-toggle value="${this.escapeAttribute(key)}" ${checked}>
                            </label>
                        `;
                    }).join("")}
                        </div>
                    </div>
                </div>
                <div class="context-menu-group">
                    <button class="context-menu-item" type="button" data-tree-column-reset>
                        <span>Tout afficher</span>
                    </button>
                </div>
                ${extraMarkup}
            `;
            menu.addEventListener("click", (clickEvent) => {
                clickEvent.stopPropagation();
                const target = clickEvent.target;
                const extraAction = target instanceof Element
                    ? target.closest("[data-tree-column-extra-action]")
                    : null;
                if (extraAction instanceof HTMLElement && this.onColumnMenuExtraAction) {
                    const action = String(extraAction.dataset.treeColumnExtraAction || "").trim();
                    if (action) {
                        Promise.resolve().then(() => this.onColumnMenuExtraAction(action, extraAction, { columns, tree: this, activeColumn }))
                            .catch(reportActionError)
                            .finally(() => closeTreeViewColumnMenu());
                    }
                    return;
                }
                if (target instanceof HTMLElement && target.matches("[data-tree-column-reset]")) {
                    this._resetColumnVisibility();
                    closeTreeViewColumnMenu();
                }
                if (target instanceof HTMLElement && target.matches("[data-tree-column-move]")) {
                    this._moveColumn(activeKey, Number(target.dataset.treeColumnMove || 0));
                    closeTreeViewColumnMenu();
                }
            });
            menu.addEventListener("change", (changeEvent) => {
                changeEvent.stopPropagation();
                const target = changeEvent.target;
                if (!(target instanceof HTMLInputElement) || !target.matches("[data-tree-column-toggle]")) {
                    return;
                }
                const key = String(target.value || "").trim();
                const columnIndex = columns.findIndex((column, index) => this._columnKey(column, index) === key);
                if (columnIndex < 0) {
                    return;
                }
                const column = columns[columnIndex];
                const visibleCount = this._visibleHideableColumnCount(columns);
                if (!target.checked && visibleCount <= 1) {
                    target.checked = true;
                    return;
                }
                this._setColumnHidden(column, columnIndex, !target.checked);
            });
            activeTreeViewColumnMenu = menu;
            this._mountMenu(menu, event.clientX, event.clientY);
            return true;
        }

        _bindInteractions() {
            if (this.headElement && !this.headElement.dataset.treeColumnDragBound) {
                this.headElement.dataset.treeColumnDragBound = "1";
                let draggedKey = "";
                this._listen(this.headElement, "dragstart", (event) => {
                    const header = event.target instanceof Element ? event.target.closest("th[data-tree-column-key]") : null;
                    draggedKey = String(header?.getAttribute("data-tree-column-key") || "");
                    if (!draggedKey) event.preventDefault(); else header?.classList.add("shared-treeview-column-dragging");
                });
                this._listen(this.headElement, "dragover", (event) => {
                    if (!draggedKey) return;
                    event.preventDefault();
                    this.headElement.querySelectorAll(".shared-treeview-column-drop-target").forEach((node) => node.classList.remove("shared-treeview-column-drop-target"));
                    const header = event.target instanceof Element ? event.target.closest("th[data-tree-column-key]") : null;
                    if (header && String(header.getAttribute("data-tree-column-key") || "") !== draggedKey) header.classList.add("shared-treeview-column-drop-target");
                });
                this._listen(this.headElement, "drop", (event) => {
                    const header = event.target instanceof Element ? event.target.closest("th[data-tree-column-key]") : null;
                    const targetKey = String(header?.getAttribute("data-tree-column-key") || "");
                    if (draggedKey && targetKey && draggedKey !== targetKey) {
                        const keys = this._resolveColumns().map((column, index) => this._columnKey(column, index));
                        keys.splice(keys.indexOf(draggedKey), 1);
                        keys.splice(keys.indexOf(targetKey), 0, draggedKey);
                        this.columnOrder = keys;
                        this._saveColumnOrder();
                        this.render();
                    }
                    draggedKey = "";
                    this.headElement.querySelectorAll(".shared-treeview-column-dragging, .shared-treeview-column-drop-target").forEach((node) => node.classList.remove("shared-treeview-column-dragging", "shared-treeview-column-drop-target"));
                });
            }
            if (this.manageSortBinding && this.headElement) {
                this._listeners.push(bindHeaderSort(this.headElement, {
                    sortState: this.sortState,
                    columnAttr: this.columnAttr,
                    onChanged: () => {
                        this.render();
                        Promise.resolve().then(() => this.onSortChanged?.({ ...this.sortState })).catch(reportActionError);
                    },
                }));
            }
            if (this.manageSearchBinding && this.searchInput && !this.searchInput.dataset.treeBound) {
                this.searchInput.dataset.treeBound = "1";
                this._listen(this.searchInput, "keydown", (event) => {
                    if (event.key === "Enter") event.preventDefault();
                });
                this._listen(this.searchInput, "input", () => {
                    if (typeof this.onSearchChanged === "function") {
                        Promise.resolve(this.onSearchChanged(String(this.searchInput?.value || ""))).catch(reportActionError);
                    }
                    this.render();
                });
            }
            if (this.columnVisibilityEnabled && this.headElement && !this.headElement.dataset.treeColumnMenuBound) {
                this.headElement.dataset.treeColumnMenuBound = "1";
                this._listen(this.headElement, "contextmenu", (event) => {
                    this._openColumnVisibilityMenu(event);
                });
            }
            if (this.selectionEnabled && this.headElement && !this.headElement.dataset.treeSelectionBound) {
                this.headElement.dataset.treeSelectionBound = "1";
                this._listen(this.headElement, "click", (event) => {
                    const target = event.target;
                    if (target instanceof HTMLInputElement && target.matches("[data-tree-select-all]")) {
                        event.stopPropagation();
                    }
                });
                this._listen(this.headElement, "mousedown", (event) => {
                    const target = event.target;
                    if (target instanceof HTMLInputElement && target.matches("[data-tree-select-all]")) {
                        event.stopPropagation();
                    }
                });
                this._listen(this.headElement, "change", (event) => {
                    const target = event.target;
                    if (!(target instanceof HTMLInputElement) || !target.matches("[data-tree-select-all]")) {
                        return;
                    }
                    event.stopPropagation();
                    this.setVisibleRowsSelected(target.checked);
                });
            }
            if (this.selectionEnabled && this.bodyElement && !this.bodyElement.dataset.treeSelectionBound) {
                this.bodyElement.dataset.treeSelectionBound = "1";
                this._listen(this.bodyElement, "click", (event) => {
                    const target = event.target;
                    if (target instanceof HTMLInputElement && target.matches("[data-tree-select-row]")) {
                        event.stopPropagation();
                    }
                });
                this._listen(this.bodyElement, "mousedown", (event) => {
                    const target = event.target;
                    if (target instanceof HTMLInputElement && target.matches("[data-tree-select-row]")) {
                        event.stopPropagation();
                    }
                });
                this._listen(this.bodyElement, "change", (event) => {
                    const target = event.target;
                    if (!(target instanceof HTMLInputElement) || !target.matches("[data-tree-select-row]")) {
                        return;
                    }
                    event.stopPropagation();
                    const key = String(target.value || "").trim();
                    if (!key) {
                        return;
                    }
                    if (target.checked) {
                        this.selectedRowKeys.add(key);
                    } else {
                        this.selectedRowKeys.delete(key);
                    }
                    const row = target.closest("tr");
                    if (row instanceof HTMLElement) {
                        row.classList.toggle("shared-treeview-row-selected", target.checked);
                    }
                    this._syncSelectionHeaderState();
                    this._emitSelectionChanged();
                });
            }
            if (this.bodyElement && !this.bodyElement.dataset.treeActionsBound) {
                this.bodyElement.dataset.treeActionsBound = "1";
                this._listen(this.bodyElement, "click", (event) => {
                    const target = event.target instanceof Element ? event.target.closest("[data-tree-action]") : null;
                    if (!(target instanceof HTMLElement) || target.hasAttribute("disabled")) {
                        return;
                    }
                    event.preventDefault();
                    event.stopPropagation();
                    const rowKey = String(target.dataset.treeRowKey || "").trim();
                    const row = this._rowForKey(rowKey);
                    this._runTreeAction(String(target.dataset.treeAction || ""), row ? [row] : [], target);
                });
                this._listen(this.bodyElement, "contextmenu", async (event) => {
                    const target = event.target;
                    if (!(target instanceof Element) || target.closest("button, a, input, select, textarea")) {
                        return;
                    }
                    const rowElement = target.closest("tr[data-tree-row-key]");
                    if (!(rowElement instanceof HTMLElement)) {
                        return;
                    }
                    const key = String(rowElement.dataset.treeRowKey || "").trim();
                    const row = this._rowForKey(key);
                    const rows = this.selectionEnabled && this.selectedRowKeys.has(key) ? this.getSelectedRows() : row ? [row] : [];
                    if (this.prepareContext && rows.length) {
                        event.preventDefault(); event.stopPropagation();
                        try { await this.prepareContext({rows,tree:this}); } catch (error) { reportActionError(error); return; }
                        if (this._destroyed || !this._rowForKey(key)) return;
                    }
                    if (!key || !this._resolveActions(this.contextActions, rows).length) {
                        if (row && this.onRowContextMenu) {
                            event.preventDefault(); event.stopPropagation();
                            Promise.resolve().then(() => this.onRowContextMenu({event,row,tree:this})).catch(reportActionError);
                        }
                        return;
                    }
                    if (this.selectionEnabled && !this.selectedRowKeys.has(key)) {
                        this.selectedRowKeys = new Set([key]);
                        this.render();
                        this._emitSelectionChanged();
                    }
                    event.preventDefault();
                    event.stopPropagation();
                    this._openContextActionsMenu(event.clientX, event.clientY, rows);
                });
            }
            if (this.bodyElement && this.onRowClick && !this.bodyElement.dataset.treeRowClickBound) {
                this.bodyElement.dataset.treeRowClickBound = "1";
                this._listen(this.bodyElement, "click", event => {
                    if (!(event.target instanceof Element) || event.target.closest("button,a,input,select,textarea")) return;
                    const element = event.target.closest("tr[data-tree-row-key]");
                    const row = element && this._rowForKey(element.dataset.treeRowKey);
                    if (row) Promise.resolve().then(() => this.onRowClick(row, this)).catch(reportActionError);
                });
            }
            if (this.bodyElement && this.onRowDoubleClick && !this.bodyElement.dataset.treeRowDoubleClickBound) {
                this.bodyElement.dataset.treeRowDoubleClickBound = "1";
                this._listen(this.bodyElement, "dblclick", (event) => {
                    const target = event.target;
                    if (!(target instanceof Element) || target.closest("button, a, input, select, textarea")) {
                        return;
                    }
                    const rowElement = target.closest("tr[data-tree-row-key]");
                    if (!(rowElement instanceof HTMLElement)) {
                        return;
                    }
                    const row = this._rowForKey(String(rowElement.dataset.treeRowKey || ""));
                    if (row) {
                        Promise.resolve().then(() => this.onRowDoubleClick(row, this)).catch(reportActionError);
                    }
                });
            }
            if (this.batchActionsElement instanceof HTMLElement && !this.batchActionsElement.dataset.treeActionsBound) {
                this.batchActionsElement.dataset.treeActionsBound = "1";
                this._listen(this.batchActionsElement, "click", (event) => {
                    const target = event.target instanceof Element ? event.target.closest("[data-tree-batch-apply]") : null;
                    if (!(target instanceof HTMLElement)) {
                        return;
                    }
                    const select = this.batchActionsElement.querySelector("[data-tree-batch-select]");
                    const action = select instanceof HTMLSelectElement ? String(select.value || "") : "";
                    if (action) {
                        this._runTreeAction(action, this.getSelectedRows(), target);
                    }
                });
            }
            if (
                (this.onBackgroundContextMenu || this._resolveActions(this.backgroundActions, []).length)
                && this.wrapElement instanceof HTMLElement
                && !this.wrapElement.dataset.treeBackgroundContextMenuBound
            ) {
                this.wrapElement.dataset.treeBackgroundContextMenuBound = "1";
                this._listen(this.wrapElement, "contextmenu", (event) => {
                    const target = event.target;
                    if (!(target instanceof Element)) {
                        return;
                    }
                    if (target.closest("thead")) {
                        return;
                    }
                    const row = target.closest("tbody tr");
                    if (row && !row.classList.contains("shared-treeview-empty")) {
                        return;
                    }
                    event.preventDefault();
                    event.stopPropagation();
                    if (!this.onBackgroundContextMenu) {
                        const selected = this.getSelectedRows();
                        this._openContextActionsMenu(event.clientX, event.clientY, selected, selected.length ? this.contextActions : this.backgroundActions);
                        return;
                    }
                    this.onBackgroundContextMenu({
                        event,
                        x: event.clientX,
                        y: event.clientY,
                        rows: Array.isArray(this._visibleRows) ? [...this._visibleRows] : [],
                        selectedRows: this.getSelectedRows(),
                        tree: this,
                    });
                });
            }
        }

        _resolveQuery() {
            if (this.getSearchQuery) {
                return normalizeSearchText(this.getSearchQuery());
            }
            return normalizeSearchText(this.searchInput?.value || "");
        }

        _resolveRawRows() {
            const rows = this.getRows();
            return Array.isArray(rows) ? rows : [];
        }

        _renderHead(columns) {
            if (!this.renderHeadEnabled || !(this.headElement instanceof HTMLElement)) {
                this._syncSortableHeadState();
                this._applyColumnVisibilityToHead(columns);
                return;
            }
            const safeColumns = Array.isArray(columns) ? columns : [];
            const selectionHeader = this.selectionEnabled
                ? `
                    <th class="shared-treeview-select-col">
                        <input type="checkbox" data-tree-select-all aria-label="Selectionner toutes les lignes visibles">
                    </th>
                `
                : "";
            const headerMarkup = safeColumns
                .map((column) => {
                    const label = String(column?.label || "").trim();
                    const key = String(column?.key || "").trim();
                    const sortable = column?.sortable !== false && key;
                    const attrs = [];
                    const classNames = [];
                    const hidden = !this._isColumnVisible(column, safeColumns.indexOf(column));
                    if (sortable) {
                        attrs.push(`data-${this.columnAttr}="${this.escapeAttribute(key)}"`);
                        classNames.push("shared-treeview-sortable");
                    }
                    if (column?.actions === true) {
                        classNames.push("shared-treeview-actions-col");
                    }
                    attrs.push(`data-tree-column-key="${this.escapeAttribute(this._columnKey(column, safeColumns.indexOf(column)))}"`);
                    attrs.push('draggable="true"');
                    classNames.push("shared-treeview-draggable-column");
                    if (hidden) {
                        attrs.push('aria-hidden="true"');
                        classNames.push("shared-treeview-col-hidden");
                    }
                    const className = String(column?.className || "").trim();
                    if (className) {
                        classNames.push(className);
                    }
                    if (classNames.length) {
                        attrs.push(`class="${this.escapeAttribute(classNames.join(" "))}"`);
                    }
                    return `<th ${attrs.join(" ")}>${this.escapeHtml(label)}</th>`;
                })
                .join("");
            this.headElement.innerHTML = `<tr>${selectionHeader}${headerMarkup}</tr>`;
            this._syncSortableHeadState();
            this._syncSelectionHeaderState();
        }

        getVisibleRows() {
            const rows = this._resolveRawRows();
            updateSearchVisibility(this.searchInput, rows.length, this.searchThreshold);
            const visibleRows = filterAndSortRows(rows, {
                query: this._resolveQuery(),
                searchText: this.searchText,
                sortColumn: String(this.sortState.column || "").trim(),
                sortDirection: String(this.sortState.direction || "asc").trim(),
                compare: this.compareRows,
            });
            this._visibleRows = visibleRows;
            return visibleRows.slice();
        }

        getVisibleColumns() {
            return this._visibleColumns(this._resolveColumns()).slice();
        }

        _columnCellValue(column, row, index) {
            if (column?.actions === true) {
                return this.renderRowActions(row, index);
            }
            if (typeof column?.renderCell === "function") {
                return String(column.renderCell(row, index, column) || "") + (Array.isArray(column.actionIds) ? this.renderRowActions(row, index, column.actionIds) : "");
            }
            if (typeof column?.value === "function") {
                return this.escapeHtml(column.value(row, index, column));
            }
            const key = String(column?.key || "").trim();
            if (!key) {
                return "";
            }
            return this.escapeHtml(row?.[key] ?? "");
        }

        _renderCellsFromColumns(row, index, columns) {
            const safeColumns = Array.isArray(columns) ? columns : [];
            return safeColumns
                .map((column, columnIndex) => {
                    const className = String(column?.cellClassName || "").trim();
                    const hidden = !this._isColumnVisible(column, columnIndex);
                    const classNames = [];
                    if (className) {
                        classNames.push(className);
                    }
                    if (column?.actions === true) {
                        classNames.push("shared-treeview-actions-cell");
                    }
                    if (hidden) {
                        classNames.push("shared-treeview-col-hidden");
                    }
                    const attrs = [
                        `data-tree-column-key="${this.escapeAttribute(this._columnKey(column, columnIndex))}"`,
                    ];
                    if (classNames.length) {
                        attrs.push(`class="${this.escapeAttribute(classNames.join(" "))}"`);
                    }
                    if (hidden) {
                        attrs.push('aria-hidden="true"');
                    }
                    return `<td ${attrs.join(" ")}>${this._columnCellValue(column, row, index)}</td>`;
                })
                .join("");
        }

        _clearCellPreviewTimer() {
            if (this._cellPreviewTimer !== null) {
                window.clearTimeout(this._cellPreviewTimer);
                this._cellPreviewTimer = null;
            }
        }

        _hideCellPreview() {
            this._clearCellPreviewTimer();
            this._cellPreviewTooltip?.remove();
            this._cellPreviewTooltip = null;
            this._cellPreviewTarget = null;
            this._cellPreviewAnchor = null;
        }

        setColumnContext(context = "") {
            const normalized = String(context || "").trim().toLowerCase();
            if (normalized === this.columnContext) return;
            this.columnContext = normalized;
            this.columnVisibilityStorageKey = normalized
                ? `${this.columnPreferenceBaseKey}:${normalized}`
                : this.columnPreferenceBaseKey;
            this.columnOrderStorageKey = `${this.columnVisibilityStorageKey}:order`;
            this.columnOrder = [];
            this.hiddenColumnKeys.clear();
            this._loadColumnOrder();
            this._loadColumnVisibility();
            if (this.loadRemoteColumnPreferences) this._loadRemoteColumnPreferences();
            this.render();
        }

        _scheduleCellPreviewHide(nextTarget) {
            if (this._cellPreviewTooltip instanceof HTMLElement && this._cellPreviewTooltip.contains(nextTarget)) {
                return;
            }
            this._clearCellPreviewTimer();
            this._cellPreviewTimer = window.setTimeout(() => this._hideCellPreview(), 120);
        }

        _cellPreviewLabel(cell) {
            const columnKey = String(cell.closest("td")?.dataset.treeColumnKey || "").trim();
            const columns = this._resolveColumns();
            const index = columns.findIndex((column, columnIndex) => this._columnKey(column, columnIndex) === columnKey);
            return index >= 0 ? this._columnLabel(columns[index], index) : "Contenu complet";
        }

        _showCellPreview(content) {
            if (this._destroyed || !(content instanceof HTMLElement) || !content.isConnected) {
                return;
            }
            const value = String(content.innerText || content.textContent || "").trim();
            if (!value) {
                return;
            }
            const anchor = this._cellPreviewAnchor;
            this._hideCellPreview();
            const label = this._cellPreviewLabel(content);
            const tooltip = document.createElement("button");
            tooltip.type = "button";
            tooltip.className = "shared-treeview-cell-tooltip";
            tooltip.textContent = value;
            tooltip.setAttribute("aria-label", `Afficher le contenu complet de ${label}`);
            tooltip.addEventListener("pointerenter", () => this._clearCellPreviewTimer());
            tooltip.addEventListener("pointerleave", (event) => this._scheduleCellPreviewHide(event.relatedTarget));
            tooltip.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                this._hideCellPreview();
                showAlertDialog({ title: label, details: [value], confirmLabel: "Fermer" });
            });
            document.body.appendChild(tooltip);
            const cellRect = content.getBoundingClientRect();
            const previewAnchor = anchor || { x: cellRect.left, y: cellRect.bottom };
            const tooltipRect = tooltip.getBoundingClientRect();
            const left = Math.max(8, Math.min(previewAnchor.x, window.innerWidth - tooltipRect.width - 8));
            const top = previewAnchor.y + tooltipRect.height > window.innerHeight
                ? Math.max(8, previewAnchor.y - tooltipRect.height)
                : Math.max(8, previewAnchor.y);
            tooltip.style.left = `${left}px`;
            tooltip.style.top = `${top}px`;
            this._cellPreviewTooltip = tooltip;
            this._cellPreviewTarget = content;
        }

        _scheduleCellPreview(content) {
            if (this._destroyed || !(content instanceof HTMLElement) || content === this._cellPreviewTarget) {
                return;
            }
            this._clearCellPreviewTimer();
            this._cellPreviewTimer = window.setTimeout(() => this._showCellPreview(content), 1000);
        }

        _decorateRenderedCells() {
            this._hideCellPreview();
            if (!(this.bodyElement instanceof HTMLElement)) {
                return;
            }
            this.bodyElement.querySelectorAll("td").forEach((cell) => {
                if (
                    cell.matches(".shared-treeview-select-cell, .shared-treeview-actions-cell, .shared-treeview-empty-cell")
                    || cell.querySelector("button, a, input, select, textarea, [contenteditable='true']")
                    || !String(cell.textContent || "").trim()
                ) {
                    return;
                }
                const content = document.createElement("span");
                content.className = "shared-treeview-cell-content";
                while (cell.firstChild) {
                    content.append(cell.firstChild);
                }
                cell.append(content);
                content.addEventListener("mouseenter", (event) => {
                    if (this._cellPreviewTarget && this._cellPreviewTarget !== content) {
                        this._hideCellPreview();
                    }
                    this._cellPreviewAnchor = { x: event.clientX, y: event.clientY };
                    this._scheduleCellPreview(content);
                });
                content.addEventListener("pointermove", (event) => {
                    this._cellPreviewAnchor = { x: event.clientX, y: event.clientY };
                });
                content.addEventListener("mouseleave", (event) => this._scheduleCellPreviewHide(event.relatedTarget));
            });
        }

        _renderSelectionCell(row, index) {
            if (!this.selectionEnabled) {
                return "";
            }
            const rowKey = String(this.getRowKey(row, index) || `${index}`);
            const checked = this.selectedRowKeys.has(rowKey);
            return `
                <td class="shared-treeview-select-cell">
                    <input
                        type="checkbox"
                        data-tree-select-row
                        value="${this.escapeAttribute(rowKey)}"
                        aria-label="Selectionner la ligne"
                        ${checked ? "checked" : ""}
                    >
                </td>
            `;
        }

        _visibleRowKeys() {
            return (Array.isArray(this._visibleRows) ? this._visibleRows : [])
                .map((row, index) => String(this.getRowKey(row, index) || `${index}`))
                .filter(Boolean);
        }

        _syncSelectionHeaderState() {
            if (!this.selectionEnabled || !(this.headElement instanceof HTMLElement)) {
                return;
            }
            const checkbox = this.headElement.querySelector("[data-tree-select-all]");
            if (!(checkbox instanceof HTMLInputElement)) {
                return;
            }
            const visibleKeys = this._visibleRowKeys();
            const selectedCount = visibleKeys.filter((key) => this.selectedRowKeys.has(key)).length;
            checkbox.checked = visibleKeys.length > 0 && selectedCount === visibleKeys.length;
            checkbox.indeterminate = selectedCount > 0 && selectedCount < visibleKeys.length;
            checkbox.disabled = visibleKeys.length === 0;
        }

        _emitSelectionChanged() {
            this._renderBatchActions();
            if (typeof this.onSelectionChanged === "function") {
                this.onSelectionChanged({
                    selectedKeys: this.getSelectedKeys(),
                    selectedRows: this.getSelectedRows(),
                });
            }
        }

        setVisibleRowsSelected(selected) {
            const visibleKeys = this._visibleRowKeys();
            visibleKeys.forEach((key) => {
                if (selected) {
                    this.selectedRowKeys.add(key);
                } else {
                    this.selectedRowKeys.delete(key);
                }
            });
            this.render();
            this._emitSelectionChanged();
        }

        clearSelection() {
            this.selectedRowKeys.clear();
            this.render();
            this._emitSelectionChanged();
        }

        getSelectedKeys() {
            return Array.from(this.selectedRowKeys);
        }

        getSelectedRows({ visibleOnly = false } = {}) {
            const sourceRows = visibleOnly ? (this._visibleRows || []) : this._resolveRawRows();
            const selected = new Set(this.getSelectedKeys());
            return sourceRows.filter((row, index) => selected.has(String(this.getRowKey(row, index) || `${index}`)));
        }

        _captureRenderContext() {
            const focused=document.activeElement;
            const owned=this.tableElement?.contains(focused);
            return {top:this.wrapElement?.scrollTop || 0,left:this.wrapElement?.scrollLeft || 0,
                focus:owned?{column:focused.closest('th')?.dataset.treeColumnKey,row:focused.closest('[data-tree-row-key]')?.dataset.treeRowKey,
                    action:focused.dataset.treeAction,selection:focused.matches('[data-tree-select-row]')}:null};
        }

        _restoreRenderContext(context) {
            const focus=context.focus;
            let target;
            if(focus?.column)target=Array.from(this.headElement?.querySelectorAll('th') || []).find(node=>node.dataset.treeColumnKey===focus.column);
            else if(focus?.row){
                const row=Array.from(this.bodyElement?.querySelectorAll('[data-tree-row-key]') || []).find(node=>node.dataset.treeRowKey===focus.row);
                if(focus.action)target=Array.from(row?.querySelectorAll('[data-tree-action]') || []).find(node=>node.dataset.treeAction===focus.action);
                else if(focus.selection)target=row?.querySelector('[data-tree-select-row]');
            }
            if(target && !target.disabled && !target.closest('[inert]') && target.getClientRects().length)target.focus({preventScroll:true});
            if(this.wrapElement){this.wrapElement.scrollTop=context.top;this.wrapElement.scrollLeft=context.left;}
        }

        render() {
            if (this._destroyed) return [];
            const renderContext=this._captureRenderContext();
            const columns = this._resolveColumns();
            const visibleColumns = this._visibleColumns(columns);
            const rows = this.getVisibleRows();
            this._bindPageSizeControls();
            this._renderPageSizeControls();
            this._renderHead(columns);
            if (!(this.bodyElement instanceof HTMLElement)) {
                this._restoreRenderContext(renderContext);
                return rows;
            }
            if (!rows.length) {
                this._hideCellPreview();
                const colspan = Math.max(1, (visibleColumns.length || 0) + (this.selectionEnabled ? 1 : 0));
                this.bodyElement.innerHTML = `
                    <tr class="shared-treeview-empty">
                        <td class="shared-treeview-empty-cell" colspan="${colspan}">${this.escapeHtml(this.emptyMessage)}</td>
                    </tr>
                `;
                this._syncSelectionHeaderState();
                this._decorateResponsiveColumns(columns);
                this._scheduleColumnSizing();
                this._restoreRenderContext(renderContext);
                return rows;
            }
            this.bodyElement.innerHTML = rows
                .map((row, index) => {
                    const rowKey = String(this.getRowKey(row, index) || `${index}`);
                    const rowClassName = String(this.getRowClassName(row, index) || "").trim();
                    const rowClassNames = ["shared-treeview-row"];
                    const rowColor = resolveListValueColor(this.getRowFormatting?.(), this.getRowValues?.(row, index) || row?.values || row);
                    if (rowColor) rowClassNames.push("shared-treeview-row-colored");
                    if (rowClassName) {
                        rowClassNames.push(rowClassName);
                    }
                    if (this.selectionEnabled && this.selectedRowKeys.has(rowKey)) {
                        rowClassNames.push("shared-treeview-row-selected");
                    }
                    const attrs = [
                        `data-tree-row-key="${this.escapeAttribute(rowKey)}"`,
                    ];
                    attrs.push(`class="${this.escapeAttribute(rowClassNames.join(" "))}"`);
                    if (rowColor) attrs.push(`style="--tree-row-color:${rowColor}"`);
                    const extraAttrs = this.getRowAttributes(row, index);
                    if (extraAttrs && typeof extraAttrs === "object") {
                        Object.entries(extraAttrs).forEach(([name, value]) => {
                            const normalizedName = String(name || "").trim();
                            if (!normalizedName) {
                                return;
                            }
                            attrs.push(`${normalizedName}="${this.escapeAttribute(String(value ?? ""))}"`);
                        });
                    }
                    const cells = this.renderRowCells
                        ? String(this.renderRowCells(row, index, columns) || "")
                        : this._renderCellsFromColumns(row, index, columns);
                    return `<tr ${attrs.join(" ")}>${this._renderSelectionCell(row, index)}${cells}</tr>`;
                })
                .join("");
            this._reorderCustomRenderedCells(columns);
            this._applyColumnVisibilityToRenderedCells(columns);
            this._decorateResponsiveColumns(columns);
            this._decorateRenderedCells();
            this._syncSelectionHeaderState();
            this._renderBatchActions();
            if (typeof this.onRowsRendered === "function") {
                this.onRowsRendered(rows, columns);
            }
            this._scheduleColumnSizing();
            this._restoreRenderContext(renderContext);
            return rows;
        }

        _rowForKey(key) {
            const normalized = String(key || "").trim();
            return this._resolveRawRows().find((row, index) => String(this.getRowKey(row, index) || "") === normalized) || null;
        }

        _resolveActions(source, rows = []) {
            const definitions = typeof source === "function" ? source(rows, this) : source;
            return (Array.isArray(definitions) ? definitions : []).filter(Boolean).map(definition => ({ ...definition, id: definition.id || definition.action })).filter((definition) => definition
                && String(definition.id || "").trim()
                && (typeof definition.visible !== "function" || definition.visible(rows, this) !== false)
                && definition.visible !== false);
        }

        renderRowActions(row, index, actionIds = null) {
            const markup = this._resolveActions(this.rowActions, [row]).filter((action) => actionIds ? actionIds.includes(action.id) : !action.columnOnly).map((action) => {
                const { id, presentation, ...spec } = action;
                const factory = presentation === "text" ? createActionButtonMarkup : createIconActionButtonMarkup;
                return factory({ ...spec,
                    label: presentation === "text" ? action.label : "",
                    icon: action.icon || "settings", title: action.title || action.label || "Action",
                    disabled: typeof action.disabled === "function" ? action.disabled([row], this) : Boolean(action.disabled),
                    data: { ...action.data, tree_action: String(id), tree_row_key: String(this.getRowKey(row, index) || "") },
                }, { escapeHtml: this.escapeHtml, escapeAttribute: this.escapeAttribute });
            }).join("");
            return markup && !actionIds ? `<span class="shared-treeview-row-actions" role="group" aria-label="Actions de la ligne">${markup}</span>` : markup;
        }

        async _runTreeAction(actionId, rows, trigger = null) {
            if (this._destroyed) return false;
            const sourceRows = this._resolveRawRows();
            rows = rows.map((row, index) => sourceRows.includes(row) ? row : this._rowForKey(this.getRowKey(row, index))).filter(Boolean);
            const sources = rows.length ? [this.rowActions, this.batchActions, this.contextActions] : [this.backgroundActions];
            const actions = sources
                .flatMap((source) => this._resolveActions(source, rows));
            const action = actions.find((item) => String(item.id) === String(actionId));
            if (!action) return false;
            if (typeof action.disabled === "function" ? action.disabled(rows, this) : action.disabled) return;
            const key = `${actionId}:${rows.map((row, index) => this.getRowKey(row, index)).sort().join(",")}`;
            this._actionsInFlight ||= new Set();
            if (this._actionsInFlight.has(key)) return false;
            this._actionsInFlight.add(key);
            try {
                if (trigger && action.action) {
                    trigger.dataset.action = action.action;
                    for (const [name, value] of Object.entries(action.data || {})) {
                        if (/^[a-z][a-z0-9_-]*$/i.test(name)) trigger.setAttribute(`data-${name.replaceAll("_", "-")}`, String(value ?? ""));
                    }
                }
                await this.onTreeAction?.({ action, actionId: String(actionId), rows, tree: this, trigger }); return true;
            }
            catch (error) { reportActionError(error); return false; }
            finally { this._actionsInFlight.delete(key); }
        }

        _renderBatchActions() {
            if (!(this.batchActionsElement instanceof HTMLElement)) return;
            const rows = this.getSelectedRows();
            const actions = this._resolveActions(this.batchActions, rows);
            if (!rows.length || !actions.length) {
                this.batchActionsElement.innerHTML = "";
                return;
            }
            this.batchActionsElement.innerHTML = `<span class="meta-badge">${this.escapeHtml(String(rows.length))} selection${rows.length > 1 ? "s" : ""}</span><select data-tree-batch-select aria-label="Action groupée"><option value="">Actions groupées…</option>${actions.map((action) => `<option value="${this.escapeAttribute(String(action.id))}"${(typeof action.disabled === "function" ? action.disabled(rows, this) : action.disabled) ? " disabled" : ""}>${this.escapeHtml(String(action.label || action.title || action.id))}</option>`).join("")}</select>${createActionButtonMarkup({ label: "Appliquer", data: { tree_batch_apply: "" } })}`;
        }

        _openContextActionsMenu(x, y, rows = this.getSelectedRows(), source = this.contextActions) {
            const actions = this._resolveActions(source, rows);
            if (!actions.length) return;
            closeSharedContextMenu();
            const menu = document.createElement("div");
            menu.className = "context-menu";
            const item=action=>`<button class="context-menu-item${action.danger ? " danger" : ""}" type="button" data-tree-context-action="${this.escapeAttribute(String(action.id))}"${(typeof action.disabled === "function" ? action.disabled(rows, this) : action.disabled) ? " disabled" : ""}>${this.escapeHtml(String(action.label || action.title || action.id))}</button>`;
            const groups=new Set();
            const markup=actions.map(action=>{
                if(!action.group || !window.NMPSharedMenu?.createSubmenu)return item(action);
                if(groups.has(action.group))return '';groups.add(action.group);
                const children=actions.filter(row=>row.group===action.group);
                return window.NMPSharedMenu.createSubmenu(action.group,children.map(item).join(''),children.every(row=>typeof row.disabled==='function'?row.disabled(rows,this):row.disabled));
            }).join('');
            menu.classList.add('shared-treeview-action-menu');
            menu.innerHTML = `<div class="context-menu-group"><div class="context-menu-title">${this.escapeHtml(rows.length===1 ? (rows[0]?.name || rows[0]?.label || 'Actions de la ligne') : `${rows.length} lignes sélectionnées`)}</div>${markup}</div>`;
            const close = () => closeSharedContextMenu(menu);
            menu.addEventListener("click", (event) => {
                const target = event.target instanceof Element ? event.target.closest("[data-tree-context-action]") : null;
                if (!(target instanceof HTMLElement) || target.disabled)return;
                this._runTreeAction(String(target.dataset.treeContextAction || ""), rows, target);
                close();
            });
            this._mountMenu(menu, x, y);
        }
    }

    function closeTopMenu(state, panel, buttons = []) {
        if (panel) {
            panel.hidden = true;
            panel.innerHTML = "";
        }
        if (state && typeof state === "object") {
            state.openTopMenu = "";
        }
        for (const button of Array.isArray(buttons) ? buttons : []) {
            if (button && button.classList) {
                button.classList.remove("active");
                button.setAttribute("aria-expanded", "false");
            }
        }
    }

    let sidebarDisclosureSequence = 0;
    function createRecordPreviewMarkup({title = "", subtitle = "", fields = [], hint = ""} = {}) {
        return `${title ? `<strong>${defaultEscape(title)}</strong>` : ""}${subtitle ? `<p class="muted">${defaultEscape(subtitle)}</p>` : ""}
            <dl class="shared-record-preview-fields">${fields.slice(0,4).map(field=>`<div><dt>${defaultEscape(field.label)}</dt><dd>${defaultEscape(field.value)}</dd></div>`).join("")}</dl>
            ${hint ? `<p class="muted">${defaultEscape(hint)}</p>` : ""}`;
    }

    function createLegendMarkup(items = []) {
        return `<ul class="shared-map-legend" aria-label="Légende des équipements">${items.map(item=>{
            const color = /^#[0-9a-f]{6}$/i.test(item.color || "") ? item.color : "#64748b";
            const count = Number.isInteger(item.count) && item.count >= 0 ? ` (${item.count})` : "";
            return `<li><span class="shared-map-legend-swatch" style="--legend-color:${color}" aria-hidden="true"></span><span>${defaultEscape(item.label)}${count}</span></li>`;
        }).join("")}</ul>`;
    }

    function createRecordPreview({container}) {
        const panel = document.createElement("div");
        panel.className = "shared-record-preview";
        panel.setAttribute("role", "tooltip"); panel.setAttribute("aria-hidden", "true");
        container.classList.add("shared-preview-host"); container.appendChild(panel);
        let current, anchor;
        return {
            show(record, position) {
                const signature = JSON.stringify(record);
                const place = signature !== current || panel.getAttribute("aria-hidden") === "true";
                if (signature !== current) { replaceSharedContent(panel, createRecordPreviewMarkup(record)); current = signature; }
                if (place) {
                    anchor = {x:position.x,y:position.y};
                    panel.style.left = `${Math.max(0,Math.min(position.x+12,container.clientWidth-panel.offsetWidth))}px`;
                    panel.style.top = `${Math.max(0,Math.min(position.y+12,container.clientHeight-panel.offsetHeight))}px`;
                }
                panel.setAttribute("aria-hidden", "false"); panel.classList.add("is-visible");
            },
            containsPointer(position) {
                if (!anchor || panel.getAttribute("aria-hidden") === "true") return false;
                const left = parseFloat(panel.style.left), top = parseFloat(panel.style.top);
                return position.x >= Math.min(anchor.x-12,left) && position.x <= Math.max(anchor.x+12,left+panel.offsetWidth)
                    && position.y >= Math.min(anchor.y-12,top) && position.y <= Math.max(anchor.y+12,top+panel.offsetHeight);
            },
            hide() {panel.classList.remove("is-visible"); panel.setAttribute("aria-hidden", "true");},
            destroy() {panel.remove(); current = null;},
        };
    }

    function positionAnchoredPanel(panel, button, rightAligned = false) {
        const rect = button.getBoundingClientRect();
        const sidebar = button.closest(".shared-page-sidebar");
        const host = sidebar || document.body;
        // Native popovers already use the top layer; moving them closes them.
        if (!panel.hasAttribute("popover") && panel.parentElement !== host) host.appendChild(panel);
        panel.classList.toggle("shared-sidebar-menu", Boolean(sidebar));
        if (sidebar) for (const summary of panel.querySelectorAll(".context-menu-summary")) {
            const submenu = summary.nextElementSibling;
            if (!submenu?.classList.contains("context-menu-submenu-panel") || summary.dataset.sharedDisclosure) continue;
            summary.dataset.sharedDisclosure = "true";
            submenu.id ||= `shared-sidebar-submenu-${++sidebarDisclosureSequence}`;
            summary.setAttribute("aria-controls", submenu.id);
            summary.setAttribute("aria-expanded", "false");
            summary.addEventListener("click", (event) => {
                event.stopPropagation();
                summary.setAttribute("aria-expanded", String(summary.getAttribute("aria-expanded") !== "true"));
                positionAnchoredPanel(panel, button, rightAligned);
            });
        }
        panel.style.width = sidebar ? `${Math.max(0, sidebar.getBoundingClientRect().width - 24)}px` : "";
        const left = sidebar ? sidebar.getBoundingClientRect().left + 12 : rightAligned ? rect.right - panel.offsetWidth : rect.left;
        const above = sidebar && rect.top > window.innerHeight / 2;
        const top = above ? rect.top - panel.offsetHeight - 8 : rect.bottom + 8;
        panel.style.left = `${Math.max(8, Math.min(left, window.innerWidth - panel.offsetWidth - 8))}px`;
        panel.style.top = `${Math.max(8, Math.min(top, window.innerHeight - panel.offsetHeight - 8))}px`;
    }

    function openTopMenu(options = {}) {
        const state = options.state;
        const panel = options.panel;
        const buttons = Array.isArray(options.buttons) ? options.buttons : [];
        const button = options.button || null;
        const menuKey = String(options.menuKey || "").trim();
        const buildMarkup = typeof options.buildMarkup === "function" ? options.buildMarkup : (() => "");
        const onBeforeOpen = typeof options.onBeforeOpen === "function" ? options.onBeforeOpen : null;
        const onAfterOpen = typeof options.onAfterOpen === "function" ? options.onAfterOpen : null;
        if (!state || !panel || !menuKey || !(button instanceof Element)) {
            return false;
        }
        if (state.openTopMenu === menuKey && !panel.hidden) {
            closeTopMenu(state, panel, buttons);
            return false;
        }
        if (onBeforeOpen) {
            onBeforeOpen();
        }
        state.openTopMenu = menuKey;
        panel.innerHTML = String(buildMarkup(menuKey) || "");
        panel.hidden = false;
        document.dispatchEvent(new CustomEvent("nmp:context-menu-open", { detail: { source: panel } }));
        for (const entry of buttons) {
            if (entry && entry.classList) {
                entry.classList.toggle("active", entry === button);
                entry.setAttribute("aria-expanded", String(entry === button));
            }
        }
        positionAnchoredPanel(panel, button);
        if (onAfterOpen) {
            onAfterOpen(menuKey, panel);
        }
        return true;
    }

    const dialogLayers = [];
    const dialogLocks = new WeakMap();
    let dialogSequence = 0;
    let scrollLocks = 0;
    let previousBodyOverflow = "";
    function dialogHasBusyForms(panel) {
        return Boolean(panel?.querySelector('[data-shared-form-busy="true"]')) || dialogLayers.some(layer =>
            layer.parent && panel?.contains(layer.parent) && dialogHasBusyForms(layer.panel));
    }
    function closeDialogChildren(panel) {
        for (const layer of [...dialogLayers].reverse()) {
            if (panel && layer.parent && panel.contains(layer.parent)) layer.dismiss("parent-closed");
        }
    }

    function manageDialog({ root, panel, onDismiss, initialFocus, isModal = () => true, uniqueTitle = true } = {}) {
        const previous = document.activeElement;
        const parent = (previous instanceof Element ? previous.closest('[role="dialog"],.app-modal-panel') : null)
            || dialogLayers.at(-1)?.panel || null;
        let destroyed = false;
        let scrollLocked = false;
        function sync() {
            const shouldLock = !destroyed && isModal();
            if (shouldLock === scrollLocked) return;
            scrollLocked = shouldLock;
            if (shouldLock) {
                if (!scrollLocks++) { previousBodyOverflow = document.body.style.overflow; document.body.style.overflow = "hidden"; }
            } else if (--scrollLocks === 0) document.body.style.overflow = previousBodyOverflow;
        }
        if (parent) {
            const lock = dialogLocks.get(parent) || { count: 0, inert: parent.inert };
            lock.count += 1; dialogLocks.set(parent, lock); parent.inert = true;
        }
        panel.setAttribute("tabindex", "-1");
        panel.setAttribute("role", "dialog"); panel.setAttribute("aria-modal", String(isModal()));
        const labelled = panel.getAttribute("aria-labelledby");
        const title = Array.from(panel.querySelectorAll("[id]")).find(node => node.id === labelled);
        if (title && uniqueTitle) { title.id = `shared-dialog-title-${++dialogSequence}`; panel.setAttribute("aria-labelledby", title.id); }
        const candidates = () => Array.from(panel.querySelectorAll('a[href],button:not(:disabled),input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled),[tabindex="0"]'))
            .filter(node => node.getClientRects().length && !node.closest("[inert]"));
        const isTop = () => !destroyed && root.isConnected && dialogLayers.at(-1) === layer;
        const focusFirst = () => {
            if (!isTop()) return;
            const requested = typeof initialFocus === "function" ? initialFocus() : null;
            (requested || candidates().find(node => !node.matches('[data-action="modal:close"]')) || panel).focus({ preventScroll: true });
        };
        function keydown(event) {
            if (!isTop() || !isModal()) return;
            const popover = event.key === "Escape" ? panel.querySelector('[popover]:popover-open') : null;
            if (popover) {
                event.preventDefault(); event.stopImmediatePropagation();
                popover.hidePopover();
                panel.querySelector(`[popovertarget="${CSS.escape(popover.id)}"]`)?.focus();
                return;
            }
            const menu = activeSharedContextMenu?._treeOwnerPanel === panel ? activeSharedContextMenu : null;
            if (menu && ["Escape", "Tab"].includes(event.key)) {
                const trigger = menu._treeReturnFocus;
                closeSharedContextMenu(menu);
                if (trigger?.isConnected) trigger.focus();
                if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); return; }
            }
            if (event.key === "Escape") {
                event.preventDefault(); event.stopImmediatePropagation(); Promise.resolve().then(() => onDismiss?.("escape")).catch(reportActionError);
            } else if (event.key === "Tab") {
                const nodes = candidates(), first = nodes[0], last = nodes.at(-1);
                if (!nodes.length) { event.preventDefault(); panel.focus(); }
                else if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) { event.preventDefault(); last.focus(); }
                else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
            }
        }
        function focusin(event) {
            const menu = activeSharedContextMenu?._treeOwnerPanel === panel ? activeSharedContextMenu : null;
            if (isTop() && isModal() && !panel.contains(event.target) && !menu?.contains(event.target)) focusFirst();
        }
        const layer = { root, panel, parent, dismiss: onDismiss, focusFirst };
        dialogLayers.push(layer);
        sync();
        document.addEventListener("keydown", keydown, true); document.addEventListener("focusin", focusin);
        queueMicrotask(focusFirst);
        return { focusFirst, sync, destroy() {
            if (destroyed) return; destroyed = true;
            if (activeSharedContextMenu?._treeOwnerPanel === panel) closeSharedContextMenu();
            sync();
            closeDialogChildren(panel);
            document.removeEventListener("keydown", keydown, true); document.removeEventListener("focusin", focusin);
            const index = dialogLayers.indexOf(layer); if (index >= 0) dialogLayers.splice(index, 1);
            if (parent) {
                const lock = dialogLocks.get(parent);
                if (lock && --lock.count === 0) { parent.inert = lock.inert; dialogLocks.delete(parent); }
            }
            if (previous?.isConnected && previous.getClientRects().length && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
            else dialogLayers.at(-1)?.focusFirst();
        } };
    }

    // A module only supplies content. Forms inherit a sheet, inventories keep
    // their workspace; full editors may explicitly declare their surface.
    function resolveSurfacePresentation(bodyMarkup, options = {}) {
        if (["sheet", "workspace", "dialog"].includes(options.presentation)) return options.presentation;
        const template = document.createElement("template");
        template.innerHTML = String(bodyMarkup || "");
        const roots = Array.from(template.content.children);
        const declared = roots.find(node => node.hasAttribute("data-shared-surface"))?.getAttribute("data-shared-surface");
        if (["sheet", "workspace", "dialog"].includes(declared)) return declared;
        if (roots.some(node => node.matches("form:not([hidden])"))) return "sheet";
        if (roots.some(node => node.matches(".shared-treeview-section,.inventory-shell"))) return "workspace";
        return options.inlineHost ? "workspace" : "sheet";
    }

    class SharedModalController {
        constructor(options = {}) {
            this.modal = options.modal instanceof HTMLElement ? options.modal : null;
            this.titleNode = options.titleNode instanceof HTMLElement ? options.titleNode : null;
            this.bodyNode = options.bodyNode instanceof HTMLElement ? options.bodyNode : null;
            this.panelNode = options.panelNode instanceof HTMLElement ? options.panelNode : null;
            this.defaultWidth = String(options.defaultWidth || "min(980px, calc(100vw - 40px))");
            this.onBeforeClose = typeof options.onBeforeClose === "function" ? options.onBeforeClose : null;
            this.onAfterClose = typeof options.onAfterClose === "function" ? options.onAfterClose : null;
            this.onAfterOpen = typeof options.onAfterOpen === "function" ? options.onAfterOpen : null;
            this.onRequestClose = typeof options.onRequestClose === "function" ? options.onRequestClose : null;
            this.lifecycle = null;
            this.workspace = null;
        }

        get hasWorkspace() { return Boolean(this.workspace); }

        createWorkspaceHeaderSlot() {
            const head = this.panelNode?.querySelector(".app-modal-head");
            if (!head || this.modal?.dataset.presentation !== "workspace") return null;
            const slot = document.createElement("div");
            slot.dataset.sharedWorkspaceHeader = "true";
            slot.className = "shared-workspace-header-slot";
            head.insertBefore(slot, this.workspaceActions || head.lastElementChild);
            return slot;
        }

        setWorkspaceActions(entries = [], onAction) {
            entries=window.NMPSharedMenu?.workspaceMenuActions?.(entries) || entries;
            this.workspaceActionEntries = entries;
            this.onWorkspaceAction = onAction;
            if (!this.workspaceActions) {
                const head = this.panelNode?.querySelector(".app-modal-head");
                if (!head) return;
                this.workspaceActions = document.createElement("nav");
                this.workspaceActions.className = "shared-workspace-actions";
                this.workspaceActions.setAttribute("aria-label", "Actions du module");
                head.insertBefore(this.workspaceActions, head.lastElementChild);
                this.workspaceActions.addEventListener("click", event => {
                    const button = event.target.closest("[data-workspace-action]");
                    if (button && !button.disabled) Promise.resolve(this.onWorkspaceAction?.(button.dataset.workspaceAction, button)).catch(reportActionError);
                });
            }
            const signature = JSON.stringify(entries);
            if (signature !== this.workspaceActionSignature) {
                this.workspaceActions.innerHTML = entries.map(entry => {
                    const factory = entry.iconOnly && entry.icon === "settings" ? createSettingsActionButtonMarkup
                        : entry.iconOnly ? createIconActionButtonMarkup : createActionButtonMarkup;
                    return factory({
                        className: entry.iconOnly ? "toolbar-btn shared-workspace-icon-action" : entry.primary ? "toolbar-btn primary-btn" : undefined,
                        icon: entry.icon, label: entry.iconOnly ? "" : entry.label,
                        ariaLabel: entry.label, title: entry.label,
                        data: {workspace_action:entry.id,compact_label:entry.iconOnly ? "" : entry.compactLabel || entry.label},
                        disabled: entry.disabled,
                    });
                }).join("");
                this.workspaceActionSignature = signature;
            }
            this.workspaceActions.hidden = this.modal.dataset.presentation !== "workspace" || !entries.length;
        }

        suspendWorkspace() {
            if (this.workspace || !this.bodyNode || this.modal?.hidden || !this.modal?.classList.contains("app-modal-inline")) return;
            const frame = document.createElement("section");
            frame.className = "app-modal-panel panel shared-workspace-context";
            frame.inert = true;
            const head = document.createElement("header"); head.className = "app-modal-head";
            const title = document.createElement("h2"); title.textContent = this.titleNode?.textContent || "";
            head.append(title);
            const headerSlots = Array.from(this.panelNode.querySelectorAll(".app-modal-head > [data-shared-workspace-header]"));
            head.append(...headerSlots);
            const body = document.createElement("div"); body.className = this.bodyNode.className;
            const scrollTop = this.bodyNode.scrollTop;
            const view = captureViewState(this.bodyNode);
            const focus = document.activeElement;
            body.append(...this.bodyNode.childNodes);
            frame.append(head, body);
            this.modal.insertBefore(frame, this.panelNode);
            body.scrollTop = scrollTop;
            this.workspace = { frame, body, headerSlots, title: title.textContent, scrollTop, focus, view, width: this.panelNode.style.width };
        }

        discardWorkspace() {
            if (!this.workspace) return;
            disposeTreeViews(this.workspace.body);
            this.workspace.frame.remove(); this.workspace = null;
        }

        open(title, bodyMarkup, options = {}) {
            const presentation = resolveSurfacePresentation(bodyMarkup, options);
            if (presentation === "sheet") this.suspendWorkspace();
            else this.discardWorkspace();
            this.panelNode?.querySelectorAll(".app-modal-head > [data-shared-workspace-header]").forEach(slot => slot.remove());
            if (this.modal) this.modal.dataset.presentation = presentation;
            if (this.workspaceActions) this.workspaceActions.hidden = presentation !== "workspace" || !this.workspaceActionEntries?.length;
            closeDialogChildren(this.panelNode);
            disposeTreeViews(this.bodyNode);
            if (this.titleNode) {
                this.titleNode.textContent = String(title || "");
            }
            if (this.bodyNode) {
                replaceSharedContent(this.bodyNode, bodyMarkup);
                this.bodyNode.scrollTop = 0;
            }
            if (this.panelNode) {
                this.panelNode.style.width = String(options.width || this.defaultWidth);
            }
            if (this.modal) {
                this.modal.hidden = false;
            }
            if (this.modal && this.panelNode) {
                const isModal = () => this.modal.dataset.presentation !== "workspace" || !this.modal.classList.contains("app-modal-inline");
                this.panelNode.setAttribute("aria-modal", String(isModal()));
                this.lifecycle ||= manageDialog({ root: this.modal, panel: this.panelNode,
                    uniqueTitle: false,
                    onDismiss: reason => this.onRequestClose ? this.onRequestClose(reason) : this.close(reason),
                    isModal,
                });
                this.lifecycle.sync();
                queueMicrotask(() => this.lifecycle?.focusFirst());
            }
            if (this.onAfterOpen) {
                this.onAfterOpen({ title, bodyMarkup, options });
            }
        }

        close(reason = "manual", { workspace = false } = {}) {
            if (!["saved", "session-ended"].includes(reason) && dialogHasBusyForms(this.panelNode)) return false;
            closeDialogChildren(this.panelNode);
            if (this.onBeforeClose) {
                this.onBeforeClose(reason);
            }
            if (this.workspace && !workspace) {
                const saved = this.workspace;
                disposeTreeViews(this.bodyNode);
                this.bodyNode.replaceChildren(...saved.body.childNodes);
                this.bodyNode.scrollTop = saved.scrollTop;
                if (this.titleNode) this.titleNode.textContent = saved.title;
                const head = this.panelNode.querySelector(".app-modal-head");
                for (const slot of saved.headerSlots) head.insertBefore(slot, this.workspaceActions || head.lastElementChild);
                this.panelNode.style.width = saved.width;
                this.modal.dataset.presentation = "workspace";
                if (this.workspaceActions) this.workspaceActions.hidden = !this.workspaceActionEntries?.length;
                this.panelNode.setAttribute("aria-modal", "false");
                saved.frame.remove(); this.workspace = null;
                this.lifecycle?.sync();
                if (saved.focus?.isConnected) saved.focus.focus({ preventScroll: true });
                restoreViewState(this.bodyNode, saved.view);
                if (this.onAfterClose) this.onAfterClose(reason);
                return true;
            }
            this.discardWorkspace();
            this.panelNode?.querySelectorAll(".app-modal-head > [data-shared-workspace-header]").forEach(slot => slot.remove());
            if (this.modal) {
                this.modal.hidden = true;
            }
            if (this.bodyNode) {
                disposeTreeViews(this.bodyNode);
                this.bodyNode.innerHTML = "";
            }
            this.lifecycle?.destroy(); this.lifecycle = null;
            if (this.onAfterClose) {
                this.onAfterClose(reason);
            }
            return true;
        }

        focusFirst() { this.lifecycle?.focusFirst(); }
        captureWorkspaceView() { return this.workspace?.view || captureViewState(this.bodyNode); }
        replaceContent(markup) { replaceSharedContent(this.bodyNode, markup); }
    }

    class SharedTopMenuController {
        constructor(options = {}) {
            this.state = options.state;
            this.panel = options.panel instanceof HTMLElement ? options.panel : null;
            this.buttons = Array.isArray(options.buttons) ? options.buttons : [];
            this.buildMarkup = typeof options.buildMarkup === "function" ? options.buildMarkup : (() => "");
            this.onBeforeOpen = typeof options.onBeforeOpen === "function" ? options.onBeforeOpen : null;
            this.onAfterOpen = typeof options.onAfterOpen === "function" ? options.onAfterOpen : null;
            this.onEscape = event => {
                if (event.key !== "Escape" || this.panel?.hidden || document.activeElement?.closest('[aria-modal="true"]')) return;
                event.preventDefault(); event.stopImmediatePropagation();
                const trigger = this.active?.button; this.close();
                if (trigger?.isConnected && !trigger.closest("[inert]")) trigger.focus();
            };
        }

        close() {
            closeTopMenu(this.state, this.panel, this.buttons);
            this.active = null;
            document.removeEventListener("keydown", this.onEscape, true);
        }

        contains(target) { return this.panel?.contains(target) || this.active?.button?.contains(target); }

        open(button, menuKey, overrides = {}) {
            const activeButtons = Array.isArray(overrides.buttons) ? overrides.buttons : this.buttons;
            this.active = { button, menuKey, buildMarkup: overrides.buildMarkup || this.buildMarkup };
            const opened = openTopMenu({
                state: this.state,
                panel: this.panel,
                buttons: activeButtons,
                button,
                menuKey,
                buildMarkup: typeof overrides.buildMarkup === "function" ? overrides.buildMarkup : this.buildMarkup,
                onBeforeOpen: typeof overrides.onBeforeOpen === "function" ? overrides.onBeforeOpen : this.onBeforeOpen,
                onAfterOpen: typeof overrides.onAfterOpen === "function" ? overrides.onAfterOpen : this.onAfterOpen,
            });
            if (opened) document.addEventListener("keydown", this.onEscape, true);
            else document.removeEventListener("keydown", this.onEscape, true);
            return opened;
        }

        destroy() { this.close(); }

        refresh({ menuKey = this.state?.openTopMenu } = {}) {
            if (!this.active || this.panel.hidden || this.state?.openTopMenu !== menuKey || this.active.menuKey !== menuKey) return false;
            const { button, buildMarkup } = this.active;
            const scrollTop = this.panel.scrollTop;
            const label = summary => summary.firstElementChild?.textContent || "";
            const expanded = new Set(Array.from(this.panel.querySelectorAll('.context-menu-summary[aria-expanded="true"]'), label));
            const focused = this.panel.contains(document.activeElement) ? document.activeElement : null;
            const action = focused?.dataset.action;
            const summaryLabel = focused?.matches(".context-menu-summary") ? label(focused) : null;
            this.panel.innerHTML = String(buildMarkup(menuKey) || "");
            positionAnchoredPanel(this.panel, button);
            for (const summary of this.panel.querySelectorAll(".context-menu-summary")) {
                if (expanded.has(label(summary))) summary.setAttribute("aria-expanded", "true");
            }
            positionAnchoredPanel(this.panel, button);
            this.panel.scrollTop = scrollTop;
            if (focused) {
                const replacement = Array.from(this.panel.querySelectorAll("button")).find(node =>
                    action ? node.dataset.action === action : summaryLabel !== null && node.matches(".context-menu-summary") && label(node) === summaryLabel);
                (replacement && !replacement.disabled ? replacement : button).focus();
            }
            return true;
        }
    }

    function createPageShell(options = {}) {
        const root = options.root;
        if (!(root instanceof HTMLElement) || !window.NMPSharedMenu?.createNavigationController) return null;
        const existing = root.__sharedPageShell;
        if (existing) return existing;
        const create = (tag, className, text) => {
            const node = document.createElement(tag); node.className = className;
            if (text) node.textContent = text;
            return node;
        };
        const frame = create("div", "shared-page-shell");
        const sidebar = create("aside", "shared-page-sidebar");
        const content = create("div", "shared-page-content");
        const header = create("header", "shared-page-header");
        const crumbs = create("nav", "shared-page-breadcrumbs"); crumbs.setAttribute("aria-label", "Fil d’Ariane");
        const home = create("a", "", "Accueil"); home.href = window.NMPSharedMenu.navigationHref(options.homeHref) || "/portal";
        const current = create("span", ""); current.setAttribute("aria-current", "page");
        crumbs.append(home, create("span", "", "/"), current);
        const title = create("h1", "shared-page-title", options.title || "Services IT");
        const heading = create("div", "shared-page-heading"); heading.append(crumbs, title);
        const mobileButton = create("button", "shared-page-menu-toggle", "☰ Menu"); mobileButton.type = "button";
        const closeButton = create("button", "shared-page-menu-close", "Fermer le menu"); closeButton.type = "button";
        const brand = create("div", "shared-page-brand");
        const image = create("img", ""); image.src = "/web/assets/itops-logo.png"; image.alt = "ITops";
        const brandText = create("div", ""); brandText.append(create("strong", "", "ITops"), create("span", "", "Services IT"));
        brand.append(image, brandText);
        const nav = create("nav", "shared-page-navigation"); nav.setAttribute("aria-label", "Modules");
        const menus = create("div", "shared-page-menus");
        const footer = create("div", "shared-page-profile");
        const quick = create("nav", "shared-page-quick-navigation"); quick.setAttribute("aria-label", "Accès rapides aux modules");
        const quickEntries = create("div", "shared-page-quick-entries");
        const more = create("button", "shared-page-more", "☰ Plus"); more.type = "button";
        const backdrop = create("button", "shared-page-backdrop"); backdrop.type = "button"; backdrop.setAttribute("aria-label", "Fermer la navigation"); backdrop.tabIndex = -1;
        const id = `shared-navigation-${++createPageShell.nextId}`; sidebar.id = id;
        for (const trigger of [mobileButton, more]) { trigger.setAttribute("aria-controls", id); trigger.setAttribute("aria-expanded", "false"); }
        sidebar.setAttribute("aria-label", "Navigation ITops");
        sidebar.append(brand, closeButton, nav, menus, footer); quick.append(quickEntries, more);
        header.append(mobileButton, heading);
        const moves = [];
        function move(node, destination) {
            if (!(node instanceof HTMLElement)) return;
            const marker = document.createComment("shared-page-slot"); node.before(marker); moves.push({ node, marker }); destination.append(node);
        }
        const original = document.createComment("shared-page-root"); root.before(original);
        original.after(frame); frame.append(sidebar, content, backdrop, quick); content.append(header);
        move(options.menuBar, menus); move(options.profileButton, footer); move(options.headerNode, header);
        for (const node of options.overlayNodes || []) move(node, sidebar);
        content.append(root); frame.hidden = root.hidden;
        const media = window.matchMedia("(max-width: 960px)");
        let opened = false, previousFocus = null, destroyed = false, lastFocused = null;
        function drawer(open, restore = true) {
            opened = Boolean(open && media.matches && !frame.hidden);
            frame.classList.toggle("is-navigation-open", opened);
            sidebar.inert = media.matches && !opened;
            content.inert = opened;
            if (opened) { sidebar.setAttribute("role", "dialog"); sidebar.setAttribute("aria-modal", "true"); }
            else { sidebar.removeAttribute("role"); sidebar.removeAttribute("aria-modal"); }
            for (const trigger of [mobileButton, more]) trigger.setAttribute("aria-expanded", String(opened));
            if (opened) { previousFocus = document.activeElement; closeButton.focus(); }
            else if (restore && previousFocus?.isConnected && media.matches) { previousFocus.focus(); previousFocus = null; }
        }
        const open = (event) => { event?.currentTarget?.focus(); drawer(true); };
        const close = () => { options.onLayoutChange?.(); drawer(false); };
        const resize = () => {
            // A breakpoint can hide the focused trigger before matchMedia fires.
            const focus = document.activeElement === document.body ? lastFocused : document.activeElement;
            options.onLayoutChange?.(); drawer(false, false);
            if (media.matches && sidebar.contains(focus)) mobileButton.focus();
            else if (!media.matches && (focus === mobileButton || focus === more || quick.contains(focus))) {
                sidebar.querySelector('[aria-current="page"], [data-navigation-id]')?.focus();
            }
        };
        const rememberFocus = (event) => {
            if (frame.contains(event.target)) lastFocused = event.target;
            else if (event.target !== document.body) lastFocused = null;
        };
        function keydown(event) {
            if (!opened) return;
            if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); close(); return; }
            if (event.key !== "Tab") return;
            const focusable = Array.from(sidebar.querySelectorAll('a[href],button:not(:disabled),input,select,[tabindex="0"]')).filter(node => node.getClientRects().length && node.getAttribute("aria-disabled") !== "true");
            const first = focusable[0], last = focusable[focusable.length - 1];
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        }
        function menuAction(event) {
            const action = event.target instanceof Element ? event.target.closest(".context-menu [data-action]") : null;
            // Release the workspace before an existing menu action opens a dialog.
            if (opened && action && !action.disabled) drawer(false, false);
        }
        const navigation = window.NMPSharedMenu.createNavigationController({
            ...options.navigation, host: nav, quickHost: quickEntries,
            onBeforeNavigate: (entry) => { drawer(false); return options.navigation?.onBeforeNavigate?.(entry); },
            onSelected: (entry) => { drawer(false); options.navigation?.onSelected?.(entry); },
        });
        const homeClick = (event) => {
            if (!options.homeId || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault(); navigation.navigate(options.homeId).catch(error => options.navigation?.onError?.(error));
        };
        home.addEventListener("click", homeClick);
        for (const button of [mobileButton, more]) button.addEventListener("click", open);
        for (const button of [closeButton, backdrop]) button.addEventListener("click", close);
        media.addEventListener("change", resize); document.addEventListener("keydown", keydown, true); sidebar.addEventListener("click", menuAction, true);
        document.addEventListener("focusin", rememberFocus);
        drawer(false, false);
        const api = {
            navigation,
            update({ entries, activeId, title: pageTitle, breadcrumb } = {}) {
                if (destroyed) return;
                if (entries) navigation.update(entries, activeId);
                else if (activeId !== undefined) navigation.setActive(activeId);
                if (pageTitle !== undefined) title.textContent = pageTitle;
                current.textContent = breadcrumb || pageTitle || title.textContent;
            },
            setVisible(visible) { frame.hidden = !visible; if (!visible) drawer(false, false); },
            closeNavigation: close,
            destroy() {
                if (destroyed) return; destroyed = true;
                drawer(false, false); navigation.destroy();
                media.removeEventListener("change", resize); document.removeEventListener("keydown", keydown, true); home.removeEventListener("click", homeClick);
                sidebar.removeEventListener("click", menuAction, true);
                document.removeEventListener("focusin", rememberFocus);
                for (const button of [mobileButton, more]) button.removeEventListener("click", open);
                for (const button of [closeButton, backdrop]) button.removeEventListener("click", close);
                moves.reverse().forEach(({node, marker}) => marker.replaceWith(node));
                original.replaceWith(root); frame.remove(); delete root.__sharedPageShell;
            },
        };
        root.__sharedPageShell = api;
        return api;
    }
    createPageShell.nextId = 0;

    function createModalController(options = {}) {
        return new SharedModalController(options);
    }

    // Render only confirmed work. A missing total represents indeterminate progress.
    function showOperationProgress(host, {label, steps = [], completed = 0, total, error = "", note = "", done = false}) {
        const max = steps.length || total;
        const count = Math.max(0, Math.min(Number(completed) || 0, max || 0));
        const markup = steps.length ? '<ol class="shared-operation-steps">' + steps.map((text, index) => {
            const status = index < count ? "done" : index > count ? "waiting" : error ? "failed" : done ? "waiting" : "active";
            const caption = {done:"Validé", waiting:"En attente", failed:"Échec", active:"En cours"}[status];
            return '<li data-step="'+status+'"><span role="img" aria-label="'+caption+'">'+
                ({done:"✓",waiting:"",failed:"×",active:"…"}[status])+'</span>'+defaultEscape(text)+'</li>';
        }).join("")+'</ol>' : error ? "" : '<progress aria-label="'+defaultEscape(label)+'" '+
            (Number.isFinite(max)&&max>0?'value="'+count+'" max="'+max+'"':"")+'></progress>';
        replaceSharedContent(host, '<div class="shared-operation" aria-live="polite"><strong>'+defaultEscape(label)+
            (max?' · '+count+' / '+Number(max):"")+'</strong>'+markup+
            (error?'<p role="alert">'+defaultEscape(error)+'</p>':"")+
            (note?'<p>'+defaultEscape(note)+'</p>':"")+'</div>');
    }

    function createProgressModal(options = {}) {
        const modal = createChildModal({...options, presentation:"dialog",
            bodyMarkup:(options.bodyMarkup || "") + '<div data-operation-log></div>'});
        const log = modal.body.querySelector("[data-operation-log]");
        const closeButton = modal.panel.querySelector('[data-action="modal:close"]');
        return Object.freeze({...modal,
            setBusy(busy){
                log.dataset.sharedFormBusy = String(busy);
                closeButton.disabled = busy;
                log.querySelectorAll("button").forEach(button=>{button.disabled=busy;});
            },
            track(label){
                const block = document.createElement("div");
                log.append(block);
                const update = (data, actions=[]) => {
                    showOperationProgress(block, {label, ...data});
                    if(!actions.length)return;
                    const controls = document.createElement("div");
                    replaceSharedContent(controls, createModalActionsMarkup({buttons:actions.map(({name,label})=>({
                        name,label,type:"button",disabled:log.dataset.sharedFormBusy==="true"
                    }))}));
                    controls.querySelectorAll("button").forEach((button,index)=>{
                        button.onclick=actions[index].run;
                    });
                    block.append(controls);
                };
                update({});
                return update;
            }
        });
    }

    function createChildModal(options = {}) {
        const root = document.createElement("div");
        const backdrop = document.createElement("div");
        const panel = document.createElement("section");
        const head = document.createElement("header");
        const title = document.createElement("h2");
        const closeButton = document.createElement("button");
        const body = document.createElement("div");
        const requestedWidth = String(options.width || "min(980px, calc(100vw - 40px))");
        let closed = false;

        root.className = "app-modal app-modal-child";
        root.dataset.presentation = options.presentation === "dialog" ? "dialog" : "sheet";
        root.dataset.sharedChildModal = "true";
        root.hidden = false;
        backdrop.className = "app-modal-backdrop";
        panel.className = "app-modal-panel panel";
        panel.setAttribute("role", "dialog");
        panel.setAttribute("aria-modal", "true");
        panel.setAttribute("tabindex", "-1");
        panel.style.width = requestedWidth;
        if (options.sheetWidth) panel.style.setProperty("--sheet-width", options.sheetWidth);
        head.className = "app-modal-head";
        title.textContent = String(options.title || "");
        closeButton.className = "toolbar-btn";
        closeButton.type = "button";
        closeButton.dataset.action = "modal:close";
        closeButton.textContent = String(options.closeLabel || "Fermer");
        body.className = "app-modal-body";
        body.innerHTML = String(options.bodyMarkup || "");
        enhanceFormControls(body);
        const titleId = `shared-child-modal-title-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        title.id = titleId;
        panel.setAttribute("aria-labelledby", titleId);

        head.append(title, closeButton);
        panel.append(head, body);
        root.append(backdrop, panel);

        let lifecycle, workspace, previousScroll;
        const leaveWorkspace = () => {
            if (!workspace) return;
            workspace.closest(".shared-page-shell")?.removeEventListener("click", navigate, true);
            workspace = null;
            window.scrollTo({top:previousScroll,behavior:"instant"});
        };
        const navigate = event => {
            if (event.target.closest(".shared-page-sidebar a, .shared-page-navigation [data-navigation-id], .shared-page-breadcrumbs a, .shared-page-quick-entries [data-navigation-id], .shared-page-sidebar .context-menu [data-action]")) close("navigation");
        };
        const close = (reason = "manual") => {
            if (closed) return false;
            if (!["saved", "parent-closed"].includes(reason) && dialogHasBusyForms(panel)) return false;
            closed = true;
            disposeTreeViews(body);
            root.remove();
            leaveWorkspace();
            lifecycle?.destroy();
            if (typeof options.onClose === "function") options.onClose(reason);
            return true;
        };
        const focusFirst = () => lifecycle?.focusFirst();
        closeButton.addEventListener("click", () => close("close-button"));
        backdrop.addEventListener("click", () => close("backdrop"));
        root.addEventListener("click", (event) => {
            const target = event.target instanceof Element ? event.target.closest('[data-action="modal:close"]') : null;
            if (target && target !== closeButton) close("action");
        });
        document.body.appendChild(root);
        lifecycle = manageDialog({ root, panel, onDismiss: close, isModal:()=>!workspace });
        const setExpanded = expanded => {
            if (options.presentation === "dialog") return;
            const content = expanded && options.expandInContent && document.querySelector(".shared-page-shell:not([hidden]) > .shared-page-content");
            if (content && !workspace) {
                previousScroll = window.scrollY;
                workspace = content;
                root.dataset.presentation = "workspace";
                root.classList.add("app-modal-inline","workspace");
                content.append(root);
                content.closest(".shared-page-shell").addEventListener("click", navigate, true);
                window.scrollTo({top:0,behavior:"instant"});
            } else if (!expanded && workspace) {
                document.body.append(root);
                root.classList.remove("app-modal-inline","workspace");
                root.dataset.presentation = "sheet";
                leaveWorkspace();
            }
            panel.setAttribute("aria-modal",String(!workspace));
            lifecycle.sync();
            if (expanded || options.sheetWidth) panel.style.setProperty("--sheet-width", expanded ? "100%" : options.sheetWidth);
            else panel.style.removeProperty("--sheet-width");
            body.scrollTop = 0;
        };
        return Object.freeze({ root, panel, body, close, focusFirst, setExpanded });
    }

    function createTopMenuController(options = {}) {
        return new SharedTopMenuController(options);
    }

    const COLOR_PRESETS = Object.freeze([
        ["#ef4444", "Rouge"], ["#f97316", "Orange"], ["#f59e0b", "Ambre"], ["#eab308", "Jaune"],
        ["#84cc16", "Citron vert"], ["#22c55e", "Vert"], ["#10b981", "Emeraude"], ["#14b8a6", "Turquoise"],
        ["#06b6d4", "Cyan"], ["#0ea5e9", "Bleu ciel"], ["#2563eb", "Bleu"], ["#4f46e5", "Indigo"],
        ["#7c3aed", "Violet"], ["#a855f7", "Pourpre"], ["#d946ef", "Magenta"], ["#ec4899", "Rose"],
        ["#92400e", "Brun"], ["#64748b", "Gris"], ["#000000", "Noir"], ["#ffffff", "Blanc"],
    ].map(Object.freeze));

    function syncColorPresets(input) {
        const picker = input.closest?.("[data-shared-color-picker]");
        const preview = picker?.querySelector("[data-color-preview]");
        if (preview) {
            preview.style.setProperty("--swatch-color", input.value);
            preview.setAttribute("aria-label", `Choisir une couleur (${input.value})`);
        }
        for (const button of picker?.querySelectorAll("[data-color-preset]") || []) {
            button.setAttribute("aria-pressed", String(button.dataset.colorPreset === input.value.toLowerCase()));
        }
    }

    document.addEventListener("click", (event) => {
        const button = event.target?.closest?.("[data-color-preset]");
        if (!button || button.disabled) return;
        const picker = button.closest("[data-shared-color-picker]");
        const input = picker?.querySelector('input[type="color"]');
        if (!input || input.disabled || input.readOnly) return;
        button.closest("[popover]")?.hidePopover();
        picker.querySelector("[data-color-preview]")?.focus();
        if (button.dataset.colorPreset) {
            input.value = button.dataset.colorPreset;
            syncColorPresets(input);
            input.dispatchEvent(new Event("input", {bubbles:true}));
            input.dispatchEvent(new Event("change", {bubbles:true}));
        }
    });
    document.addEventListener("toggle", (event) => {
        const panel = event.target;
        if (event.newState !== "open" || !panel?.matches?.("[data-color-palette]")) return;
        positionAnchoredPanel(panel, panel.closest("[data-shared-color-picker]").querySelector("[data-color-preview]"));
    }, true);
    for (const eventName of ["input", "change"]) document.addEventListener(eventName, (event) => {
        if (event.target?.matches?.('[data-shared-color-picker] input[type="color"]')) syncColorPresets(event.target);
    });

    let fieldSequence = 0;
    function setFieldSuggestions(input, values) {
        const list = input.ownerDocument.getElementById(input.getAttribute("aria-controls"));
        if (!list) return;
        const prefix = input.value.trim().toLowerCase();
        const matches = prefix ? values.filter(value => value.toLowerCase().startsWith(prefix)) : [];
        list.hidden = !prefix || matches.some(value => value.toLowerCase() === prefix);
        if (list.hidden) {
            list.replaceChildren();
            return;
        }
        list.innerHTML = matches.map(value => createActionButtonMarkup({
            type: "button", className: "toolbar-btn shared-field-suggestion", label: value, value,
        })).join("") || '<span class="shared-field-help">Aucune correspondance</span>';
        list.onclick = event => {
            const button = event.target.closest("button");
            if (!button || input.disabled || input.readOnly) return;
            input.value = button.value;
            list.hidden = true;
            input.focus();
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.dispatchEvent(new Event("change", { bubbles: true }));
        };
        input.onkeydown = list.onkeydown = event => {
            if (list.hidden) return;
            if (event.key === "Escape") {
                list.hidden = true;
                input.focus();
            } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                const buttons = Array.from(list.querySelectorAll("button"));
                if (!buttons.length) return;
                const index = buttons.indexOf(event.target);
                const next = index + (event.key === "ArrowDown" ? 1 : -1);
                (next < 0 ? input : buttons[Math.min(next, buttons.length - 1)]).focus();
            } else {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
        };
    }

    function createFieldMarkup(spec = {}) {
        const { key, label, value = "", wide = false, multiline = false, options, data = {}, help = "", error = "", required = false, readOnly = false, disabled = false } = spec;
        const escape = typeof spec.escapeHtml === "function" ? spec.escapeHtml : defaultEscape;
        const attr = defaultEscape;
        const id = String(spec.id || `shared-field-${++fieldSequence}`);
        const choices = Array.isArray(options) ? options : [];
        const requestedType = String(spec.inputType || "text");
        const kind = multiline || requestedType === "textarea" ? "textarea"
            : requestedType === "choice" || requestedType === "select" || choices.length ? "select" : requestedType;
        const type = ["text", "password", "url", "email", "number", "date", "datetime-local", "time", "search", "tel", "checkbox", "file", "hidden", "color"].includes(kind) ? kind : "text";
        const checked = spec.checked ?? [true, "true", 1, "1", "yes", "oui", "on"].includes(value);
        const describedBy = [help ? `${id}-help` : "", `${id}-error`].filter(Boolean).join(" ");
        const extra = Object.entries(data || {}).filter(([name]) => /^[a-z][a-z0-9_-]*$/i.test(name))
            .map(([name, content]) => ` data-${name.replaceAll("_", "-")}="${attr(content)}"`).join("");
        const constraints = ["min", "max", "step", "minlength", "maxlength", "pattern", "autocomplete", "placeholder", "inputmode", "accept"]
            .filter(name => spec[name] !== undefined).map(name => ` ${name}="${attr(spec[name])}"`).join("");
        const listId = spec.suggestions && ["email", "text", "search"].includes(kind) ? attr(id + "-suggestions") : "";
        const treeCell = spec.treeCell === true && ["select", "text", "date", "url", "number"].includes(kind);
        const attrs = treeCell
            ? `class="no-code-inline-edit-control" aria-label="${attr(label)}"${required ? " required" : ""}${extra}${constraints}`
            : `id="${attr(id)}" name="${attr(key)}"${listId ? ` aria-controls="${listId}"` : ""} aria-describedby="${attr(describedBy)}"${error ? ' aria-invalid="true"' : ""}${required ? " required" : ""}${extra}${constraints}`;
        const readonlyControl = readOnly && ["select", "checkbox", "color"].includes(kind);
        const disabledAttr = disabled || readonlyControl ? " disabled" : "";
        const mirror = readonlyControl && !disabled ? `<input type="hidden" name="${attr(key)}" value="${attr(kind === "checkbox" ? Boolean(checked) : value)}">` : "";
        const caption = `<span class="shared-field-label">${escape(label)}${required ? '<span aria-hidden="true"> *</span>' : ""}</span>`;
        const messages = `${help ? `<span class="shared-field-help" id="${attr(id)}-help">${escape(help)}</span>` : ""}<span class="shared-field-error" id="${attr(id)}-error" data-field-error role="alert"${error ? "" : " hidden"}>${escape(error)}</span>`;
        if (kind === "checkbox") {
            const fallback = !disabled && !readOnly && spec.uncheckedValue !== null ? `<input type="hidden" name="${attr(key)}" value="${attr(spec.uncheckedValue ?? "false")}">` : "";
            return `<div class="field${wide ? " wide" : ""}" data-shared-field="${attr(key)}"><label class="check-field" for="${attr(id)}">${mirror}${fallback}<input type="checkbox" ${attrs} value="${attr(spec.checkedValue ?? "true")}"${checked ? " checked" : ""}${disabledAttr}>${caption}</label>${messages}</div>`;
        }
        const input = kind === "select"
            ? `<select ${attrs}${disabledAttr}>${choices.map(option => {
                const item = option && typeof option === "object" ? option : { value: option, label: option };
                return `<option value="${attr(item.value)}"${String(item.value ?? "") === String(value ?? "") ? " selected" : ""}${item.disabled ? " disabled" : ""}>${escape(item.label ?? item.value)}</option>`;
            }).join("")}</select>`
            : kind === "textarea" ? `<textarea ${attrs}${disabledAttr}${readOnly ? " readonly" : ""}>${escape(value)}</textarea>`
            : `<input ${kind === "color" ? 'class="shared-color-native" ' : ""}type="${attr(type)}" ${attrs}${type === "file" ? "" : ` value="${attr(value)}"`}${disabledAttr}${readOnly ? " readonly" : ""}>`;
        if (treeCell) return input;
        if (kind === "color") {
            const color = window.NMPSharedIcons.color(value, "#64748b");
            const palette = COLOR_PRESETS.map(([color, name]) => createActionButtonMarkup({
                className:"shared-color-swatch", title:`${name} (${color})`, ariaLabel:`${name} (${color})`,
                disabled:disabled || readOnly, data:{color_preset:color},
                attrs:{style:`--swatch-color:${color}`, "aria-pressed":String(String(value).toLowerCase() === color)},
            })).join("");
            const preview = createActionButtonMarkup({id:`${id}-preview`, className:"shared-color-preview", ariaLabel:`Choisir une couleur (${color})`,
                disabled:disabled || readOnly, data:{color_preview:true},
                attrs:{style:`--swatch-color:${color}`,popovertarget:`${id}-palette`,"aria-describedby":describedBy}});
            const custom = `<label class="shared-color-custom" for="${attr(id)}">Couleur personnalisée…${input}</label>`;
            return `<div class="field${wide ? " wide" : ""}" data-shared-field="${attr(key)}" data-shared-color-picker><label for="${attr(id)}-preview">${caption}</label>${mirror}${preview}<div id="${attr(id)}-palette" class="shared-color-palette" data-color-palette popover="auto"><div class="shared-color-presets" role="group" aria-label="Couleurs pr&#233;d&#233;finies">${palette}</div>${custom}</div>${messages}</div>`;
        }
        if (listId) {
            return `<div class="field${wide ? " wide" : ""}" data-shared-field="${attr(key)}"><label for="${attr(id)}">${caption}</label>${input}<div id="${listId}" class="shared-field-suggestions" role="group" aria-label="Suggestions" hidden></div>${messages}</div>`;
        }
        return `<label class="field${wide ? " wide" : ""}" data-shared-field="${attr(key)}" for="${attr(id)}">${caption}${mirror}${input}${messages}</label>`;
    }

    function createFormSectionMarkup({ title = "", description = "", fields = [], compact = false, columns = 0 } = {}) {
        const gridClass = [1, 2, 3].includes(columns) ? ` shared-form-grid-${columns}` : "";
        return `<fieldset class="shared-form-section${compact ? " is-compact" : ""}"><legend>${defaultEscape(title)}</legend>${description ? `<p class="muted">${defaultEscape(description)}</p>` : ""}<div class="modal-grid${gridClass}">${fields.join("")}</div></fieldset>`;
    }

    function createConditionalFieldsMarkup({ name, value = true, active = false, fields = [], inline = false } = {}) {
        const condition = defaultEscape(JSON.stringify({ name, value }));
        return `<fieldset class="shared-conditional-fields modal-grid${inline ? " is-inline" : ""}" data-shared-condition="${condition}"${active ? "" : " hidden disabled"}>${fields.join("")}</fieldset>`;
    }

    function refreshConditionalFields(root) {
        const groups = Array.from(root?.querySelectorAll?.("[data-shared-condition]") || []);
        if (root?.matches?.("[data-shared-condition]")) groups.unshift(root);
        const controlsByScope = new Map();
        for (const group of groups) {
            let matches = false;
            try {
                const { name, value } = JSON.parse(group.dataset.sharedCondition);
                if (typeof name !== "string" || !name.trim()) throw new Error("Missing condition parent");
                const scope = group.closest("form") || root;
                if (!controlsByScope.has(scope)) {
                    const byName = new Map();
                    for (const control of scope.querySelectorAll("input,select,textarea")) {
                        if (control.type === "hidden") continue;
                        for (const key of new Set([control.name, control.id])) {
                            if (!key) continue;
                            if (!byName.has(key)) byName.set(key, []);
                            byName.get(key).push(control);
                        }
                    }
                    controlsByScope.set(scope, byName);
                }
                const parents = controlsByScope.get(scope).get(name) || [];
                matches = parents.some(control => {
                    if (control.type === "checkbox") return control.checked === value;
                    if (control.type === "radio" && !control.checked) return false;
                    return String(control.value) === String(value);
                });
            } catch { /* Missing or malformed parents leave dependent fields hidden. */ }
            group.hidden = !matches;
            // Fieldsets suspend native validation and submission, including nested
            // groups, without changing values, constraints or individual permissions.
            group.disabled = !matches;
        }
    }

    function refreshConditionsFromEvent(event) {
        const root = event.target?.closest?.("form,[data-shared-form-controls]") || document;
        if (event.type === "change" && event.target?.matches?.("[data-list-color-field]")) switchListColorField(event.target);
        refreshConditionalFields(root);
    }
    document.addEventListener("change", refreshConditionsFromEvent);
    document.addEventListener("input", refreshConditionsFromEvent);
    document.addEventListener("reset", event => queueMicrotask(() => refreshConditionsFromEvent(event)));

    function listColorPaletteMarkup(prefix, field, colors = {}) {
        const options = [...(field?.options || [])];
        for (const value of Object.keys(colors)) if (!options.some(option => option.value === value)) {
            options.push({value, label:`${value} (ancienne valeur)`});
        }
        return options.length ? options.map((option, index) => {
            const name = `${prefix}_value_${index}`;
            const active = /^#[0-9a-f]{6}$/i.test(colors[option.value] || "");
            return `<div class="shared-list-color-rule" data-list-color-value="${defaultEscape(option.value)}">${createFieldMarkup({
                key:`${name}_enabled`,label:option.label,inputType:"checkbox",checked:active,uncheckedValue:null,data:{list_color_use:true},
            })}${createConditionalFieldsMarkup({name:`${name}_enabled`,active,fields:[createFieldMarkup({
                key:`${name}_color`,label:`Couleur — ${option.label}`,inputType:"color",value:active ? colors[option.value] : "#2563eb",
            })]})}</div>`;
        }).join("") : '<p class="muted wide">Choisissez un champ liste contenant des valeurs.</p>';
    }

    function createListColorEditorMarkup({prefix, fields = [], config = {}, fixedFieldKey = ""} = {}) {
        const choices = fields.filter(field => field.field_kind === "list" && !/password|login|secret|token|api_key|mot_de_passe|mdp/i.test(field.field_key || ""))
            .map(field => ({field_key:field.field_key,label:field.label || field.field_key,options:listValueOptions(field)}));
        const selected = choices.find(field=>field.field_key === config.field_key);
        const options = [{value:"",label:"Choisir un champ liste"},...choices.map(field=>({value:field.field_key,label:field.label}))];
        if (config.field_key && !selected) options.push({value:config.field_key,label:"Champ indisponible — choisissez un autre champ"});
        return `<div class="shared-list-color-editor" data-list-color-editor="${defaultEscape(prefix)}" data-list-color-fields="${defaultEscape(JSON.stringify(choices))}" data-list-color-active="${defaultEscape(config.field_key || "")}">${createFormSectionMarkup({
            title:"Couleur des lignes",description:fixedFieldKey ? "Cochez les valeurs à colorer. La couleur est appliquée en fond léger ; survol et sélection restent prioritaires." : "Choisissez un champ liste, puis cochez les valeurs à colorer. La couleur est appliquée en fond léger ; survol et sélection restent prioritaires.",fields:[
                createFieldMarkup({key:`${prefix}_enabled`,label:"Activer la mise en forme conditionnelle",inputType:"checkbox",checked:config.enabled === true,uncheckedValue:null,wide:true}),
                createConditionalFieldsMarkup({name:`${prefix}_enabled`,active:config.enabled === true,fields:[
                    fixedFieldKey ? `<input type="hidden" data-list-color-field value="${defaultEscape(fixedFieldKey)}">` : createFieldMarkup({key:`${prefix}_field`,label:"Champ liste de référence",inputType:"select",value:config.field_key || "",options,data:{list_color_field:true},wide:true}),
                    `<div class="shared-list-color-palette" data-list-color-palette>${listColorPaletteMarkup(prefix,selected,config.colors || {})}</div>`,
                ]}),
            ],
        })}</div>`;
    }

    function readListColorPalette(editor) {
        const colors = {};
        for (const row of editor.querySelectorAll("[data-list-color-value]")) {
            if (row.querySelector("[data-list-color-use]")?.checked) {
                const color = row.querySelector('input[type="color"]')?.value;
                if (/^#[0-9a-f]{6}$/i.test(color || "")) Object.defineProperty(colors,row.dataset.listColorValue,{value:color.toLowerCase(),enumerable:true});
            }
        }
        return colors;
    }

    const listColorDrafts = new WeakMap();
    function switchListColorField(select) {
        const editor = select.closest("[data-list-color-editor]");
        if (!editor) return;
        const drafts = listColorDrafts.get(editor) || new Map();
        drafts.set(editor.dataset.listColorActive,readListColorPalette(editor));
        listColorDrafts.set(editor,drafts);
        const fields = JSON.parse(editor.dataset.listColorFields);
        replaceSharedContent(editor.querySelector("[data-list-color-palette]"),listColorPaletteMarkup(editor.dataset.listColorEditor,
            fields.find(field=>field.field_key === select.value),drafts.get(select.value) || {}));
        editor.dataset.listColorActive = select.value;
    }

    function readListColorEditor(root, prefix) {
        const editor = Array.from(root.querySelectorAll("[data-list-color-editor]")).find(node=>node.dataset.listColorEditor === prefix);
        if (!editor) return undefined;
        const enabled = Array.from(editor.querySelectorAll('input[type="checkbox"]')).find(node=>node.name === `${prefix}_enabled`);
        return {enabled:enabled?.checked === true,field_key:editor.querySelector("[data-list-color-field]")?.value || "",colors:readListColorPalette(editor)};
    }

    function createIconPickerMarkup(options = {}) {
        const icons = window.NMPSharedIcons;
        const value = icons.normalize(options.value);
        const selected = icons.canonical(value);
        const color = icons.color(options.color,"#64748b");
        const definitions = [{code:"",label:"Automatique"},...icons.list()];
        return `<section class="shared-icon-picker no-code-service-icon-section" data-shared-icon-picker style="--service-icon-color:${color}">
            <div class="type-schema-fields-head"><div><h3>${defaultEscape(options.title || "Icône et couleur")}</h3><p class="muted">${defaultEscape(options.description || "Une identité commune aux menus, aux tuiles et aux fiches.")}</p></div>
                ${createFieldMarkup({key:options.colorName || "icon_color",label:"Couleur du module",inputType:"color",value:color})}
                <div class="service-icon-preview">${icons.mark({icon:selected || "grid",color})}</div>
            </div>
            <input name="${defaultEscape(options.name || "icon")}" type="hidden" value="${defaultEscape(value)}">
            <div class="service-icon-gallery" role="group" aria-label="Choisir une icône">${definitions.map(item => createActionButtonMarkup({
                label:item.label,iconHtml:icons.mark({icon:item.code || "grid",color}),
                className:`service-icon-choice${item.code === selected ? " is-selected" : ""}`,type:"button",action:options.action,
                data:{[options.dataKey || "icon"]:item.code},attrs:{"aria-pressed":String(item.code === selected)},title:item.label,
            })).join("")}</div></section>`;
    }

    function updateIconPickerColor(root, value) {
        if (!(root instanceof HTMLElement)) return;
        const color = window.NMPSharedIcons.color(value,"#64748b");
        root.style.setProperty("--service-icon-color",color);
        for (const mark of root.querySelectorAll(".shared-module-mark")) {
            mark.style.setProperty("--module-color",color);
            mark.style.setProperty("--module-ink",window.NMPSharedIcons.foreground(color));
        }
    }

    function enhanceFormControls(root) {
        // Adapt existing declarative/native forms before their domain bindings.
        // Keep the original control node, values and attributes (including autofill).
        for (const label of Array.from(root?.querySelectorAll?.("label.field:not([data-shared-field])") || [])) {
            const controls = label.querySelectorAll('input:not([type="hidden"]),select,textarea');
            const control = controls[0];
            const caption = Array.from(label.children).find(node => node.tagName === "SPAN");
            if (controls.length !== 1 || control.parentElement !== label || !caption) continue;
            const spec = { key: control.name || control.id, id: control.id || undefined,
                label: caption.textContent.trim(), value: control.value, wide: label.classList.contains("wide"),
                inputType: control.tagName === "SELECT" ? "select" : control.tagName === "TEXTAREA" ? "textarea" : control.type,
                checked: control.checked, uncheckedValue: null, required: control.required, disabled: control.disabled, readOnly: control.readOnly,
                options: control.tagName === "SELECT" ? Array.from(control.options, option => ({value:option.value,label:option.textContent,disabled:option.disabled})) : undefined,
            };
            const wrapper = document.createElement("div");
            wrapper.innerHTML = createFieldMarkup(spec);
            const replacement = wrapper.firstElementChild, generated = replacement.querySelector("input:not([type='hidden']),select,textarea");
            if (!replacement || !generated) continue;
            control.id ||= generated.id;
            if (control.type === "color") {
                control.classList.add("shared-color-native");
            }
            for (const attr of Array.from(generated.attributes)) if (attr.name.startsWith("aria-")) {
                const value = attr.name === "aria-describedby"
                    ? Array.from(new Set(`${control.getAttribute(attr.name) || ""} ${attr.value}`.split(/\s+/).filter(Boolean))).join(" ")
                    : attr.value;
                control.setAttribute(attr.name, value);
            }
            generated.replaceWith(control);
            for (const attr of Array.from(label.attributes)) {
                if (["id", "style", "hidden"].includes(attr.name) || attr.name.startsWith("data-")) replacement.setAttribute(attr.name, attr.value);
            }
            for (const name of label.classList) replacement.classList.add(name);
            if (caption.id) replacement.querySelector(".shared-field-label").id = caption.id;
            for (const child of Array.from(label.childNodes)) if (child !== caption && child !== control && (child.nodeType === 1 || child.textContent.trim())) replacement.append(child);
            label.replaceWith(replacement);
        }
        for (const form of Array.from(root?.querySelectorAll?.("[data-shared-form-readonly]") || [])) {
            setControlsReadOnly(form, form.dataset.sharedFormReadonly === "true", form.dataset.sharedReadonlySelector);
        }
        refreshConditionalFields(root);
    }

    const readOnlyControlStates = new WeakMap();
    function setControlsReadOnly(root, readOnly, selector = "input,select,textarea") {
        const controls = new Set(root.querySelectorAll(selector));
        for (const control of controls) if (control.type === "color") {
            for (const button of control.closest?.('[data-shared-color-picker]')?.querySelectorAll('button') || []) controls.add(button);
        }
        for (const control of controls) {
            if (readOnly) {
                if (!readOnlyControlStates.has(control)) readOnlyControlStates.set(control, {disabled:control.disabled,readOnly:control.readOnly});
                if (["SELECT", "BUTTON"].includes(control.tagName) || ["checkbox", "radio", "file", "color"].includes(control.type)) control.disabled = true;
                else control.readOnly = true;
                control.setAttribute("aria-readonly", "true");
            } else if (readOnlyControlStates.has(control)) {
                Object.assign(control, readOnlyControlStates.get(control));
                readOnlyControlStates.delete(control); control.removeAttribute("aria-readonly");
            }
        }
    }

    function createFeedbackMarkup({ id = "", message = "", kind = "info", data = {} } = {}) {
        const attrs = Object.entries(data).filter(([key]) => /^[a-z][a-z0-9_-]*$/i.test(key)).map(([key, value]) => ` data-${key}="${defaultEscape(value)}"`).join("");
        const state = ["info", "loading", "success", "error", "empty"].includes(kind) ? kind : "info";
        return `<p class="shared-feedback"${id ? ` id="${defaultEscape(id)}"` : ""} data-feedback-kind="${state}" role="${state === "error" ? "alert" : "status"}"${attrs}${message ? "" : " hidden"}>${defaultEscape(message)}</p>`;
    }

    function setFeedbackState(node, { message = "", kind = "info" } = {}) {
        if (!node) return;
        node.textContent = String(message || "");
        node.hidden = !message;
        node.classList?.add("shared-feedback");
        if (node.dataset) node.dataset.feedbackKind = kind;
        node.setAttribute?.("role", kind === "error" ? "alert" : "status");
        node.setAttribute?.("aria-live", kind === "error" ? "assertive" : "polite");
    }

    const formSubmissions = new WeakMap();
    function setFormErrors(form, errors = {}) {
        for (const control of Array.from(form.querySelectorAll?.("[aria-invalid]") || [])) control.removeAttribute("aria-invalid");
        for (const node of Array.from(form.querySelectorAll?.("[data-field-error]") || [])) { node.textContent = ""; node.hidden = true; }
        let first = null;
        for (const [name, message] of Object.entries(errors)) {
            const control = Array.from(form.querySelectorAll?.("[name]") || []).find(node => node.name === name && node.type !== "hidden");
            if (!control) continue;
            control.setAttribute("aria-invalid", "true");
            const target = control.closest("[data-shared-field]")?.querySelector("[data-field-error]");
            if (target) { target.textContent = String(message); target.hidden = false; }
            first ||= control;
        }
        first?.focus();
    }

    async function runFormSubmission(form, task, options = {}) {
        if (!form || formSubmissions.get(form)) return false;
        refreshConditionalFields(form);
        if (options.validate !== false && form.reportValidity && !form.reportValidity()) return false;
        formSubmissions.set(form, true);
        const feedback = options.feedback || form.querySelector?.("[data-feedback],.inventory-feedback");
        const buttons = Array.from(form.querySelectorAll?.('button[type="submit"],input[type="submit"]') || []);
        const states = buttons.map(button => button.disabled);
        form.dataset ||= {};
        form.dataset.sharedFormBusy = "true";
        form.setAttribute?.("aria-busy", "true");
        buttons.forEach(button => { button.disabled = true; });
        setFormErrors(form);
        setFeedbackState(feedback, { kind: "loading", message: options.loadingMessage || "Enregistrement…" });
        let error = null, outcome;
        try {
            outcome = await task(form);
            if (outcome !== false && form.isConnected !== false) setFeedbackState(feedback, { kind: "success", message: options.successMessage ?? "Enregistrement effectué." });
        } catch (failure) { error = failure; }
        finally {
            formSubmissions.delete(form);
            delete form.dataset.sharedFormBusy;
            form.removeAttribute?.("aria-busy");
            buttons.forEach((button, index) => { button.disabled = states[index]; });
        }
        if (error) {
            if (form.isConnected !== false) {
                setFeedbackState(feedback, { kind: "error", message: options.normalizeErrorMessage ? options.normalizeErrorMessage(error.message) : error.message || "L’enregistrement a échoué." });
                setFormErrors(form, error.fieldErrors || {});
            }
            await options.onError?.(error);
            return false;
        }
        return outcome !== false;
    }

    function createFormController({ form, onSubmit, ...options } = {}) {
        let destroyed = false;
        const submit = (event) => { event.preventDefault(); return destroyed ? Promise.resolve(false) : runFormSubmission(form, onSubmit, options); };
        form.addEventListener("submit", submit);
        return { submit, isSubmitting: () => Boolean(formSubmissions.get(form)), destroy() { destroyed = true; form.removeEventListener("submit", submit); } };
    }

    const ACTION_BUTTON_PRESETS = Object.freeze({
        cancel: {
            className: "toolbar-btn",
            type: "button",
            action: "modal:close",
            label: "Annuler",
            iconClass: "cancel",
        },
        close: {
            className: "toolbar-btn",
            type: "button",
            action: "modal:close",
            label: "Fermer",
            iconClass: "close",
        },
        back: {
            className: "toolbar-btn",
            type: "button",
            label: "Retour",
            iconClass: "back",
        },
        save: {
            className: "primary-btn",
            type: "submit",
            label: "Enregistrer",
            iconClass: "save",
        },
        add: {
            className: "primary-btn",
            type: "submit",
            label: "Ajouter",
            iconClass: "add",
        },
        settings: {
            className: "toolbar-btn",
            type: "button",
            label: "Parametres",
            iconClass: "settings",
        },
        refresh: {
            className: "toolbar-btn",
            type: "button",
            label: "Actualiser",
            iconClass: "refresh",
        },
        download: {
            className: "toolbar-btn",
            type: "button",
            label: "Telecharger",
            iconClass: "download",
        },
        import: {
            className: "primary-btn",
            type: "button",
            label: "Importer",
            iconClass: "import",
        },
        export: {
            className: "toolbar-btn",
            type: "button",
            label: "Exporter",
            iconClass: "export",
        },
        stop: {
            className: "toolbar-btn",
            type: "button",
            label: "Arreter",
            iconClass: "stop",
        },
        run: {
            className: "primary-btn",
            type: "submit",
            label: "Lancer",
            iconClass: "run",
        },
    });

    function normalizeActionButtonSpec(rawSpec) {
        if (typeof rawSpec === "string") {
            return { preset: rawSpec };
        }
        if (rawSpec && typeof rawSpec === "object" && !Array.isArray(rawSpec)) {
            return rawSpec;
        }
        return {};
    }

    function createActionButtonMarkup(spec = {}, options = {}) {
        const escape = typeof options.escapeHtml === "function" ? options.escapeHtml : defaultEscape;
        const escapeAttr = typeof options.escapeAttribute === "function" ? options.escapeAttribute : escape;
        const normalized = normalizeActionButtonSpec(spec);
        const presetKey = String(normalized.preset || "").trim().toLowerCase();
        const preset = ACTION_BUTTON_PRESETS[presetKey] || {};
        const buttonClass = String(normalized.className || preset.className || "toolbar-btn").trim() || "toolbar-btn";
        const buttonType = String(normalized.type || preset.type || "button").trim().toLowerCase() || "button";
        const buttonAction = String(normalized.action || preset.action || "").trim();
        const buttonLabel = String(normalized.label ?? preset.label ?? "").trim();
        const buttonTitle = String(normalized.title || "").trim();
        const buttonId = String(normalized.id || "").trim();
        const buttonName = String(normalized.name || "").trim();
        const buttonValue = String(normalized.value || "").trim();
        const iconClass = String(normalized.iconClass || preset.iconClass || "").trim();
        const iconHtml = String(normalized.iconHtml || window.NMPSharedIcons?.action(normalized.icon || preset.iconClass) || "").trim();
        const iconText = String(normalized.iconText || "").trim();
        const showIcon = normalized.showIcon !== false && Boolean(iconHtml || iconText);
        const attrs = [
            `class="${escapeAttr(buttonClass)}"`,
            `type="${escapeAttr(buttonType)}"`,
        ];
        if (buttonAction) {
            attrs.push(`data-action="${escapeAttr(buttonAction)}"`);
        }
        const dataAttrs = normalized.data && typeof normalized.data === "object" ? normalized.data : {};
        Object.entries(dataAttrs).forEach(([name, value]) => {
            const rawName = String(name || "").trim();
            if (!rawName || value === undefined || value === null || value === false) {
                return;
            }
            const dataName = rawName
                .replaceAll("_", "-")
                .replaceAll(" ", "-")
                .replace(/[A-Z]/g, (match) => `-${match.toLowerCase()}`);
            if (value === true) {
                attrs.push(`data-${dataName}`);
                return;
            }
            attrs.push(`data-${dataName}="${escapeAttr(String(value))}"`);
        });
        const extraAttrs = normalized.attrs && typeof normalized.attrs === "object" ? normalized.attrs : {};
        Object.entries(extraAttrs).forEach(([name, value]) => {
            const attrName = String(name || "").trim();
            if (!attrName || value === undefined || value === null || value === false) {
                return;
            }
            if (value === true) {
                attrs.push(attrName);
                return;
            }
            attrs.push(`${attrName}="${escapeAttr(String(value))}"`);
        });
        if (buttonTitle) {
            attrs.push(`title="${escapeAttr(buttonTitle)}"`);
        }
        if (buttonId) {
            attrs.push(`id="${escapeAttr(buttonId)}"`);
        }
        if (buttonName) {
            attrs.push(`name="${escapeAttr(buttonName)}"`);
        }
        if (buttonValue) {
            attrs.push(`value="${escapeAttr(buttonValue)}"`);
        }
        if (normalized.disabled) {
            attrs.push("disabled");
        }
        const ariaLabel = String(normalized.ariaLabel || (buttonLabel ? "" : buttonTitle)).trim();
        if (ariaLabel) {
            attrs.push(`aria-label="${escapeAttr(ariaLabel)}"`);
        }
        const iconSpanClass = iconClass ? ` ui-action-btn-icon-${escapeAttr(iconClass)}` : "";
        const iconMarkup = showIcon
            ? `<span class="ui-action-btn-icon${iconSpanClass}" aria-hidden="true">${iconHtml || escape(iconText)}</span>`
            : "";
        const labelMarkup = buttonLabel ? `<span class="ui-action-btn-label">${escape(buttonLabel)}</span>` : "";
        return `<button ${attrs.join(" ")}>${iconMarkup}${labelMarkup}</button>`;
    }

    function createIconActionButtonMarkup(spec = {}, options = {}) {
        const normalized = normalizeActionButtonSpec(spec);
        const baseClass = String(normalized.className || "inventory-action-btn").trim() || "inventory-action-btn";
        const className = normalized.danger ? `${baseClass} danger` : baseClass;
        return createActionButtonMarkup({
            ...normalized,
            className,
            type: String(normalized.type || "button").trim() || "button",
            showIcon: normalized.showIcon !== false,
            ariaLabel: normalized.ariaLabel || normalized.title || normalized.label || "",
        }, options);
    }

    function createSettingsActionButtonMarkup(spec = {}) {
        const label = spec.ariaLabel || spec.title || spec.label || "Paramètres du module";
        return createIconActionButtonMarkup({
            ...spec, icon:"settings", className:"toolbar-btn shared-settings-action", label:"",
            title:spec.title || label, ariaLabel:label,
        });
    }

    function createModalActionsMarkup(options = {}) {
        const escape = typeof options.escapeHtml === "function" ? options.escapeHtml : defaultEscape;
        const escapeAttr = typeof options.escapeAttribute === "function" ? options.escapeAttribute : escape;
        const buttons = Array.isArray(options.buttons) && options.buttons.length
            ? options.buttons
            : [{ preset: "cancel" }, { preset: "save" }];
        const className = ["modal-actions", String(options.className || "").trim()].filter(Boolean).join(" ");
        const buttonMarkup = buttons
            .map((button) => createActionButtonMarkup(button, { escapeHtml: escape, escapeAttribute: escapeAttr }))
            .join("");
        return `<div class="${escapeAttr(className)}">${buttonMarkup}</div>`;
    }

    function showConfirmDialog(options = {}) {
        return new Promise((resolve) => {
            const title = String(options.title || "Confirmation").trim() || "Confirmation";
            const message = String(options.message || "").trim();
            const details = Array.isArray(options.details)
                ? options.details.map((item) => String(item || "").trim()).filter(Boolean)
                : [];
            const confirmLabel = String(options.confirmLabel || "Confirmer").trim() || "Confirmer";
            const cancelLabel = options.cancelLabel === "" ? "" : (String(options.cancelLabel || "Annuler").trim() || "Annuler");
            const showCancel = options.showCancel !== false && Boolean(cancelLabel);
            const danger = Boolean(options.danger);
            let lifecycle;
            let settled = false;
            const dialog = document.createElement("div");
            dialog.className = "itops-confirm-overlay";
            dialog.innerHTML = `
                <div class="app-modal-panel itops-confirm-panel" role="dialog" aria-modal="true" aria-labelledby="itops-confirm-title">
                    <div class="app-modal-head">
                        <h2 id="itops-confirm-title">${defaultEscape(title)}</h2>
                        ${createIconActionButtonMarkup({className:"app-modal-close",icon:"close",title:"Fermer",data:{itops_confirm_cancel:true}})}
                    </div>
                    <div class="app-modal-body itops-confirm-body">
                        ${message ? `<p class="muted">${defaultEscape(message)}</p>` : ""}
                        ${details.length ? `
                            <div class="itops-confirm-details">
                                ${details.map((item) => `<div>${defaultEscape(item)}</div>`).join("")}
                        </div>
                    ` : ""}
                    <div class="modal-actions">
                        ${options.linkLabel ? createActionButtonMarkup({ className: "itops-confirm-link", type: "button", label: options.linkLabel, attrs: { "data-itops-confirm-link": true } }) : ""}
                        ${showCancel ? createActionButtonMarkup({ className: "toolbar-btn", type: "button", label: cancelLabel, attrs: { "data-itops-confirm-cancel": true } }) : ""}
                        ${createActionButtonMarkup({ className: danger ? "danger-btn" : "primary-btn", type: "button", label: confirmLabel, attrs: { "data-itops-confirm-ok": true } })}
                    </div>
                    </div>
                </div>
            `;
            const cleanup = (value) => {
                if (settled) return; settled = true;
                dialog.remove();
                lifecycle?.destroy();
                resolve(value);
            };
            dialog.addEventListener("click", (event) => {
                const target = event.target;
                if (!(target instanceof Element)) {
                    return;
                }
                if (target.closest("[data-itops-confirm-cancel]")) {
                    cleanup(false);
                    return;
                }
                if (options.linkLabel && target.closest("[data-itops-confirm-link]")) {
                    cleanup("link");
                    return;
                }
                if (target.closest("[data-itops-confirm-ok]")) {
                    cleanup(true);
                }
            });
            document.body.appendChild(dialog);
            lifecycle = manageDialog({ root: dialog, panel: dialog.querySelector(".app-modal-panel"), onDismiss: () => cleanup(false), initialFocus: () => dialog.querySelector('[data-itops-confirm-ok]') });
            const confirmButton = dialog.querySelector("[data-itops-confirm-ok]");
            if (confirmButton instanceof HTMLElement) {
                confirmButton.focus();
            }
        });
    }

    function showPromptDialog(options = {}) {
        return new Promise((resolve) => {
            const title = String(options.title || "Saisie").trim() || "Saisie";
            const message = String(options.message || "").trim();
            const label = String(options.label || "Valeur").trim() || "Valeur";
            const value = String(options.value ?? options.defaultValue ?? "");
            const placeholder = String(options.placeholder || "").trim();
            const inputType = String(options.type || options.inputType || "text").trim().toLowerCase() === "password" ? "password" : "text";
            const confirmLabel = String(options.confirmLabel || "Valider").trim() || "Valider";
            const cancelLabel = String(options.cancelLabel || "Annuler").trim() || "Annuler";
            const required = options.required !== false;
            let lifecycle;
            let settled = false;
            const dialog = document.createElement("div");
            dialog.className = "itops-confirm-overlay";
            dialog.innerHTML = `
                <form class="app-modal-panel itops-confirm-panel" role="dialog" aria-modal="true" aria-labelledby="itops-prompt-title">
                    <div class="app-modal-head">
                        <h2 id="itops-prompt-title">${defaultEscape(title)}</h2>
                        ${createIconActionButtonMarkup({className:"app-modal-close",icon:"close",title:"Fermer",data:{itops_prompt_cancel:true}})}
                    </div>
                    <div class="app-modal-body itops-confirm-body">
                        ${message ? `<p class="muted">${defaultEscape(message)}</p>` : ""}
                        <label class="field wide itops-dialog-field">
                            <span>${defaultEscape(label)}</span>
                            <input name="itops_prompt_value" type="${defaultEscape(inputType)}" value="${defaultEscape(value)}" placeholder="${defaultEscape(placeholder)}" ${required ? "required" : ""}>
                        </label>
                        <div class="modal-actions">
                            ${createActionButtonMarkup({ className: "toolbar-btn", type: "button", label: cancelLabel, attrs: { "data-itops-prompt-cancel": true } })}
                            ${createActionButtonMarkup({ className: "primary-btn", type: "submit", label: confirmLabel })}
                        </div>
                    </div>
                </form>
            `;
            const cleanup = (valueToResolve) => {
                if (settled) return; settled = true;
                dialog.remove();
                lifecycle?.destroy();
                resolve(valueToResolve);
            };
            dialog.addEventListener("click", (event) => {
                const target = event.target;
                if (!(target instanceof Element)) {
                    return;
                }
                if (target.closest("[data-itops-prompt-cancel]")) {
                    cleanup(null);
                }
            });
            dialog.addEventListener("submit", (event) => {
                event.preventDefault();
                const input = dialog.querySelector('input[name="itops_prompt_value"]');
                const nextValue = input instanceof HTMLInputElement ? input.value : "";
                if (required && !String(nextValue || "").trim()) {
                    if (input instanceof HTMLInputElement) {
                        input.focus();
                    }
                    return;
                }
                cleanup(nextValue);
            });
            document.body.appendChild(dialog);
            lifecycle = manageDialog({ root: dialog, panel: dialog.querySelector(".app-modal-panel"), onDismiss: () => cleanup(null), initialFocus: () => dialog.querySelector('input') });
            const input = dialog.querySelector('input[name="itops_prompt_value"]');
            if (input instanceof HTMLInputElement) {
                input.focus();
                input.select();
            }
        });
    }

    const notices = new Map();
    const noticeDurations = { success: 5000, info: 5000, warning: 10000, error: 0, loading: 0 };

    function dismissNotification(key) {
        const entry = notices.get(key);
        if (!entry) return;
        notices.delete(key);
        clearTimeout(entry.timer);
        const stack = entry.node.parentElement;
        entry.node.remove();
        if (!notices.size) stack?.remove();
    }

    function showNotification({message, kind = "info", key, durationMs} = {}) {
        const text = String(message ?? "").trim();
        if (!text) return;
        if (!Object.hasOwn(noticeDurations, kind)) kind = "info";
        key ??= kind + ":" + text;
        let stack = document.querySelector(".shared-notifications");
        if (!stack) {
            stack = document.createElement("section");
            stack.className = "shared-notifications";
            stack.setAttribute("aria-label", "Notifications");
            document.body.appendChild(stack);
        }
        let entry = notices.get(key);
        if (!entry) {
            const node = document.createElement("div");
            node.className = "shared-notification";
            const close = createIconActionButtonMarkup({icon:"close", title:"Fermer la notification", className:"toolbar-btn"});
            replaceSharedContent(node, `<span></span>${close}`);
            const button = node.querySelector("button");
            button.setAttribute("aria-label", "Fermer la notification");
            button.addEventListener("click", () => dismissNotification(key));
            entry = {node, timer:0};
            notices.set(key, entry);
            const pause = () => clearTimeout(entry.timer);
            entry.resume = () => {
                pause();
                if (notices.get(key) === entry && entry.duration > 0 && !node.matches(":hover, :focus-within")) {
                    entry.timer = setTimeout(() => {
                        if (notices.get(key) === entry) dismissNotification(key);
                    }, entry.duration);
                }
            };
            node.addEventListener("mouseenter", pause);
            node.addEventListener("mouseleave", entry.resume);
            node.addEventListener("focusin", pause);
            node.addEventListener("focusout", entry.resume);
            stack.prepend(node);
        }
        const {node} = entry;
        node.dataset.kind = kind;
        const content = node.querySelector("span");
        content.setAttribute("role", kind === "error" ? "alert" : "status");
        content.textContent = text;
        entry.duration = kind === "error" || kind === "loading" ? 0 : durationMs ?? noticeDurations[kind];
        entry.resume();
        return key;
    }

    function clearNotifications() {
        for (const key of notices.keys()) dismissNotification(key);
    }

    const reportedActionErrors = new WeakSet();
    function reportActionError(error) {
        if (error?.name === "AbortError" || error?.isAuthFailure) return;
        if (error && typeof error === "object") {
            if (reportedActionErrors.has(error)) return;
            reportedActionErrors.add(error);
        }
        showNotification({kind:"error", message:error?.message || error || "L’action n’a pas pu aboutir."});
    }

    function showAlertDialog(options = {}) {
        return showConfirmDialog({
            title: String(options.title || "Information").trim() || "Information",
            message: String(options.message || "").trim(),
            details: Array.isArray(options.details) ? options.details : [],
            confirmLabel: String(options.confirmLabel || "OK").trim() || "OK",
            cancelLabel: "",
            showCancel: false,
        });
    }

    function promptCredentialSessionPassword(message = "", prompt = {}) {
        return new Promise((resolve) => {
            let lifecycle;
            let settled = false;
            const overlay = document.createElement("div");
            overlay.className = "credential-prompt-overlay";
            overlay.innerHTML = `
                <form class="credential-prompt-dialog" aria-label="${defaultEscape(prompt.passwordLabel || "Verification du mot de passe de session")}">
                    <h3>${defaultEscape(prompt.title || "Afficher le mot de passe")}</h3>
                    <label class="field"><span>${defaultEscape(prompt.passwordLabel || "Mot de passe de session ITOPS")}</span><input name="session_password" type="password" autocomplete="${prompt.passwordLabel ? "off" : "current-password"}" required></label>
                    <p class="muted credential-prompt-help">${defaultEscape(prompt.help || "Cette verification est requise avant d'afficher le mot de passe enregistre.")}</p>
                    <p class="inventory-feedback" data-credential-prompt-error></p>
                    <div class="modal-actions">
                        <button type="button" class="toolbar-btn" data-credential-prompt="cancel">Annuler</button>
                        <button type="submit" class="primary-btn">${defaultEscape(prompt.submit || "Afficher")}</button>
                    </div>
                </form>
            `;
            const close = (value = null) => {
                if (settled) return; settled = true;
                overlay.remove();
                lifecycle?.destroy();
                resolve(value);
            };
            overlay.addEventListener("click", (event) => {
                const target = event.target;
                if (target === overlay || (target instanceof Element && target.closest('[data-credential-prompt="cancel"]'))) {
                    close();
                }
            });
            overlay.addEventListener("submit", (event) => {
                event.preventDefault();
                const input = overlay.querySelector('input[name="session_password"]');
                const value = input instanceof HTMLInputElement ? input.value : "";
                if (!value) {
                    input?.focus();
                    return;
                }
                close(value);
            });
            document.body.appendChild(overlay);
            lifecycle = manageDialog({ root: overlay, panel: overlay.querySelector(".credential-prompt-dialog"), onDismiss: () => close(), initialFocus: () => overlay.querySelector('input') });
            overlay.querySelector('[data-credential-prompt-error]').textContent = String(message || "");
            overlay.querySelector('input[name="session_password"]')?.focus();
        });
    }

    async function requestWithCredentialSessionPassword({ initialPassword = "", prompt, request, onInvalid = () => {}, onSuccess = () => {} }) {
        let password = String(initialPassword || "");
        let message = "";
        while (true) {
            if (!password) {
                password = await promptCredentialSessionPassword(message, prompt);
                if (password === null) return null;
            }
            try {
                const result = await request(password);
                onSuccess(password);
                return result;
            } catch (error) {
                if (!String(error?.message || "").toLowerCase().includes("mot de passe de session invalide")) throw error;
                onInvalid();
                password = "";
                message = "Mot de passe de session incorrect. Réessayez.";
            }
        }
    }

    function showRevealedCredentialPassword(password) {
        return new Promise((resolve) => {
            const value = String(password || "");
            let lifecycle;
            let settled = false;
            const overlay = document.createElement("div");
            overlay.className = "credential-prompt-overlay";
            overlay.innerHTML = `
                <section class="credential-prompt-dialog" role="dialog" aria-modal="true" aria-label="Mot de passe revele">
                    <h3>Mot de passe revele</h3>
                    <label class="field"><span>Mot de passe</span><input type="text" readonly value="${defaultEscape(value)}" autocomplete="off"></label>
                    <p class="muted credential-prompt-help">Refermez cette fenetre apres consultation.</p>
                    <div class="modal-actions">
                        ${createIconActionButtonMarkup({ icon: "list", title: "Copier le mot de passe", ariaLabel: "Copier le mot de passe", data: { credential_revealed: "copy" } })}
                        <button type="button" class="primary-btn" data-credential-revealed="close">Fermer</button>
                    </div>
                    <p class="muted credential-prompt-help" data-credential-revealed-feedback></p>
                </section>
            `;
            const close = () => {
                if (settled) return; settled = true;
                overlay.remove();
                lifecycle?.destroy();
                resolve();
            };
            overlay.addEventListener("click", (event) => {
                const target = event.target;
                if (target === overlay || (target instanceof Element && target.closest('[data-credential-revealed="close"]'))) {
                    close();
                    return;
                }
                if (target instanceof Element && target.closest('[data-credential-revealed="copy"]')) {
                    const feedback = overlay.querySelector("[data-credential-revealed-feedback]");
                    if (navigator.clipboard?.writeText) {
                        navigator.clipboard.writeText(value).then(() => {
                            if (feedback instanceof HTMLElement) feedback.textContent = "Mot de passe copie dans le presse-papiers.";
                        }).catch(() => {
                            if (feedback instanceof HTMLElement) feedback.textContent = "Copie impossible : selectionnez le mot de passe puis copiez-le manuellement.";
                        });
                    } else if (feedback instanceof HTMLElement) {
                        feedback.textContent = "Copie non disponible : selectionnez le mot de passe puis copiez-le manuellement.";
                    }
                }
            });
            document.body.appendChild(overlay);
            lifecycle = manageDialog({ root: overlay, panel: overlay.querySelector(".credential-prompt-dialog"), onDismiss: () => close(), initialFocus: () => overlay.querySelector('input') });
            const input = overlay.querySelector("input");
            if (input instanceof HTMLInputElement) {
                input.focus();
                input.select();
            }
        });
    }

    function showChoiceDialog(options = {}) {
        return new Promise((resolve) => {
            const title = String(options.title || "Choisir").trim() || "Choisir";
            const message = String(options.message || "").trim();
            const details = Array.isArray(options.details)
                ? options.details.map((item) => String(item || "").trim()).filter(Boolean)
                : [];
            const choices = Array.isArray(options.choices) && options.choices.length
                ? options.choices
                : [{ value: "cancel", label: "Annuler", className: "toolbar-btn" }];
            const advancedChoiceValues = new Set(
                (Array.isArray(options.advancedChoices) ? options.advancedChoices : [])
                    .map((item) => String(item || "").trim())
                    .filter(Boolean),
            );
            const standardChoiceValues = new Set(
                (Array.isArray(options.standardChoices) ? options.standardChoices : [])
                    .map((item) => String(item || "").trim())
                    .filter(Boolean),
            );
            const advancedLabel = String(options.advancedLabel || "").trim();
            const hasAdvanced = Boolean(advancedLabel) && advancedChoiceValues.size > 0;
            let lifecycle;
            let settled = false;
            const dialog = document.createElement("div");
            dialog.className = "itops-confirm-overlay";
            const actionMarkup = choices.map((choice) => {
                const value = String(choice?.value ?? "").trim();
                const label = String(choice?.label || value || "Choisir").trim();
                const className = String(choice?.className || "toolbar-btn").trim() || "toolbar-btn";
                const isAdvancedChoice = hasAdvanced && advancedChoiceValues.has(value);
                return createActionButtonMarkup({
                    className,
                    type: "button",
                    label,
                    attrs: {
                        "data-itops-choice": value,
                        "data-itops-advanced-choice": isAdvancedChoice ? "1" : null,
                    },
                });
            }).join("");
            dialog.innerHTML = `
                <div class="app-modal-panel itops-confirm-panel" role="dialog" aria-modal="true" aria-labelledby="itops-choice-title">
                    <div class="app-modal-head">
                        <h2 id="itops-choice-title">${defaultEscape(title)}</h2>
                    </div>
                    <div class="app-modal-body itops-confirm-body">
                        ${message ? `<p class="muted">${defaultEscape(message)}</p>` : ""}
                        ${details.length ? `
                            <div class="itops-confirm-details">
                                ${details.map((item) => `<div>${defaultEscape(item)}</div>`).join("")}
                            </div>
                        ` : ""}
                        ${hasAdvanced ? `
                            <label class="check-field itops-dialog-check">
                                <input type="checkbox" data-itops-choice-advanced>
                                <span>${defaultEscape(advancedLabel)}</span>
                            </label>
                        ` : ""}
                        <div class="modal-actions">
                            ${actionMarkup}
                        </div>
                    </div>
                </div>
            `;
            const finish = (value) => { if (settled) return; settled = true; dialog.remove(); lifecycle?.destroy(); resolve(value); };
            dialog.addEventListener("click", (event) => {
                const target = event.target;
                if (!(target instanceof Element)) {
                    return;
                }
                const button = target.closest("[data-itops-choice]");
                if (!button) {
                    return;
                }
                const value = String(button.getAttribute("data-itops-choice") || "");
                finish(value);
            });
            const syncAdvancedChoices = () => {
                const advancedInput = dialog.querySelector("[data-itops-choice-advanced]");
                const advancedEnabled = advancedInput instanceof HTMLInputElement && advancedInput.checked;
                Array.from(dialog.querySelectorAll("[data-itops-choice]")).forEach((button) => {
                    if (!(button instanceof HTMLElement)) {
                        return;
                    }
                    const value = String(button.getAttribute("data-itops-choice") || "");
                    if (advancedChoiceValues.has(value)) {
                        button.hidden = !advancedEnabled;
                    } else if (standardChoiceValues.has(value)) {
                        button.hidden = advancedEnabled;
                    }
                });
            };
            if (hasAdvanced) {
                const advancedInput = dialog.querySelector("[data-itops-choice-advanced]");
                if (advancedInput instanceof HTMLInputElement) {
                    advancedInput.addEventListener("change", syncAdvancedChoices);
                }
                syncAdvancedChoices();
            }
            document.body.appendChild(dialog);
            lifecycle = manageDialog({ root: dialog, panel: dialog.querySelector(".app-modal-panel"), onDismiss: () => finish(String(options.cancelValue ?? "cancel")), initialFocus: () => dialog.querySelector('.primary-btn') || dialog.querySelector('[data-itops-choice]') });
            const primaryButton = dialog.querySelector(".primary-btn") || dialog.querySelector("[data-itops-choice]");
            if (primaryButton instanceof HTMLElement) {
                primaryButton.focus();
            }
        });
    }

    function pluralizeBatchLabel(count, singularLabel = "element", pluralLabel = "") {
        const safeCount = Number(count || 0);
        const singular = String(singularLabel || "element").trim() || "element";
        const plural = String(pluralLabel || "").trim() || `${singular}s`;
        return safeCount > 1 ? plural : singular;
    }

    function confirmBatchAction(options = {}) {
        const count = Math.max(0, Number(options.count || 0));
        if (!count) {
            return Promise.resolve(false);
        }

        const actionLabel = String(options.actionLabel || "Appliquer").trim() || "Appliquer";
        const title = String(options.title || "Action par lot").trim() || "Action par lot";
        const itemLabel = pluralizeBatchLabel(count, options.itemLabel || "element", options.itemPluralLabel || "");
        const destructive = Boolean(options.danger || options.destructive);
        const selectedSuffix = `selectionne${count > 1 ? "s" : ""}`;
        const message = String(options.message || "").trim()
            || (
                destructive
                    ? `Confirmer la suppression definitive de ${count} ${itemLabel} ${selectedSuffix} ?`
                    : `${actionLabel} ${count} ${itemLabel} ${selectedSuffix} ?`
            );
        const defaultDetails = destructive
            ? ["Aucune suppression par lot n'est appliquee sans validation."]
            : ["Cette action modifie toutes les lignes selectionnees."];
        const details = Array.isArray(options.details)
            ? options.details.map((item) => String(item || "").trim()).filter(Boolean)
            : defaultDetails;
        return showConfirmDialog({
            title,
            message,
            details,
            confirmLabel: String(options.confirmLabel || (destructive ? "Confirmer la suppression" : actionLabel)).trim(),
            cancelLabel: String(options.cancelLabel || "Annuler").trim(),
            danger: destructive,
        });
    }

    function buildTreeViewQuickFiltersMarkup(options = {}) {
        const escape = typeof options.escapeHtml === "function" ? options.escapeHtml : defaultEscape;
        const escapeAttr = typeof options.escapeAttribute === "function" ? options.escapeAttribute : escape;
        const filters = Array.isArray(options.filters) ? options.filters : [];
        const filterDataAttribute = String(options.filterDataAttribute || "data-tree-quick-filter").trim() || "data-tree-quick-filter";
        const fieldsMarkup = filters.map((filter) => {
            const id = String(filter?.id || "").trim();
            const key = String(filter?.key || id).trim();
            const label = String(filter?.label || key).trim();
            if (!id || !key || !label) return "";
            const value = String(filter?.value || "").trim();
            const optionsMarkup = (Array.isArray(filter?.options) ? filter.options : []).map((option) => {
                const optionValue = String(option?.value ?? "");
                const optionLabel = String(option?.label ?? optionValue);
                return `<option value="${escapeAttr(optionValue)}"${optionValue === value ? " selected" : ""}>${escape(optionLabel)}</option>`;
            }).join("");
            return `<label class="field no-code-quick-filter-field"><span>${escape(label)}</span><select id="${escapeAttr(id)}" ${escapeAttr(filterDataAttribute)}="${escapeAttr(key)}">${optionsMarkup}</select></label>`;
        }).join("");
        if (!fieldsMarkup) return "";
        const resetAction = String(options.resetAction || "").trim();
        const resetMarkup = resetAction
            ? createActionButtonMarkup({
                className: "toolbar-btn",
                type: "button",
                action: resetAction,
                label: String(options.resetLabel || "Reinitialiser"),
                disabled: Boolean(options.resetDisabled),
            }, { escapeHtml: escape, escapeAttribute: escapeAttr })
            : "";
        return `
            <section class="shared-treeview-filter-section no-code-quick-filters">
                <div class="type-schema-fields-head"><h3>Filtres rapides</h3>${resetMarkup}</div>
                <div class="no-code-quick-filter-line"><div class="content-filter-grid no-code-quick-filter-grid">${fieldsMarkup}</div></div>
            </section>
        `;
    }

    // Inventories declare capabilities and callbacks; this renderer owns their presentation.
    function createInventoryActionsMarkup({create, transfers, actions = []} = {}) {
        return [
            create ? createActionButtonMarkup({...create, preset:"add", type:"button", className:"toolbar-btn primary-btn"}) : "",
            transfers ? createActionButtonMarkup({...transfers, type:"button", className:"toolbar-btn", label:"Importer / Exporter",
                attrs:{...transfers.attrs, "aria-haspopup":"menu", "aria-expanded":"false"}}) : "",
            ...actions.filter(Boolean).map(action => action.iconOnly && action.icon === "settings"
                ? createSettingsActionButtonMarkup(action) : createActionButtonMarkup({...action, type:"button",
                className:action.primary ? "toolbar-btn primary-btn" : "toolbar-btn"})),
        ].join("");
    }

    function buildTreeViewSectionMarkup(options = {}) {
        const escape = typeof options.escapeHtml === "function" ? options.escapeHtml : defaultEscape;
        const escapeAttr = typeof options.escapeAttribute === "function" ? options.escapeAttribute : escape;
        const title = String(options.title || "").trim();
        const description = String(options.description || "").trim();
        const sectionClassName = ["modal-section", "shared-treeview-section", String(options.sectionClassName || "").trim()]
            .filter(Boolean)
            .join(" ");
        const titleActionsMarkup = String(options.titleActionsMarkup || "");
        const inventoryActionsMarkup = options.inventoryActions ? createInventoryActionsMarkup(options.inventoryActions) : "";
        const searchId = String(options.searchId || "").trim();
        const searchPlaceholder = String(options.searchPlaceholder || "").trim();
        const searchLabel = String(options.searchLabel || "Recherche").trim() || "Recherche";
        const searchValue = String(options.searchValue || "");
        const searchInTitleRow = Boolean(options.searchInTitleRow);
        const extraToolsIsFunction = typeof options.extraToolsMarkup === "function";
        const filtersMarkup = String(options.filtersMarkup || options.filterMarkup || "");
        const beforeTableMarkup = String(options.beforeTableMarkup || "");
        const afterTableMarkup = String(options.afterTableMarkup || "");
        const feedbackId = String(options.feedbackId || "").trim();
        const footerActionsMarkup = String(options.footerActionsMarkup || "");
        const tableClassName = String(options.tableClassName || "device-table inventory-table").trim() || "device-table inventory-table";
        const headId = String(options.headId || "").trim();
        const bodyId = String(options.bodyId || "").trim();
        const headMarkup = String(options.headMarkup || "");
        const bodyMarkup = String(options.bodyMarkup || "");
        const tableWrapClassName = ["table-wrap", "shared-treeview-table-wrap", String(options.tableWrapClassName || "").trim()]
            .filter(Boolean)
            .join(" ");
        const searchMarkup = searchId
            ? `
                <label class="field inline-field shared-treeview-search">
                    <span>${escape(searchLabel)}</span>
                    <input id="${escapeAttr(searchId)}" type="search" placeholder="${escapeAttr(searchPlaceholder)}" value="${escapeAttr(searchValue)}">
                </label>
            `
            : "";
        const extraToolsMarkup = extraToolsIsFunction
            ? String(options.extraToolsMarkup(searchMarkup, { escapeHtml: escape, escapeAttribute: escapeAttr }) || "")
            : String(options.extraToolsMarkup || "");
        const defaultToolsSearchMarkup = !extraToolsIsFunction && !searchInTitleRow ? searchMarkup : "";
        const toolsMarkup = ((!searchInTitleRow && searchMarkup) || extraToolsMarkup)
            ? `
                <div class="inventory-controls shared-treeview-tools">
                    ${defaultToolsSearchMarkup}
                    ${extraToolsMarkup}
                </div>
            `
            : "";
        const feedbackMarkup = feedbackId
            ? `<p id="${escapeAttr(feedbackId)}" class="muted inventory-feedback shared-treeview-feedback"></p>`
            : "";
        return `
            <section class="${escapeAttr(sectionClassName)}">
                <div class="section-head shared-treeview-title-row">
                    <h3>${escape(title)}</h3>
                    ${(titleActionsMarkup || (searchInTitleRow && searchMarkup))
        ? `<div class="inventory-row-actions shared-treeview-title-actions">${titleActionsMarkup}${searchInTitleRow ? searchMarkup : ""}</div>`
        : ""}
                </div>
                ${description ? `<p class="muted shared-treeview-description">${escape(description)}</p>` : ""}
                ${inventoryActionsMarkup ? `<div class="shared-inventory-actions">${inventoryActionsMarkup}</div>` : ""}
                ${toolsMarkup}
                ${filtersMarkup}
                ${beforeTableMarkup}
                <div class="${escapeAttr(tableWrapClassName)}">
                    <table class="${escapeAttr(tableClassName)} shared-treeview-table">
                        <thead ${headId ? `id="${escapeAttr(headId)}"` : ""}>${headMarkup}</thead>
                        <tbody ${bodyId ? `id="${escapeAttr(bodyId)}"` : ""}>${bodyMarkup}</tbody>
                    </table>
                    <div class="shared-treeview-loading-overlay" data-tree-loading-overlay hidden>
                        <div class="shared-treeview-loading-card">
                            <div class="shared-treeview-loading-head">
                                <span data-tree-loading-status>Chargement...</span>
                                <strong data-tree-loading-percent>0%</strong>
                            </div>
                            <progress data-tree-loading-progress value="0" max="100"></progress>
                        </div>
                    </div>
                </div>
                ${afterTableMarkup}
                ${feedbackMarkup}
                ${footerActionsMarkup}
            </section>
        `;
    }

    function normalizeWebPort(rawPort) {
        const parsed = Number(rawPort || 8000);
        if (!Number.isFinite(parsed)) {
            return 8000;
        }
        return Math.max(1, Math.min(65535, Math.trunc(parsed)));
    }

    function normalizeSessionTtlMinutes(rawMinutes) {
        const parsed = Number(rawMinutes || 15);
        if (!Number.isFinite(parsed)) {
            return 15;
        }
        return Math.max(5, Math.min(1440, Math.trunc(parsed)));
    }

    function buildWebServerSettingsMarkup(options = {}) {
        const settings = options.settings || {};
        const field = typeof options.field === "function"
            ? options.field
            : (key, label, value, wide = false) => createFieldMarkup({ key, label, value, wide });
        const rawProxy = String(settings.web_server_reverse_proxy_type || "aucun").trim().toLowerCase();
        const reverseProxyType = ["aucun", "nginx", "caddy"].includes(rawProxy) ? rawProxy : "aucun";
        const sessionTtlSeconds = Number(settings.web_session_ttl_seconds || 900);
        const sessionTtlMinutes = normalizeSessionTtlMinutes(Math.round((Number.isFinite(sessionTtlSeconds) ? sessionTtlSeconds : 900) / 60));
        return `
    <form id="modal-webserver-form" class="modal-form">
        <div class="modal-settings-grid">
            ${field("web_server_host", "Host", settings.web_server_host || "127.0.0.1")}
            ${field("web_server_port", "Port", settings.web_server_port || 8000)}
            ${field("web_session_ttl_minutes", "Deconnexion apres inactivite (minutes)", sessionTtlMinutes)}
            ${field("web_server_public_url", "URL publique", settings.web_server_public_url || "", true)}
            <label class="field">
                <span>Reverse proxy</span>
                <select name="web_server_reverse_proxy_type">
                    <option value="aucun" ${reverseProxyType === "aucun" ? "selected" : ""}>Aucun</option>
                    <option value="nginx" ${reverseProxyType === "nginx" ? "selected" : ""}>Nginx</option>
                    <option value="caddy" ${reverseProxyType === "caddy" ? "selected" : ""}>Caddy</option>
                </select>
            </label>
        </div>
        <label class="check-field">
            <input name="web_server_autostart" type="checkbox" ${settings.web_server_autostart ? "checked" : ""}>
            <span>Demarrage automatique</span>
        </label>
        <label class="check-field">
            <input name="web_server_use_public_url" type="checkbox" ${settings.web_server_use_public_url ? "checked" : ""}>
            <span>Utiliser l'URL publique</span>
        </label>
        <label class="check-field">
            <input name="web_revoke_sessions_on_startup" type="checkbox" ${settings.web_revoke_sessions_on_startup !== false ? "checked" : ""}>
            <span>Invalider les sessions au demarrage d'ITops</span>
        </label>
        <p id="modal-webserver-feedback" class="muted inventory-feedback"></p>
        ${createModalActionsMarkup({
            buttons: [{ preset: "cancel" }, { preset: "save" }],
        })}
    </form>
    `;
    }

    function parseWebServerSettingsForm(form) {
        const formData = new window.FormData(form);
        const rawProxy = String(formData.get("web_server_reverse_proxy_type") || "aucun").trim().toLowerCase();
        const reverseProxyType = ["aucun", "nginx", "caddy"].includes(rawProxy) ? rawProxy : "aucun";
        return {
            web_server_host: String(formData.get("web_server_host") || "127.0.0.1").trim() || "127.0.0.1",
            web_server_port: normalizeWebPort(formData.get("web_server_port")),
            web_session_ttl_seconds: normalizeSessionTtlMinutes(formData.get("web_session_ttl_minutes")) * 60,
            web_server_autostart: form?.querySelector?.('[name="web_server_autostart"]')?.checked ?? false,
            web_server_public_url: String(formData.get("web_server_public_url") || "").trim(),
            web_server_use_public_url: form?.querySelector?.('[name="web_server_use_public_url"]')?.checked ?? false,
            web_server_reverse_proxy_type: reverseProxyType,
            web_revoke_sessions_on_startup: form?.querySelector?.('[name="web_revoke_sessions_on_startup"]')?.checked ?? true,
        };
    }

    function normalizeDashboardMetric(metric = {}) {
        const present = metric.value !== null && metric.value !== undefined && metric.value !== "";
        const value = present ? Number(metric.value) : NaN;
        const status = metric.status || (Number.isFinite(value) ? "ready" : "unavailable");
        return { ...metric, status, value: status === "ready" && Number.isFinite(value) ? value : null,
            text: status === "loading" ? "Chargement…" : status !== "ready" || !Number.isFinite(value) ? "Indisponible" : String(value) };
    }

    function dashboardEntityViews(rows = [], entities = [], assignedModuleCodes) {
        const allowed=rows.filter(row=>row.granted && !row.is_technical);
        const assigned=new Set(assignedModuleCodes || entities.flatMap(entity=>(entity.modules || []).map(view=>view.module_code)));
        const sections=[],views=[];
        for(const entity of entities) {
            const assignments=(entity.modules || []).filter(view=>allowed.some(row=>row.code===view.module_code));
            if(!assignments.length)continue;
            sections.push({id:entity.code,label:entity.label,icon:'building',color:window.NMPSharedIcons.color(entity.color)});
            for(const assignment of assignments)views.push({id:`entity:${entity.code}:${assignment.module_code}`,sectionId:entity.code,
                row:allowed.find(row=>row.code===assignment.module_code),view:{id:`entity:${entity.code}:${assignment.module_code}`,entityCode:entity.code,moduleCode:assignment.module_code,label:entity.label,filters:assignment.filters || {}}});
        }
        const common=allowed.filter(row=>!assigned.has(row.code));
        if(common.length){sections.push({id:'__common',label:'Services communs',icon:'layers'});views.push(...common.map(row=>({id:row.code,sectionId:'__common',row,view:null})));}
        return {sections,views};
    }

    function listValueOptions(field) {
        return Array.from(new Set(String(field?.options || '').split(/[,;\n\r]+/).map(value=>value.trim()).filter(Boolean)))
            .map(value=>({value,label:window.NMPSharedUi.listValues.label(field,value)}));
    }

    function dashboardIndicatorValueMarkup(field, index, value = '') {
        const options = field?.field_kind === 'list' ? [{value:'',label:'Choisir une valeur'},...field.options] : undefined;
        if (options && value && !options.some(option=>option.value === String(value))) {
            options.push({value,label:`${value} (valeur indisponible)`});
        }
        return createFieldMarkup({key:`dashboard_indicator_${index}_value`,label:'Valeur à compter',
            inputType:options ? 'select' : 'text',options,value,disabled:!field});
    }

    document.addEventListener('change', event=>{
        const select = event.target?.closest?.('[data-dashboard-indicator-field]');
        if (!select) return;
        const editor = select.closest('[data-dashboard-indicator-editor]');
        if (!editor) return;
        const fields = JSON.parse(editor.dataset.dashboardIndicatorFields);
        const index = select.dataset.dashboardIndicatorField;
        replaceSharedContent(editor.querySelector(`[data-dashboard-indicator-value="${index}"]`),
            dashboardIndicatorValueMarkup(fields.find(field=>field.field_key === select.value), index));
    });

    function createDashboardIndicatorEditorMarkup(fields = [], indicators = []) {
        const choices=fields.filter(field=>field.quick_filter && !['login','password','device_password','device_login'].includes(field.field_key))
            .map(field=>({field_key:field.field_key,label:field.label || field.field_key,field_kind:field.field_kind,options:listValueOptions(field)}));
        const options=[{value:'',label:'Aucun indicateur'},...choices.map(field=>({value:field.field_key,label:field.label}))];
        return `<div data-dashboard-indicator-editor data-dashboard-indicator-fields="${defaultEscape(JSON.stringify(choices))}">${createFormSectionMarkup({title:'Indicateurs de la tuile',description:'Deux compteurs facultatifs, calculés sur les filtres rapides du module et dans le périmètre de l’entité. Pour un filtre liste, choisissez la valeur à compter dans ses choix.',fields:[0,1].flatMap(index=>{
            const row=indicators[index] || {};
            return [createFieldMarkup({key:`dashboard_indicator_${index}_field`,label:`Indicateur ${index+1} : filtre`,inputType:'select',options,value:row.field || '',data:{dashboard_indicator_field:String(index)}}),
                `<div data-dashboard-indicator-value="${index}">${dashboardIndicatorValueMarkup(choices.find(field=>field.field_key === row.field),index,row.value ?? '')}</div>`,
                createFieldMarkup({key:`dashboard_indicator_${index}_label`,label:'Libellé affiché',value:row.label || ''})];
        })})}</div>`;
    }

    function readDashboardIndicators(form) {
        if(!form.querySelector('[data-dashboard-indicator-editor]'))return undefined;
        return [0,1].flatMap(index=>{
            const get=key=>String(form.querySelector(`[name="dashboard_indicator_${index}_${key}"]`)?.value || '').trim();
            return get('field')?[{field:get('field'),value:get('value'),label:get('label'),attention:true}]:[];
        });
    }

    function createDashboardCardMarkup(card = {}) {
        const id = String(card.id || "");
        const data = Object.entries(card.data || {}).filter(([key]) => /^[a-z][a-z0-9_-]*$/.test(key))
            .map(([key, value]) => ` data-${key}="${defaultEscape(String(value))}"`).join("");
        const action = spec => createActionButtonMarkup({ ...spec, type: "button", id: `dashboard-${id}-${spec.id}`,
            className: `${spec.primary ? "primary-btn" : "toolbar-btn"}${spec.compact ? ' shared-overview-shortcut' : ''}`, data: { dashboard_card_action: spec.id } });
        const metrics=(card.metrics || []).map(normalizeDashboardMetric);
        const primary=card.primaryAction;
        const navigation=primary?` data-dashboard-primary-action="${defaultEscape(primary.id)}" role="link" tabindex="${card.disabled?-1:0}" aria-disabled="${Boolean(card.disabled)}" aria-label="${defaultEscape(primary.label || card.title || id)}"`:'';
        return `<article class="dash-card panel shared-overview-card${card.disabled ? ' module-ghost' : ' clickable'}" data-dashboard-card-id="${defaultEscape(id)}"${navigation}${data}${/^#[\da-f]{6}$/i.test(card.color || "") ? ` style="--dashboard-module-color:${card.color}"` : ""}>
            <div class="shared-overview-card-heading"><div><h2 class="dash-card-title" title="${defaultEscape(card.title || id)}">${defaultEscape(card.title || id)}</h2><p class="dash-card-sub" title="${defaultEscape(card.description || "")}">${defaultEscape(card.description || "")}</p></div>${card.visualMarkup || ""}</div>
            <div class="shared-overview-metrics"><div class="shared-overview-totals">${metrics.filter(metric=>!metric.action).map(metric=>
                `<p class="shared-overview-metric" data-metric-status="${defaultEscape(metric.status)}"><strong>${defaultEscape(metric.text)}</strong><span title="${defaultEscape(metric.label || "")}">${defaultEscape(metric.label || "")}</span></p>`
            ).join('')}</div><div class="shared-overview-shortcuts">${metrics.filter(metric=>metric.action).map(metric => {
                const label = `${metric.text} ${metric.label || ""}`.trim();
                return action({ id: metric.action, label, title: `${card.title || id} : ${label}`, ariaLabel: `${card.title || id} : ${label}`, compact:true, disabled: card.disabled || metric.disabled || metric.status !== "ready", primary: metric.attention && metric.value > 0 });
            }).join("")}</div></div>
            <div class="shared-overview-card-actions">${(card.actions || []).map(spec => action({ ...spec, disabled: card.disabled || spec.disabled })).join("")}${card.canFavorite === true ? action({ id: "favorite", label: "☆ Favori", ariaLabel: `Ajouter ${card.title || id} aux favoris` }) : ""}</div>
        </article>`;
    }

    function createDashboardEditor(options = {}) {
        const scope = String(options.scope || "dashboard").trim() || "dashboard";
        const grid = options.grid instanceof HTMLElement ? options.grid : null;
        const supportsLayout = options.layoutTarget instanceof HTMLElement;
        const overviewOnly = Boolean(options.overviewOnly);
        const sections=()=>typeof options.getSections==='function'?options.getSections():[];
        let selectedSection='all', preferenceVersion=0, preferenceQueue=Promise.resolve();
        const preferenceSubject=()=>String(options.getSubject?.() || '');
        let loadedPreferenceSubject=null;
        let preparedPreferenceSubject=null, preferencePreparation=null;
        const cardMarkup=new WeakMap();
        let workspaceActive = false;
        let overviewHead = null;
        const layoutTarget = options.layoutTarget instanceof HTMLElement ? options.layoutTarget : grid;
        const tilesToggleButton = options.tilesToggleButton instanceof HTMLButtonElement ? options.tilesToggleButton : null;
        const tilesToggleTitleContainer = options.tilesToggleTitleContainer instanceof HTMLElement
            ? options.tilesToggleTitleContainer
            : null;
        const tilesToggleActionsContainer = options.tilesToggleActionsContainer instanceof HTMLElement
            ? options.tilesToggleActionsContainer
            : null;
        const defaultTilesExpanded = Boolean(options.defaultTilesExpanded);
        const editButton = options.editButton instanceof HTMLButtonElement ? options.editButton : null;
        const loadPreferences = typeof options.loadPreferences === "function" ? options.loadPreferences : async () => ({});
        const savePreferences = typeof options.savePreferences === "function" ? options.savePreferences : async () => {};
        const getCardId = typeof options.getCardId === "function"
            ? options.getCardId
            : (card) => String(card?.dataset?.cardId || "").trim();
        const isCardActive = typeof options.isCardActive === "function" ? options.isCardActive : () => true;
        const toggleCardActive = typeof options.toggleCardActive === "function" ? options.toggleCardActive : null;
        const canToggleCardActive = typeof options.canToggleCardActive === "function"
            ? options.canToggleCardActive
            : () => Boolean(toggleCardActive);
        const canPinCard = typeof options.canPinCard === "function" ? options.canPinCard : () => false;
        const defaultCardPinned = typeof options.defaultCardPinned === "function" ? options.defaultCardPinned : () => true;
        const defaultCardHidden = typeof options.defaultCardHidden === "function" ? options.defaultCardHidden : () => false;
        const onChanged = typeof options.onChanged === "function" ? options.onChanged : () => {};
        const state = {
            editing: false,
            preferences: null,
            order: [],
            hidden: [],
            pinned: [],
            draggingId: "",
            layoutMode: "grid",
            sidebarDisplayMode: "cards",
            tilesCollapsed: false,
            tilesVisibilityChanged: false,
        };
        let editDock = null;

        const cardId = (card) => String(getCardId(card) || "").trim();
        const cards = () => grid instanceof HTMLElement ? Array.from(grid.querySelectorAll("[data-dashboard-card-id]")) : [];
        let titleResizeObserver=null,titleMutationObserver=null,titleFitFrame=0,titleObservedWidth=-1,titleFittingBound=false;
        function stopTitleFitting() {
            titleResizeObserver?.disconnect();titleMutationObserver?.disconnect();
            titleResizeObserver=null;titleMutationObserver=null;titleFittingBound=false;titleObservedWidth=-1;
            document.fonts?.removeEventListener?.('loadingdone',scheduleTitleFit);
            window.removeEventListener('resize',scheduleTitleFit);
            if(titleFitFrame)window.cancelAnimationFrame(titleFitFrame);
            titleFitFrame=0;
        }
        function fitCardTitles() {
            if(!grid?.isConnected){stopTitleFitting();return;}
            for(const title of grid.querySelectorAll('.shared-overview-card .dash-card-title')){
                title.title=title.textContent;
                title.style.removeProperty('font-size');
                const available=title.clientWidth;
                if(!available || !title.textContent)continue;
                const range=document.createRange();range.selectNodeContents(title);
                const maximum=parseFloat(window.getComputedStyle(title).fontSize);
                if(range.getBoundingClientRect().width<=available)continue;
                let low=0,high=maximum;
                // Measure the actual loaded font, including weight and kerning.
                // Only shrink; CSS remains the source of the normal font size.
                for(let step=0;step<12;step++){
                    const size=(low+high)/2;title.style.fontSize=`${size}px`;
                    if(range.getBoundingClientRect().width<=available)low=size;else high=size;
                }
                title.style.fontSize=`${Math.floor(low*100)/100}px`;
            }
        }
        function scheduleTitleFit() {
            if(titleFitFrame)return;
            titleFitFrame=window.requestAnimationFrame(()=>{titleFitFrame=0;fitCardTitles();});
        }
        function observeTitleFitting() {
            if(!grid?.isConnected || titleFittingBound)return;
            titleFittingBound=true;
            if(window.ResizeObserver){
                titleResizeObserver=new window.ResizeObserver(entries=>{
                    const width=entries[0]?.contentRect.width;
                    if(width!==titleObservedWidth){titleObservedWidth=width;scheduleTitleFit();}
                });titleResizeObserver.observe(grid);
            }else window.addEventListener('resize',scheduleTitleFit);
            if(window.MutationObserver){
                titleMutationObserver=new window.MutationObserver(records=>{
                    if(!grid.isConnected){stopTitleFitting();return;}
                    if(records.some(record=>grid.contains(record.target)))scheduleTitleFit();
                });
                // Observe removal as well as content changes, even when the
                // grid is hidden and its ResizeObserver size is already zero.
                titleMutationObserver.observe(grid.ownerDocument,{childList:true,subtree:true,characterData:true});
            }
            document.fonts?.addEventListener?.('loadingdone',scheduleTitleFit);
            document.fonts?.ready?.then(()=>{if(titleFittingBound)scheduleTitleFit();});
        }
        const normalizePreferenceIds = (values) => Array.isArray(values)
            ? values.map((item) => String(item || "").trim()).filter(Boolean)
            : [];

        function applyPreferenceState(preferences = {}) {
            state.preferences = preferences && typeof preferences === "object" ? preferences : {};
            const order = normalizePreferenceIds(state.preferences.cards_order);
            const hidden = new Set(normalizePreferenceIds(state.preferences.hidden_cards));
            const hasPinnedPreference = Array.isArray(state.preferences.pinned_cards);
            const pinned = new Set(hasPinnedPreference ? normalizePreferenceIds(state.preferences.pinned_cards) : []);
            // A former module tile can become several entity views. Carry its
            // preferences forward until each new view is customized independently.
            for(const card of cards()){
                const id=cardId(card),legacy=card.dataset.moduleCode;
                if(id!==legacy && order.includes(legacy) && !order.includes(id)){
                    order.splice(order.indexOf(legacy)+1,0,id);
                    if(hidden.has(legacy))hidden.add(id);
                    if(pinned.has(legacy))pinned.add(id);
                }
            }
            cards().forEach((card) => {
                const id = cardId(card);
                if (!id) {
                    return;
                }
                const newCard = !order.includes(id);
                if (newCard && defaultCardHidden(id, card)) {
                    hidden.add(id);
                }
                if (!canPinCard(id, card)) {
                    return;
                }
                if ((newCard || !hasPinnedPreference) && defaultCardPinned(id, card)) {
                    pinned.add(id);
                }
            });
            state.order = order;
            state.hidden = Array.from(hidden);
            state.pinned = Array.from(pinned);
            const savedLayout = String(state.preferences.layout_mode || "grid").trim().toLowerCase();
            state.layoutMode = savedLayout === "sidebar-right"
                ? "sidebar-right"
                : (savedLayout === "sidebar" || savedLayout === "sidebar-left" ? "sidebar-left" : "grid");
            state.sidebarDisplayMode = String(state.preferences.sidebar_display_mode || "").trim().toLowerCase() === "buttons"
                ? "buttons"
                : "cards";
            state.tilesCollapsed = defaultTilesExpanded && !state.tilesVisibilityChanged
                ? false
                : Boolean(state.preferences.tiles_collapsed);
        }

        async function loadPrefs() {
            await preferenceQueue.catch(()=>{});
            const version=++preferenceVersion,subject=preferenceSubject();
            if(subject!==loadedPreferenceSubject){loadedPreferenceSubject=subject;applyPreferenceState({});}
            let preferences = {};
            try {
                preferences = await loadPreferences(scope);
            } catch (_error) {
                return;
            }
            if(version!==preferenceVersion || subject!==preferenceSubject())return;
            applyPreferenceState(preferences);
            preparedPreferenceSubject=subject;
        }

        // Loading preferences and publishing cards are separate operations so a
        // caller can prepare its data concurrently and commit one complete view.
        function prepare() {
            const subject=preferenceSubject();
            if(preparedPreferenceSubject===subject)return Promise.resolve();
            if(preferencePreparation?.subject===subject)return preferencePreparation.promise;
            const preparation={subject,promise:null};
            preparation.promise=loadPrefs().finally(()=>{if(preferencePreparation===preparation)preferencePreparation=null;});
            preferencePreparation=preparation;
            return preparation.promise;
        }

        function reconcileCardContent(current,next) {
            if(current.nodeType!==next.nodeType || current.nodeName!==next.nodeName || current.id!==next.id){current.replaceWith(next);return;}
            if(current.nodeType===3){if(current.nodeValue!==next.nodeValue)current.nodeValue=next.nodeValue;return;}
            if(current.nodeType!==1)return;
            for(const attribute of Array.from(current.attributes))if(!next.hasAttribute(attribute.name))current.removeAttribute(attribute.name);
            for(const attribute of Array.from(next.attributes))if(current.getAttribute(attribute.name)!==attribute.value)current.setAttribute(attribute.name,attribute.value);
            const oldChildren=Array.from(current.childNodes),newChildren=Array.from(next.childNodes);
            for(let index=0;index<Math.max(oldChildren.length,newChildren.length);index++){
                if(!newChildren[index])oldChildren[index].remove();
                else if(!oldChildren[index])current.appendChild(newChildren[index]);
                else reconcileCardContent(oldChildren[index],newChildren[index]);
            }
        }

        function clearPlaceholder() {
            if(grid)Array.from(grid.children).filter(node=>!node.matches('[data-dashboard-card-id], [data-dashboard-section]')).forEach(node=>node.remove());
        }

        function renderCards(definitions = []) {
            if(!grid)return;
            clearPlaceholder();
            const existing=new Map(cards().map(card=>[cardId(card),card]));
            for(const definition of definitions){
                const markup=createDashboardCardMarkup(definition),id=String(definition.id || '');
                let card=existing.get(id);existing.delete(id);
                if(cardMarkup.get(card)===markup)continue;
                const template=document.createElement('template');template.innerHTML=markup;
                const next=template.content.firstElementChild;
                if(!card){card=next;grid.appendChild(card);}
                else {
                    // The editor owns placement, visibility and its overlay.
                    // Refresh only the data-owned content, retaining buttons and focus.
                    for(const name of ['shared-overview-card-heading','shared-overview-metrics','shared-overview-card-actions']){
                        reconcileCardContent(card.querySelector(`.${name}`),next.querySelector(`.${name}`));
                    }
                    for(const key of Object.keys(card.dataset))if(key!=='dashboardCardPinned' && !(key in next.dataset))delete card.dataset[key];
                    Object.assign(card.dataset,next.dataset);
                    for(const name of ['role','tabindex','aria-label','aria-disabled']){
                        if(next.hasAttribute(name))card.setAttribute(name,next.getAttribute(name));else card.removeAttribute(name);
                    }
                    for(const name of ['module-ghost','clickable'])card.classList.toggle(name,next.classList.contains(name));
                    const color=next.style.getPropertyValue('--dashboard-module-color');
                    if(color)card.style.setProperty('--dashboard-module-color',color);else card.style.removeProperty('--dashboard-module-color');
                }
                cardMarkup.set(card,markup);
            }
            existing.forEach(card=>card.remove());
            applyPreferenceState({...state.preferences,cards_order:state.order,hidden_cards:state.hidden,pinned_cards:state.pinned,
                layout_mode:state.layoutMode,sidebar_display_mode:state.sidebarDisplayMode,tiles_collapsed:state.tilesCollapsed});
            decorateCards();
        }

        async function persistPrefs() {
            const currentOrder = state.order.length
                ? state.order
                : cards().map((card) => cardId(card)).filter(Boolean);
            const next = {
                scope,
                cards_order: Array.from(new Set(currentOrder.map((item) => String(item || "").trim()).filter(Boolean))),
                hidden_cards: Array.from(new Set(state.hidden.map((item) => String(item || "").trim()).filter(Boolean))),
                pinned_cards: Array.from(new Set(state.pinned.map((item) => String(item || "").trim()).filter(Boolean))),
                layout_mode: state.layoutMode,
                sidebar_display_mode: state.sidebarDisplayMode,
                tiles_collapsed: state.tilesCollapsed,
            };
            const version=++preferenceVersion,subject=preferenceSubject();
            preferenceQueue=preferenceQueue.catch(()=>{}).then(async()=>{
                if(subject!==preferenceSubject())return;
                const saved = await savePreferences(next, scope);
                if(version===preferenceVersion && subject===preferenceSubject())applyPreferenceState(saved || next);
            });
            await preferenceQueue;
        }

        function syncOrderFromDom() {
            state.order = cards().map((card) => cardId(card)).filter(Boolean);
        }

        function applyOrder() {
            if (!(grid instanceof HTMLElement)) {
                return;
            }
            const rank = new Map(state.order.map((id, index) => [id, index]));
            const focused = grid.contains(document.activeElement) ? document.activeElement : null;
            const ordered=cards().sort((a, b) => (overviewOnly ? Number(isPinned(cardId(b), b)) - Number(isPinned(cardId(a), a)) : 0)
                || (rank.get(cardId(a)) ?? 1e9) - (rank.get(cardId(b)) ?? 1e9));
            const groups=sections();
            const place=(target,nodes)=>nodes.forEach((node,index)=>{if(target.children[index]!==node)target.insertBefore(node,target.children[index] || null);});
            if(groups.length) {
                grid.classList.add('shared-overview-grouped');
                const current=new Set(groups.map(group=>group.id));
                grid.querySelectorAll('[data-dashboard-section]').forEach(node=>{if(!current.has(node.dataset.dashboardSection))node.remove();});
                const orderedSections=[];
                for(const group of groups){
                    let section=Array.from(grid.querySelectorAll('[data-dashboard-section]')).find(node=>node.dataset.dashboardSection===group.id);
                    if(!section){section=document.createElement('section');section.className='shared-overview-section';section.dataset.dashboardSection=group.id;
                        section.innerHTML=`<div class="shared-overview-section-heading"><span class="shared-overview-section-icon">${window.NMPSharedIcons.markup(group.icon || 'building')}</span><h2></h2></div><div class="shared-overview-section-grid"></div>`;
                    }
                    const entityColor=window.NMPSharedIcons.color(group.color);
                    if(entityColor)section.style.setProperty('--entity-color',entityColor);else section.style.removeProperty('--entity-color');
                    if(section.querySelector('h2').textContent!==group.label)section.querySelector('h2').textContent=group.label;
                    const target=section.querySelector('.shared-overview-section-grid');
                    place(target,ordered.filter(card=>card.dataset.dashboardSectionId===group.id));
                    orderedSections.push(section);
                }
                place(grid,orderedSections);
            } else {
                place(grid,ordered);
                grid.querySelectorAll('[data-dashboard-section]').forEach(section=>section.remove());
                grid.classList.remove('shared-overview-grouped');
            }
            if(focused && document.activeElement!==focused)focused.focus({preventScroll:true});
        }

        function setHidden(id, hidden) {
            const next = new Set(state.hidden);
            if (hidden) {
                next.add(id);
            } else {
                next.delete(id);
            }
            state.hidden = Array.from(next);
        }

        function isPinned(id, card) {
            if (!canPinCard(id, card)) {
                return false;
            }
            if (state.pinned.includes(id)) {
                return true;
            }
            return !state.order.includes(id) && defaultCardPinned(id, card);
        }

        function setPinned(id, pinned) {
            const next = new Set(state.pinned);
            if (pinned) {
                next.add(id);
            } else {
                next.delete(id);
            }
            state.pinned = Array.from(next);
        }

        function renderOverlay(card) {
            const id = cardId(card);
            if (!id) {
                return;
            }
            const currentOverlay = card.querySelector(".dashboard-card-editor");
            if (!state.editing) {
                currentOverlay?.remove();
                return;
            }
            const hidden = state.hidden.includes(id);
            const active = Boolean(isCardActive(id, card));
            const activatable = Boolean(canToggleCardActive(id, card));
            const pinnable = Boolean(canPinCard(id, card));
            const pinned = isPinned(id, card);
            const signature = `${hidden ? "hidden" : "visible"}:${active ? "active" : "inactive"}:${activatable ? "activatable" : "fixed"}:${pinnable ? (pinned ? "pinned" : "unpinned") : "fixed"}`;
            if (currentOverlay instanceof HTMLElement && currentOverlay.dataset.signature === signature) {
                return;
            }
            currentOverlay?.remove();
            const overlay = document.createElement("div");
            overlay.className = "dashboard-card-editor";
            overlay.dataset.signature = signature;
            overlay.innerHTML = `
                ${createIconActionButtonMarkup({className:"dashboard-card-editor-btn " + (hidden ? "is-muted" : "is-visible"),
                    data:{dashboard_action:"visibility"},title:hidden ? "Afficher la tuile" : "Masquer la tuile",icon:"eye"})}
                ${activatable ? createIconActionButtonMarkup({className:"dashboard-card-editor-btn " + (active ? "is-power-on" : "is-power-off"),
                    data:{dashboard_action:"power"},title:active ? "Désactiver" : "Activer",icon:"power"}) : ""}
                ${pinnable ? `
                    <label class="dashboard-card-editor-pin" title="${overviewOnly ? 'Placer cette tuile dans vos favoris' : 'Afficher cette tuile meme quand un module est ouvert'}">
                        <input type="checkbox" data-dashboard-action="pin" ${pinned ? "checked" : ""}>
                        <span>${overviewOnly ? 'Favori' : 'Toujours afficher'}</span>
                    </label>
                ` : ""}
            `;
            card.appendChild(overlay);
        }

        function ensureEditDock() {
            if (editDock instanceof HTMLElement) {
                return editDock;
            }
            editDock = document.createElement("div");
            editDock.className = "dashboard-edit-dock";
            editDock.innerHTML = `
                <div>
                    <strong>Modification de l’interface</strong>
                    <span>Déplacez les tuiles et les menus. Enregistrement automatique par utilisateur. Menus : glisser-déposer ou Alt + flèches.</span>
                </div>
                ${supportsLayout && !overviewOnly ? `
                    <label class="dashboard-layout-choice">
                        <span>Disposition</span>
                        <select data-dashboard-layout-mode>
                            <option value="grid">Grille</option>
                            <option value="sidebar-left">Colonne a gauche</option>
                            <option value="sidebar-right">Colonne a droite</option>
                        </select>
                    </label>
                    <label class="dashboard-layout-choice" data-dashboard-sidebar-display-choice>
                        <span>Affichage lateral</span>
                        <select data-dashboard-sidebar-display-mode>
                            <option value="cards">Tuiles detaillees</option>
                            <option value="buttons">Boutons</option>
                        </select>
                    </label>
                ` : ""}
                <button class="toolbar-btn primary-btn dashboard-edit-done" type="button">Terminer</button>
            `;
            editDock.querySelector(".dashboard-edit-done")?.addEventListener("click", () => {
                setEditing(false).catch(() => {});
            });
            editDock.querySelector("[data-dashboard-layout-mode]")?.addEventListener("change", async (event) => {
                const selectedLayout = event.target instanceof HTMLSelectElement ? event.target.value : "grid";
                state.layoutMode = ["sidebar-left", "sidebar-right"].includes(selectedLayout)
                    ? selectedLayout
                    : "grid";
                await persistPrefs();
                decorateCards();
                onChanged({ action: "layout", layoutMode: state.layoutMode });
            });
            editDock.querySelector("[data-dashboard-sidebar-display-mode]")?.addEventListener("change", async (event) => {
                const selectedMode = event.target instanceof HTMLSelectElement ? event.target.value : "cards";
                state.sidebarDisplayMode = selectedMode === "buttons" ? "buttons" : "cards";
                await persistPrefs();
                decorateCards();
                onChanged({ action: "sidebar-display", sidebarDisplayMode: state.sidebarDisplayMode });
            });
            document.body.appendChild(editDock);
            return editDock;
        }

        function updateEditDock() {
            const dock = ensureEditDock();
            dock.hidden = !state.editing;
            const layoutSelect = dock.querySelector("[data-dashboard-layout-mode]");
            if (layoutSelect instanceof HTMLSelectElement) {
                layoutSelect.value = state.layoutMode;
            }
            const sidebarDisplayChoice = dock.querySelector("[data-dashboard-sidebar-display-choice]");
            if (sidebarDisplayChoice instanceof HTMLElement) {
                sidebarDisplayChoice.hidden = !supportsLayout || state.layoutMode === "grid";
            }
            const sidebarDisplaySelect = dock.querySelector("[data-dashboard-sidebar-display-mode]");
            if (sidebarDisplaySelect instanceof HTMLSelectElement) {
                sidebarDisplaySelect.value = state.sidebarDisplayMode;
            }
        }

        function decorateCards() {
            applyOrder();
            if (layoutTarget instanceof HTMLElement) {
                layoutTarget.dataset.dashboardLayout = overviewOnly ? "grid" : state.layoutMode;
                layoutTarget.dataset.dashboardSidebarDisplay = state.sidebarDisplayMode;
                layoutTarget.dataset.dashboardTilesCollapsed = String(state.tilesCollapsed);
            }
            if (tilesToggleButton) {
                const toggleContainer = state.layoutMode === "sidebar-right"
                    ? tilesToggleActionsContainer
                    : tilesToggleTitleContainer;
                if (toggleContainer && tilesToggleButton.parentElement !== toggleContainer) {
                    toggleContainer.append(tilesToggleButton);
                }
                const label = state.tilesCollapsed ? "Afficher les tuiles" : "Masquer les tuiles";
                tilesToggleButton.title = label;
                tilesToggleButton.setAttribute("aria-label", label);
                tilesToggleButton.setAttribute("aria-pressed", String(state.tilesCollapsed));
                tilesToggleButton.classList.toggle("is-collapsed", state.tilesCollapsed);
                tilesToggleButton.classList.toggle("is-sidebar-right", state.layoutMode === "sidebar-right");
                if (overviewOnly) tilesToggleButton.hidden = true;
            }
            cards().forEach((card) => {
                const id = cardId(card);
                const hidden = state.hidden.includes(id);
                const pinned = isPinned(id, card);
                card.classList.toggle("dashboard-card-editing", state.editing);
                card.classList.toggle("dashboard-card-hidden", hidden);
                card.classList.toggle("dashboard-card-pinned", pinned);
                card.dataset.dashboardCardPinned = pinned ? "true" : "false";
                card.draggable = state.editing;
                if(card.dataset.dashboardPrimaryAction)card.tabIndex=state.editing || card.getAttribute('aria-disabled')==='true'?-1:0;
                card.hidden = hidden && !state.editing;
                const favorite = card.querySelector('[data-dashboard-card-action="favorite"]');
                if (favorite) {
                    favorite.textContent = pinned ? "★ Favori" : "☆ Favori";
                    favorite.setAttribute("aria-pressed", String(pinned));
                    favorite.setAttribute("aria-label", `${pinned ? 'Retirer des favoris' : 'Ajouter aux favoris'} : ${card.querySelector('.dash-card-title')?.textContent || id}`);
                }
                renderOverlay(card);
            });
            grid.querySelectorAll('[data-dashboard-section]').forEach(section=>{
                section.hidden=(selectedSection!=='all' && selectedSection!==section.dataset.dashboardSection) || !Array.from(section.querySelectorAll('[data-dashboard-card-id]')).some(card=>!card.hidden);
            });
            if(overviewHead){
                let tabs=overviewHead.querySelector('.shared-overview-entity-tabs');
                const groups=sections();
                if(groups.length){
                    if(!tabs){tabs=document.createElement('div');tabs.className='shared-overview-entity-tabs';tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Filtrer les entités');overviewHead.appendChild(tabs);}
                    if(selectedSection!=='all' && !groups.some(group=>group.id===selectedSection))selectedSection='all';
                    const signature=JSON.stringify(groups.map(group=>[group.id,group.label]));
                    if(tabs.dataset.signature!==signature){tabs.replaceChildren();tabs.dataset.signature=signature;
                        for(const group of [{id:'all',label:'Toutes les entités'},...groups]){const button=document.createElement('button');button.type='button';button.className='toolbar-btn';button.textContent=group.label;button.dataset.overviewEntity=group.id;button.addEventListener('click',()=>setSection(group.id));tabs.appendChild(button);}
                    }
                    tabs.querySelectorAll('button').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.overviewEntity===selectedSection)));
                }else tabs?.remove();
                let highlights=overviewHead.querySelector('.shared-overview-highlights');
                if(!highlights){highlights=document.createElement('div');highlights.className='shared-overview-highlights';overviewHead.appendChild(highlights);}
                const items=(options.getHighlights?.() || []).filter(item=>selectedSection==='all' || item.sectionId===selectedSection).slice(0,4);
                highlights.hidden=!items.length;highlights.replaceChildren();
                if(items.length){const title=document.createElement('strong');title.textContent='À votre attention';highlights.appendChild(title);
                    for(const item of items){const button=document.createElement('button');button.type='button';button.className='toolbar-btn';button.textContent=item.label;button.addEventListener('click',()=>Promise.resolve(options.onCardAction?.(item.id,item.action)).catch(reportActionError));highlights.appendChild(button);}
                }
            }
            updateEditDock();
            if (overviewOnly) {
                grid.hidden = workspaceActive;
                if (overviewHead) overviewHead.hidden = workspaceActive;
                if (editDock) editDock.hidden = workspaceActive || !state.editing;
            }
            observeTitleFitting();fitCardTitles();
        }

        function setSection(id = 'all') {
            if(id!=='all' && !sections().some(section=>section.id===id))return false;
            selectedSection=id;decorateCards();options.onSectionChanged?.(id);return true;
        }

        async function refresh() {
            await loadPrefs();
            decorateCards();
        }

        async function setEditing(editing) {
            await options.onEditingChanged?.(Boolean(editing));
            state.editing = Boolean(editing);
            if (editButton) {
                editButton.classList.toggle("active", state.editing);
            }
            if (state.editing) {
                await loadPrefs();
            }
            decorateCards();
            onChanged({ action: "editing", editing: state.editing });
        }

        async function toggleEditing() {
            await setEditing(!state.editing);
        }

        function bind() {
            if (editButton) {
                editButton.addEventListener("click", () => {
                    toggleEditing().catch(() => {});
                });
            }
            if (!(grid instanceof HTMLElement)) {
                return;
            }
            tilesToggleButton?.addEventListener("click", async () => {
                const nextCollapsed = !state.tilesCollapsed;
                const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
                if (nextCollapsed && layoutTarget instanceof HTMLElement && !reducedMotion) {
                    layoutTarget.classList.add("dashboard-tiles-collapsing");
                    await new Promise((resolve) => window.setTimeout(resolve, 380));
                    layoutTarget.classList.remove("dashboard-tiles-collapsing");
                }
                state.tilesCollapsed = nextCollapsed;
                state.tilesVisibilityChanged = true;
                decorateCards();
                await persistPrefs();
                onChanged({ action: "tiles-visibility", collapsed: state.tilesCollapsed });
            });
            grid.addEventListener('keydown',event=>{
                if(state.editing || event.repeat || !['Enter',' '].includes(event.key) || !event.target.matches?.('[data-dashboard-primary-action]'))return;
                event.preventDefault();event.target.click();
            });
            grid.addEventListener("click", async (event) => {
                const targetElement=event.target instanceof Element?event.target:null;
                const explicitAction=targetElement?.closest('[data-dashboard-card-action]');
                const cardAction=explicitAction || (!targetElement?.closest('button,a,input,select,textarea,[contenteditable="true"]')?targetElement?.closest('[data-dashboard-primary-action]'):null);
                if (cardAction && !cardAction.disabled && cardAction.getAttribute('aria-disabled')!=='true' && !state.editing) {
                    event.preventDefault(); event.stopPropagation();
                    const card = cardAction.closest("[data-dashboard-card-id]");
                    if (cardAction.dataset.dashboardCardAction === "favorite") {
                        cardAction.disabled = true;
                        try { setPinned(cardId(card), !isPinned(cardId(card), card)); await persistPrefs(); decorateCards(); }
                        catch (error) { reportActionError(error); }
                        finally { cardAction.disabled = false; }
                    } else {
                        cardAction.disabled = true;
                        try { await options.onCardAction?.(cardId(card), cardAction.dataset.dashboardCardAction || cardAction.dataset.dashboardPrimaryAction); }
                        catch (error) { reportActionError(error); }
                        finally { cardAction.disabled = false; }
                    }
                    return;
                }
                if (!state.editing) {
                    return;
                }
                const target = event.target;
                if (!(target instanceof Element)) {
                    return;
                }
                const actionButton = target.closest("[data-dashboard-action]");
                if (!(actionButton instanceof HTMLButtonElement)) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                const card = actionButton.closest("[data-dashboard-card-id]");
                const id = card instanceof HTMLElement ? cardId(card) : "";
                if (!id) {
                    return;
                }
                const action = String(actionButton.dataset.dashboardAction || "").trim();
                if (action === "visibility") {
                    setHidden(id, !state.hidden.includes(id));
                    await persistPrefs();
                    decorateCards();
                    onChanged({ action, id });
                    return;
                }
                if (action === "power" && toggleCardActive && canToggleCardActive(id, card)) {
                    actionButton.disabled = true;
                    try {
                        await toggleCardActive(id, card);
                        onChanged({ action, id });
                    } finally {
                        actionButton.disabled = false;
                    }
                }
            });
            grid.addEventListener("change", async (event) => {
                if (!state.editing) {
                    return;
                }
                const target = event.target;
                if (!(target instanceof HTMLInputElement) || String(target.dataset.dashboardAction || "") !== "pin") {
                    return;
                }
                const card = target.closest("[data-dashboard-card-id]");
                const id = card instanceof HTMLElement ? cardId(card) : "";
                if (!id || !canPinCard(id, card)) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                setPinned(id, target.checked);
                await persistPrefs();
                decorateCards();
                onChanged({ action: "pin", id });
            });
            grid.addEventListener("dragstart", (event) => {
                if (!state.editing) {
                    event.preventDefault();
                    return;
                }
                const card = event.target instanceof Element ? event.target.closest("[data-dashboard-card-id]") : null;
                const id = card instanceof HTMLElement ? cardId(card) : "";
                if (!id) {
                    event.preventDefault();
                    return;
                }
                state.draggingId = id;
                card.classList.add("dashboard-card-dragging");
                event.dataTransfer?.setData("text/plain", id);
            });
            grid.addEventListener("dragover", (event) => {
                if (!state.editing || !state.draggingId) {
                    return;
                }
                const targetCard = event.target instanceof Element ? event.target.closest("[data-dashboard-card-id]") : null;
                if (!(targetCard instanceof HTMLElement) || cardId(targetCard) === state.draggingId) {
                    return;
                }
                event.preventDefault();
                const dragging = cards().find((card) => cardId(card) === state.draggingId);
                if (!(dragging instanceof HTMLElement)) {
                    return;
                }
                if(dragging.dataset.dashboardSectionId!==targetCard.dataset.dashboardSectionId)return;
                const rect = targetCard.getBoundingClientRect();
                const after = event.clientY > rect.top + rect.height / 2 || event.clientX > rect.left + rect.width / 2;
                targetCard.parentElement.insertBefore(dragging, after ? targetCard.nextSibling : targetCard);
            });
            grid.addEventListener("dragend", async () => {
                cards().forEach((card) => card.classList.remove("dashboard-card-dragging"));
                if (!state.editing || !state.draggingId) {
                    state.draggingId = "";
                    return;
                }
                state.draggingId = "";
                syncOrderFromDom();
                await persistPrefs();
                decorateCards();
                onChanged({ action: "order" });
            });
        }

        if (overviewOnly && grid) {
            grid.classList.add("shared-overview-grid");
            overviewHead = document.createElement("section"); overviewHead.className = "shared-overview-head";
            overviewHead.innerHTML = `<div><h2>Vue d’ensemble</h2><p class="muted">Vos services par entité. Les informations utiles, au bon endroit.</p></div>`;
            grid.before(overviewHead);
        }
        bind();
        return {
            refresh,
            prepare,
            renderCards,
            reset() {
                preferenceVersion++;preparedPreferenceSubject=null;loadedPreferenceSubject=null;preferencePreparation=null;
                state.editing=false;state.tilesVisibilityChanged=false;selectedSection='all';applyPreferenceState({});
                grid?.replaceChildren();grid?.removeAttribute('aria-busy');
                overviewHead?.querySelector('[data-dashboard-loading]')?.remove();
                decorateCards();
            },
            setLoading(loading) {
                grid?.setAttribute('aria-busy',String(Boolean(loading)));
                let status=overviewHead?.querySelector('[data-dashboard-loading]');
                if(loading && !cards().length && overviewHead && !status){
                    clearPlaceholder();
                    status=document.createElement('p');status.dataset.dashboardLoading='';status.className='muted';
                    status.setAttribute('role','status');status.textContent='Chargement de la vue d’ensemble…';overviewHead.appendChild(status);
                }
                if(!loading)status?.remove();
            },
            decorateCards,
            setSection,
            setWorkspaceActive(active) {
                workspaceActive = Boolean(active);
                if (workspaceActive) {state.editing = false;options.onEditingChanged?.(false);}
                decorateCards();
            },
            setEditing,
            toggleEditing,
            isEditing: () => state.editing,
        };
    }

    function createEmbeddedFrameLoader(options = {}) {
        const frame = options.frame instanceof HTMLIFrameElement ? options.frame : null;
        const onLoadingChange = typeof options.onLoadingChange === "function" ? options.onLoadingChange : () => {};
        let frameLoading = false;
        let contentLoading = false;
        let reportedLoading = false;

        function reportLoading() {
            const next = frameLoading || contentLoading;
            if (reportedLoading === next) return;
            reportedLoading = next;
            onLoadingChange(next);
        }

        function setFrameLoading(nextLoading) {
            frameLoading = Boolean(nextLoading);
            reportLoading();
        }

        function complete() {
            setFrameLoading(false);
        }

        frame?.addEventListener("load", complete);
        frame?.addEventListener("error", complete);

        return {
            load(source) {
                const url = String(source || frame?.dataset.src || "").trim();
                if (!frame || !url) return;
                setFrameLoading(true);
                frame.src = url;
            },
            reload() {
                if (!frame?.contentWindow) return;
                setFrameLoading(true);
                frame.contentWindow.location.reload();
            },
            setContentLoading(nextLoading) {
                contentLoading = Boolean(nextLoading);
                reportLoading();
            },
            destroy() {
                frame?.removeEventListener("load", complete);
                frame?.removeEventListener("error", complete);
                frameLoading = false;
                contentLoading = false;
                reportLoading();
            },
        };
    }

    function createEmbeddedLoadingReporter(options = {}) {
        const messageType = String(options.messageType || "").trim();
        let pendingRequests = 0;

        function publish() {
            if (!messageType || window.parent === window) return;
            window.parent.postMessage({ type: messageType, loading: pendingRequests > 0 }, window.location.origin);
        }

        return {
            begin() {
                pendingRequests += 1;
                if (pendingRequests === 1) publish();
                let completed = false;
                return () => {
                    if (completed) return;
                    completed = true;
                    pendingRequests = Math.max(0, pendingRequests - 1);
                    if (!pendingRequests) publish();
                };
            },
        };
    }

    const LOCAL_UI_THEME_STORAGE_KEY = "nmp_ui_theme";
    let activeThemeConfig = null;

    function normalizeThemeKey(theme) {
        return String(theme || "").trim().toLowerCase() === "dark" ? "dark" : "light";
    }

    function getLocalUiTheme(config = null) {
        return normalizeThemeKey(userUiTheme || config?.ui_theme || "light");
    }

    function resolveLocalUiConfig(config) {
        const baseConfig = config || {};
        return {
            ...baseConfig,
            local_ui_theme: getLocalUiTheme(baseConfig),
        };
    }

    function setLocalUiTheme(theme, config = null) {
        userUiTheme = normalizeThemeKey(theme);
        applyThemeConfig(resolveLocalUiConfig(config || activeThemeConfig));
        const token = String(window.localStorage?.getItem("nmp_token") || "").trim();
        if (token) {
            requestPreference("/user-preferences/interface/theme", {
                method: "PUT",
                body: JSON.stringify({ theme: userUiTheme }),
            }).catch(() => {});
        }
    }

    function restoreUserThemePreference() {
                const token = String(window.localStorage?.getItem("nmp_token") || "").trim();
                if (!token) return Promise.resolve();
                return requestPreference("/user-preferences/interface/theme")
                    .then((payload) => {
                        if (String(window.localStorage?.getItem("nmp_token") || "").trim() === token && payload?.theme) {
                            userUiTheme = normalizeThemeKey(payload.theme);
                            applyThemeConfig(resolveLocalUiConfig(activeThemeConfig));
                        }
                    }).catch(() => {});
    }

    function toggleLocalUiTheme(config = null) {
        const current = getLocalUiTheme(config);
        const nextTheme = current === "dark" ? "light" : "dark";
        setLocalUiTheme(nextTheme, config);
        return nextTheme;
    }

    function updateThemeToggleButton(button, theme) {
        if (!(button instanceof HTMLElement)) {
            return;
        }
        const normalized = normalizeThemeKey(theme);
        const nextTheme = normalized === "dark" ? "light" : "dark";
        const icon = normalized === "dark" ? "☀" : "☾";
        const label = normalized === "dark" ? "Theme sombre actif" : "Theme clair actif";
        button.dataset.theme = normalized;
        button.innerHTML = `<span class="theme-toggle-icon" aria-hidden="true">${icon}</span>`;
        button.setAttribute("aria-label", `${label}. Basculer vers le theme ${nextTheme === "dark" ? "sombre" : "clair"}`);
        button.title = `Basculer vers le theme ${nextTheme === "dark" ? "sombre" : "clair"}`;
    }

    function createThemeToggleController(options = {}) {
        const button = options.button;
        const getTheme = typeof options.getTheme === "function" ? options.getTheme : () => document.documentElement.dataset.uiTheme;
        const onToggle = typeof options.onToggle === "function" ? options.onToggle : null;
        if (!(button instanceof HTMLElement) || !onToggle) {
            return null;
        }
        const refresh = () => updateThemeToggleButton(button, getTheme());
        button.addEventListener("click", async () => {
            const previousTheme = normalizeThemeKey(getTheme());
            const nextTheme = previousTheme === "dark" ? "light" : "dark";
            button.disabled = true;
            updateThemeToggleButton(button, nextTheme);
            try {
                await onToggle(nextTheme);
                refresh();
            } catch (_error) {
                updateThemeToggleButton(button, previousTheme);
            } finally {
                button.disabled = false;
            }
        });
        refresh();
        return { refresh };
    }

    function createProfileMenuController(options = {}) {
        const button = options.button;
        const panel = options.panel;
        const state = options.state || {};
        const closePeers = typeof options.closePeers === "function" ? options.closePeers : () => {};
        const getUiConfig = typeof options.getUiConfig === "function" ? options.getUiConfig : () => null;
        const onThemeChanged = typeof options.onThemeChanged === "function" ? options.onThemeChanged : () => {};
        const onDashboardEdit = typeof options.onDashboardEdit === "function" ? options.onDashboardEdit : null;
        const canDashboardEdit = typeof options.canDashboardEdit === "function" ? options.canDashboardEdit : () => true;
        const onLogout = typeof options.onLogout === "function" ? options.onLogout : null;
        const escapeHtml = typeof options.escapeHtml === "function"
            ? options.escapeHtml
            : (value) => String(value || "")
                .replaceAll("&", "&amp;")
                .replaceAll("<", "&lt;")
                .replaceAll(">", "&gt;")
                .replaceAll('"', "&quot;")
                .replaceAll("'", "&#039;");
        const createMenuButton = typeof options.createMenuButton === "function"
            ? options.createMenuButton
            : window.NMPSharedMenu?.createMenuButton;

        if (!(button instanceof HTMLElement) || !(panel instanceof HTMLElement) || typeof createMenuButton!=='function') {
            return null;
        }

        function renderLabel() {
            const label = String(state.sessionLabel || state.sessionSubject || "-").trim() || "-";
            button.textContent = label;
        }

        function close() {
            panel.hidden = true;
            button.setAttribute("aria-expanded", "false");
        }

        function markup() {
            const theme = getLocalUiTheme(getUiConfig());
            const themeLabel = theme === "dark" ? "Sombre" : "Clair";
            const icons = {
                account: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
                theme: '<path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/>',
                dashboard: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
                logout: '<path d="M9 21H4V3h5m5 5 5 4-5 4m-6-4h13"/>',
            };
            const item = (label, action, icon, hint = "") => createMenuButton(label, action, hint)
                .replace('<span>', `<svg class="profile-menu-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[icon]}</svg><span>`)
                .replace('class="context-menu-item"', `class="context-menu-item${icon === "logout" ? " danger" : ""}"`);
            const dashboardEdit = onDashboardEdit && canDashboardEdit()
                ? item("Modifier l’interface", "profile:dashboard-edit", "dashboard")
                : "";
            const logout = onLogout
                ? item("Se déconnecter", "profile:logout", "logout")
                : "";
            return `
                <div class="context-menu-group">
                    ${item("Mon compte", "profile:account", "account")}
                    ${item("Thème", "profile:theme-toggle", "theme", themeLabel)}
                    ${dashboardEdit}
                </div>
                ${logout ? `<div class="context-menu-group">${logout}</div>` : ""}
            `;
        }

        function open() {
            if (!panel.hidden) {
                close();
                return;
            }
            closePeers();
            panel.innerHTML = markup();
            panel.classList.add("shared-profile-menu");
            panel.hidden = false;
            document.dispatchEvent(new CustomEvent("nmp:context-menu-open", { detail: { source: panel } }));
            button.setAttribute("aria-expanded", "true");
            positionAnchoredPanel(panel, button, true);
        }

        button.addEventListener("click", (event) => {
            event.stopPropagation();
            open();
        });

        panel.addEventListener("click", async (event) => {
            const actionButton = event.target?.closest?.("[data-action]");
            if (!actionButton || actionButton.disabled) {
                return;
            }
            const action = String(actionButton.dataset.action || "");
            close();
            if (action === "profile:account") {
                createChildModal({ title: "Mon compte", bodyMarkup: createFormSectionMarkup({ title: "Profil", fields: [
                    createFieldMarkup({ key: "account_label", label: "Nom", value: state.sessionLabel || state.sessionSubject || "", readOnly: true }),
                    createFieldMarkup({ key: "account_subject", label: "Identifiant", value: state.sessionSubject || "", readOnly: true }),
                ] }) });
                return;
            }
            if (action === "profile:theme-toggle") {
                toggleLocalUiTheme(getUiConfig());
                onThemeChanged();
                return;
            }
            if (action === "profile:dashboard-edit" && onDashboardEdit && canDashboardEdit()) {
                await onDashboardEdit();
                return;
            }
            if (action === "profile:logout" && onLogout) {
                await onLogout();
            }
        });

        renderLabel();
        return {
            close,
            open,
            renderLabel,
            contains: (target) => panel.contains(target) || button.contains(target),
            isOpen: () => !panel.hidden,
        };
    }

    function applyEnvironmentBanner(label) {
        const root = document.documentElement;
        let banner = document.getElementById?.("runtime-environment-banner");
        const text = String(label || "").trim();
        if (!text) {
            banner?.remove();
            delete root.dataset.runtimeEnvironment;
            return;
        }
        if (!document.body?.prepend) return;
        if (!banner) {
            banner = document.createElement("aside");
            banner.id = "runtime-environment-banner";
            banner.className = "runtime-environment-banner";
            banner.setAttribute("role", "status");
            document.body.prepend(banner);
        }
        banner.textContent = text;
        root.dataset.runtimeEnvironment = "development";
    }

    function applyThemeConfig(config) {
        activeThemeConfig = config || null;
        applyEnvironmentBanner(config?.environment_label);
        const root = document.documentElement;
        const themeKey = normalizeThemeKey((config && (config.local_ui_theme || config.ui_theme)) || "light");
        const palettes = (config && config.theme_palettes) || {};
        const colors = palettes[themeKey] || (config && config.theme_colors) || {};
        root.dataset.uiTheme = themeKey;
        const hoverBase = colors.interaction_hover_bg || colors.control_hover_bg || colors.nav_active_bg;
        const mapped = {
            "--bg": colors.app_bg,
            "--surface": colors.surface_bg,
            "--panel": colors.panel_bg,
            "--panel-hover": colors.panel_hover_bg,
            "--text": colors.text_primary,
            "--text-secondary": colors.text_secondary,
            "--muted": colors.text_muted,
            "--line": colors.placeholder_border || colors.line_soft,
            "--accent": colors.accent_primary || colors.button_global_bg || colors.nav_active_bg,
            "--accent-strong": colors.interaction_hover_border || colors.control_hover_border || colors.button_global_bg || colors.nav_active_bg,
            "--accent-deep": colors.interaction_hover_fg || colors.control_hover_fg || colors.text_primary,
            "--interaction-hover-bg": hoverBase,
            "--interaction-hover-bg-top": colors.interaction_hover_bg_top
                || (hoverBase ? `color-mix(in srgb, ${hoverBase} 82%, white 18%)` : ""),
            "--interaction-hover-fg": colors.interaction_hover_fg || colors.control_hover_fg || colors.text_primary,
            "--interaction-hover-border": colors.interaction_hover_border || colors.control_hover_border || colors.nav_active_bg,
            "--interaction-selected-bg": colors.interaction_selected_bg || colors.tree_select_bg || colors.nav_active_bg,
            "--interaction-selected-fg": colors.interaction_selected_fg || colors.tree_fg || colors.text_primary,
            "--interaction-selected-border": colors.interaction_selected_border || colors.control_hover_border || colors.nav_active_bg,
            "--success": colors.success_bg || colors.button_active_bg,
            "--control-bg": colors.control_bg || colors.button_inactive_bg,
            "--control-fg": colors.control_fg || colors.button_inactive_fg,
            "--control-border": colors.control_border || colors.placeholder_border || colors.line_soft,
            "--control-hover-bg": colors.interaction_hover_bg || colors.control_hover_bg || colors.nav_active_bg,
            "--control-hover-fg": colors.interaction_hover_fg || colors.control_hover_fg || colors.text_primary,
            "--control-hover-border": colors.interaction_hover_border || colors.control_hover_border || colors.nav_active_bg,
            "--tree-bg": colors.tree_bg,
            "--tree-fg": colors.tree_fg,
            "--tree-heading-bg": colors.tree_heading_bg,
            "--tree-heading-fg": colors.tree_heading_fg,
            "--tree-hover-bg": colors.interaction_hover_bg || colors.control_hover_bg || colors.nav_active_bg,
            "--tree-selected-bg": colors.interaction_selected_bg || colors.tree_select_bg || colors.nav_active_bg,
            "--tree-selected-border": colors.interaction_selected_border || colors.control_hover_border || colors.nav_active_bg,
        };
        Object.entries(mapped).forEach(([name, value]) => {
            if (value) {
                root.style.setProperty(name, value);
            } else {
                // Missing configuration returns to the active CSS palette;
                // never retain a previous user's or theme's inline overrides.
                root.style.removeProperty(name);
            }
        });
    }

    function monitoringTypeIconMarkup(typeCode, label) {
        const typeKey = `${String(typeCode || "")} ${String(label || "")}`
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase();
        const icon = (content) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${content}</svg>`;

        if (/(wifi|wi-fi|sans fil)/.test(typeKey)) return icon('<path d="M3.5 9.5a12 12 0 0 1 17 0"/><path d="M6.6 12.6a7.6 7.6 0 0 1 10.8 0"/><path d="M9.7 15.7a3.2 3.2 0 0 1 4.6 0"/><circle cx="12" cy="19" r=".8" fill="currentColor" stroke="none"/>');
        if (/(serveur|server)/.test(typeKey)) return icon('<rect x="4" y="3.5" width="16" height="7" rx="1.5"/><rect x="4" y="13.5" width="16" height="7" rx="1.5"/><path d="M7 7h.01M7 17h.01M10 7h6M10 17h6"/>');
        if (/(switch|commutateur)/.test(typeKey)) return icon('<rect x="3" y="7" width="18" height="10" rx="2"/><path d="M6 11h.01M9 11h.01M12 11h.01M15 11h.01M18 11h.01M6 14h12"/>');
        if (/(camera|cam\b|video)/.test(typeKey)) return icon('<path d="M4 7.5h11a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2Z"/><path d="m17 10 4-2v8l-4-2Z"/><circle cx="9.5" cy="12" r="2"/>');
        if (/(toip|teleph|telephone|phone)/.test(typeKey)) return icon('<path d="M7.2 3.5 4.8 5.2c-.8.6-1.1 1.6-.7 2.5 2 5 5.8 8.8 10.8 10.8.9.4 1.9.1 2.5-.7l1.7-2.4-3.8-2.5-1.5 1.5a12.4 12.4 0 0 1-4.1-4.1l1.5-1.5Z"/>');
        if (/(minilide|box|boitier|appliance)/.test(typeKey)) return icon('<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="7" y="8" width="10" height="5" rx="1"/><path d="M8 16h.01M12 16h.01M16 16h.01"/>');
        if (/(routeur|router|pare-feu|firewall)/.test(typeKey)) return icon('<path d="M4 9h16v8H4z"/><path d="m8 6-3 3 3 3M16 6l3 3-3 3M8 13h.01M12 13h.01M16 13h.01"/>');
        return icon('<path d="M5 6h14v12H5z"/><path d="M8 10h.01M12 10h.01M16 10h.01M8 14h8"/>');
    }

    function createMonitoringTypeControlMarkup(item = {}) {
        const typeCode = String(item.typeCode || item.type_code || "").trim();
        const label = String(item.label || typeCode || "Type").trim();
        const running = Boolean(item.running);
        const online = Number(item.online || 0);
        const offline = Number(item.offline || 0);
        const escapedTypeCode = defaultEscape(typeCode);
        const escapedLabel = defaultEscape(label);
        const action = running ? "Arrêter" : "Démarrer";
        return `
            <div class="monitoring-type-control is-${running ? "running" : "stopped"}">
                <button class="monitoring-type-filter" type="button" data-monitoring-type-action="filter" data-monitoring-type-code="${escapedTypeCode}" title="Afficher les ${escapedLabel}">
                    <span class="monitoring-type-copy"><strong>${escapedLabel}</strong></span>
                </button>
                <div class="monitoring-type-stats" aria-label="Filtres de statut ${escapedLabel}">
                    <button class="monitoring-type-stat is-online" type="button" data-monitoring-type-action="status-filter" data-monitoring-type-code="${escapedTypeCode}" data-monitoring-status="online" title="Afficher les ${online} ${escapedLabel} en ligne">${online} en ligne</button>
                    <button class="monitoring-type-stat is-offline" type="button" data-monitoring-type-action="status-filter" data-monitoring-type-code="${escapedTypeCode}" data-monitoring-status="offline" title="Afficher les ${offline} ${escapedLabel} hors ligne">${offline} hors ligne</button>
                </div>
                <button class="monitoring-type-icon monitoring-type-icon-toggle" type="button" data-monitoring-type-action="toggle" data-monitoring-type-code="${escapedTypeCode}" title="${action} le monitoring ${escapedLabel}" aria-label="${action} le monitoring ${escapedLabel}" aria-pressed="${running ? "true" : "false"}">${monitoringTypeIconMarkup(typeCode, label)}</button>
            </div>
        `;
    }

    window.NMPSharedUi = {
        closeTopMenu,
        openTopMenu,
        applyThemeConfig,
        createFieldMarkup,
        createActionButtonMarkup,
        createIconActionButtonMarkup,
        createSettingsActionButtonMarkup,
        createModalActionsMarkup,
        webServer: {
            buildSettingsMarkup: buildWebServerSettingsMarkup,
            parseSettingsForm: parseWebServerSettingsForm,
        },
        formControls: {
            createIconPickerMarkup,
            updateIconPickerColor,
            enhanceFormControls,
            setReadOnly: setControlsReadOnly,
            setFieldSuggestions,
            createFieldMarkup,
            createFormSectionMarkup,
            createConditionalFieldsMarkup,
            refreshConditionalFields,
            createListColorEditorMarkup,
            readListColorEditor,
            createFeedbackMarkup,
            setFeedbackState,
            setFormErrors,
            runSubmission: runFormSubmission,
            createController: createFormController,
            createActionButtonMarkup,
            createIconActionButtonMarkup,
            createSettingsActionButtonMarkup,
            createModalActionsMarkup,
        },
        progress: {render:showOperationProgress, createModal:createProgressModal},
        notifications: {show:showNotification, dismiss:dismissNotification, clear:clearNotifications},
        dialogs: {
            alert: showAlertDialog,
            choice: showChoiceDialog,
            prompt: showPromptDialog,
            showChoice: showChoiceDialog,
            showConfirm: showConfirmDialog,
            showPrompt: showPromptDialog,
            showAlert: showAlertDialog,
            reportActionError,
        },
        credentialDialogs: {
            promptSessionPassword: promptCredentialSessionPassword,
            requestWithSessionPassword: requestWithCredentialSessionPassword,
            showPassword: showRevealedCredentialPassword,
        },
        tableTools: {
            compareValues: compareTreeViewValues,
            updateSearchVisibility,
            filterAndSortRows,
            bindHeaderSort,
            normalizeSearchText,
        },
        shell: {
            createLegendMarkup,
            createRecordPreview, createRecordPreviewMarkup,
            openContextMenu: showSharedContextMenu,
            closeContextMenu: closeSharedContextMenu,
            replaceContent: replaceSharedContent,
            registerViewDisposer,
            captureViewState,
            restoreViewState,
            isBusy: dialogHasBusyForms,
            createPageShell,
            applyThemeConfig,
            createModalController,
            resolvePresentation: resolveSurfacePresentation,
            createChildModal,
            createTopMenuController,
        },
        theme: {
            createThemeToggleController,
            updateThemeToggleButton,
            getLocalUiTheme,
            resolveLocalUiConfig,
            setLocalUiTheme,
            toggleLocalUiTheme,
            restorePreference: restoreUserThemePreference,
        },
        profileMenu: {
            createController: createProfileMenuController,
        },
        batchActions: {
            confirm: confirmBatchAction,
        },
        inventory: {createActionsMarkup: createInventoryActionsMarkup},
        treeView: {
            resolveListValueColor,
            SharedTreeView,
            fitColumnWidths: fitTreeColumnWidths,
            getUserScope: () => treeViewUserScope || "anonymous",
            setUserScope: (subject) => {
                treeViewUserScope = String(subject || "").trim().toLowerCase();
                void restoreUserThemePreference();
            },
            buildQuickFiltersMarkup: buildTreeViewQuickFiltersMarkup,
            buildSectionMarkup: buildTreeViewSectionMarkup,
        },
        dashboard: {
            entityViews: dashboardEntityViews,
            createIndicatorEditorMarkup: createDashboardIndicatorEditorMarkup,
            readIndicators: readDashboardIndicators,
            createEditor: createDashboardEditor,
            createCardMarkup: createDashboardCardMarkup,
            normalizeMetric: normalizeDashboardMetric,
        },
        embeddedFrame: {
            createLoader: createEmbeddedFrameLoader,
            createLoadingReporter: createEmbeddedLoadingReporter,
        },
        listValues: {
            options: listValueOptions,
            label: (field, value) => String(Object.hasOwn(field?.option_labels || {}, String(value ?? ""))
                ? field.option_labels[String(value ?? "")] : (value ?? "")),
        },
        monitoringControls: {
            createTypeControlMarkup: createMonitoringTypeControlMarkup,
        },
    };
for (const form of Array.from(document.querySelectorAll?.("[data-shared-form-controls]") || [])) enhanceFormControls(form);
})();
