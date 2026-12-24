(function () {
    function normalizeErrorMessage(defaultNormalize, message) {
        if (typeof defaultNormalize === "function") {
            return defaultNormalize(message);
        }
        return String(message || "").trim() || "Erreur d'import.";
    }

    function normalizeImportHttpError(response, detail, normalize) {
        const status = Number(response?.status || 0);
        const rawDetail = String(detail || "").trim();
        if (status === 413) {
            return "Le fichier est trop volumineux pour etre importe.";
        }
        if (status === 422) {
            return normalize(rawDetail || "Le fichier ou le mapping contient une valeur invalide.");
        }
        if (status >= 500) {
            const suffix = rawDetail && rawDetail !== `${response.status} ${response.statusText}`
                ? ` Detail: ${normalize(rawDetail)}`
                : "";
            return `L'import a rencontre une erreur serveur. Verifie le fichier, le mapping des colonnes et reessaie.${suffix}`;
        }
        return normalize(rawDetail || `${response.status} ${response.statusText}`);
    }

    function resolveFilename(disposition, fallback) {
        const raw = String(disposition || "");
        const match = raw.match(/filename=\"?([^\";]+)\"?/i);
        if (match && match[1]) {
            return String(match[1]);
        }
        return String(fallback || "export.csv");
    }

    function exportFilename(value, fallback = "export.csv") {
        const name = String(value || "").trim().replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").replace(/[. ]+$/, "");
        const safeName = name || fallback;
        return /\.csv$/i.test(safeName) ? safeName : `${safeName}.csv`;
    }

    async function saveExportBlob(blob, filename, destination = null) {
        const sharedDownload = window.NMPSharedDownload;
        if (typeof sharedDownload?.saveBlob === "function") {
            return sharedDownload.saveBlob(blob, filename, destination);
        }
        if (destination || typeof sharedDownload?.triggerBrowserDownload !== "function") {
            throw new Error("Telechargement indisponible.");
        }
        sharedDownload.triggerBrowserDownload(blob, filename);
        return filename;
    }

    function escapeHtml(value) {
        return String(value || "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    function escapeAttribute(value) {
        return escapeHtml(value).replaceAll("`", "&#96;");
    }

    async function parseErrorResponse(response) {
        let detail = `${response.status} ${response.statusText}`;
        try {
            const errorPayload = await response.json();
            detail = errorPayload?.detail || errorPayload?.message || detail;
        } catch (_error) {
        }
        return String(detail || "");
    }

    function normalizeColumnMappingRows(rows = [], options = {}) {
        const defaultTarget = String(options.defaultTarget || "__ignore__").trim() || "__ignore__";
        return (Array.isArray(rows) ? rows : [])
            .map((row) => ({
                source_column: String(row?.source_column || "").trim(),
                target_field: String(row?.target_field || defaultTarget).trim() || defaultTarget,
                custom_key: String(row?.custom_key || "").trim(),
                field_kind: String(row?.field_kind || "auto").trim() || "auto",
            }))
            .filter((row) => row.source_column);
    }

    function mappingRowsFromEffectiveMapping(headers = [], effectiveMapping = [], draftMapping = [], options = {}) {
        const defaultTarget = String(options.defaultTarget || "__ignore__").trim() || "__ignore__";
        const effectiveBySource = new Map(
            normalizeColumnMappingRows(effectiveMapping, { defaultTarget }).map((row) => [row.source_column, row]),
        );
        const draftBySource = new Map(
            normalizeColumnMappingRows(draftMapping, { defaultTarget }).map((row) => [row.source_column, row]),
        );
        return (Array.isArray(headers) ? headers : [])
            .map((header, index) => {
                const sourceColumn = String(header || `Colonne ${index + 1}`).trim();
                const mapped = draftBySource.get(sourceColumn) || effectiveBySource.get(sourceColumn) || {
                    source_column: sourceColumn,
                    target_field: defaultTarget,
                    custom_key: "",
                };
                return {
                    source_column: sourceColumn,
                    target_field: String(mapped.target_field || defaultTarget).trim() || defaultTarget,
                    custom_key: String(mapped.custom_key || "").trim(),
                    field_kind: String(mapped.field_kind || "auto").trim() || "auto",
                };
            })
            .filter((row) => row.source_column);
    }

    function normalizeTargetOptions(options = []) {
        return (Array.isArray(options) ? options : [])
            .map((option) => ({
                value: String(option?.value || "").trim(),
                label: String(option?.label || option?.value || "").trim(),
                required: Boolean(option?.required),
            }))
            .filter((option) => option.value);
    }

    function collectColumnMappings(root, options = {}) {
        const container = root && typeof root.querySelectorAll === "function" ? root : document;
        const rowSelector = String(options.rowSelector || "tr[data-source-column]");
        const targetName = String(options.targetName || "import_mapping_target");
        const customName = String(options.customName || "import_mapping_custom");
        const fieldKindName = String(options.fieldKindName || "import_mapping_field_kind");
        return Array.from(container.querySelectorAll(rowSelector))
            .map((row) => {
                const sourceColumn = String(row.getAttribute("data-source-column") || "").trim();
                const selector = row.querySelector(`select[name="${targetName}"]`);
                const customInput = row.querySelector(`input[name="${customName}"]`);
                const fieldKindSelect = row.querySelector(`select[name="${fieldKindName}"]`);
                return {
                    source_column: sourceColumn,
                    target_field: String(selector?.value || "__ignore__").trim() || "__ignore__",
                    custom_key: String(customInput?.value || "").trim(),
                    field_kind: String(fieldKindSelect?.value || "auto").trim() || "auto",
                };
            })
            .filter((row) => row.source_column);
    }

    function buildSourcePreviewTable(options = {}) {
        const headers = Array.isArray(options.headers) ? options.headers : [];
        const rows = Array.isArray(options.rows) ? options.rows : [];
        const tableClassName = String(options.tableClassName || "device-table");
        const wrapClassName = String(options.wrapClassName || "table-wrap");
        const emptyMarkup = String(options.emptyMarkup || '<p class="muted">Aucune colonne detectee.</p>');
        if (!rows.length) {
            return emptyMarkup;
        }
        const maxColumns = Math.max(
            headers.length,
            ...rows.map((row) => (Array.isArray(row) ? row.length : 0)),
            0,
        );
        const resolvedHeaders = maxColumns
            ? Array.from({ length: maxColumns }, (_value, index) => String(headers[index] || `Colonne ${index + 1}`))
            : [];
        const headCells = resolvedHeaders.map((header) => `<th>${escapeHtml(header)}</th>`).join("");
        const bodyRows = rows.map((row, index) => {
            const cells = resolvedHeaders
                .map((_header, columnIndex) => `<td>${escapeHtml(String(row?.[columnIndex] || ""))}</td>`)
                .join("");
            return `<tr><td class="muted">${index + 1}</td>${cells}</tr>`;
        }).join("");
        return `
            <div class="${escapeAttribute(wrapClassName)}">
                <table class="${escapeAttribute(tableClassName)}">
                    <thead><tr><th>#</th>${headCells}</tr></thead>
                    <tbody>${bodyRows}</tbody>
                </table>
            </div>
        `;
    }

    function buildColumnMappingRows(options = {}) {
        const headers = Array.isArray(options.headers) ? options.headers : [];
        const targetOptions = normalizeTargetOptions(options.targetOptions || []);
        const rows = mappingRowsFromEffectiveMapping(
            headers,
            options.effectiveMapping || [],
            options.draftMapping || [],
            { defaultTarget: options.defaultTarget || "__ignore__" },
        );
        const targetName = String(options.targetName || "import_mapping_target");
        const customName = String(options.customName || "import_mapping_custom");
        const customTargetValue = String(options.customTargetValue || "custom");
        const customTargetValues = new Set(
            [customTargetValue, ...(Array.isArray(options.customTargetValues) ? options.customTargetValues : [])]
                .map((value) => String(value || "").trim())
                .filter(Boolean),
        );
        const showCustomKey = Boolean(options.showCustomKey);
        return rows.map((row) => {
            const selectedTarget = String(row.target_field || "__ignore__");
            const selectedCustom = String(row.custom_key || "");
            const optionMarkup = targetOptions
                .filter(option => !options.excludeSelf || option.value !== row.source_column)
                .map((option) => `<option value="${escapeAttribute(option.value)}" ${selectedTarget === option.value ? "selected" : ""}>${escapeHtml(option.label)}</option>`)
                .join("");
            return `
                <tr data-source-column="${escapeAttribute(row.source_column)}">
                    <td>${escapeHtml(options.sourceLabels?.[row.source_column] || row.source_column)}
                        ${options.sourceDetails?.[row.source_column] ? `<br><small class="muted">${escapeHtml(options.sourceDetails[row.source_column])}</small>` : ""}
                    </td>
                    <td>
                        <select aria-label="${escapeAttribute(options.sourceLabels?.[row.source_column] || row.source_column)}" name="${escapeAttribute(targetName)}">
                            ${optionMarkup}
                        </select>
                    </td>
                    ${showCustomKey ? `
                        <td>
                            <input
                                name="${escapeAttribute(customName)}"
                                value="${escapeAttribute(selectedCustom)}"
                                placeholder="${escapeAttribute(options.customPlaceholder || "Ex: site")}"
                                ${customTargetValues.has(selectedTarget) ? "" : "disabled"}
                                style="${customTargetValues.has(selectedTarget) ? "" : "display:none;"}"
                            >
                        </td>
                    ` : ""}
                </tr>
            `;
        }).join("");
    }

    function firstNonBlankSample(rows = [], columnIndex = 0) {
        for (const row of Array.isArray(rows) ? rows : []) {
            const value = String(Array.isArray(row) ? row[columnIndex] || "" : "").trim();
            if (value) {
                return value;
            }
        }
        return "";
    }

    function importMappingSelectClass(value, ignoreValue = "__ignore__") {
        return String(value || "").trim() === String(ignoreValue || "__ignore__").trim()
            ? "is-ignored"
            : "is-mapped";
    }

    function updateMappingSelectClass(select) {
        if (!(select instanceof HTMLSelectElement)) {
            return;
        }
        const ignoreValue = String(select.getAttribute("data-ignore-value") || "__ignore__");
        select.classList.remove("is-mapped", "is-ignored");
        select.classList.add(importMappingSelectClass(select.value, ignoreValue));
        const label = select.closest(".import-mapping-select-label");
        if (label instanceof HTMLElement) {
            label.classList.remove("is-mapped", "is-ignored");
            label.classList.add(importMappingSelectClass(select.value, ignoreValue));
        }
    }

    function clampNumber(value, min, max) {
        const parsed = Number(value);
        if (!Number.isFinite(parsed)) {
            return min;
        }
        return Math.max(min, Math.min(max, Math.trunc(parsed)));
    }

    function updateIntegratedMappingPagination(root, requestedPage) {
        const container = root instanceof HTMLElement
            ? root.closest("[data-import-mapping-widget]") || root.querySelector("[data-import-mapping-widget]")
            : null;
        if (!(container instanceof HTMLElement)) {
            return false;
        }
        const totalColumns = Math.max(0, Number(container.getAttribute("data-import-mapping-total-columns") || 0));
        const columnsPerPage = Math.max(1, Number(container.getAttribute("data-import-mapping-columns-per-page") || 6));
        const totalPages = Math.max(1, Math.ceil(totalColumns / columnsPerPage));
        const currentPage = clampNumber(container.getAttribute("data-import-mapping-current-page") || 0, 0, totalPages - 1);
        const nextPage = clampNumber(requestedPage, 0, totalPages - 1);
        container.setAttribute("data-import-mapping-current-page", String(nextPage));
        const startIndex = nextPage * columnsPerPage;
        const endIndex = Math.min(startIndex + columnsPerPage, totalColumns);
        container.querySelectorAll("[data-import-mapping-column-index]").forEach((cell) => {
            const columnIndex = Number(cell.getAttribute("data-import-mapping-column-index") || 0);
            cell.classList.toggle("import-mapping-col-hidden", columnIndex < startIndex || columnIndex >= endIndex);
        });
        container.querySelectorAll("[data-import-mapping-page-indicator]").forEach((indicator) => {
            indicator.textContent = totalColumns
                ? `Colonnes ${startIndex + 1} a ${endIndex} sur ${totalColumns}`
                : "Aucune colonne";
        });
        container.querySelectorAll("[data-import-mapping-page-action='previous']").forEach((button) => {
            if (button instanceof HTMLButtonElement) {
                button.disabled = nextPage <= 0;
            }
        });
        container.querySelectorAll("[data-import-mapping-page-action='next']").forEach((button) => {
            if (button instanceof HTMLButtonElement) {
                button.disabled = nextPage >= totalPages - 1;
            }
        });
        return nextPage !== currentPage;
    }

    function handleIntegratedMappingPaginationClick(target) {
        const button = target instanceof HTMLElement ? target.closest("[data-import-mapping-page-action]") : null;
        if (!(button instanceof HTMLElement)) {
            return false;
        }
        const container = button.closest("[data-import-mapping-widget]");
        if (!(container instanceof HTMLElement)) {
            return false;
        }
        const action = String(button.getAttribute("data-import-mapping-page-action") || "");
        const currentPage = Number(container.getAttribute("data-import-mapping-current-page") || 0);
        const requestedPage = action === "previous" ? currentPage - 1 : currentPage + 1;
        updateIntegratedMappingPagination(container, requestedPage);
        return true;
    }

    function buildIntegratedMappingPreviewTable(options = {}) {
        const headers = Array.isArray(options.headers) ? options.headers : [];
        const rows = Array.isArray(options.rows) ? options.rows : [];
        const sampleRows = Array.isArray(options.sampleRows) ? options.sampleRows : rows;
        const targetOptions = normalizeTargetOptions(options.targetOptions || []);
        const mappingRows = mappingRowsFromEffectiveMapping(
            headers,
            options.effectiveMapping || [],
            options.draftMapping || [],
            { defaultTarget: options.defaultTarget || "__ignore__" },
        );
        if (!headers.length && !rows.length) {
            return '<p class="muted">Aucune colonne detectee.</p>';
        }
        const rowBySource = new Map(mappingRows.map((row) => [row.source_column, row]));
        const ignoreValue = String(options.ignoreValue || "__ignore__");
        const selectName = String(options.selectName || "import_mapping_target");
        const customName = String(options.customName || "import_mapping_custom");
        const fieldKindName = String(options.fieldKindName || "import_mapping_field_kind");
        const fieldKindOptions = Array.isArray(options.fieldKindOptions) ? options.fieldKindOptions : [];
        const customTargetValue = String(options.customTargetValue || "custom");
        const customTargetValues = new Set(
            [customTargetValue, ...(Array.isArray(options.customTargetValues) ? options.customTargetValues : [])]
                .map((value) => String(value || "").trim())
                .filter(Boolean),
        );
        const showCustomKey = Boolean(options.showCustomKey);
        const tableClassName = String(options.tableClassName || "device-table import-mapping-table");
        const wrapClassName = String(options.wrapClassName || "table-wrap import-mapping-table-wrap");
        const columnsPerPage = Math.max(1, Number(options.columnsPerPage || 6));
        const requestedPage = Math.max(0, Number(options.columnPage || 0));
        const maxColumns = Math.max(
            headers.length,
            ...rows.map((row) => (Array.isArray(row) ? row.length : 0)),
            0,
        );
        const resolvedHeaders = maxColumns
            ? Array.from({ length: maxColumns }, (_value, index) => String(headers[index] || `Colonne ${index + 1}`))
            : [];
        const totalPages = Math.max(1, Math.ceil(resolvedHeaders.length / columnsPerPage));
        const columnPage = clampNumber(requestedPage, 0, totalPages - 1);
        const visibleStart = columnPage * columnsPerPage;
        const visibleEnd = Math.min(visibleStart + columnsPerPage, resolvedHeaders.length);
        const validateRequiredTargets = options.validateRequiredTargets !== false;
        const requiredTargets = new Set(
            validateRequiredTargets
                ? targetOptions.filter((option) => option.required).map((option) => option.value)
                : [],
        );
        const mappedTargets = new Set(mappingRows.map((row) => row.target_field).filter((value) => value && value !== ignoreValue));
        const missingRequired = Array.from(requiredTargets).filter((value) => !mappedTargets.has(value));
        const targetByValue = new Map(targetOptions.map((option) => [option.value, option]));
        const headCells = resolvedHeaders.map((sourceColumn, columnIndex) => {
            const row = rowBySource.get(sourceColumn) || {
                source_column: sourceColumn,
                target_field: ignoreValue,
            };
            const selectedTarget = String(row.target_field || ignoreValue);
            const selectedCustom = String(row.custom_key || "");
            const selectedFieldKind = String(row.field_kind || "auto").trim() || "auto";
            const sample = firstNonBlankSample(sampleRows, columnIndex);
            const selectClass = importMappingSelectClass(selectedTarget, ignoreValue);
            const optionMarkup = targetOptions
                .map((option) => `<option value="${escapeAttribute(option.value)}" ${selectedTarget === option.value ? "selected" : ""}>${escapeHtml(option.label)}</option>`)
                .join("");
            const fieldKindMarkup = fieldKindOptions.length
                ? `
                    <label class="import-mapping-select-label import-mapping-field-kind-label">
                        <span>Type</span>
                        <select name="${escapeAttribute(fieldKindName)}">
                            ${fieldKindOptions.map((option) => {
                                const value = String(option?.value || "").trim();
                                const label = String(option?.label || value).trim();
                                return `<option value="${escapeAttribute(value)}" ${selectedFieldKind === value ? "selected" : ""}>${escapeHtml(label)}</option>`;
                            }).join("")}
                        </select>
                    </label>
                `
                : "";
            const hiddenClass = columnIndex < visibleStart || columnIndex >= visibleEnd ? " import-mapping-col-hidden" : "";
            return `
                <th data-source-column="${escapeAttribute(sourceColumn)}" data-import-mapping-column-index="${columnIndex}" class="${hiddenClass.trim()}">
                    <div class="import-mapping-col-title">Colonne fichier: ${escapeHtml(sourceColumn)}</div>
                    <div class="import-mapping-col-source">
                        <span>Ligne detectee</span>
                        <strong>${escapeHtml(sample || "-")}</strong>
                    </div>
                    <label class="import-mapping-select-label ${selectClass}">
                        <span>Mapper vers</span>
                        <select name="${escapeAttribute(selectName)}" class="${selectClass}" data-ignore-value="${escapeAttribute(ignoreValue)}">
                            ${optionMarkup}
                        </select>
                    </label>
                    ${showCustomKey ? `
                        <input
                            name="${escapeAttribute(customName)}"
                            value="${escapeAttribute(selectedCustom)}"
                            placeholder="${escapeAttribute(options.customPlaceholder || "Ex: site")}"
                            ${customTargetValues.has(selectedTarget) ? "" : "disabled"}
                            style="${customTargetValues.has(selectedTarget) ? "" : "display:none;"}"
                        >
                    ` : ""}
                    ${fieldKindMarkup}
                </th>
            `;
        }).join("");
        const bodyRows = rows.length
            ? rows.map((row, index) => {
                const cells = resolvedHeaders
                    .map((_header, columnIndex) => {
                        const hiddenClass = columnIndex < visibleStart || columnIndex >= visibleEnd ? " import-mapping-col-hidden" : "";
                        return `<td data-import-mapping-column-index="${columnIndex}" class="${hiddenClass.trim()}">${escapeHtml(String(row?.[columnIndex] || ""))}</td>`;
                    })
                    .join("");
                return `<tr><td class="muted">${index + 1}</td>${cells}</tr>`;
            }).join("")
            : `<tr><td colspan="${resolvedHeaders.length + 1}" class="muted">Aucune ligne de previsualisation.</td></tr>`;
        const missingLabels = missingRequired
            .map((value) => targetByValue.get(value)?.label || value)
            .filter(Boolean);
        const validationMarkup = validateRequiredTargets && targetOptions.some((option) => option.required)
            ? `
                <div class="import-mapping-status ${missingLabels.length ? "is-warning" : "is-valid"}">
                    <strong>${missingLabels.length ? "Mappage incomplet" : "Mappage pret"}</strong>
                    <span>${missingLabels.length ? `Champs a associer: ${escapeHtml(missingLabels.join(", "))}` : "Les champs obligatoires sont associes."}</span>
                </div>
            `
            : "";
        const toolbarMarkup = resolvedHeaders.length > columnsPerPage
            ? `
                <div class="import-mapping-toolbar">
                    <div class="import-mapping-toolbar-left">
                        <button type="button" class="toolbar-btn" data-import-mapping-page-action="previous" ${columnPage <= 0 ? "disabled" : ""}>Colonnes precedentes</button>
                        <span class="muted" data-import-mapping-page-indicator>Colonnes ${visibleStart + 1} a ${visibleEnd} sur ${resolvedHeaders.length}</span>
                        <button type="button" class="toolbar-btn" data-import-mapping-page-action="next" ${columnPage >= totalPages - 1 ? "disabled" : ""}>Colonnes suivantes</button>
                    </div>
                    <div class="import-mapping-toolbar-right">
                        <span class="muted">Toutes les associations restent conservees en changeant de page.</span>
                    </div>
                </div>
            `
            : "";
        return `
            <div
                data-import-mapping-widget
                data-import-mapping-total-columns="${resolvedHeaders.length}"
                data-import-mapping-columns-per-page="${columnsPerPage}"
                data-import-mapping-current-page="${columnPage}"
            >
                ${validationMarkup}
                ${toolbarMarkup}
                <div class="${escapeAttribute(wrapClassName)}">
                    <table class="${escapeAttribute(tableClassName)}">
                        <thead><tr><th>#</th>${headCells}</tr></thead>
                        <tbody>${bodyRows}</tbody>
                </table>
                </div>
            </div>
        `;
    }

    function pickFile(options = {}) {
        const accept = String(options.accept || ".xlsx,.csv,.txt,.tsv").trim() || ".xlsx,.csv,.txt,.tsv";
        const input = document.createElement("input");
        input.type = "file";
        input.accept = accept;
        return new Promise((resolve) => {
            input.addEventListener("cancel", () => resolve(null), { once:true });
            input.addEventListener(
                "change",
                () => resolve(input.files && input.files[0] ? input.files[0] : null),
                { once: true },
            );
            input.click();
        });
    }

    function readAsBase64(file) {
        return new Promise((resolve, reject) => {
            const reader = new window.FileReader();
            reader.onload = () => {
                const result = String(reader.result || "");
                const marker = "base64,";
                const markerIndex = result.indexOf(marker);
                if (markerIndex < 0) {
                    reject(new Error("Encodage fichier impossible."));
                    return;
                }
                resolve(result.slice(markerIndex + marker.length));
            };
            reader.onerror = () => reject(new Error("Lecture fichier impossible."));
            reader.readAsDataURL(file);
        });
    }

    async function postImport(options = {}) {
        const file = options.file;
        if (!file) {
            throw new Error("Aucun fichier selectionne.");
        }
        const candidatePaths = Array.isArray(options.candidatePaths) ? options.candidatePaths.filter(Boolean) : [];
        if (!candidatePaths.length) {
            throw new Error("Aucun endpoint d'import configure.");
        }
        const headersFactory = typeof options.headersFactory === "function" ? options.headersFactory : () => ({});
        const normalize = (message) => normalizeErrorMessage(options.normalizeErrorMessage, message);
        const mapper = typeof options.responseMapper === "function" ? options.responseMapper : (payload) => payload;
        const contentBase64 = await readAsBase64(file);
        const requestBodyBuilder = typeof options.requestBodyBuilder === "function"
            ? options.requestBodyBuilder
            : (ctx) => ({
                filename: String(ctx.file?.name || ""),
                content_base64: String(ctx.contentBase64 || ""),
            });
        const body = JSON.stringify(
            requestBodyBuilder({
                file,
                contentBase64,
            }),
        );
        let payload = null;
        let lastErrorMessage = "";
        for (const path of candidatePaths) {
            try {
                payload = await window.NMPSharedApi.requestJson(path, {
                    method: "POST", headers: headersFactory(), body, errorPresentation: "inline",
                }, { normalizeErrorMessage: normalize });
                break;
            } catch (error) {
                if (error.status === 404 || error.status === 405) {
                    lastErrorMessage = String(error.message || "");
                    continue;
                }
                error.message = normalizeImportHttpError({ status: error.status }, error.message, normalize);
                throw error;
            }
        }
        if (!payload) {
            const fallbackMessage = lastErrorMessage || "Import indisponible sur ce serveur.";
            throw new Error(
                `${normalize(fallbackMessage)} Verifiez que le serveur a bien ete redemarre apres la mise a jour.`,
            );
        }
        return mapper(payload);
    }

    async function downloadExport(options = {}) {
        const candidatePaths = Array.isArray(options.candidatePaths) ? options.candidatePaths.filter(Boolean) : [];
        if (!candidatePaths.length) {
            throw new Error("Aucun endpoint d'export configure.");
        }
        const method = String(options.method || "GET").trim() || "GET";
        const headersFactory = typeof options.headersFactory === "function" ? options.headersFactory : () => ({});
        const normalize = (message) => normalizeErrorMessage(options.normalizeErrorMessage, message);
        const defaultFilename = String(options.defaultFilename || "export.csv");
        const body = options.body;
        let lastErrorMessage = "";
        for (const path of candidatePaths) {
            const response = await fetch(path, {
                method,
                headers: {
                    ...headersFactory(),
                },
                body,
            });
            if (response.ok) {
                const blob = await response.blob();
                const filename = options.filename
                    ? exportFilename(options.filename)
                    : resolveFilename(response.headers.get("Content-Disposition"), defaultFilename);
                const savedFilename = await saveExportBlob(blob, filename, options.destination);
                return {
                    filename: savedFilename,
                    size: Number(blob?.size || 0),
                    path,
                };
            }
            const detail = await parseErrorResponse(response);
            if (response.status === 404 || response.status === 405) {
                lastErrorMessage = detail;
                continue;
            }
            throw new Error(normalize(detail));
        }
        const fallbackMessage = lastErrorMessage || "Export indisponible sur ce serveur.";
        throw new Error(
            `${normalize(fallbackMessage)} Verifiez que le serveur a bien ete redemarre apres la mise a jour.`,
        );
    }

    async function downloadTreeViewExport(options = {}) {
        const tree = options.tree;
        if (typeof tree?.getVisibleRows !== "function" || typeof tree?.getVisibleColumns !== "function") {
            throw new Error("Vue d'inventaire indisponible.");
        }
        const resourceCode = String(options.resourceCode || "").trim().toLowerCase();
        await window.NMPSharedApi.requestJson(`/exports/treeview/authorize?resource_code=${encodeURIComponent(resourceCode)}`, {
            headers: options.headersFactory?.() || {}, errorPresentation: "inline",
        }, { normalizeErrorMessage: message => normalizeErrorMessage(options.normalizeErrorMessage, message) });
        const columns = tree.getVisibleColumns().filter((column) => column.actions !== true && (
            typeof options.includeColumn !== "function" || options.includeColumn(column)));
        if (!columns.length) {
            throw new Error("Aucune colonne visible a exporter.");
        }
        const rows = tree.getVisibleRows();
        const getCellValue = typeof options.getCellValue === "function" ? options.getCellValue : (row, column) => row?.[column.key];
        const escapeCsv = (value) => {
            const text = String(value ?? "");
            return /[;"\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
        };
        const csvParts = ["\ufeff", columns.map((column) => escapeCsv(column.label || column.key || "")).join(";"), "\r\n"];
        for (const row of rows) {
            csvParts.push(columns.map((column) => escapeCsv(getCellValue(row, column))).join(";"), "\r\n");
        }
        const blob = new Blob(csvParts, { type: "text/csv;charset=utf-8" });
        const filename = exportFilename(options.filename || `export_${resourceCode}`);
        const savedFilename = await saveExportBlob(blob, filename, options.destination);
        return { filename: savedFilename, size: blob.size };
    }

    function selectExportMode(options = {}) {
        const createChildModal = window.NMPSharedUi?.shell?.createChildModal;
        const createActions = window.NMPSharedUi?.formControls?.createModalActionsMarkup;
        if (typeof createChildModal !== "function" || typeof createActions !== "function") {
            return Promise.reject(new Error("Options d'export indisponibles."));
        }
        const visibleCount = Math.max(0, Number(options.visibleCount || 0));
        return new Promise((resolve) => {
            let settled = false;
            const finish = (selection) => {
                if (settled) return;
                settled = true;
                resolve(selection);
            };
            const suggestedName = exportFilename(`export_${String(options.moduleName || "module").trim().replace(/\s+/g, "_")}`);
            const modal = createChildModal({
                title: "Options d'export",
                width: "min(620px, calc(100vw - 40px))",
                bodyMarkup: `<form class="modal-form" data-treeview-export-options>
                    <label class="check-field"><input type="radio" name="export_mode" value="all" checked><span>Export des données du module</span></label>
                    <label class="check-field"><input type="radio" name="export_mode" value="view"><span>Vue actuelle (colonnes et relations affichées, ${visibleCount} ligne${visibleCount > 1 ? "s" : ""})</span></label>
                    <p class="muted">La vue actuelle conserve les filtres, le tri, les colonnes visibles et leur ordre, y compris les colonnes liées. Choisissez « Afficher : Tout » dans l'inventaire pour exporter toutes les lignes filtrées.</p>
                    <label class="field wide"><span>Nom du fichier</span><input type="text" name="export_filename" value="${escapeAttribute(suggestedName)}" required></label>
                    <p class="muted">Le choix du dossier s'ouvre après validation si le navigateur le permet ; sinon le fichier va dans les téléchargements configurés du navigateur.</p>
                    <p class="muted" data-export-error role="alert"></p>
                    ${createActions({ buttons: [{ preset: "cancel" }, { preset: "export", type: "submit", label: "Exporter" }] })}
                </form>`,
                onClose: () => finish(null),
            });
            modal.body.querySelector("[data-treeview-export-options]")?.addEventListener("submit", async (event) => {
                event.preventDefault();
                const mode = modal.body.querySelector('input[name="export_mode"]:checked')?.value;
                const filename = exportFilename(modal.body.querySelector('[name="export_filename"]')?.value, suggestedName);
                let destination = null;
                try {
                    destination = await window.NMPSharedDownload?.chooseSaveDestination?.(filename) || null;
                } catch (error) {
                    if (error?.name === "AbortError") {
                        finish(null);
                        modal.close();
                        return;
                    }
                    if (error?.name === "NotAllowedError" || error?.name === "SecurityError") {
                        destination = null;
                    } else {
                        modal.body.querySelector("[data-export-error]").textContent = "Impossible de choisir le dossier : " + String(error?.message || error);
                        return;
                    }
                }
                finish({ mode: mode === "view" ? "view" : "all", filename, destination });
                modal.close();
            });
        });
    }

    function chooseRecordImportSource() {
        const ui = window.NMPSharedUi;
        return new Promise(resolve => {
            const modal = ui.shell.createChildModal({
                title: "Importer des données", presentation: "dialog", width: "min(540px, 96vw)",
                bodyMarkup: `<p>Choisissez la source des données à importer.</p>
                    <div class="modal-actions">${ui.createActionButtonMarkup({
                        label: "Fichier Excel ou CSV", type: "button", className: "toolbar-btn", data: {import_source:"file"}
                    })}${ui.createActionButtonMarkup({
                        label: "Fiches existantes du module", type: "button", className: "primary-btn", data: {import_source:"records"}
                    })}</div>`,
                onClose: reason => resolve(["file","records"].includes(reason) ? reason : ""),
            });
            modal.body.addEventListener("click", event => {
                const source = event.target.closest("[data-import-source]")?.dataset.importSource;
                if (source) modal.close(source);
            });
        });
    }

    async function openRecordMapping({title, request, onSaved}) {
        const ui = window.NMPSharedUi;
        const controls = ui.formControls;
        const button = ui.createActionButtonMarkup;
        const initial = await request("preview", {source:"records"});
        const labels = initial.internal.fields;
        const headers = Object.keys(labels);
        const targets = initial.internal.targets;
        if (!targets.length || headers.length < 2) throw Error("Deux champs compatibles sont nécessaires pour copier des données.");
        const mapping = buildColumnMappingRows({
            headers, sourceLabels:labels, excludeSelf:true,
            sourceDetails:Object.fromEntries(headers.map(key => [
                key, `${targets.includes(key) ? key + " · " : ""}${initial.internal.filled[key]}/${initial.detected_rows}`,
            ])),
            targetOptions:[{value:"__ignore__",label:"Ignorer"}, ...targets.map(value=>({value,label:labels[value]}))],
        });
        const modal = ui.shell.createChildModal({
            title: "Importer depuis les fiches · " + title,
            bodyMarkup: `<form class="modal-form" data-record-mapping>
                <p>Les ${Number(initial.detected_rows)} fiches du module seront analysées, y compris les fiches filtrées.
                Chaque valeur sera copiée dans la même fiche. Les sources restent intactes. Une source vide ne remplace jamais une valeur.</p>
                <fieldset class="modal-section" data-mapping-inputs>
                    <legend>Correspondance des champs</legend>
                    <div class="table-wrap"><table class="device-table import-mapping-table">
                        <thead><tr><th>Champ source</th><th>Copier vers</th></tr></thead><tbody>${mapping}</tbody>
                    </table></div>
                    ${controls.createFieldMarkup({key:"overwrite",label:"Remplacer aussi les valeurs déjà renseignées",
                        inputType:"checkbox",uncheckedValue:null,checked:false,
                        help:"Par défaut, seules les destinations vides sont complétées."})}
                </fieldset>
                ${controls.createFeedbackMarkup({data:{feedback:true}})}
                <div data-record-changes></div>
                <div class="modal-actions">
                    ${button({label:"Annuler",type:"button",action:"modal:close",className:"toolbar-btn"})}
                    ${button({label:"Prévisualiser",type:"submit",className:"primary-btn"})}
                </div>
            </form>`,
        });
        const form = modal.body.querySelector("form");
        const inputs = form.querySelector("[data-mapping-inputs]");
        const submit = form.querySelector('[type="submit"]');
        const feedback = form.querySelector("[data-feedback]");
        const details = form.querySelector("[data-record-changes]");
        let approved;
        function reset() {
            approved = null;
            submit.textContent = "Prévisualiser";
            details.replaceChildren();
            controls.setFeedbackState(feedback, {message:""});
        }
        inputs.addEventListener("change", reset);
        form.addEventListener("submit", async event => {
            event.preventDefault();
            if (inputs.disabled) return;
            const applying = Boolean(approved);
            let result, payload;
            const ok = await controls.runSubmission(form, async () => {
                payload = approved || {
                    source:"records", fill_missing_values_only: !form.elements.overwrite.checked,
                    column_mappings:collectColumnMappings(inputs).filter(row=>row.target_field!=="__ignore__"),
                };
                if (!payload.column_mappings.length) throw Error("Choisissez au moins une destination.");
                inputs.disabled = true;
                try {
                    result = await request(applying ? "apply" : "preview", payload);
                } finally {
                    inputs.disabled = false;
                }
            }, {feedback, loadingMessage:applying ? "Importation en cours…" : "Analyse des fiches…",
                successMessage:"", onError:()=>{approved=null; submit.textContent="Prévisualiser"; details.replaceChildren();}});
            if (!ok) return;
            if (applying) {
                if (form.isConnected) modal.close("saved");
                await onSaved(result).catch(ui.dialogs.reportActionError);
                return;
            }
            if (!form.isConnected) return;
            const data = result.internal;
            const summary = [
                `${data.updates} fiche(s) à modifier sur ${result.detected_rows}`,
                `${data.replacements} remplacement(s)`, `${data.protected} valeur(s) protégée(s)`,
                `${data.empty} source(s) vide(s)`, `${data.unchanged} valeur(s) identique(s)`,
                `${data.invalid} fiche(s) invalide(s)`, `${data.duplicates} doublon(s) GPS`,
            ];
            if (data.invalid) summary.push("Import bloqué. Corrigez les erreurs puis relancez l’analyse.");
            controls.setFeedbackState(feedback,{message:summary.join(" · "),kind:data.invalid?"error":"info"});
            ui.shell.replaceContent(details, result.issues.map(issue=>`<p>${escapeHtml(issue)}</p>`).join("") +
                (data.changes.length ? "<h3>Aperçu des modifications (20 premières valeurs)</h3>" +
                    buildSourcePreviewTable({headers:["Fiche","Destination","Avant","Après"],rows:data.changes}) : ""));
            if (data.token) {
                approved = {...payload, preview_token:data.token};
                submit.textContent = `Appliquer à ${data.updates} fiche(s)`;
            }
        });
    }

    window.NMPSharedImport = {
        chooseRecordImportSource,
        openRecordMapping,
        pickFile,
        readAsBase64,
        postImport,
        downloadExport,
        downloadTreeViewExport,
        selectExportMode,
        normalizeColumnMappingRows,
        mappingRowsFromEffectiveMapping,
        collectColumnMappings,
        buildSourcePreviewTable,
        buildColumnMappingRows,
        buildIntegratedMappingPreviewTable,
        updateMappingSelectClass,
        updateIntegratedMappingPagination,
        handleIntegratedMappingPaginationClick,
    };
})();
