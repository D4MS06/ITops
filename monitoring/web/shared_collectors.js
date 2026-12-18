(() => {
    "use strict";
    const randomCode = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), n=>n.toString(16).padStart(2,"0")).join("");
    const accessName = (cfg,key)=>Object.hasOwn(cfg.credential_labels||{},key)?cfg.credential_labels[key]:key;
    const profileName = (cfg,key)=>cfg.profiles.find(p=>p.code===key)?.label || "Profil supprimé";
    const bindingName = (cfg,b)=>b.approved_ip ? b.approved_ip+" · "+profileName(cfg,b.profile_id) : b.code;
    const displayName = (cfg,op,key)=>op==="credentials"?accessName(cfg,key):op==="profiles"?profileName(cfg,key):
        bindingName(cfg,cfg.bindings.find(b=>b.code===key)||{code:key});
    function historySummary(samples,metrics={}) {
        const series = new Map();
        for (const sample of samples.slice().reverse()) {
            for (const row of sample.values) {
                if (row.attempt !== sample.observed_at) continue;
                const id = JSON.stringify([row.metric || row.field,row.instance ?? ""]);
                if (!series.has(id)) series.set(id,{points:[],label:""});
                const entry = series.get(id);
                const valid = row.quality === "ok" && Number.isFinite(row.value);
                if (valid) entry.label = [metrics[row.metric]?.label || row.field || row.metric,
                    row.instance,row.unit].filter(Boolean).join(" · ");
                entry.points.push({time:row.attempt,value:valid ? row.value : null});
            }
        }
        const graphs = [];
        for (const {label,points} of series.values()) {
            const values = points.filter(p=>p.value != null).map(p=>p.value);
            if (values.length < 2) continue;
            const low = Math.min(...values), high = Math.max(...values);
            const span = points.at(-1).time-points[0].time || 1;
            const line = [];
            const dots = [];
            let connected = false;
            for (const p of points) {
                if (p.value == null) { connected = false; continue; }
                const x = 5+390*(p.time-points[0].time)/span;
                const y = high===low ? 42 : 80-75*(p.value-low)/(high-low);
                line.push((connected ? "L":"M")+x+" "+y);
                dots.push(`<circle cx="${x}" cy="${y}" r="2" fill="currentColor"/>`);
                connected = true;
            }
            const caption = window.NMPSharedApi.escapeHtml(label+" · min "+low+" · max "+high);
            graphs.push(`<figure class="shared-measure-series"><figcaption>${caption}</figcaption>
                <svg role="img" aria-label="${caption}" viewBox="0 0 400 85"><path fill="none"
                stroke="currentColor" stroke-width="2" d="${line.join(" ")}"/>${dots.join("")}</svg></figure>`);
            if (graphs.length === 8) break;
        }
        return graphs.length ? window.NMPSharedUi.formControls.createFormSectionMarkup({
            title:"Évolution des mesures",description:"Huit premières séries numériques · de la plus ancienne à la plus récente",
            columns:2,fields:graphs}) : "";
    }

    function renderResults(host, title, columns, rows, summary = "", actions = {}, layout = {}) {
        const tree = window.NMPSharedUi.treeView;
        const prefix = host.hasAttribute("data-results") ? "snmp-detail" : host.hasAttribute("data-metrics") ? "metric" : "snmp";
        const escape = window.NMPSharedApi.escapeHtml;
        window.NMPSharedUi.shell.replaceContent(host,summary+tree.buildSectionMarkup({
            title,searchId:prefix+"-search",headId:prefix+"-head",bodyId:prefix+"-body",
            searchPlaceholder:"Rechercher dans les résultats",...layout
        }));
        class CollectorTree extends tree.SharedTreeView {}
        const view = new CollectorTree({
            headElement:host.querySelector("#"+prefix+"-head"),bodyElement:host.querySelector("#"+prefix+"-body"),
            searchInput:host.querySelector("#"+prefix+"-search"),columnAttr:"snmp-col",
            emptyMessage:"Aucun résultat",searchThreshold:5,
            getRows:()=>rows,getRowKey:row=>row.id,...actions,
            getColumns:()=>[...Object.entries(columns).map(([key,label])=>({
                key,label,renderCell:row=>escape(String(row[key] ?? "—"))
            })),...(actions.rowActions ? [{key:"actions",label:"Actions",actions:true,sortable:false,hideable:false}] : [])],
            searchText:row=>Object.values(row).join(" ")
        });
        view.render();
        return view;
    }

    function osRule(config,module,label) {
        const normalize=value=>{
            const key=String(value||"").trim().toLowerCase().replace(/\s+/g," ");
            return key==="dsm"?"synology dsm":key;
        };
        return config.os_rules?.find(r=>r.module===module && normalize(r.os_name)===normalize(label));
    }

    async function deviceMode(form,module,id,current,previous) {
        const cfg=await requestJson("/collectors/status",{errorPresentation:"inline",showGlobalLoading:false}).catch(()=>null);
        if(!form.isConnected) return;
        function showField(spec){
            const anchor=form.elements.device_subtype||form.elements.ip;
            if(!anchor) return;
            form.querySelector('[data-shared-field="snmp_mode"]')?.remove();
            anchor.closest("[data-shared-field]").insertAdjacentHTML("afterend",window.NMPSharedUi.createFieldMarkup({
                key:"snmp_mode",label:"Collecte SNMP",...spec
            }));
            return form.elements.snmp_mode;
        }
        if(!cfg?.privileged){
            const render=()=>showField({disabled:true,options:["Indisponible"],
                help:cfg?"Droits d’administration SNMP requis":"Chargement SNMP impossible. Rouvrez la fiche."});
            render();
            return {render,save:async()=>{}};
        }
        const off=cfg.disabled_devices?.[module]?.includes(id) || false;
        const assigned=cfg.bindings.filter(b=>b.source==="device" && b.module===module && b.record_id===id);
        let mode=previous || (off?"off":"auto");
        const os=()=>form.elements.device_subtype?.value||current.device_subtype||current.type||"";
        function selection(){
            const rule=osRule(cfg,module,os());
            const b=assigned[0];
            const manual=assigned.length>1 || (b && (!b.os_name || b.condition || b.group || Object.keys(b.mappings||{}).length));
            const profile=cfg.profiles.find(p=>p.code===(manual?b.profile_id:rule?.profile_id));
            const ready=!manual && rule?.enabled && profile && (b?.credential_id||rule.credential_id||cfg.defaults?.credential_id);
            const seconds=b?.interval_s||rule?.interval_s||profile?.interval_s||cfg.defaults?.interval_s||900;
            const info=manual?"Configuration individuelle dans le moteur SNMP":
                !profile?"Aucun profil SNMP configuré pour cet OS":
                !rule.enabled?"Collecte suspendue pour cet OS":!ready?"Aucun accès SNMP associé":
                !b?.enabled || b.os_name!==rule.os_name || b.approved_ip!==form.elements.ip?.value.trim()
                    ?"Enregistrez la fiche pour approuver l’adresse IP."
                    :"Fréquence par défaut : "+(seconds%60===0?seconds/60+" min":seconds+" s");
            return {rule,ready,help:[profile?.label,info,cfg.paused?"Moteur suspendu":""].filter(Boolean).join(" · ")};
        }
        function render(){
            const select=showField({value:mode,options:[
                    {value:"auto",label:"Automatique"},{value:"off",label:"Désactivée"}],
                help:mode==="off"?"Exception pour cet équipement":selection().help
            });
            if(!select) return;
            select.onchange=event=>{
                mode=event.target.value;
                render();
                form.elements.snmp_mode.focus();
            };
        }
        render();
        return {render,get value(){return mode;},async save(recordId){
            const disabled=mode==="off";
            const {rule,ready}=selection();
            const ip=form.elements.ip?.value.trim()||current.ip;
            const b=assigned[0];
            const value={module,record_id:String(recordId),disabled};
            if(!disabled && ready && ip && (!b?.enabled || b.approved_ip!==ip || b.os_name!==rule.os_name)){
                if(!await window.NMPSharedUi.dialogs.showConfirm({title:"Autoriser la collecte SNMP",
                    message:"Autoriser la lecture de "+ip+" avec le profil "+profileName(cfg,rule.profile_id)+" ?",
                    confirmLabel:"Autoriser",cancelLabel:"Plus tard"})) return;
                value.approved_ip=ip;
                value.os_name=rule.os_name;
            } else if(disabled===off) return;
            try{
                await requestJson("/collectors/device_mode",{method:"POST",body:JSON.stringify({revision:cfg.revision,value}),errorPresentation:"inline"});
                await loadTargets();
            } catch(error){
                throw Error("Fiche enregistrée. Réglage SNMP non appliqué. Rouvrez la fiche. "+error.message);
            }
        }};
    }

    async function configureOs({requestJson,module,label,rename}) {
        const cfg=await requestJson("/collectors/status");
        if (!cfg.privileged) return rename();
        const rule=osRule(cfg,module,label);
        const {shell,formControls:ui,notifications,createModalActionsMarkup}=window.NMPSharedUi;
        const field=ui.createFieldMarkup;
        const modal=shell.createChildModal({title:"Paramètres de l’OS · "+label,bodyMarkup:
            '<form class="modal-form">'+ui.createFormSectionMarkup({title:"Synchronisation SNMP",
            description:"Le profil est proposé aux fiches de cet OS. Chaque adresse doit être approuvée sur sa fiche.",
            fields:[
                field({key:"profile_id",label:"Profil de collecte",value:rule?.profile_id||"",options:[
                    {value:"",label:"Non configuré"},...cfg.profiles.map(p=>({value:p.code,label:p.label}))]}),
                field({key:"enabled",label:"Autoriser la collecte",inputType:"checkbox",checked:rule?.enabled??true,uncheckedValue:null}),
                field({key:"credential_id",label:"Compte technique",value:rule?.credential_id||"",options:[
                    {value:"",label:cfg.defaults?.credential_id?"Accès général · "+accessName(cfg,cfg.defaults.credential_id):"Aucun compte sélectionné"},
                    ...cfg.credentials.map(value=>({value,label:accessName(cfg,value)}))],
                    help:"Sélectionnez un compte enregistré dans Comptes techniques."})
            ]})+'<div role="alert"></div>'+createModalActionsMarkup({buttons:[
                {type:"button",name:"renameOs",label:"Renommer l’OS",disabled:!!rule,title:rule?"Détacher le profil avant de renommer":""},
                {type:"submit",className:"primary-btn",label:"Enregistrer le réglage SNMP"}
            ]})+'</form>'});
        const form=modal.body.querySelector("form");
        form.onsubmit=event=>{
            event.preventDefault();
            return ui.runSubmission(form,async()=>{
                const v=Object.fromEntries(new FormData(form));
                if (!v.profile_id && !rule) return modal.close("cancel");
                try{
                    const value=v.profile_id?{...rule,module,os_name:label,profile_id:v.profile_id,
                        enabled:form.elements.enabled.checked,credential_id:v.credential_id||null}:rule;
                    await requestJson("/collectors/os_rules",{method:"POST",body:JSON.stringify({
                        revision:cfg.revision,value,remove:!v.profile_id})});
                    modal.close("saved");
                    notifications.show({key:"collector",kind:"success",message:"Configuration SNMP de l’OS enregistrée."});
                }catch(e){form.querySelector("[role=alert]").textContent=e.message;}
            });
        };
    }

    const protocols=[{value:"sha256",label:"SHA-256 (recommandé)"},{value:"sha1",label:"SHA (SHA-1, compatibilité)"}];
    function snmpFields(version,field,secret,stored={}) {
        if(version==="v2c") return [secret("community","Communauté SNMP","SNMPv2c transmet la communauté sans chiffrement.")];
        return [
            field({key:"username",label:"Nom d’utilisateur",value:stored.username||"",required:true,maxLength:32}),
            field({key:"auth_protocol",label:"Protocole d’authentification",value:stored.auth_protocol||"sha256",options:protocols}),
            secret("auth","Mot de passe d’authentification","8 caractères minimum."),
            field({key:"encryption",label:"Confidentialité SNMP",value:"Activée · AES-128",readOnly:true,disabled:true}),
            secret("privacy","Mot de passe de chiffrement","8 caractères minimum. Utilisez un mot de passe distinct.")
        ];
    }

    class TechnicalIdentity extends HTMLElement {
        connectedCallback(){
            this.ready=this.load();
        }
        async load(){
            const standard=this.parentElement.querySelector("[data-standard-credentials]");
            const ui=window.NMPSharedUi;
            const canEdit=this.dataset.edit==="true";
            this.pathFor=id=>"/collectors/accounts/"+encodeURIComponent(id)+"/identity";
            try {
                const stored=this.dataset.record
                    ? await requestJson(this.pathFor(this.dataset.record),{showGlobalLoading:false,errorPresentation:"inline"})
                    : {version:"standard"};
                if(!this.isConnected) return;
                this.stored=stored;
                const field=ui.createFieldMarkup;
                ui.shell.replaceContent(this,field({key:"credential_type",label:"Type d’identifiant",value:stored.version,
                    disabled:!canEdit,options:[{value:"standard",label:"Standard"},{value:"v2c",label:"SNMPv2c"},{value:"v3",label:"SNMPv3"}]})+
                    '<div class="modal-settings-grid" data-account-fields></div>');
                const selector=this.querySelector("select");
                const container=this.querySelector("[data-account-fields]");
                const draw=()=>{
                    const version=selector.value;
                    const existing=version===stored.version;
                    this.version=version;
                    standard.hidden=version!=="standard";
                    for(const input of standard.querySelectorAll("input,button")){
                        if(!input.hasAttribute("data-original-disabled")) input.dataset.originalDisabled=String(input.disabled);
                        input.disabled=standard.hidden||input.dataset.originalDisabled==="true";
                    }
                    if(!standard.hidden) {ui.shell.replaceContent(container,"");return;}
                    const control=spec=>field({...spec,key:"snmp_"+spec.key,disabled:spec.disabled||!canEdit});
                    const secret=(key,label,help)=>{
                        const input=control({key,label,inputType:"password",autocomplete:"new-password",required:!existing,
                            placeholder:existing?"••••••••":"",help:existing?"Vide pour conserver le secret.":help});
                        return !existing?input:'<div class="password-reveal-field">'+input+ui.createIconActionButtonMarkup({
                            type:"button",icon:"key",title:"Consulter · "+label,data:{snmp_reveal:key}
                        })+'</div>';
                    };
                    ui.shell.replaceContent(container,snmpFields(version,control,secret,existing?stored:{}).join(""));
                    for(const btn of container.querySelectorAll("[data-snmp-reveal]")){
                        btn.onclick=()=>revealSnmpSecret(stored.code,btn.dataset.snmpReveal,this);
                    }
                };
                selector.onchange=draw;
                draw();
            } catch {
                this.textContent="Identifiants indisponibles. Rouvrez la fiche.";
            }
        }
        async prepare(){
            await this.ready;
            if(!this.stored || !this.isConnected) throw Error("Rouvrez la fiche pour vérifier les identifiants.");
            if(this.dataset.edit!=="true") return null;
            const version=this.version,stored=this.stored;
            const value={version};
            for(const input of this.querySelectorAll("[name^=snmp_]:enabled")){
                if(input.type==="password" && !input.value) continue;
                value[input.name.slice(5)]=input.value;
            }
            if(version===stored.version && Object.entries(value).every(([k,v])=>v===stored[k])) return null;
            if(version!==stored.version && ((version==="v2c" && !value.community) || (version==="v3" && (!value.auth || !value.privacy))))
                throw Error("Complétez les identifiants SNMP.");
            if(version==="v3" && (!value.username.trim() || [value.auth,value.privacy].some(v=>v!==undefined && v.length<8)))
                throw Error("Vérifiez le nom d’utilisateur et les mots de passe SNMPv3 (8 caractères minimum).");
            if(version==="standard" && stored.in_use) throw Error("Ce compte est utilisé. Modifiez d’abord les associations SNMP.");
            if(stored.code && !await window.NMPSharedUi.dialogs.showConfirm({
                title:"Modifier le compte technique",
                message:version==="standard"?"Supprimer les identifiants SNMP de ce compte ? Retirez d’abord les associations.":"Appliquer la modification à tous les équipements utilisant ce compte ?",
                confirmLabel:"Confirmer",cancelLabel:"Annuler"})) return false;
            return async(id=this.dataset.record)=>{
                if(!id) throw Error("Compte technique introuvable.");
                const path=this.pathFor(id);
                const current=this.dataset.record ? stored : await requestJson(path,{errorPresentation:"inline"});
                if(current.version!==stored.version) throw Error("Identifiants modifiés. Rouvrez la fiche.");
                return requestJson(path,{method:"PUT",body:JSON.stringify({revision:current.revision,value}),errorPresentation:"inline"});
            };
        }
    }
    customElements.define("itops-technical-identity",TechnicalIdentity);
    async function enrichAccounts(rows, request) {
        try {
            const accounts=await request("/collectors/accounts",{showGlobalLoading:false,errorPresentation:"inline"});
            const byRecord=new Map(accounts.filter(item=>item.record_id).map(item=>[item.record_id,item]));
            for (const row of rows) row.technicalIdentity=byRecord.get(row.id)||{version:"standard",protocol:"Standard"};
        } catch {
            for (const row of rows) row.technicalIdentity={protocol:"Indisponible"};
        }
    }

    function secretActions(identity) {
        const labels=identity.version==="v3"?{auth:"Mot de passe d’authentification",privacy:"Mot de passe de chiffrement"}:
            identity.version==="v2c"?{community:"Communauté SNMP"}:{};
        return Object.entries(labels).map(([field,label])=>({
            id:"credential:"+field,icon:field==="privacy"?"shield":"key",title:"Consulter · "+label
        }));
    }

    async function mount({root, requestJson}) {
        const {shell,formControls:ui} = window.NMPSharedUi;
        shell.replaceContent(root,'<section data-shared-surface="workspace" data-snmp-workspace>Chargement…</section>');
        const host = root.querySelector("[data-snmp-workspace]");
        let state;
        try {
            state = await requestJson("/collectors/status");
        } catch (error) {
            if (!host.isConnected) return;
            host.textContent = "Impossible de charger la configuration SNMP.";
            throw error;
        }
        if (!host.isConnected) return;
        const shared = window.NMPSharedUi;
        const titles = {
            profiles:"Profils de collecte SNMP", paused:"Paramètres du moteur SNMP",
            credentials:"Identifiants", bindings:"Affectations", runs:"Tableau de bord et journal",
            preview:"Tester sans enregistrer", refresh:"Actualiser maintenant", latest:"Dernières valeurs",
            history:"Historique", events:"Alertes et rétablissements"
        };
        const inventories = {
            profiles:{label:"Nom",manufacturer:"Constructeur",device_type:"Type",count:"Métriques",usage:"Affectations",active:"Actives"},
            credentials:{label:"Nom de l’accès",count:"Affectations"},
            bindings:{module:"Module",approved_ip:"Adresse IP",profile_id:"Profil",status:"État"}
        };
        const settings = ["paused","credentials","bindings"];
        const monitoring = ["runs","latest","history","events","refresh","preview"];
        const filters = {usage:"",type:"",query:""};
        let version = 0;
        function show(op = "profiles") {
            if (settings.includes(op) && !state.privileged) return;
            const profiles = op === "profiles";
            const pages = settings.includes(op) ? settings : monitoring;
            const navigation = profiles ? "" : shared.inventory.createActionsMarkup({
                actions:["profiles",...pages.filter(key=>key!==op)].map(key=>({
                    name:"navigate",value:key,label:key==="profiles"?"Retour aux profils":titles[key]
                }))
            });
            shell.replaceContent(host,(profiles ? "" : `<div class="shared-inventory-actions">${navigation}</div>`)+
                '<div data-snmp-content></div>');
            const content = host.querySelector("[data-snmp-content]");
            host.querySelectorAll("[name=navigate]").forEach(button=>button.onclick=()=>show(button.value));
            const current = ++version;
            const valid = () => host.isConnected && current === version;
            const title = titles[op];
            const reload = async () => {
                if (!host.isConnected) return;
                const next = await requestJson("/collectors/status");
                if (!host.isConnected || next.revision < state.revision) return;
                state = next;
                if (valid()) show(op);
            };
            const edit = (code="") => {
                const child = ["credentials","preview"].includes(op);
                const back = ui.createActionButtonMarkup({type:"button",label:"Retour à la liste",name:"back"});
                let modal;
                const done = async () => {
                    modal?.close("saved");
                    await reload();
                };
                editor({requestJson,state,op,code,done,display:bodyMarkup=>{
                    if (child) {
                        let unregister;
                        modal = shell.createChildModal({title,bodyMarkup,onClose:()=>unregister?.()});
                        unregister = shell.registerViewDisposer(content,()=>modal.close("navigation"));
                        return modal.body;
                    }
                    if (inventories[op]) {
                        const list = content.querySelector("[data-snmp-list]");
                        const panel = content.querySelector("[data-snmp-editor]");
                        const position = shell.captureViewState(list);
                        list.hidden = true;
                        shell.replaceContent(panel,back+bodyMarkup);
                        panel.querySelector("[name=back]").onclick = () => {
                            shell.replaceContent(panel,"");
                            list.hidden = false;
                            shell.restoreViewState(list,position);
                        };
                        return panel;
                    }
                    shell.replaceContent(content,ui.createFormSectionMarkup({
                        title,fields:[bodyMarkup],columns:1,
                        description:op==="paused" ? "La suspension bloque les collectes automatiques et manuelles. Les tests sans enregistrement restent disponibles." : ""
                    }));
                    return content;
                }});
            };
            if (inventories[op]) {
                const rows = state[op].map(item => {
                    if (op === "credentials") return {id:item,code:item,label:accessName(state,item),count:state.bindings.filter(b=>(b.credential_id||(b.os_name && osRule(state,b.module,b.os_name)?.credential_id)||state.defaults?.credential_id)===item).length};
                    if (profiles) {
                        const links = state.bindings.filter(b=>b.profile_id===item.code);
                        return {id:item.code,code:item.code,label:item.label,manufacturer:item.manufacturer,device_type:item.device_type,count:item.metrics.filter(m=>m.enabled!==false).length,
                            usage:links.length,active:links.filter(b=>b.enabled).length,
                            table:item.metrics.some(m=>m.kind==="table")};
                    }
                    return {id:item.code,code:item.code,module:item.module,record_id:item.record_id,
                        approved_ip:item.approved_ip,profile_id:profileName(state,item.profile_id),status:item.source==="device" && state.disabled_devices?.[item.module]?.includes(item.record_id)?"Désactivée sur la fiche":item.enabled?"Active":"Inactive"};
                });
                shell.replaceContent(content,'<div data-snmp-list></div><div data-snmp-editor></div>');
                const list = content.querySelector("[data-snmp-list]");
                const filter = (key,label,yes,no)=>({key,label,id:"snmp-"+key,value:filters[key],
                    options:[{value:"",label:"Tous"},{value:"yes",label:yes},{value:"no",label:no}]});
                const matches = (key,flag) => !filters[key] || filters[key]===(flag?"yes":"no");
                const actions = state.privileged ? {
                    rowActions:([row])=>op==="credentials" && state.account_codes?.includes(row.code)?[]:[
                        {id:"edit",label:"Modifier",icon:"edit"},
                        {id:"delete",label:"Supprimer",icon:"delete",danger:true}
                    ],
                    onTreeAction:async ({actionId,rows:[row]})=>{
                        if (!valid() || !row) return;
                        if (actionId==="edit") edit(row.code);
                        if (actionId==="delete") await removeItem({op,code:row.code,state,requestJson,done:reload,valid});
                    }
                } : {};
                const view = renderResults(list,title,inventories[op],rows,"",{
                    ...actions,searchThreshold:0,emptyMessage:profiles && !rows.length?"Aucun profil de collecte enregistré.":"Aucun résultat",
                    getRows:()=>profiles ? rows.filter(row=>matches("usage",row.usage>0) && matches("type",row.table)) : rows,
                    onSearchChanged:query=>{if(profiles) filters.query=query;}
                },{
                    description:op==="credentials"?"Créez ou modifiez les identifiants dans la fiche du compte technique. Les anciens accès non rattachés restent modifiables ici.":profiles ? "Planification SNMP "+(state.paused?"suspendue":"active") : "",
                    inventoryActions:{
                        create:state.privileged && op!=="credentials" ? {name:"add",label:profiles?"Créer un profil":"Ajouter"} : null,
                        actions:profiles ? [{name:"monitor",label:"Suivi des collectes"},
                            {name:"resetFilters",label:"Réinitialiser les filtres"},
                            state.privileged && {name:"settings",title:titles.paused,iconOnly:true,icon:"settings"}] : []
                    },
                    searchValue:profiles ? filters.query : "",
                    searchPlaceholder:profiles?"Nom, constructeur ou type":"Rechercher",
                    filtersMarkup:profiles ? shared.treeView.buildQuickFiltersMarkup({filters:[
                        filter("usage","Affectation","Profils affectés","Profils non affectés"),
                        filter("type","Lecture","Avec table","Sans table")
                    ]}) : ""
                });
                if (state.privileged && op!=="credentials") list.querySelector("[name=add]").onclick = ()=>edit();
                if (profiles) {
                    if (state.privileged) list.querySelector("[name=settings]").onclick = ()=>show("paused");
                    list.querySelector("[name=monitor]").onclick = ()=>show("runs");
                    const controls = list.querySelectorAll("[data-tree-quick-filter]");
                    controls.forEach(control=>control.onchange=()=>{
                        filters[control.dataset.treeQuickFilter]=control.value;
                        view.render();
                    });
                    list.querySelector("[name=resetFilters]").onclick=()=>{
                        controls.forEach(control=>{filters[control.dataset.treeQuickFilter]=control.value="";});
                        const search = list.querySelector("#snmp-search");
                        filters.query=search.value="";
                        search.dispatchEvent(new Event("input",{bubbles:true}));
                    };
                }
            } else if (op === "preview") {
                shell.replaceContent(content,ui.createActionButtonMarkup({type:"button",name:"test",label:title}));
                content.querySelector("[name=test]").onclick = ()=>edit();
            } else edit();
        }
        show();
    }

    async function removeItem({op,code,state,requestJson,done,valid}) {
        const {dialogs,notifications} = window.NMPSharedUi;
        if (op==="profiles" && (state.bindings.some(b=>b.profile_id===code)||state.os_rules?.some(r=>r.profile_id===code))) {
            notifications.show({key:"collector",kind:"error",message:"Retirez les affectations de ce profil avant de le supprimer."});
            return;
        }
        if (!await dialogs.showConfirm({title:"Suppression SNMP",message:"Supprimer « "+displayName(state,op,code)+" » ?",
            danger:true,confirmLabel:"Supprimer"}) || !valid()) return;
        await requestJson("/collectors/"+op,{method:"POST",body:JSON.stringify({
            revision:state.revision,remove:true,value:code})});
        await loadTargets();
        if (valid()) await done();
        notifications.show({key:"collector",kind:"success",message:"Suppression effectuée."});
    }

    function editor({requestJson,state,op,code="",context,done,display,suggestedName=""}) {
        const {formControls:ui,notifications} = window.NMPSharedUi;
        const field = ui.createFieldMarkup;
        const allBindings = state.bindings;
        if (context) state = {...state,bindings:allBindings.filter(b => b.source === context.source &&
            b.module === context.module && b.record_id === context.record_id)};
        const labels = {profiles:code?"Enregistrer les modifications":"Créer le profil",
            bindings:"Enregistrer l’affectation",credentials:"Enregistrer les identifiants",
            runs:"Actualiser le journal",paused:"Enregistrer la planification",preview:"Lancer le test",
            refresh:"Actualiser maintenant",history:"Afficher l’historique",events:"Afficher les alertes",latest:"Afficher les mesures"};
        const body = display(`<form id="collector-editor">
            <div id="collector-fields"></div>
            <div role="alert" id="collector-error"></div>
            ${window.NMPSharedUi.createModalActionsMarkup({buttons:[{type:"submit",className:"primary-btn",label:labels[op]}]})}
            <div id="collector-output" aria-live="polite"></div>
        </form>`);
        const form = body.querySelector("#collector-editor");
        const fields = form.querySelector("#collector-fields");
        const error = form.querySelector("#collector-error");
        const output = form.querySelector("#collector-output");
        const examples = {
            profiles:state.templates[0],
            bindings:{code:"",source:"device",module:"",record_id:"",address_field:context?.initialAddressField||"ip",
                approved_ip:context?.initialIp||"",profile_id:state.profiles[0]?.code || "",credential_id:null,
                enabled:false,history:null,mappings:{},modes:{},...context}
        };
        const defaults = state.defaults || {interval_s:900,port:161,timeout_s:3,retries:1,history:false,retention_days:30};
        const fold = (label,html)=>`<details class="modal-section"><summary>${window.NMPSharedApi.escapeHtml(label)}</summary>${html}</details>`;
        const access = (data,global=false)=>field({key:"credential_id",label:"Compte technique",value:data.credential_id||"",
            options:[{value:"",label:global?"Aucun par défaut":"Hériter"},...state.credentials.map(value=>({value,label:accessName(state,value)}))]});
        const numeric = (data,key,label,min,max,global=false)=>field({key,label,inputType:"number",min,max,
            required:global,value:data[key]??"",help:global?"":"Vide pour hériter"});
        const timing = (data,global=false)=>[
            numeric(data,"interval_s","Fréquence (secondes)",30,86400,global),
            field({key:"history",label:"Historisation",value:data.history==null?"":String(data.history),
                options:[...global?[]:[{value:"",label:"Hériter"}],{value:"true",label:"Active"},{value:"false",label:"Inactive"}]})
        ];
        const transport = (data,global=false)=>[
            numeric(data,"port","Port UDP",1,65535,global),numeric(data,"timeout_s","Délai (secondes)",1,10,global),
            numeric(data,"retries","Tentatives supplémentaires",0,3,global)
        ];
        const readSettings = v=>({credential_id:v.credential_id||null,history:v.history===""?null:v.history==="true",
            ...Object.fromEntries(["interval_s","port","timeout_s","retries"].map(k=>[k,v[k]?Number(v[k]):null]))});
        const slug = label=>label.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase()
            .replace(/[^a-z0-9]+/g,"_").replace(/^[^a-z]+/,"").slice(0,64)||"profil_"+randomCode().slice(0,8);
        function editDefinition(op, initial, importedProfile=false) {
            const input = (key,label,value,options,extra={}) => field({key,label,value,options,...extra});
            const check = (key,label,value) => field({key,label,checked:value,inputType:"checkbox",uncheckedValue:null});
            const group = (title,controls) => ui.createFormSectionMarkup({title,columns:2,fields:controls});
            const required = {required:true};

            const data = initial;

            if (op === "profiles") {
                const metrics = structuredClone(data.metrics);
                fields.insertAdjacentHTML("beforeend",group("Informations générales",[
                    input("label","Nom",data.label,null,required),input("manufacturer","Constructeur",data.manufacturer),
                    input("device_type","Type d’appareil",data.device_type),input("description","Description",data.description)
                ])+'<div data-metrics></div>'+fold("Fréquence et historisation",
                    group("Réglages du profil",timing(data))));
                const container = fields.querySelector("[data-metrics]");
                function draw(){
                    const rows=metrics.map((m,i)=>({id:String(i),label:m.label,unit:m.unit,
                        enabled:m.enabled===false?"Non":"Oui",frequency:m.interval_s?m.interval_s+" s":"Héritée"}));
                    renderResults(container,"Informations à collecter",{enabled:"Collecter",label:"Information",unit:"Unité",frequency:"Fréquence"},rows,"",{
                        rowActions:([row])=>[
                            {id:"toggle",label:row.enabled==="Oui"?"Désactiver":"Activer",icon:row.enabled==="Oui"?"ban":"play"},
                            {id:"edit",label:"Modifier",icon:"edit"},
                            {id:"delete",label:"Retirer",icon:"delete",danger:true}],
                        onTreeAction:async ({actionId,rows:[row]})=>{
                            const i=Number(row.id);
                            if(actionId==="edit") return metricEditor(i);
                            if(actionId==="toggle") metrics[i].enabled=metrics[i].enabled===false;
                            if(actionId==="delete" && await window.NMPSharedUi.dialogs.showConfirm({
                                title:"Retirer la métrique",message:"Retirer "+row.label+" du profil ?",confirmLabel:"Retirer"})) metrics.splice(i,1);
                            if(container.isConnected) draw();
                        }
                    },{inventoryActions:{create:{id:"add-metric",label:"Ajouter une métrique"}}});
                    container.querySelector("#add-metric").onclick=()=>metricEditor(metrics.length);
                }
                function metricEditor(index){
                    const m=metrics[index]||{};
                    const n="m0_";
                    const main=group("Métrique",[
                        input(n+"key","Clé",m.key,null,required),input(n+"label","Libellé",m.label,null,required),
                        input(n+"oid","OID numérique",m.oid,null,required),
                        input(n+"kind","Lecture",m.kind,["scalar","table"]),
                        input(n+"type","Type",m.type,["text","integer","boolean","counter64"]),
                        input(n+"unit","Unité",m.unit),
                        ]);
                    const advanced = group("Conversion et seuils",[
                        input(n+"category","Rubrique",m.category||"",null,{maxlength:48,placeholder:"Automatique"}),
                        input(n+"display_order","Ordre d’affichage",m.display_order||0,null,{inputType:"number",min:0,max:999}),
                        input(n+"highlight","Afficher dans le résumé",String(highlighted(m)),[{value:"false",label:"Non"},{value:"true",label:"Oui"}]),
                        input(n+"below","Alerte sous",m.threshold?.below,null,{inputType:"number",step:"any"}),
                        input(n+"recovery","Rétablissement à partir de",m.threshold?.recovery,null,{inputType:"number",step:"any"}),
                        input(n+"consecutive","Mesures consécutives",m.threshold?.consecutive ?? 2,null,{inputType:"number",min:1,max:100}),
                        input(n+"interval_s","Intervalle en secondes",m.interval_s ?? "",null,
                            {inputType:"number",min:30,max:86400,help:"Vide pour hériter"}),
                        input(n+"conversion","Conversion",m.conversion?.kind,["identity","scale","ratio","enum","complement","used_percent"]),
                        input(n+"parameter","Facteur, clé de capacité ou dictionnaire JSON",
                            m.conversion?.kind === "enum" ? JSON.stringify(m.conversion.choices) :
                            ["ratio","used_percent"].includes(m.conversion?.kind) ? m.conversion.capacity : m.conversion?.factor),
                    ]);
                    const shell=window.NMPSharedUi.shell;
                    let release;
                    const modal=shell.createChildModal({title:m.label?"Modifier la métrique":"Ajouter une métrique",
                        onClose:()=>release?.(),bodyMarkup:'<form>'+main+fold("Paramètres avancés",advanced)+
                        '<div role="alert"></div>'+window.NMPSharedUi.createModalActionsMarkup({buttons:[{type:"submit",className:"primary-btn",label:"Valider la métrique"}]})+'</form>'});
                    release=shell.registerViewDisposer(container,()=>modal.close("navigation"));
                    const sub=modal.body.querySelector("form");
                    sub.onsubmit=event=>{
                        event.preventDefault();
                        const values=Object.fromEntries(new FormData(sub));
                        try {
                        const kind = values[n+"conversion"];
                        const parameter = values[n+"parameter"];
                        const conversion = {kind};
                        if (["ratio","used_percent"].includes(kind)) conversion.capacity = parameter;
                        if (kind === "scale") conversion.factor = Number(parameter);
                        if (kind === "enum") conversion.choices = JSON.parse(parameter);
                        const threshold = values[n+"below"] !== "" ? {below:Number(values[n+"below"]),
                            recovery:Number(values[n+"recovery"]),consecutive:Number(values[n+"consecutive"])} : null;
                        if (threshold && !values[n+"recovery"]) throw Error("Rétablissement requis.");
                        const updated = {enabled:m.enabled!==false,key:values[n+"key"],label:values[n+"label"],oid:values[n+"oid"],threshold,
                            category:values[n+"category"].trim(),display_order:Number(values[n+"display_order"]),highlight:values[n+"highlight"]==="true",
                            kind:values[n+"kind"],type:values[n+"type"],unit:values[n+"unit"],
                            interval_s:Number(values[n+"interval_s"])||null,conversion};
                        if(metrics.some((item,i)=>index!==i && item.key===updated.key)) throw Error("Clé déjà utilisée.");
                        metrics[index]=updated;
                        modal.close("saved");
                        draw();
                        } catch(e){sub.querySelector("[role=alert]").textContent=e.message;}
                    };
                }
                draw();
                return v=>{
                    if(!metrics.some(m=>m.enabled!==false)) throw Error("Activez au moins une métrique.");
                    const generated=slug(v.label);
                    let identifier=code || (importedProfile ? data.code : generated);
                    if(!code && !importedProfile) {
                        let suffix=2;
                        while(state.profiles.some(p=>p.code===identifier)) identifier=generated.slice(0,59)+"_"+suffix++;
                    }
                    return {interval_s:Number(v.interval_s)||null,history:v.history===""?null:v.history==="true",port:data.port,timeout_s:data.timeout_s,retries:data.retries,code:identifier,label:v.label,manufacturer:v.manufacturer,
                        device_type:v.device_type,description:v.description,metrics};
                };
            }
            const condition = data.condition;
            const rule=op==="bindings" && data.source==="device" ? osRule(state,data.module,context?.os||data.os_name) : null;
            const automatic=rule && (data.os_name || !data.code);
            const profiles=state.profiles.map(p=>({label:p.label,value:p.code}));
            const inherited=rule?.credential_id||defaults.credential_id;
            const source=rule?.credential_id?"OS":"moteur";
            const custom=rule && (!automatic || !!data.credential_id || !inherited);
            const overrides=[
                input("profile_id","Profil",automatic?"@os":data.profile_id,rule?[{value:"@os",label:"Automatique · "+profileName(state,rule.profile_id)},...profiles]:profiles,required),
                access(data),

            ];
            fields.insertAdjacentHTML("beforeend",group("Cible",[
                ...(context ? [] : [
                    input("source","Source",data.source,[{value:"device",label:"Équipement réseau"},{value:"custom",label:"Module personnalisé"}]),
                    input("module","Code du module ou type",data.module,null,required),
                    input("record_id","Identifiant de la fiche",data.record_id,null,required)
                ]),

                input("approved_ip","Adresse IP approuvée",data.approved_ip,null,required),
                check("enabled","Activer la collecte",data.enabled),
                ...(rule ? [
                    input("os_profile","Profil de l’OS",profileName(state,rule.profile_id)+(rule.enabled?"":" (suspendu)"),null,{readOnly:true}),
                    input("os_access","Accès hérité",inherited?accessName(state,inherited):"Aucun accès configuré",null,{readOnly:true}),
                    check("customize","Personnaliser cette fiche",custom),
                    ui.createConditionalFieldsMarkup({name:"customize",active:custom,fields:overrides})
                ] : overrides)
            ])+fold("Correspondance des champs",'<div data-mapping></div>')+
            fold("Paramètres spécifiques",group("Configuration",[input("address_field","Champ IP",data.address_field,null,required),
                ...transport(data)])+group("Sélection conditionnelle",[
                input("group","Groupe de profils",data.group || ""),input("priority","Priorité",data.priority ?? 10,null,{inputType:"number",min:0}),
                input("condition","Champ de condition",condition?.field),
                input("match","Valeurs séparées par une virgule",[].concat(condition?.value || []).join(", "))
            ])));
            const useOS=()=>rule && (!form.elements.customize.checked || form.elements.profile_id.value==="@os");
            const metrics = () => state.profiles.find(p => p.code === (useOS()?rule.profile_id:form.elements.profile_id.value))?.metrics || [];
            function map() {
                ui.refreshConditionalFields(form);
                const id=useOS()?inherited:defaults.credential_id;
                form.elements.credential_id.options[0].text=id?"Hériter · "+(useOS()?source:"moteur")+" · "+accessName(state,id):"Sélectionner un accès";
                form.elements.credential_id.required=!id;
                fields.querySelector("[data-mapping]").innerHTML = '<p class="muted">Laissez les champs vides pour consulter les mesures sans modifier la fiche. L’historisation se règle séparément.</p>'+group("Correspondances",metrics().flatMap(m => [
                    input("field_"+m.key,m.label,data.mappings[m.key]),
                    input("mode_"+m.key,"Mode",data.modes[m.key] || "dynamic",[
                        {value:"dynamic",label:"Affichage dynamique"},{value:"fill",label:"Compléter si vide"},
                        {value:"sync",label:"Synchroniser"},{value:"managed",label:"Lecture seule gérée"},
                        {value:"review",label:"Validation manuelle"}
                    ])
                ]));
            }
            if(rule) form.elements.customize.onchange=map;
            form.elements.profile_id.onchange = map;
            map();
            return values => {
                const binding = {code:data.code||"snmp_"+randomCode(),...readSettings(values),interval_s:data.interval_s,history:data.history,mappings:{},modes:{},enabled:!!values.enabled,
                    priority:Number(values.priority),group:values.group || null};
                for (const key of ["source","module","record_id","address_field","approved_ip","profile_id"])
                    binding[key] = context?.[key] ?? values[key];
                if(useOS()){binding.os_name=rule.os_name;binding.profile_id=rule.profile_id;}
                if(!binding.credential_id && !(useOS()?inherited:defaults.credential_id))
                    throw Error("Sélectionnez un accès SNMP sur la fiche ou dans les paramètres de l’OS.");
                if (values.condition) binding.condition = {field:values.condition,op:"in",value:values.match.split(",").map(x=>x.trim())};
                for (const m of metrics()) {
                    if (!values["field_"+m.key]) {
                        if (values["mode_"+m.key] !== "dynamic") throw Error("Champ requis pour "+m.label);
                        continue;
                    }
                    binding.mappings[m.key] = values["field_"+m.key];
                    binding.modes[m.key] = values["mode_"+m.key];
                }
                return binding;
            };
        }
        let definition;
        function render(code = "", imported = null) {
            window.NMPSharedUi.shell.replaceContent(output,"");
            error.textContent = "";
            if (op === "runs") {
                fields.replaceChildren();
                return;
            }
            if (op === "paused") {
                fields.innerHTML = ui.createFormSectionMarkup({title:"Général",fields:[
                    field({key:"paused",label:"Planification SNMP",value:String(state.paused),
                        options:[{value:"true",label:"Suspendue"},{value:"false",label:"Active"}]}),access(defaults,true)
                ]})+fold("Planification et historique",timing(defaults,true).join("")+
                    numeric(defaults,"retention_days","Conservation (jours)",1,365,true))+
                    fold("Paramètres avancés",transport(defaults,true).join(""));
                return;
            }
            const editing = ["profiles","bindings","credentials"].includes(op);
            const items = state[editing ? op : "bindings"];
            const options = editing && !context ? [] : items.map(item => ({value:item.code,label:bindingName(state,item)}));
            const template = op==="profiles" && !items.some(row=>row.code===code);
            if (template && imported) options.push({value:"",label:"Profil importé"});
            if (template) options.push(...state.templates.map(t => ({
                value:"template:"+t.code, label:t.label
            })));
            if (context) options.unshift({value:"",label:"Ajouter"});
            const chooser = !editing || context || template;
            fields.innerHTML = chooser ? field({key:"item",label:template?"Modèle de départ":editing?"Configuration":"Affectation",
                options,value:code,required:!editing}) : "";
            if (!editing) {
                if (!items.length) error.textContent = "Aucune affectation accessible.";
                return;
            }
            if (op === "credentials") {
                const conditional = ui.createConditionalFieldsMarkup;
                const secret = (key,label,help)=>field({key,label,inputType:"password",required:true,help});
                const connection = [
                    field({key:"version",label:"Version SNMP",value:"v3",options:[
                        {value:"v3",label:"SNMPv3"},{value:"v2c",label:"SNMPv2c"}]}),
                    conditional({name:"version",value:"v3",active:true,fields:snmpFields("v3",field,secret)}),
                    conditional({name:"version",value:"v2c",fields:snmpFields("v2c",field,secret)}),
                    fold("Paramètres avancés",field({key:"networkMode",label:"Restriction réseau supplémentaire",
                        value:code?"keep":"none",options:[
                            ...(code?[{value:"keep",label:"Conserver le réglage actuel"}]:[]),
                            {value:"none",label:"Adresses approuvées sur les fiches uniquement"},
                            {value:"limit",label:"Limiter aussi à des adresses ou réseaux"}
                        ]})+conditional({name:"networkMode",value:"limit",fields:[
                            field({key:"networks",label:"Adresses ou réseaux autorisés",required:true,
                                help:"Séparez les adresses ou réseaux CIDR par des virgules. Exemple : 192.0.2.10/32."})
                        ]}))
                ];
                fields.innerHTML=ui.createFormSectionMarkup({title:"Accès SNMP",columns:1,fields:[
                    field({key:"label",label:"Nom de l’accès",value:code?accessName(state,code):suggestedName||"Accès SNMP "+(state.credentials.length+1),required:true,maxLength:128}),
                    ...(code ? [field({key:"replaceAccess",label:"Remplacer les paramètres de connexion",inputType:"checkbox",uncheckedValue:null}),
                        conditional({name:"replaceAccess",fields:connection})] : connection)
                ]});
                const sync=()=>ui.refreshConditionalFields(form);
                fields.onchange=sync;
                sync();
                fields.querySelectorAll("input[type=password]").forEach(input=>input.autocomplete="new-password");
            } else {
                const value = items.find(row => row.code === code)
                    || state.templates.find(t => "template:"+t.code === code) || examples[op];
                definition = editDefinition(op, imported || value, !!imported);
            }
            if (chooser) form.elements.namedItem('item').onchange = event => render(event.target.value);
            const existing = items.some(row => (row.code || row) === code);
            if (op === "profiles" && !existing) {
                fields.insertAdjacentHTML("beforeend",field({key:"upload",label:"Importer un profil JSON",inputType:"file"}));
                form.elements.upload.onchange = async event => {
                    const file = event.target.files[0];
                    if (!file) return;
                    try {
                        if (file.size > 1048576) throw Error("Fichier supérieur à 1 Mio.");
                        const profile = await requestJson("/collectors/import",{method:"POST",
                            body:JSON.stringify({content:await file.text()})});
                        if (!event.target.isConnected) return;
                        if (items.some(row => row.code === profile.code)) throw Error("Code déjà utilisé.");
                        render("",{...profile,credential_id:null});
                    } catch (e) { error.textContent = e.message; }
                };
            } else if (op==="profiles" && existing) {
                fields.insertAdjacentHTML("beforeend",ui.createActionButtonMarkup({id:"snmp-export",label:"Exporter",type:"button"}));
                    fields.querySelector("#snmp-export").onclick = () => window.NMPSharedDownload.saveBlob(
                        new Blob([JSON.stringify({...items.find(p => p.code === code),credential_id:null},null,2)],{type:"application/json"}),
                    code+".json");
            }
            if (existing && context) {
                fields.insertAdjacentHTML("beforeend",ui.createActionButtonMarkup({id:"snmp-remove",label:"Supprimer",type:"button"}));
                fields.querySelector("#snmp-remove").onclick = () => ui.runSubmission(form,
                    ()=>removeItem({op,code,state,requestJson,done,valid:()=>form.isConnected}),{validate:false});
            }
        }
        render(code);
        form.onsubmit = event => {
            event.preventDefault();
            return ui.runSubmission(form, async () => {
                const data = Object.fromEntries(new FormData(form));
                if (!Object.hasOwn(data,'item')) data.item = code;
                error.textContent = "";
                try {
                    if (op === "runs") {
                        const report = await requestJson("/collectors/runs");
                        if (!form.isConnected) return;
                        const labels = {success:"Réussites",partial:"Résultats partiels",error:"Échecs"};
                        const summary = ui.createFormSectionMarkup({title:"Dernières 24 heures",columns:3,
                            fields:Object.entries(labels).map(([key,label]) => field({key,label,readOnly:true,
                                value:report.summary[key]?.count || 0,
                                help:"Durée moyenne · "+(report.summary[key]?.average_ms ?? "—")+" ms"}))});
                        renderResults(output,"100 dernières exécutions",
                            {date:"Début",code:"Affectation",status:"Résultat",duration_ms:"Durée (ms)"},
                            report.runs.map((r,i)=>({...r,code:displayName(state,"bindings",r.code),id:String(i),date:new Date(1000*r.started).toLocaleString(),
                                status:labels[r.outcome]})),summary);
                        return;
                    }
                    const body = {revision:state.revision,code:data.item};
                    if (op === "credentials") {
                        data.code=data.item||"access_"+randomCode();
                        data.label=data.label.trim();
                        if (!data.label || state.credentials.some(k=>k!==data.code && accessName(state,k).toLowerCase()===data.label.toLowerCase()))
                            throw Error("Choisissez un nom d’accès unique.");
                        const rename=data.item && !form.elements.replaceAccess.checked;
                        delete data.replaceAccess;
                        delete data.encryption;
                        if (!rename && data.version==="v3" && (data.auth.length<8 || data.privacy.length<8))
                            throw Error("Chaque mot de passe doit contenir au moins 8 caractères.");
                        if (data.item && !rename && !await window.NMPSharedUi.dialogs.showConfirm({
                            title:"Remplacer les identifiants",message:"Appliquer ces identifiants à toutes les affectations associées ?"
                        })) return false;
                        delete data.item;
                        if (data.networkMode==="limit") data.networks=data.networks.split(",").map(x=>x.trim());
                        else if(data.networkMode==="none") data.networks=[];
                        else delete data.networks;
                        delete data.networkMode;
                        body.value = rename ? {code:data.code,label:data.label} : data;
                    } else if (examples[op]) {
                        body.value = definition(data);
                        if (op === "profiles" && data.item === body.value.code) {
                            const usages = state.bindings.filter(b=>b.profile_id === data.item);
                            if (usages.length && !await window.NMPSharedUi.dialogs.showConfirm({
                                title:"Modifier le profil partagé",message:"Mettre à jour les affectations "+usages.map(b=>bindingName(state,b)).join(", ")+" ?"
                            })) return false;
                        }
                        if (body.value.code !== data.item && (context ? allBindings : state[op]).some(row => row.code === body.value.code))
                            throw Error("Ce code existe déjà. Sélectionnez-le pour le modifier.");
                    }
                    else if (op === "paused") {
                        body.value={paused:data.paused==="true",defaults:{...readSettings(data),retention_days:Number(data.retention_days)}};
                        if(body.value.defaults.retention_days<defaults.retention_days && !await window.NMPSharedUi.dialogs.showConfirm({
                            title:"Réduire la conservation",message:"Les anciennes mesures et alertes seront supprimées à la prochaine purge."})) return false;
                    }
                    const result = await requestJson("/collectors/"+(op==="paused"?"settings":op),{method:"POST",body:JSON.stringify(body)});
                    if (!form.isConnected) return;
                    if (op === "events") {
                        renderResults(output,"Événements",{date:"Date",metric:"Métrique",instance:"Instance",
                            category:"Cause",transition:"État"},result.map(event=>({...event,
                                date:new Date(event.observed_at*1000).toLocaleString(),
                                category:event.category==="threshold"?"Seuil":"Collecte",
                                transition:event.transition==="alert"?"Alerte":"Rétablissement"})));
                    } else if (result.revision !== undefined) {
                        await loadTargets();
                        await done(op==="credentials"?data.code:undefined);
                    } else {
                        const selected=state.bindings.find(b=>b.code===data.item);
                        const metrics=state.profiles.find(p=>p.code===selected?.profile_id)?.metrics||[];
                        const lines = result.flatMap((sample,index) => {
                            const stamp = sample.observed_at ? new Date(sample.observed_at*1000).toLocaleString() : "";
                            return (sample.values || [sample]).map((row,i) => ({
                                id:index+"-"+i,date:stamp,field:metrics.find(m=>m.key===row.metric)?.label||row.field||row.metric,
                                instance:row.instance,value:row.value,unit:row.unit,quality:qualityName(row.quality)
                            }));
                        });
                        if(lines.length && lines.every(r=>r.quality===qualityName("auth_error"))){
                            error.textContent="Authentification refusée. Vérifiez le protocole et les deux mots de passe en SNMPv3.";
                            window.NMPSharedUi.shell.replaceContent(output,"");
                            return false;
                        }
                        renderResults(output,"Mesures",{date:"Date",field:"Champ",instance:"Instance",
                            value:"Valeur",unit:"Unité",quality:"Qualité"},lines,op === "history" ? historySummary(result,Object.fromEntries(metrics.map(m=>[m.key,m]))) : "");
                    }
                    notifications.show({key:"collector",kind:"success",message:"Opération SNMP terminée."});
                } catch (e) {
                    error.textContent = e instanceof SyntaxError ? "Définition JSON invalide." : e.message;
                }
            });
        };
        if (op === "runs") form.requestSubmit();
    }
    const qualityName = quality=>({ok:"Disponible",auth_error:"Authentification refusée",timeout:"Délai dépassé",
        unsupported:"Non pris en charge",invalid:"Valeur invalide",unavailable:"Indisponible",truncated:"Résultat incomplet"})[quality]||quality;
    function highlighted(metric) {
        return metric?.highlight ?? /^1\.3\.6\.1\.4\.1\.6574\.1\.(1|2|3|4\.1)\.0$/.test(metric?.oid||"");
    }
    function category(metric) {
        if(metric?.category) return metric.category;
        if(metric?.oid?.startsWith("1.3.6.1.4.1.6574.2.")) return "Disques";
        if(metric?.oid?.startsWith("1.3.6.1.4.1.6574.3.")) return "Stockage";
        return metric?.kind==="table"?"Détails par instance":"Général";
    }
    function capacity(value) {
        const unit=Math.min(5,Math.floor(Math.log10(Math.max(1,value))/3));
        return (value/1000**unit).toLocaleString("fr-FR",{maximumFractionDigits:2})+" "+["o","ko","Mo","Go","To","Po"][unit];
    }
    function displayValue(row,metric) {
        if(row.value==null) return "—";
        const oid=metric?.oid||"";
        if(/^1\.3\.6\.1\.4\.1\.6574\.1\.(1|3|4\.1)\.0$/.test(oid) && [1,2].includes(row.value))
            return row.value===1?"Normal":"Défaillance";
        if(/^1\.3\.6\.1\.4\.1\.6574\.(2\.1\.1\.5|3\.1\.1\.3)$/.test(oid) && row.value===1) return "Normal";
        if(/^1\.3\.6\.1\.4\.1\.6574\.3\.1\.1\.[45]$/.test(oid) && !row.unit && Number.isFinite(Number(row.value)))
            return capacity(Number(row.value));
        return String(row.value)+(row.unit?" "+row.unit:"");
    }
    function detailData(group) {
        const tabs=new Map([["Général",[]]]),summary=[],issues=[];
        const rows=group.values.slice().sort((a,b)=>(group.metrics[a.metric]?.display_order||0)-(group.metrics[b.metric]?.display_order||0));
        for(const row of rows){
            const metric=group.metrics[row.metric];
            const label=metric?.label||row.field||row.metric;
            const value=displayValue(row,metric);
            const warning=[row.quality!=="ok"?qualityName(row.quality):"",row.stale?"Périmé":"",
                row.alert?.active?(group.previewAt?"Alerte du dernier relevé enregistré":"Seuil franchi"):"",value==="Défaillance"?value:""].filter(Boolean).join(" · ");
            if(warning) issues.push({id:String(issues.length),label,instance:row.instance||"—",warning,value});
            if(row.value==null) continue;
            const item={label,value,warning,row};
            if(metric?.kind!=="table" && highlighted(metric)) {summary.push(item);continue;}
            const name=category(metric);
            if(!tabs.has(name)) tabs.set(name,[]);
            tabs.get(name).push(item);
        }
        return {summary,tabs,issues};
    }
    async function details(row,module) {
        const {shell,formControls:ui,notifications}=window.NMPSharedUi;
        const escape=window.NMPSharedApi.escapeHtml;
        const params={source:module?"custom":"device",module:module||row.device_type,record_id:String(row.id)};
        const subject=state.sessionSubject;
        let groups,index=0,selected="Général",tree,expanded=false;
        const modal=shell.createChildModal({onClose:()=>tree?.destroy?.(),title:"Détails SNMP · "+(row.name||row.label||row.ip||row.id),
            bodyMarkup:'<div class="snmp-details" aria-live="polite">Chargement des mesures…</div>'});
        const host=modal.body.querySelector(".snmp-details");
        const current=()=>host.isConnected && subject===state.sessionSubject;
        const key="snmp-detail-"+randomCode();
        const button=(name,label,value)=>ui.createActionButtonMarkup({name,label,value:String(value),type:"button"});
        const cards=items=>items.length?'<div class="snmp-cards">'+items.map(({label,value,warning,row})=>
            '<div><span class="muted">'+escape(label)+'</span><strong class="'+(warning?"warning":value==="Normal"?"healthy":"")+'">'+escape(value)+'</strong>'+
            (expanded && row.unit==="%" && Number.isFinite(Number(row.value)) && row.value>=0 && row.value<=100?
                '<progress data-usage aria-label="'+escape(label)+'" max="100" value="'+Number(row.value)+'"></progress>':"")+
            (warning?'<small>'+escape(warning)+'</small>':"")+'</div>').join("")+'</div>':"";
        const read=(op,code)=>requestJson("/collectors/"+op,{
            method:"POST",body:JSON.stringify({code}),errorPresentation:"inline"
        });
        async function reload(code,group){
            if(group.loading || !current() || !permitted()) return;
            group.loading=true;
            group.error="";
            draw();
            notifications.show({key,kind:"loading",message:"Lecture SNMP en cours…"});
            try{
                const values=await read("preview",code);
                const received=values.some(r=>r.quality==="ok");
                if(received || !group.values.length){
                    const rowKey=item=>JSON.stringify([item.metric,item.instance ?? ""]);
                    const previous=new Map(group.values.map(item=>[rowKey(item),item]));
                    group.values=values.map(item=>{
                        const last=previous.get(rowKey(item));
                        if(!last) return item;
                        const result={...item,alert:last.alert};
                        if(item.quality!=="ok" && last.value!=null){
                            Object.assign(result,{value:last.value,unit:last.unit,last_success:last.last_success,stale:true});
                        }
                        return result;
                    });
                    group.previewAt=Date.now()/1000;
                }
                if(!received){
                    group.error="Aucune valeur reçue. "+(values.length?qualityName(values[0].quality):"");
                }
            }catch(e){group.error=e.message||"Lecture impossible.";}
            finally{
                group.loading=false;
                notifications.show({key,kind:group.error?"error":"success",message:group.error||"Lecture SNMP terminée."});
                if(current() && groups[index][1]===group) draw();
            }
        }
        async function charts(code,group,node){
            if(!group.chartRequest){
                group.chartRequest=read("history",code).then(samples=>{
                    return historySummary(samples,group.metrics)||"Courbes disponibles après deux relevés numériques historisés pour une même mesure.";
                }).catch(()=>{
                    group.chartRequest=null;
                    return "Historique indisponible.";
                });
            }
            const result=await group.chartRequest;
            if(current() && node.isConnected) shell.replaceContent(node,result);
        }
        function openProfile(){
            const [code,group]=groups[index];
            if(permitted() && !group.attempted){
                group.attempted=true;
                return reload(code,group);
            }
            draw();
        }
        function draw(){
            tree?.destroy?.();
            tree=null;
            const [code,group]=groups[index];
            const {tabs,summary,issues}=detailData(group);
            const names=[...tabs.keys(),null];
            const highlights=summary.length?summary:[...tabs.values()].flat().filter(item=>!item.row.instance).slice(0,4);
            const count=group.values.filter(r=>r.quality==="ok").length;
            const status=group.loading?"Actualisation en cours…":group.error?
                group.error+(count?" Dernières valeurs conservées.":""):!permitted()?"Consultation des mesures enregistrées.":"";

            if(!names.includes(selected)) selected="Général";
            const date=group.previewAt||group.values.reduce((t,v)=>Math.max(t,v.attempt||v.last_success||0),0);
            const info=[row.ip,group.label,group.paused?"Planification suspendue":"",
                date?new Date(date*1000).toLocaleString("fr-FR"):"",
                group.values.length?count+" valeurs reçues":"Aucune mesure enregistrée",
                group.previewAt?"Lecture sans enregistrement":""].filter(Boolean).join(" · ");
            const selectors=(items,field)=>'<div class="snmp-switcher">'+items.map((name,i)=>button(field,name,i)).join("")+'</div>';
            shell.replaceContent(host,(groups.length>1?selectors(groups.map(([,g])=>g.label),"profile"):"")+
                '<div class="muted">'+escape(info)+'</div>'+
                (status?'<div role="status">'+escape(status)+'</div>':"")+
                cards(expanded?summary:highlights)+
                (expanded?selectors(names.map(n=>n??"Diagnostic ("+issues.length+")"),"section")+
                    '<div data-results></div>'+(permitted()?'<div data-charts>Chargement des courbes…</div>':""):
                    (issues.length?'<div>'+escape(issues.length+(issues.length===1?" anomalie · ":" anomalies · ")+issues.slice(0,3).map(i=>i.label+" — "+i.warning).join(" · "))+'</div>':""))+
                ui.createModalActionsMarkup({buttons:[{name:"dismiss",label:"Fermer",type:"button"},
                ...(permitted()?[{name:"reload",label:"Actualiser",type:"button"}]:[]),
                {name:"expand",label:expanded?"Retour au résumé":"Voir la fiche complète",type:"button",className:"primary-btn"}]}));
            const output=host.querySelector("[data-results]");
            if(expanded && permitted()) charts(code,group,host.querySelector("[data-charts]"));
            if(expanded && selected===null){
                tree=renderResults(output,"Diagnostic",{label:"Information",instance:"Instance",warning:"État",value:"Valeur"},issues);
            }else if(expanded){
                const items=tabs.get(selected),instances=new Map(),columns={instance:"Instance"};
                const fields=[],space=new Map();
                for(const item of items){
                    const {row,label,value,warning}=item;
                    if(group.metrics[row.metric]?.kind!=="table"){fields.push(item);continue;}
                    const id=String(row.instance||"—"),col="m_"+row.metric;
                    columns[col]=label;
                    if(!instances.has(id)) instances.set(id,{id,instance:id});
                    const capacityOid=group.metrics[row.metric]?.oid?.match(/^1\.3\.6\.1\.4\.1\.6574\.3\.1\.1\.([45])$/);
                    if(capacityOid && !warning && !row.unit){
                        if(!space.has(id)) space.set(id,{});
                        space.get(id)[capacityOid[1]==="4"?"free":"total"]=Number(row.value);
                    }
                    instances.get(id)[col]=value+(warning?" · "+warning:"");
                }
                const values=Array.from(instances.values()).sort((a,b)=>a.id.localeCompare(b.id,"fr",{numeric:true}));
                const bars=values.map(v=>{
                    const {free,total}=space.get(v.id)||{};
                    if(!(total>0 && free>=0 && free<=total)) return "";
                    const used=Math.round(100*(1-free/total));
                    return '<label>'+escape(v.m_raid||v.id)+' · '+used+' % utilisés <progress data-usage max="100" value="'+used+'"></progress></label>';
                }).join("");
                const intro=cards(fields)+bars;
                if(values.length) tree=renderResults(output,selected,columns,values,intro);
                else shell.replaceContent(output,intro||(!group.values.length && permitted()?"Cliquez sur Actualiser pour lire les mesures.":issues.length?"Consultez le diagnostic pour les mesures indisponibles.":""));
            }
            host.querySelectorAll("button[name=section],button[name=profile]").forEach(node=>{
                const profile=node.name==="profile";
                node.setAttribute("aria-pressed",String(profile?index===+node.value:selected===names[+node.value]));
                node.onclick=()=>{
                    if(profile){
                        index=+node.value;
                        selected="Général";
                        openProfile();
                    }else{
                        selected=names[+node.value];
                        draw();
                    }
                };
            });
            host.querySelector("[name=dismiss]").onclick=()=>modal.close();
            host.querySelector("[name=expand]").onclick=()=>{
                expanded=!expanded;
                modal.setExpanded(expanded);
                draw();
                host.querySelector("[name=expand]").focus({preventScroll:true});
            };
            const refreshButton=host.querySelector("[name=reload]");
            for(const profile of host.querySelectorAll("button[name=profile]")) profile.disabled=!!group.loading;
            if(refreshButton){
                refreshButton.disabled=!!group.loading;
                refreshButton.onclick=()=>reload(code,group);
            }
        }
        try{
            groups=Object.entries(await requestJson("/collectors/record?"+new URLSearchParams(params),{errorPresentation:"inline"}));
            if(!current()) return;
            if(groups.length) await openProfile();
            else host.textContent=!module && osRule(inheritance,row.device_type,row.device_subtype||row.type)
                ?"Profil hérité de l’OS. Aucune collecte disponible. Vérifiez l’accès associé à l’OS, puis enregistrez la fiche en mode Automatique et approuvez son adresse IP."
                :"Aucune affectation SNMP accessible pour cette fiche.";
        }catch(e){if(current()) host.textContent=e.message;}
    }
    function measurementSections(code,group,admin,button,expanded) {
        const ui=window.NMPSharedUi.formControls;
        const escape=window.NMPSharedApi.escapeHtml;
        const buckets=new Map();
        const authFailed=group.values.length && group.values.every(r=>r.quality==="auth_error" && r.value==null);
        for(const [i,row] of group.values.entries()){
            if(authFailed) break;
            const metric=group.metrics?.[row.metric];
            const section=category(metric);
            const part=section!=="Général"?section:["model","serial","dsm"].includes(row.metric)?"Identification":"";
            if(!buckets.has(part)) buckets.set(part,[]);
            let html=ui.createFieldMarkup({
                key:"snmp_measure_"+code+"_"+i,readOnly:true,disabled:true,
                label:(metric?.label||row.field||row.metric)+(row.instance?" · "+row.instance:""),
                value:displayValue(row,metric),
                help:[row.quality==="ok"?"":qualityName(row.quality),row.stale?"Périmé":"",
                    row.alert?.active?"Seuil franchi":"",row.failures>=3?"Échecs répétés":"",
                    row.last_success?new Date(row.last_success*1000).toLocaleString():""].filter(Boolean).join(" · ")
            });
            if(admin && !group.paused && row.mode==="review" && !row.stale && !row.decision && row.quality==="ok")
                html+=[true,false].map(accept=>button(accept?"Accepter":"Refuser",
                    {op:"decision",body:{code,sequence:group.sequence,metric:row.metric,accept}})).join("");
            buckets.get(part).push({html,instance:row.instance||""});
        }
        const controls=permitted() && !group.paused?[button("Actualiser maintenant",{op:"refresh",body:{code}})]:[];
        const description=[group.paused?"Collecte suspendue":"",authFailed?"Authentification refusée. Vérifiez le protocole et les identifiants SNMP.":group.values.length?"":"Aucune mesure"].filter(Boolean).join(" · ");
        const summary=ui.createFormSectionMarkup({title:"SNMP · "+group.label,description,columns:3,
            fields:[...(buckets.get("")||[]).map(r=>r.html),...controls]});
        buckets.delete("");
        return summary+Array.from(buckets,([part,items])=>{
            const key=code+"-"+part;
            const fields=items.sort((a,b)=>a.instance.localeCompare(b.instance,"fr",{numeric:true})).map(r=>r.html);
            return `<details class="modal-section" data-snmp-part="${escape(key)}" ${expanded.has(key)?"open":""}><summary>${escape(part)}</summary>${ui.createFormSectionMarkup({columns:3,fields})}</details>`;
        }).join("");
    }

    class RecordMeasures extends HTMLElement {
        connectedCallback() {
            this.hidden = true;
            this.generation = (this.generation || 0) + 1;
            this.load(this.generation, true);
        }
        disconnectedCallback() {
            this.generation++;
            clearTimeout(this.timer);
            this.socket?.close();
            this.socket = null;
        }
        async load(generation, connect) {
            const params = {source:this.dataset.source,module:this.dataset.module,record_id:this.dataset.record};
            const url = "/collectors/record?" + new URLSearchParams(params);
            const subject = state.sessionSubject;
            const current = () => this.isConnected && this.generation === generation && subject === state.sessionSubject;
            const read = this.read = (this.read || 0)+1;
            try {
                const result = await requestJson(url,{showGlobalLoading:false});
                if (!current() || read !== this.read) return;
                const ui = window.NMPSharedUi.formControls;
                const actions = [];
                const admin = state.sessionRoleCode === "admin" || state.sessionSubject === "sa";
                const button = (label, action) => {
                    const index = actions.push(action)-1;
                    return ui.createActionButtonMarkup({type:"button",label,name:"snmp_action",value:String(index)});
                };
                const expanded=new Set(Array.from(this.querySelectorAll("details[open][data-snmp-part]"),el=>el.dataset.snmpPart));
                this.innerHTML = Object.entries(result).filter(([,group])=>group.values.length).map(([code,group])=>measurementSections(code,group,admin,button,expanded)).join("");
                this.querySelectorAll("button[name=snmp_action]").forEach(node => {
                    node.onclick = async event => {
                        event.preventDefault();
                        const action = actions[Number(node.value)];
                        node.disabled = true;
                        try {
                            if (action.op === "decision" && !await window.NMPSharedUi.dialogs.showConfirm({
                                title:"Proposition SNMP",message:action.body.accept ?
                                    "Enregistrer cette valeur dans la fiche ?" : "Refuser cette valeur ?"
                            })) return;
                            await requestJson("/collectors/"+action.op,{method:"POST",body:JSON.stringify(action.body)});
                            if (current()) await this.load(generation,false);
                            window.NMPSharedUi.notifications.show({key:"snmp-record",kind:"success",message:"Opération SNMP terminée."});
                        } catch (e) {
                            window.NMPSharedUi.dialogs.reportActionError(e);
                        } finally {
                            node.disabled = false;
                        }
                    };
                });
                if (admin && params.source==="custom") {
                    const configure = async () => {
                        let modal;
                        const done = () => {
                            modal.close("saved");
                            window.NMPSharedUi.notifications.show({key:"collector",kind:"success",message:"Affectation enregistrée."});
                            if (current()) {
                                this.disconnectedCallback();
                                this.connectedCallback();
                            }
                        };
                        try {
                            const config = await requestJson("/collectors/status");
                            if (!current() || !config.privileged) return;
                            const address_field=this.dataset.addressField||"ip";
                            const initialIp=this.closest("form")?.elements.namedItem("record_field_"+address_field)?.value||"";
                            editor({requestJson,state:config,op:"bindings",context:{...params,initialAddressField:address_field,initialIp},done,display:bodyMarkup => {
                                modal = window.NMPSharedUi.shell.createChildModal({title:"Affectation SNMP",bodyMarkup});
                                return modal.body;
                            }});
                        } catch (e) { window.NMPSharedUi.dialogs.reportActionError(e); }
                    };
                    this.insertAdjacentHTML("beforeend",ui.createModalActionsMarkup({buttons:[
                        {type:"button",label:"Configurer SNMP",name:"configure_snmp"}
                    ]}));
                    this.querySelector("[name=configure_snmp]").onclick = configure;
                }
                this.hidden = !(admin && params.source==="custom") && !Object.values(result).some(group=>group.values.length);
                if (connect && permitted() && !this.checkedFreshness) {
                    this.checkedFreshness = true;
                    const stale = Object.entries(result).filter(([,group]) =>
                        !group.paused && (!group.values.length || group.values.some(v=>v.stale)));
                    for (const [code] of stale) {
                        requestJson("/collectors/due",{method:"POST",body:JSON.stringify({code}),
                            showGlobalLoading:false,errorPresentation:"inline"}).then(() => {
                                if (current()) this.load(generation,false);
                            }).catch(() => {});
                    }
                }
                if (!connect || !Object.keys(result).length || !window.WebSocket) return;
                const protocol = location.protocol === "https:" ? "wss:" : "ws:";
                const socket = new WebSocket(protocol+"//"+location.host+"/collectors/ws");
                this.socket = socket;
                let signature = "", refreshedAt = Date.now();
                socket.onopen = () => {
                    if (current()) socket.send(JSON.stringify({...params, token:state.token}));
                };
                socket.onmessage = async event => {
                    if (!current()) return;
                    if (signature !== event.data || Date.now()-refreshedAt >= 60000) {
                        signature = event.data;
                        refreshedAt = Date.now();
                        await this.load(generation,false);
                    }
                    if (current() && socket.readyState === WebSocket.OPEN) socket.send("ack");
                };
                socket.onclose = event => {
                    if (!current()) return;
                    if (event.code === 1008) this.replaceChildren();
                    else if (!this.hidden) this.timer = setTimeout(() => this.load(generation,true),5000);
                };
            } catch {
                if (current() && read === this.read) {
                    this.replaceChildren();
                    this.hidden = true;
                }
            }
        }
    }
    customElements.define("itops-measures",RecordMeasures);
    function markup(source,module,record,addressField="ip") {
        const node = document.createElement("itops-measures");
        Object.assign(node.dataset,{source,module,record,addressField});
        return node.outerHTML;
    }
    function attach(root,...args) {
        root?.insertAdjacentHTML?.("beforeend",markup(...args));

    }
    let inheritance={}, paused=true, active = new Set(), owner = "", generation = 0;
    function permitted() {
        return state.sessionRoleCode === "admin" || state.sessionSubject === "sa"
            || state.moduleAccess?.some(row => row.code === "snmp" && row.granted && row.permissions?.includes("configure"));
    }
    async function loadTargets() {
        const request = ++generation, subject = state.sessionSubject;

        try {
            const result = await requestJson("/collectors/visible-targets",{showGlobalLoading:false,errorPresentation:"inline"});
            if (request === generation && subject === state.sessionSubject) {
                owner = subject;
                inheritance=result;
                paused=result.paused;
                active = new Set(result.targets.map(t=>JSON.stringify(t)));
            }
        } catch { if(request === generation) { active.clear(); inheritance={}; } }
    }
    function assigned(row,module) {
        return active.has(JSON.stringify([module?"custom":"device",module||row.device_type,String(row.id)]));
    }
    function detailActions(rows,module) {
        const row=rows?.[0];
        if (!row || owner!==state.sessionSubject) return [];
        if (!assigned(row,module)) {
            if (module || inheritance.disabled_devices?.[row.device_type]?.includes(String(row.id)) ||
                !osRule(inheritance,row.device_type,row.device_subtype||row.type)) return [];
            return [{id:"snmp:configure",label:"Configurer la collecte SNMP",icon:"telemetry",
                title:"SNMP non autorisé · Ouvrir la fiche pour approuver l’adresse IP",
                className:"inventory-action-btn is-muted"}];
        }
        return [{id:"snmp:details",label:"Détails SNMP",title:"Détails SNMP",icon:"telemetry"}];
    }
    function actions(rows,module) {
        if(paused || !permitted() || owner!==state.sessionSubject || !rows.some(row=>assigned(row,module))) return [];
        return [{id:"snmp:refresh",label:"Actualiser SNMP",title:"Actualiser SNMP",icon:"settings"}];
    }
    async function refresh(rows,module) {
        const targets = rows.map(row=>({source:module ? "custom" : "device",
            module:module || row.device_type,record_id:String(row.id)}));
        const key = "snmp-batch";
        const report = (message,kind) => window.NMPSharedUi.notifications.show({message,kind,key});
        if (targets.length>100) return report("Sélectionnez au maximum 100 fiches.","error");
        report("Actualisation SNMP en cours…","loading");
        try {
            const result = await requestJson("/collectors/batch",{method:"POST",
                body:JSON.stringify({targets}),errorPresentation:"inline"});
            if (!result.length) return report("Aucune affectation SNMP active pour cette sélection.","info");
            const ok = result.filter(r=>r.quality==="ok").length;
            report(ok+" collecte(s) réussie(s) sur "+result.length,ok === result.length ? "success" : "error");
        } catch(e) { report(e.message,"error"); }
    }
    window.NMPCollectors = {deviceMode,configureOs,mount,enrichAccounts,secretActions,markup,attach,actions,detailActions,details,refresh,loadTargets};
})();
