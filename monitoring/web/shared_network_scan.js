(() => {
  "use strict";
  const key = value => String(value || "").trim().toLowerCase();

  function markup() {
    const ui = window.NMPSharedUi, c = ui.formControls;
    const field = c.createFieldMarkup, condition = c.createConditionalFieldsMarkup;
    return '<form id="shared-network-scan-form" class="modal-form" data-network-scan-form>'
      + c.createFormSectionMarkup({title:"Périmètre et options",columns:2,compact:true,fields:[
        field({key:"scan_mode",label:"Mode de scan",inputType:"select",value:"vlan",
          options:[{value:"vlan",label:"VLAN"},{value:"manual",label:"Plage manuelle"}]}),
        condition({name:"scan_mode",value:"vlan",active:true,inline:true,fields:[
          field({key:"scan_vlan",label:"VLAN",inputType:"number",value:1,min:0,max:255,required:true})]}),
        condition({name:"scan_mode",value:"manual",fields:[
          field({key:"scan_start_ip",label:"Début IP",value:"192.168.1.1",required:true}),
          field({key:"scan_end_ip",label:"Fin IP",value:"192.168.1.254",required:true})]}),
        field({key:"scan_vendor_online",label:"Rechercher les fabricants en ligne",inputType:"checkbox",uncheckedValue:null}),
        field({key:"scan_advanced",label:"Paramètres avancés",inputType:"checkbox",uncheckedValue:null}),
        condition({name:"scan_advanced",fields:[
          field({key:"scan_timeout_ms",label:"Timeout (ms)",inputType:"number",value:800,min:100,max:5000,required:true}),
          field({key:"scan_workers",label:"Sondes simultanées",inputType:"number",value:16,min:4,max:128,required:true})]}),
      ]})
      + c.createFeedbackMarkup({data:{feedback:true}})
      + '<div class="network-scan-toolbar"><div class="modal-scan-progress modal-scan-progress-inline"><progress data-progress value="0" max="100" aria-label="Progression du scan"></progress><span data-status class="muted" role="status">Prêt.</span></div>'
      + c.createModalActionsMarkup({className:"network-scan-actions",buttons:[
        {label:"Fermer",attrs:{"data-close":true}},{label:"Arrêter",disabled:true,attrs:{"data-stop":true}},
        {label:"Scanner",className:"primary-btn",type:"submit"},
      ]}) + '</div>'
      + ui.treeView.buildSectionMarkup({title:"Résultats",searchId:"network-scan-search",searchPlaceholder:"IP, nom, fabricant, MAC…",
        headId:"network-scan-head",bodyId:"network-scan-body",tableWrapClassName:"network-scan-results-wrap",emptyMessage:"Aucun résultat."})
      + '</form>';
  }

  function open(options = {}) {
    if (typeof options.openModal !== "function") throw new Error("Modal indisponible.");
    const ui = window.NMPSharedUi;
    const normalize = options.normalizeErrorMessage || (error => String(error || "Erreur inconnue."));
    let aborter = null, closed = false, rows = [];
    const openedModal = options.openModal("Scan réseau", markup(), options.modalOptions || {});
    const scanRoot = openedModal?.body instanceof HTMLElement ? openedModal.body : options.root instanceof HTMLElement ? options.root : document;
    const form = scanRoot.querySelector("[data-network-scan-form]");
    if (!(form instanceof HTMLFormElement)) return;
    const node = selector => form.querySelector(selector);
    const input = name => node('[name="' + name + '"]');
    const feedback = (message, kind = "info") => ui.formControls.setFeedbackState(node("[data-feedback]"), {message,kind});
    class NetworkScanTreeView extends ui.treeView.SharedTreeView {}
    const tree = new NetworkScanTreeView({
      headElement:node("#network-scan-head"),bodyElement:node("#network-scan-body"),searchInput:node("#network-scan-search"),
      getRows:() => rows,getRowKey:row => row.ip,emptyMessage:"Aucun résultat.",
      getColumns:() => [
        {key:"ip",label:"IP",priority:"primary",minWidth:105},
        {key:"displayName",label:"Nom",priority:"primary",minWidth:80,maxWidth:360,grow:2},
        {key:"vendor",label:"Fabricant",maxWidth:260},{key:"mac",label:"MAC",minWidth:145},
        {key:"stateLabel",label:"État",minWidth:100},
        {key:"actions",label:"Actions",actions:true,sortable:false,hideable:false},
      ],
      searchText:row => [row.ip,row.displayName,row.vendor,row.mac,row.stateLabel].join(" "),
      getRowClassName:row => row.role === "itops_proxy" ? "" : row.exists ? "scan-row-known" : "scan-row-new",
      rowActions:([row]) => {
        if (row.role === "itops_proxy") return [];
        return [
          ...(!row.exists && typeof options.onAdd === "function" ? [{id:"add",icon:"plus",label:"Ajouter l’équipement"}] : []),
          ...(typeof options.onWeb === "function" && window.NMPRemoteActions?.canRunBuiltinAction(row.existingDevice || row,"web")
            ? [{id:"web",icon:"screen",label:"Ouvrir l’interface web"}] : []),
          ...(row.exists && typeof options.onEdit === "function" ? [{id:"edit",icon:"edit",label:"Modifier l’équipement"}] : []),
        ];
      },
      onTreeAction:async ({actionId,rows:[row]}) => {
        if (closed || row.role === "itops_proxy") return;
        const action = {add:options.onAdd,web:options.onWeb,edit:options.onEdit}[actionId];
        try { await action?.(row); }
        catch (error) { if (!closed) feedback(normalize(error?.message || error),"error"); }
      },
    });
    tree.render();
    let renderFrame = null;
    const renderResults = () => {
      if (renderFrame !== null) return;
      renderFrame = requestAnimationFrame(() => { renderFrame = null; if (!closed) tree.render(); });
    };
    ui.formControls.refreshConditionalFields(form);
    const dispose = () => {
      if (closed) return;
      closed = true; aborter?.abort();
      if (renderFrame !== null) cancelAnimationFrame(renderFrame);
      tree.destroy();
    };
    const unregister = ui.shell.registerViewDisposer(form,dispose);
    const close = () => { if (!closed) { dispose(); unregister(); options.onClose?.(); } };
    form.addEventListener("click", event => {
      if (event.target.closest("[data-close]")) close();
      else if (event.target.closest("[data-stop]")) { aborter?.abort(); node("[data-stop]").disabled = true; }
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (aborter || closed || !form.reportValidity()) return;
      const advanced = input("scan_advanced").checked;
      const payload = {
        mode:input("scan_mode").value,vlan:Number(input("scan_vlan").value || 1),
        start_ip:input("scan_start_ip").value.trim(),end_ip:input("scan_end_ip").value.trim(),
        allow_vendor_online:input("scan_vendor_online").checked,
        timeout_ms:advanced ? Number(input("scan_timeout_ms").value || 800) : 800,
        max_workers:advanced ? Number(input("scan_workers").value || 16) : 16,
      };
      rows = []; tree.render();
      const controller = new AbortController();
      aborter = controller;
      const status = node("[data-status]"), progress = node("[data-progress]");
      const run = node('[type="submit"]'), stop = node("[data-stop]");
      run.disabled = true; stop.disabled = false;
      progress.value = 0; progress.max = 100;
      feedback(""); status.textContent = "Démarrage…";
      let reader, completed = false, ok = false, message = "";
      const receive = line => {
        if (!line.trim() || closed) return;
        const item = JSON.parse(line);
        if (item.type === "progress") {
          progress.max = Math.max(1,Number(item.total) || 1);
          progress.value = Math.min(Number(item.done) || 0,progress.max);
          status.textContent = "Scan en cours : " + progress.value + "/" + progress.max + " — trouvés : " + rows.length;
        } else if (item.type === "row" && item.row) {
          const existingDevice = options.resolveKnown?.(item.row.ip) || null;
          const row = {...item.row,ip:String(item.row.ip || ""),hostname:String(item.row.hostname || ""),
            vendor:String(item.row.vendor || ""),mac:String(item.row.mac || ""),role:String(item.row.role || ""),
            exists:Boolean(existingDevice || options.isKnown?.(item.row.ip)),existingDevice,existingName:String(existingDevice?.name || "")};
          row.displayName = row.role === "itops_proxy" ? "Proxy ITops" : row.existingName || row.hostname;
          row.stateLabel = row.role === "itops_proxy" ? "Proxy ITops" : row.exists ? "Déjà géré" : "Nouveau";
          const index = rows.findIndex(previous => key(previous.ip) === key(row.ip));
          if (index < 0) rows.push(row); else rows[index] = row;
          renderResults();
        } else if (item.type === "done") { completed = true; ok = Boolean(item.ok); message = String(item.message || ""); }
      };
      try {
        const response = await fetch("/network-scan/stream",{method:"POST",signal:controller.signal,
          headers:{"Content-Type":"application/json",...(options.headers?.() || {})},body:JSON.stringify(payload)});
        if (!response.ok || !response.body) throw new Error(response.status + " " + response.statusText);
        reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const packet = await reader.read();
          if (closed || controller.signal.aborted) break;
          if (packet.done) { buffer += decoder.decode(); if (buffer.trim()) receive(buffer); break; }
          buffer += decoder.decode(packet.value,{stream:true});
          const lines = buffer.split("\n"); buffer = lines.pop() || "";
          lines.forEach(receive);
        }
        if (closed) return;
        if (controller.signal.aborted) throw new DOMException("Scan arrêté","AbortError");
        if (!completed) throw new Error("Le flux du scan a été interrompu avant sa confirmation.");
        feedback(ok ? "" : "Erreur scan : " + (message || "inconnue"),ok ? "success" : "error");
        status.textContent = ok ? "Scan terminé : " + rows.length + " hôte(s)." : "Scan en erreur.";
      } catch (error) {
        const aborted = controller.signal.aborted;
        if (!aborted) controller.abort();
        if (!closed) {
          feedback(aborted ? "" : normalize(error.message),aborted ? "info" : "error");
          status.textContent = aborted ? "Scan annulé." : "Scan en erreur.";
        }
      } finally {
        reader?.releaseLock();
        if (aborter === controller) aborter = null;
        if (!closed) { run.disabled = false; stop.disabled = true; }
      }
    });
    return {close};
  }
  window.NMPNetworkScan = Object.freeze({open});
})();
