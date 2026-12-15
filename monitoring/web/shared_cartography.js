(function () {
    const SCRIPT_URL = document.currentScript.src;
    const ASSET_BASE = new URL("assets/cesium/1.147.0/", SCRIPT_URL).href;
    let loading;
    function loadCesium() {
        if (window.Cesium) return Promise.resolve(window.Cesium);
        if (loading) return loading;
        loading = new Promise((resolve, reject) => {
            window.CESIUM_BASE_URL = ASSET_BASE;
            const css = document.createElement("link");
            css.rel = "stylesheet"; css.href = `${ASSET_BASE}Widgets/widgets.css`;
            document.head.append(css);
            const script = document.createElement("script");
            script.src = `${ASSET_BASE}Cesium.js`;
            script.onload = () => resolve(window.Cesium);
            script.onerror = () => {
                script.remove(); css.remove(); loading = null;
                const error = new Error("Les ressources Cesium locales sont absentes ou inaccessibles. Relancez la mise à jour des dépendances ITops sur le serveur.");
                error.name = "CesiumAssetsError";
                reject(error);
            };
            document.head.append(script);
        });
        return loading;
    }
    function validateCollection(data) {
        if (data?.type !== "FeatureCollection" || !Array.isArray(data.features) || !data.metadata) throw new Error("Réponse cartographique invalide.");
        if (![data.metadata.missing,data.metadata.invalid].every(n=>Number.isInteger(n) && n>=0)
            || typeof data.metadata.loaded_at !== "string") throw new Error("Métadonnées cartographiques invalides.");
        const ids = new Set();
        if (data.boundary && !/^cartography-data\/[a-z0-9_-]+\/commune\.geojson$/.test(data.boundary.url || "")) throw new Error("Contour local invalide.");
        for (const layer of data.backgrounds || []) {
            if (!/^cartography-data\/[a-z0-9_-]+\/[a-z0-9_-]+\/\{z\}\/\{x\}\/\{y\}\.(png|jpg)$/.test(layer.url || "")
                || !Array.isArray(layer.bounds) || layer.bounds.length !== 4 || !layer.bounds.every(Number.isFinite)
                || !Number.isInteger(layer.minimumLevel) || !Number.isInteger(layer.maximumLevel)
                || layer.minimumLevel < 0 || layer.maximumLevel > 20 || layer.minimumLevel > layer.maximumLevel) throw new Error("Fond local invalide.");
        }
        for (const feature of data.features) {
            const coordinates = feature?.geometry?.coordinates;
            if (feature?.type !== "Feature" || typeof feature.id !== "string" || ids.has(feature.id)
                || feature.geometry?.type !== "Point" || !Array.isArray(coordinates) || coordinates.length !== 2
                || !coordinates.every(Number.isFinite) || Math.abs(coordinates[0]) > 180 || Math.abs(coordinates[1]) > 90
                || typeof feature.properties?.record_id !== "string" || typeof feature.properties?.label !== "string") throw new Error("Équipement cartographique invalide.");
            ids.add(feature.id);
        }
        if (data.items !== undefined) {
            if (!Array.isArray(data.items)) throw new Error("Liste des équipements invalide.");
            const itemIds = new Set();
            for (const item of data.items) {
                if (typeof item?.id !== "string" || itemIds.has(item.id) || typeof item.record_id !== "string"
                    || typeof item.label !== "string" || !["located","missing","invalid"].includes(item.location)
                    || (item.location === "located") !== ids.has(item.id)) throw new Error("Équipement de la liste invalide.");
                itemIds.add(item.id);
            }
            if ([...ids].some(id=>!itemIds.has(id))) throw new Error("Liste des équipements incomplète.");
        }
        return data;
    }
    function equipmentField(items = [], selectedId = "") {
        return window.NMPSharedUi.createFieldMarkup({key:"map_equipment",label:"Équipement du module",inputType:"select",wide:true,value:selectedId,
            options:[{value:"",label:items.length ? `Choisir un équipement (${items.length})` : "Aucun équipement"},
                ...items.map(item=>({value:item.id,label:`${item.label}${item.location === "missing" ? " — sans position GPS" : item.location === "invalid" ? " — position GPS invalide" : ""}`}))]});
    }
    function markup() {
        const ui = window.NMPSharedUi;
        return `<section class="shared-cartography" data-shared-surface="workspace">
            <div class="shared-cartography-toolbar"><div class="shared-cartography-navigation"><div data-map-picker>${equipmentField()}</div>
            ${ui.createFieldMarkup({key:"map_search",label:"Rechercher un équipement",inputType:"search"})}</div><div class="shared-cartography-actions">
            ${[['refresh','Actualiser'],['home','Cadrer les équipements'],['vertical','Vue verticale'],['oblique','Vue oblique'],['inventory','Revenir à l’inventaire']].map(([action,label])=>ui.createActionButtonMarkup({action:`map:${action}`,label})).join("")}
            <div class="shared-cartography-background" data-map-background>${ui.createFieldMarkup({key:"map_background",label:"Fond de carte",inputType:"select",wide:true,options:[{value:"",label:"Chargement des fonds locaux…"}],disabled:true})}</div></div></div>
            ${ui.formControls.createFeedbackMarkup({message:"Chargement de la carte…",data:{feedback:""}})}
            <div data-map-selection hidden><p data-map-label></p><div data-map-summary></div>${ui.createActionButtonMarkup({action:"map:record",label:"Consulter la fiche"})}</div>
            <figure class="shared-cartography-scene" aria-label="Cartographie du territoire">
                <div class="shared-cartography-canvas" data-map-canvas aria-label="Carte des équipements">
                    <div class="shared-cartography-zoom" role="group" aria-label="Zoom de la carte">${ui.createActionButtonMarkup({action:"map:zoom-in",label:"+",title:"Zoomer",ariaLabel:"Zoomer"})}${ui.createActionButtonMarkup({action:"map:zoom-out",label:"−",title:"Dézoomer",ariaLabel:"Dézoomer"})}</div>
                </div>
                <figcaption class="shared-cartography-scene-caption"><div data-map-legend></div><p data-map-count role="status"></p><p class="muted" data-map-layer-status>Fond détaillé, relief et bâtiments non disponibles.</p><div class="shared-cartography-credits" data-map-credits></div></figcaption>
            </figure>
        </section>`;
    }
    function createController({root, load, openRecord, onInventory, subscribe}) {
        const ui = window.NMPSharedUi;
        const feedback = root.querySelector("[data-feedback]") || root.querySelector(".inventory-feedback");
        let destroyed = false, viewer, picker, unregister, snapshot, selectedId, busy = false, pendingRefresh = false, C, preview, removeCameraListener, openingRecord = false;
        const entities = new Map();
        function pickEquipment(position, size = 3) {
            const hit = viewer.scene.pick(position,size,size);
            if (entities.has(hit?.id?.id)) return hit.id.id;
            // Geographic reference layers must never intercept an equipment action.
            if (hit?.id && viewer.scene.drillPick) return viewer.scene.drillPick(position,10,size,size).find(p=>entities.has(p.id?.id))?.id.id;
        }
        let backgrounds = [], backgroundId = "", backgroundSignature = "", imageryLayer, removeImageryError, backgroundFailed = false;
        let boundarySource, boundaryUrl = "", boundarySequence = 0;
        function renderLegend() {
            const rows = [...(snapshot?.legend || [{label:"Équipements",color:"#64748b",count:snapshot?.features.length || 0}])];
            if (boundarySource && snapshot?.boundary) rows.push({label:"Limite communale",color:snapshot.boundary.color});
            ui.shell.replaceContent(root.querySelector("[data-map-legend]"),ui.shell.createLegendMarkup(rows));
        }
        async function configureBoundary(data) {
            const url = data.boundary?.url || "";
            if (url === boundaryUrl) return;
            boundaryUrl = url; const sequence = ++boundarySequence;
            if (boundarySource) {viewer.dataSources.remove(boundarySource,true); boundarySource=undefined;}
            if (!url) {renderLegend();return;}
            try {
                const source = await C.GeoJsonDataSource.load(new URL(url,SCRIPT_URL).href);
                if (destroyed || sequence !== boundarySequence) return;
                const color = /^#[0-9a-f]{6}$/i.test(data.boundary.color || "") ? C.Color.fromCssColorString(data.boundary.color) : C.Color.GRAY;
                for (const entity of source.entities.values) if (entity.polygon) {
                    const hierarchy = entity.polygon.hierarchy.getValue(viewer.clock.currentTime);
                    entity.polygon.fill=false; entity.polygon.outline=false;
                    entity.polyline={positions:[...hierarchy.positions,hierarchy.positions[0]],width:3,
                        material:new C.PolylineDashMaterialProperty({color,dashLength:16})};
                }
                await viewer.dataSources.add(source);
                if (destroyed || sequence !== boundarySequence) {if(!destroyed)viewer.dataSources.remove(source,true);return;}
                boundarySource=source;renderLegend();viewer.scene.requestRender();
            } catch(error) {if(!destroyed && sequence === boundarySequence){boundaryUrl="";setFeedback("Contour communal local indisponible.","error");}}
        }
        const search = root.querySelector('[name="map_search"]');
        const refreshButton = root.querySelector('[data-action="map:refresh"]');
        const setFeedback = (message, kind = "info") => ui.formControls.setFeedbackState(feedback, {message,kind});
        const byLabel = new Intl.Collator("fr", {numeric:true});
        const visibleItems = new Map();
        let sortedItems = [];
        function indexEquipment(data) {
            const items = data.items ?? data.features.map(f=>({...f.properties,id:f.id,location:"located"}));
            sortedItems = items.map(item=>({item, name:item.label.toLocaleLowerCase("fr")}))
                .sort((a,b)=>byLabel.compare(a.item.label,b.item.label));
        }
        const showSelection = () => {
            const item = visibleItems.get(selectedId);
            const panel = root.querySelector("[data-map-selection]");
            panel.hidden = !item;
            root.querySelector("[data-map-label]").textContent = item ? `${item.label}${item.location === "missing" ? " — sans position GPS" : item.location === "invalid" ? " — position GPS invalide" : ""}` : "";
            ui.shell.replaceContent(root.querySelector("[data-map-summary]"),item ? ui.shell.createRecordPreviewMarkup({fields:item.summary || []}) : "");
            for (const [id,entity] of entities) entity.label.show = id === selectedId;
            root.querySelector('[name="map_equipment"]').value = item?.id || "";
        };
        function filter() {
            preview?.hide();
            const query = search.value.trim().toLocaleLowerCase("fr");
            visibleItems.clear();
            for (const {item, name} of sortedItems) {
                const visible = name.includes(query);
                const marker = entities.get(item.id);
                if (marker && marker.show !== visible) marker.show = visible;
                if (visible) visibleItems.set(item.id, item);
            }
            if (!visibleItems.has(selectedId)) selectedId = undefined;
            ui.shell.replaceContent(root.querySelector("[data-map-picker]"), equipmentField([...visibleItems.values()],selectedId));
            showSelection(); viewer?.scene.requestRender();
        }
        function applyBackground(id) {
            const layer = backgrounds.find(layer=>layer.id === id);
            const signature = JSON.stringify(layer || null);
            if (signature !== backgroundSignature) {
                backgroundFailed = false;
                removeImageryError?.(); removeImageryError = undefined;
                let added;
                if (layer) {
                    const provider = new C.UrlTemplateImageryProvider({url:new URL(layer.url,SCRIPT_URL).href.replaceAll('%7B','{').replaceAll('%7D','}'),
                        tilingScheme:new C.WebMercatorTilingScheme(),
                        minimumLevel:layer.minimumLevel,maximumLevel:layer.maximumLevel,
                        rectangle:C.Rectangle.fromDegrees(...layer.bounds),credit:new C.Credit(window.NMPSharedApi.escapeHtml(layer.credit || ""),true)});
                    let reported = false;
                    removeImageryError = provider.errorEvent.addEventListener(()=>{
                        if (!destroyed && !reported) {reported=true;backgroundFailed=true;root.querySelector("[data-map-layer-status]").textContent="Fond local partiellement indisponible. Les équipements restent consultables.";setFeedback("Certaines images du fond local sont indisponibles. Les équipements restent consultables.","error");}
                    });
                    added = viewer.imageryLayers.addImageryProvider(provider);
                }
                if (imageryLayer) viewer.imageryLayers.remove(imageryLayer,true);
                imageryLayer = added; backgroundSignature = signature;
            }
            backgroundId = layer?.id || "";
            root.querySelector("[data-map-layer-status]").textContent = backgroundFailed ? "Fond local partiellement indisponible. Les équipements restent consultables." : layer
                ? `Fond local : ${layer.label}. Relief et bâtiments 3D non disponibles.`
                : "Fond détaillé, relief et bâtiments non disponibles.";
            viewer.scene.requestRender();
        }
        function configureBackgrounds(data) {
            backgrounds = data.backgrounds || [];
            const id = backgrounds.some(l=>l.id === backgroundId) ? backgroundId : backgrounds.find(l=>l.id === "photo")?.id || backgrounds[0]?.id || "";
            ui.shell.replaceContent(root.querySelector("[data-map-background]"),ui.createFieldMarkup({key:"map_background",label:"Fond de carte",inputType:"select",wide:true,value:id,
                options:backgrounds.length ? backgrounds.map(l=>({value:l.id,label:l.label})) : [{value:"",label:"Aucun fond local disponible"}],disabled:!backgrounds.length}));
            applyBackground(id);
            if (data.background_error) root.querySelector("[data-map-layer-status]").textContent = data.background_error;
        }
        async function selectEquipment(event) {
            if (event.target === root.querySelector('[name="map_background"]')) {
                try {applyBackground(event.target.value);} catch(error) {if(!destroyed){event.target.value=backgroundId;setFeedback(error.message,"error");}}
                return;
            }
            if (event.target !== root.querySelector('[name="map_equipment"]')) return;
            selectedId = event.target.value;
            showSelection(); viewer?.scene.requestRender();
            const entity = entities.get(selectedId);
            if (entity && viewer) {
                try { await viewer.zoomTo([entity],new C.HeadingPitchRange(0,C.Math.toRadians(-45),1500)); }
                catch (error) { if (!destroyed) setFeedback(error.message,"error"); }
            }
        }
        function home(vertical = false) {
            if (!viewer || !entities.size) return;
            const visible = [...entities.values()].filter(e=>e.show);
            if (!visible.length) return;
            viewer.zoomTo(visible, new C.HeadingPitchRange(0, C.Math.toRadians(vertical ? -90 : -45), 0));
        }
        function defaultView() {
            if (!viewer) return;
            hidePreview();
            const bounds = snapshot?.view_bounds || backgrounds[0]?.bounds;
            if (bounds) {
                viewer.camera.setView({destination:C.Rectangle.fromDegrees(...bounds),orientation:{heading:0,pitch:C.Math.toRadians(-90),roll:0}});
                viewer.scene.requestRender();
            } else home(true);
        }
        async function refresh() {
            if (destroyed || !viewer) return;
            if (busy) { pendingRefresh = true; return; }
            busy = true; refreshButton.disabled = true;
            setFeedback("Chargement des équipements…", "loading");
            try {
                const data = validateCollection(await load());
                if (destroyed) return;
                const ids = new Set(data.features.map(f=>f.id));
                for (const [id, entity] of entities) if (!ids.has(id)) { viewer.entities.remove(entity); entities.delete(id); }
                for (const feature of data.features) {
                    const position = C.Cartesian3.fromDegrees(...feature.geometry.coordinates);
                    const color = /^#[0-9a-f]{6}$/i.test(feature.properties.color || "") ? C.Color.fromCssColorString(feature.properties.color) : C.Color.GRAY;
                    let entity = entities.get(feature.id);
                    if (!entity) {
                        entity = viewer.entities.add({id:feature.id,position,point:{pixelSize:12,color,outlineColor:C.Color.WHITE,outlineWidth:2},label:{text:feature.properties.label,font:"14px sans-serif",pixelOffset:new C.Cartesian2(0,-24),showBackground:true}});
                        entities.set(feature.id, entity);
                    } else { entity.position = position; entity.label.text = feature.properties.label; entity.point.color = color; }
                }
                const first = !snapshot;
                snapshot = data;
                indexEquipment(data);
                filter();
                configureBackgrounds(data);
                renderLegend();void configureBoundary(data);
                const loaded = new Date(data.metadata.loaded_at);
                const loadedAt = Number.isNaN(loaded.valueOf()) ? data.metadata.loaded_at : loaded.toLocaleString("fr-FR");
                root.querySelector("[data-map-count]").textContent = `${data.features.length} géolocalisé(s) · ${data.metadata.missing} sans position · ${data.metadata.invalid} position(s) invalide(s) · actualisé le ${loadedAt}`;
                setFeedback(data.features.length ? "Équipements actualisés." : "Aucun équipement géolocalisé dans ce périmètre.");
                if (first) {
                    if (backgrounds.length) defaultView();
                    else home();
                }
            } catch (error) {
                if (!destroyed) setFeedback(`${error.message}${snapshot ? ` Dernières données conservées (${snapshot.metadata.loaded_at}).` : ""}`, "error");
            } finally {
                busy = false;
                if (!destroyed) refreshButton.disabled = false;
                if (pendingRefresh && !destroyed) { pendingRefresh = false; void refresh(); }
            }
        }
        async function click(event) {
            const action = event.target.closest("[data-action]")?.dataset.action;
            if (!action?.startsWith("map:")) return;
            try {
                if ((action === "map:zoom-in" || action === "map:zoom-out") && viewer) {
                    hidePreview();
                    const height = Math.max(1,viewer.camera.positionCartographic.height);
                    const controls = viewer.scene.screenSpaceCameraController;
                    if (action === "map:zoom-in") viewer.camera.zoomIn(Math.max(0,height-Math.max(controls?.minimumZoomDistance || 1,height/2)));
                    else viewer.camera.zoomOut(Math.max(0,Math.min(controls?.maximumZoomDistance || Number.POSITIVE_INFINITY,height*2)-height));
                    viewer.scene.requestRender();
                }
                if (action === "map:refresh") await refresh();
                if (action === "map:home" || action === "map:oblique") home();
                if (action === "map:vertical") defaultView();
                if (action === "map:inventory") await onInventory();
                if (action === "map:record") await consult(selectedId);
            } catch (error) { if (!destroyed) setFeedback(error.message, "error"); }
        }
        async function consult(id) {
            const item = visibleItems.get(id);
            if (!item || destroyed || openingRecord) return;
            openingRecord = true; preview?.hide();
            try { await openRecord(item.record_id); }
            catch (error) { if (!destroyed) setFeedback(error.message,"error"); }
            finally { openingRecord = false; }
        }
        function hidePreview() { preview?.hide(); }
        const unsubscribe = subscribe?.(refresh);
        function destroy() {
            if (destroyed) return;
            destroyed = true; boundarySequence++; root.removeEventListener("click", click); search.removeEventListener("input", filter);
            root.removeEventListener("change", selectEquipment);
            root.querySelector("[data-map-canvas]").removeEventListener("pointerleave", hidePreview);
            removeCameraListener?.(); removeImageryError?.(); preview?.destroy();
            unsubscribe?.(); unregister?.(); picker?.destroy(); viewer?.destroy();
            entities.clear();
            visibleItems.clear();
            sortedItems = [];
            snapshot = null;
        }
        unregister = ui.shell.registerViewDisposer(root, destroy);
        root.addEventListener("click", click); search.addEventListener("input", filter);
        root.addEventListener("change", selectEquipment);
        const ready = (async () => {
            try {
                C = await loadCesium(); if (destroyed) return;
                C.Ion.defaultAccessToken = "";
                // This viewer uses only local data, never Cesium ion services/assets.
                // Keep software and data attribution as text via the public API.
                C.CreditDisplay.cesiumCredit = new C.Credit("CesiumJS",true);
                viewer = new C.Viewer(root.querySelector("[data-map-canvas]"), {baseLayer:false,baseLayerPicker:false,
                    creditContainer:root.querySelector("[data-map-credits]"),
                    terrainProvider:new C.EllipsoidTerrainProvider(),geocoder:false,animation:false,timeline:false,
                    homeButton:false,sceneModePicker:false,navigationHelpButton:false,fullscreenButton:false,
                    infoBox:false,selectionIndicator:false,requestRenderMode:true});
                // Cesium stretches the edge texels of its first imagery layer globally.
                // Keep a global neutral base; municipal imagery must remain an overlay.
                const neutralColor = window.getComputedStyle?.(root).getPropertyValue("--surface").trim() || "#e3e8ef";
                viewer.scene.globe.baseColor = C.Color.fromCssColorString(neutralColor);
                const pixel = document.createElement("canvas");pixel.width=pixel.height=1;
                const paint = pixel.getContext("2d");paint.fillStyle=neutralColor;paint.fillRect(0,0,1,1);
                viewer.imageryLayers.addImageryProvider(new C.SingleTileImageryProvider({tileWidth:1,tileHeight:1,url:pixel.toDataURL("image/png")}));
                picker = new C.ScreenSpaceEventHandler(viewer.scene.canvas);
                preview = ui.shell.createRecordPreview({container:root.querySelector("[data-map-canvas]")});
                root.querySelector("[data-map-canvas]").addEventListener("pointerleave",hidePreview);
                removeCameraListener = viewer.camera.moveStart.addEventListener(hidePreview);
                picker.setInputAction(position=>{
                    const id = pickEquipment(position.endPosition,22);
                    const item = visibleItems.get(id);
                    if (!item || !entities.get(id)?.show) {
                        if (!preview.containsPointer(position.endPosition)) hidePreview();
                        return;
                    }
                    preview.show({title:item.label,subtitle:item.category,fields:item.summary || [],hint:"Cliquez sur le point pour consulter la fiche."},position.endPosition);
                },C.ScreenSpaceEventType.MOUSE_MOVE);
                picker.setInputAction(position=>{
                    selectedId = pickEquipment(position.position);
                    showSelection(); viewer.scene.requestRender();
                    void consult(selectedId);
                }, C.ScreenSpaceEventType.LEFT_CLICK);
                await refresh();
            } catch (error) {
                if (!destroyed) setFeedback(`Carte indisponible : ${error.message}${error.name === "CesiumAssetsError" ? "" : " Vérifiez aussi la prise en charge WebGL du poste."}`, "error");
            }
        })();
        return {ready,refresh,destroy};
    }
    window.NMPSharedCartography = {markup,createController,validateCollection};
})();
