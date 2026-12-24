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
                if (row.archive===false || !Number.isFinite(row.attempt) || row.attempt !== sample.observed_at) continue;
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
            const regions=[];
            const dots = [];
            let connected = false;
            for (const p of points) {
                if (p.value == null) { connected = false; continue; }
                const x = 5+390*(p.time-points[0].time)/span;
                const y = high===low ? 42 : 80-75*(p.value-low)/(high-low);
                line.push((connected ? "L":"M")+x+" "+y);
                if(!connected)regions.push([]);
                regions.at(-1).push([x,y]);
                dots.push(`<circle cx="${x}" cy="${y}" r="2" fill="currentColor"><title>${scheduleDate(p.time)} · ${p.value}</title></circle>`);
                connected = true;
            }
            const caption=window.NMPSharedApi.escapeHtml(label);
            const areas=regions.filter(r=>r.length>1).map(r=>`<polygon points="${r[0][0]},85 ${r.join(" ")} ${r.at(-1)[0]},85" fill="currentColor" opacity=".14"/>`).join("");
            const ticks=[5,30,55,80].map(y=>`<line x1="5" x2="395" y1="${y}" y2="${y}" stroke="currentColor" opacity=".22" stroke-dasharray="3 4"/>`).join("");
            graphs.push(`<figure class="shared-measure-series"><figcaption><b>${caption}</b><span>Min ${low} · Max ${high}</span></figcaption>
                <svg role="img" aria-label="${caption}" viewBox="0 0 400 85">${ticks}${areas}<path fill="none"
                stroke="currentColor" stroke-width="2" d="${line.join(" ")}"/>${dots.join("")}</svg>
                <small><span>${scheduleDate(points[0].time)}</span><span>${scheduleDate(points.at(-1).time)}</span></small></figure>`);
            if (graphs.length === 8) break;
        }
        return graphs.length ? window.NMPSharedUi.formControls.createFormSectionMarkup({
            title:"Évolution des mesures",description:"Relevés enregistrés · survolez un point pour afficher sa valeur",
            columns:2,fields:graphs}) : "";
    }

    function renderResults(host, title, columns, rows, summary = "", actions = {}, layout = {}) {
        const tree = window.NMPSharedUi.treeView;
        const prefix = host.hasAttribute("data-deploy-list")?"deploy":host.hasAttribute("data-token-list")?"device-token":host.hasAttribute("data-results") ? "snmp-detail" : host.hasAttribute("data-metrics") ? "metric" : "snmp";
        const escape = window.NMPSharedApi.escapeHtml;
        window.NMPSharedUi.shell.replaceContent(host,summary+tree.buildSectionMarkup({
            title,searchId:prefix+"-search",headId:prefix+"-head",bodyId:prefix+"-body",
            searchPlaceholder:"Rechercher dans les résultats",...layout
        }));
        class CollectorTree extends tree.SharedTreeView {}
        const view = new CollectorTree({
            headElement:host.querySelector("#"+prefix+"-head"),bodyElement:host.querySelector("#"+prefix+"-body"),
            searchInput:host.querySelector("#"+prefix+"-search"),columnAttr:"snmp-col",
            emptyMessage:"Aucun résultat",searchThreshold:layout.searchThreshold??5,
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
        return config.os_rules?.find(r=>(r.scope||"os")==="os" && r.module===module && normalize(r.os_name)===normalize(label));
    }

    async function deviceMode(form,module,id,current,previous) {
        const cfg=await requestJson("/collectors/status",{errorPresentation:"inline",showGlobalLoading:false}).catch(()=>null);
        if(!form.isConnected) return;
        function showField(spec){
            const anchor=form.elements.device_subtype||form.elements.ip;
            if(!anchor) return;
            form.querySelector('[data-shared-field="snmp_mode"]')?.remove();
            anchor.closest("[data-shared-field]").insertAdjacentHTML("afterend",window.NMPSharedUi.createFieldMarkup({
                key:"snmp_mode",label:"Collecte",...spec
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
            const b=assigned[0];
            const rule=cfg.os_rules?.find(r=>r.module===module && r.scope==="device" && r.record_id===id)
                ||osRule(cfg,module,os())||cfg.os_rules?.find(r=>r.module===module && r.scope==="type");
            const info=b ? [profileName(cfg,b.profile_id),scopeNames[originOf(b)],b.enabled?"":"Collecte désactivée"] :
                rule?[profileName(cfg,rule.profile_id),rule.enabled?"Vérifier dans Synchronisation → Collecte → Affectations":"Collecte désactivée"]:
                ["Aucune affectation · Synchronisation → Collecte"];
            return {help:[...info,cfg.paused?"Planification suspendue":""].filter(Boolean).join(" · ")};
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
            if(disabled===off)return;
            const value={module,record_id:String(recordId),disabled};
            try{
                await requestJson("/collectors/device_mode",{method:"POST",body:JSON.stringify({revision:cfg.revision,value}),errorPresentation:"inline"});
                await loadTargets();
            } catch(error){
                throw Error("Fiche enregistrée. Réglage SNMP non appliqué. Rouvrez la fiche. "+error.message);
            }
        }};
    }

    function snmpFields(version,field,secret,stored={}) {
        if(version==="proxmox") return [
            field({key:"username",label:"Identifiant du jeton",value:stored.username||"",required:true,placeholder:"itops@pve!monitoring"}),
            secret("auth","Secret du jeton","Utilisez un jeton limité aux droits nécessaires.")];
        if(version==="v2c") return [secret("community","Communauté SNMP","SNMPv2c transmet la communauté sans chiffrement.")];
        return [
            field({key:"username",label:"Nom d’utilisateur",value:stored.username||"",required:true,maxLength:32}),
            field({key:"auth_protocol",label:"Protocole d’authentification",value:stored.auth_protocol||"sha256",options:protocols}),
            secret("auth","Mot de passe d’authentification","8 caractères minimum."),
            field({key:"encryption",label:"Confidentialité SNMP",value:"Activée · AES-128",readOnly:true,disabled:true}),
            secret("privacy","Mot de passe de chiffrement","8 caractères minimum. Utilisez un mot de passe distinct.")
        ];
    }

    // The connector supplies eligible devices. Shared controls handle secret updates and removal.
    const deviceKey=d=>d.module+":"+d.id;

    function tokenInventory(catalog,stored){
        const devices=new Map(catalog.devices.map(d=>[deviceKey(d),d]));
        const eligible=new Set([...devices.keys()].filter(key=>!catalog.owners[key]||catalog.owners[key]===stored.code));
        const types=new Map(catalog.types.map(t=>[t.code,t.label]));
        let type=stored.filter_type||"",os=stored.filter_os||"";
        const matches=d=>!type||d.module===type;
        const options=(values,all,label=v=>v)=>[{value:"",label:all},...[...new Set(values.filter(Boolean))]
            .map(value=>({value,label:label(value)})).sort((a,b)=>a.label.localeCompare(b.label,"fr"))];
        function filters(slot,refresh){
            const {shell,formControls:ui}=window.NMPSharedUi;
            const rows=[...devices.values()];
            shell.replaceContent(slot,ui.createFormSectionMarkup({title:"Filtrer les équipements",columns:2,fields:[
                ui.createFieldMarkup({key:"token_type",label:"Type d’équipement",value:type,
                    options:options([type,...rows.map(d=>d.module)],"Tous les types",v=>types.get(v)||v)}),
                ui.createFieldMarkup({key:"token_os",label:"OS",value:os,
                    options:options([os,...rows.filter(matches).map(d=>d.type)],"Tous les OS")})
            ]}));
            slot.querySelector("[name=token_type]").onchange=e=>{type=e.target.value;os="";refresh();};
            slot.querySelector("[name=token_os]").onchange=e=>{os=e.target.value;refresh();};
        }
        return {devices,eligible,filters,restore:values=>{type=values.filter_type;os=values.filter_os;},values:()=>({filter_type:type,filter_os:os}),
            choices:()=>[...eligible].filter(key=>{
                const d=devices.get(key);
                return matches(d)&&(!os||d.type===os);
            })};
    }

    async function copyCollectorValue(value,key,success,failure,input){
        const {notifications}=window.NMPSharedUi;
        try{
            await navigator.clipboard.writeText(value);
        }catch{
            if(input&&!input.isConnected)return;
            if(input){
                input.focus();
                input.select();
            }
            notifications.show({key,kind:"error",message:failure});
            return;
        }
        if(!input||input.isConnected)notifications.show({key,kind:"success",message:success});
    }

    function tokenInterfaceUrl(device){
        const remote=window.NMPRemoteActions;
        if(!remote||!device?.web_url?.trim())return "";
        const target={...device,device_type:device.module};
        try{
            const url=new URL(remote.builtinActionUrl(target,"web"));
            if(!["http:","https:"].includes(url.protocol)||url.username||url.password)return "";
            return remote.shouldUseSwitchWebProxy(target)?remote.switchWebProxyUrl(target,state.token):url.href;
        }catch{return "";}
    }

    function deviceTokenFields(host,slot,inventory,stored){
        const {shell,formControls:ui,dialogs}=window.NMPSharedUi;
        const {devices,eligible}=inventory;
        const saved=new Set(stored.device_ids||[]);
        if(stored.device_key)saved.add(stored.device_key);
        const active=new Set(saved),updates=new Map();
        let tree,modal;
        shell.replaceContent(slot,'<div data-token-list></div>');
        const list=slot.querySelector("[data-token-list]");
        const label=id=>devices.get(id)?.name||id;
        function edit(id){
            if(modal)return;
            const initial=inventory.values();
            const login=host.querySelector("[name=snmp_username]").value.trim();
            const loginMarkup=login?'<div class="shared-field-with-action">'+
                ui.createFieldMarkup({key:"token_login",label:"Identifiant du jeton",value:login,readOnly:true})+
                ui.createActionButtonMarkup({name:"copy_login",type:"button",icon:"copy",label:"Copier le login"})+
                '</div>':"";
            modal=shell.createChildModal({
                title:id?"Remplacer le jeton":"Ajouter un jeton",
                presentation:"dialog",width:"min(480px, calc(100vw - 32px))",
                bodyMarkup:'<form class="modal-form" data-token-editor><div data-token-filters></div>'+loginMarkup+'<div data-token-fields></div>'+
                    '<p role="alert"></p>'+ui.createModalActionsMarkup({buttons:[
                        {type:"button",name:"cancel_token",label:"Annuler"},
                        {type:"submit",name:"confirm_token",label:id?"Remplacer":"Ajouter",className:"primary-btn"}
                    ]})+'</form>',
                onClose:reason=>{
                    window.NMPSharedUi.notifications.dismiss("token-login");
                    if(reason!=="saved")inventory.restore(initial);
                    modal=null;
                }
            });
            const form=modal.body.querySelector("form");
            const filters=form.querySelector("[data-token-filters]");
            const fields=form.querySelector("[data-token-fields]");
            const error=form.querySelector("[role=alert]");
            if(login)form.elements.copy_login.onclick=()=>copyCollectorValue(
                login,"token-login","Identifiant copié.","Copie automatique indisponible. Copiez le texte sélectionné avec Ctrl+C.",form.elements.token_login
            );
            form.elements.cancel_token.onclick=()=>modal.close("cancel");
            const confirm=form.elements.confirm_token;
            filters.hidden=!!id;
            function refresh(){
                if(!id)inventory.filters(filters,refresh);
                const choices=id?[id]:inventory.choices().filter(key=>!active.has(key));
                const options=choices.map(value=>({value,label:[label(value),devices.get(value)?.ip].filter(Boolean).join(" · ")}));
                if(!id)options.unshift({value:"",label:choices.length?"Choisir un équipement":"Aucun équipement disponible"});
                shell.replaceContent(fields,ui.createFormSectionMarkup({columns:1,fields:[
                    '<div class="shared-field-with-action">'+
                        ui.createFieldMarkup({key:"token_target",label:"Équipement",disabled:!!id||!choices.length,value:id||"",options})+
                        ui.createActionButtonMarkup({name:"open_interface",type:"button",label:"Ouvrir l’interface",title:"Ouvrir dans un nouvel onglet"})+
                    '</div>',
                    ui.createFieldMarkup({key:"token_secret",label:"Jeton",disabled:!choices.length,inputType:"password",autocomplete:"new-password",maxLength:255})
                ]}));
                error.textContent="";
                confirm.disabled=!choices.length;
                const target=form.elements.token_target;
                const open=form.elements.open_interface;
                const interfaceUrl=()=>tokenInterfaceUrl(devices.get(target.value));
                const updateInterface=()=>{open.hidden=!interfaceUrl();};
                target.onchange=updateInterface;
                updateInterface();
                open.onclick=()=>{
                    const url=interfaceUrl();
                    if(url)window.open(url,"_blank","noopener,noreferrer");
                };
                const secret=form.elements.token_secret;
                secret.oninput=()=>{
                    for(const field of filters.querySelectorAll("select"))field.disabled=!!secret.value;
                    target.disabled=!!id||!!secret.value&&!!target.value;
                };
                form.onsubmit=event=>{
                    event.preventDefault();
                    const key=id||target.value;
                    if(!choices.includes(key)||!secret.value.trim()){
                        error.textContent="Sélectionnez un équipement et saisissez son jeton.";
                        return;
                    }
                    updates.set(key,secret.value);
                    active.add(key);
                    modal.close("saved");
                    draw();
                };
                if(id)secret.focus();
            }
            refresh();
        }
        function draw(){
            tree?.destroy?.();
            const rows=[...active].map(id=>({id,name:label(id),ip:devices.get(id)?.ip||"—",
                status:updates.has(id)?"À enregistrer":devices.has(id)?"Enregistré":"Absent de l’inventaire"}));
            const mode=host.querySelector("[name=multi_token]");
            mode.disabled=!!stored.multi_token&&!stored.single||updates.size>0||saved.size!==active.size;
            const canAdd=[...eligible].some(key=>!active.has(key));
            const hint=canAdd?"Enregistrez la fiche pour appliquer les modifications.":"Aucun autre équipement disponible.";
            tree=renderResults(list,"Jetons par équipement",{name:"Équipement",ip:"Adresse IP",status:"État"},rows,"",{
                rowActions:([row])=>[
                    ...(saved.has(row.id)&&!updates.has(row.id)?[{id:"reveal",label:"Consulter le jeton",icon:"key"}]:[]),
                    ...(eligible.has(row.id)?[{id:"edit",label:"Remplacer le jeton",icon:"edit"}]:[]),
                    {id:"delete",label:"Retirer le jeton",icon:"delete",danger:true}],
                onTreeAction:async({actionId,rows:[row]})=>{
                    if(actionId==="reveal")return revealSnmpSecret(stored.code,stored.multi_token?"token-"+row.id:"auth",host);
                    if(modal)return;
                    if(actionId==="edit")return edit(row.id);
                    if(actionId==="delete" && await dialogs.showConfirm({title:"Retirer le jeton",message:"Retirer le jeton de "+row.name+" à l’enregistrement de la fiche ?",confirmLabel:"Retirer",danger:true})){
                        active.delete(row.id);updates.delete(row.id);draw();
                    }
                }
            },{description:hint,inventoryActions:{create:{name:"add_token",label:"Ajouter",icon:"plus"}}});
            const add=list.querySelector("[name=add_token]");
            add.disabled=!canAdd;
            add.onclick=()=>edit();
        }
        draw();
        host.disposeTokens=()=>{modal?.close('parent-closed');tree?.destroy?.();updates.clear();};
        return ()=>{
            if(modal)throw Error("Terminez ou annulez la saisie du jeton en cours.");
            if(host.querySelector("[name=snmp_username]").value!==stored.username && [...active].some(id=>!updates.has(id)))
                throw Error("Pour changer l’identifiant commun, remplacez les jetons conservés.");
            return {...inventory.values(),multi_token:true,tokens:Object.fromEntries(updates),remove_ids:[...saved].filter(id=>!active.has(id))};
        };
    }

    class TechnicalIdentity extends HTMLElement {
        disconnectedCallback(){this.disposeTokens?.();}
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
                ui.shell.replaceContent(this,field({key:"credential_type",label:"Type d’identifiant",value:stored.version==="proxmox"?"api_token":stored.version,
                    disabled:!canEdit,options:[{value:"standard",label:"Standard"},{value:"v2c",label:"SNMPv2c"},{value:"v3",label:"SNMPv3"},{value:"api_token",label:"Jeton API"}]})+
                    '<div class="modal-settings-grid" data-account-fields></div>');
                const selector=this.querySelector("select");
                const container=this.querySelector("[data-account-fields]");
                const draw=()=>{
                    const version=selector.value==="api_token"?"proxmox":selector.value;
                    const existing=version===stored.version || (version==="proxmox" && stored.multi_token);
                    this.version=version;
                    this.readTokens=null;
                    this.disposeTokens?.();
                    this.tokenList?.remove();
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
                    if(version==="proxmox" && canEdit){
                        const list=document.createElement("div");
                        list.className="modal-form";
                        container.after(list);
                        this.tokenList=list;
                        list.textContent="Chargement des équipements…";
                        this.targets=requestJson("/collectors/tokens/catalog",{showGlobalLoading:false,errorPresentation:"inline"}).then(catalog=>{
                            if(!list.isConnected)return;
                            const multi=field({key:"multi_token",inputType:"checkbox",label:"Multi-jetons · un jeton par équipement",disabled:!!stored.multi_token&&!stored.single,uncheckedValue:null});
                            container.insertAdjacentHTML("afterbegin",multi);
                            const slot=document.createElement("div");
                            container.prepend(slot);
                            const inventory=tokenInventory(catalog,stored);
                            this.inventory=inventory;
                            const legacy=stored.version==="proxmox";
                            const hypervisors=new Set(catalog.hypervisors);
                            function drawSingle(){
                                ui.shell.replaceContent(slot,'<div data-token-filters></div><div data-token-device></div>');
                                const current=legacy?stored.device_id:stored.device_ids?.[0];
                                if(!legacy)inventory.filters(slot.querySelector("[data-token-filters]"),()=>{
                                    input.value="";
                                    drawSingle();
                                });
                                const options=inventory.choices().flatMap(key=>{
                                    const d=inventory.devices.get(key);
                                    if(legacy&&(d.module!=="server"||!hypervisors.has(d.id)))return [];
                                    return [{value:legacy?d.id:key,label:[d.name,d.ip].filter(Boolean).join(" · ")}];
                                });
                                ui.shell.replaceContent(slot.querySelector("[data-token-device]"),control({
                                    key:"device_id",label:"Équipement",required:true,value:current||"",
                                    options:[{value:"",label:"Choisir un équipement"},...options]}));
                            }
                            const mode=container.querySelector('[name="multi_token"]');
                            const input=container.querySelector('[name="snmp_auth"]');
                            const single=input.closest(".password-reveal-field")||input.closest("[data-shared-field]")||input.parentElement;
                            const update=()=>{
                                if(mode.checked)input.value="";
                                single.hidden=mode.checked;
                                input.disabled=mode.checked;
                                slot.hidden=mode.checked;
                                list.hidden=!mode.checked;
                                ui.shell.replaceContent(slot,"");
                                if(mode.checked)this.readTokens=deviceTokenFields(this,list,inventory,stored);
                                else if(this.readTokens){
                                    this.disposeTokens?.();
                                    this.readTokens=null;
                                    ui.shell.replaceContent(list,"");
                                }
                                if(!mode.checked)drawSingle();
                            };
                            mode.checked=!!stored.multi_token&&!stored.single;
                            mode.onchange=update;
                            update();
                        }).catch(()=>{list.hidden=false;list.textContent="Inventaire indisponible. Rouvrez la fiche.";});
                    }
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
            if(version==="proxmox"){
                await this.targets;
                if(!this.readTokens && !this.querySelector("[name=snmp_device_id]")?.value)throw Error("Sélectionnez un équipement disponible.");
            }
            const value={version};
            for(const input of this.querySelectorAll("[name^=snmp_]:enabled")){
                if(input.type==="password" && !input.value) continue;
                value[input.name.slice(5)]=input.value;
            }
            if(version!==this.version || !this.isConnected)throw Error("Vérifiez le type d’identifiant sélectionné.");
            if(this.readTokens){
                const patch=this.readTokens();
                if(stored.multi_token && !stored.single && value.username===stored.username
                    && patch.filter_type===(stored.filter_type||"") && patch.filter_os===(stored.filter_os||"")
                    && !Object.keys(patch.tokens).length && !patch.remove_ids.length)return null;
                Object.assign(value,patch,{version:"api_token"});
            }else if(version==="proxmox" && stored.version!=="proxmox"){
                const {device_id:key,auth}=value,old=stored.device_ids?.[0];
                if(!auth && (key!==old||value.username!==stored.username))throw Error("Saisissez le jeton de cet équipement.");
                const filters=this.inventory.values();
                if(!auth && filters.filter_type===stored.filter_type && filters.filter_os===stored.filter_os)return null;
                delete value.auth;
                delete value.device_id;
                Object.assign(value,filters,{version:"api_token",multi_token:true,single:true,
                    tokens:auth?{[key]:auth}:{},remove_ids:old&&key!==old?[old]:[]});
            }
            if(version===stored.version && Object.entries(value).every(([k,v])=>v===stored[k])) return null;
            if(version!==stored.version && ((version==="v2c" && !value.community) || (version==="v3" && (!value.auth || !value.privacy))))
                throw Error("Complétez les identifiants SNMP.");
            if(version==="v3" && (!value.username.trim() || [value.auth,value.privacy].some(v=>v!==undefined && v.length<8)))
                throw Error("Vérifiez le nom d’utilisateur et les mots de passe SNMPv3 (8 caractères minimum).");
            if(stored.multi_token && !["standard","api_token"].includes(value.version))throw Error("Retirez les associations et repassez ce compte en Standard avant de changer de protocole.");
            if((stored.device_id||stored.multi_token) && !["proxmox","api_token"].includes(version))value.detach=true;
            if(version==="standard" && stored.in_use && !value.detach) throw Error("Ce compte est utilisé. Modifiez d’abord les associations de collecte.");
            if(stored.code && !await window.NMPSharedUi.dialogs.showConfirm({
                title:"Modifier le compte technique",
                message:value.single&&value.remove_ids.length?"Déplacer le jeton vers le nouvel équipement et retirer l’ancien accès ?":
                    value.multi_token?(value.remove_ids.length?"Retirer "+value.remove_ids.length+" jeton(s) et appliquer les autres modifications ?":"Enregistrer les jetons par équipement en conservant les secrets non modifiés ?"):
                    stored.multi_token && value.detach?"Supprimer tous les jetons de ce compte et interrompre les collectes associées ?":
                    value.detach?"Retirer le jeton de l’hyperviseur et interrompre sa collecte Proxmox ?":
                    stored.device_id && stored.device_id!==value.device_id?"Déplacer ce jeton vers le nouvel hyperviseur et interrompre la collecte du précédent ?":
                    version==="standard"?"Supprimer les identifiants de collecte de ce compte ? Retirez d’abord les associations.":"Appliquer la modification à tous les équipements utilisant ce compte ?",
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
        if(identity.multi_token&&!identity.single)return [];
        const labels=identity.single||identity.version==="proxmox"?{auth:"Secret du jeton"}:identity.version==="v3"?{auth:"Mot de passe d’authentification",privacy:"Mot de passe de chiffrement"}:
            identity.version==="v2c"?{community:"Communauté SNMP"}:{};
        return Object.entries(labels).map(([field,label])=>({
            id:"credential:"+field,icon:field==="privacy"?"shield":"key",title:"Consulter · "+label
        }));
    }

    const protocols=[{value:"sha256",label:"SHA-256 (recommandé)"},{value:"sha1",label:"SHA (SHA-1, compatibilité)"}];
    const scopeNames={device:"Équipement",os:"OS",type:"Type"};
    const scopeOf=rule=>rule.scope||"os";
    const originOf=b=>b.origin|| (b.os_name?"os":"device");
    const assignmentValue=r=>({module:r.module,scope:scopeOf(r),os_name:r.os_name||"",record_id:r.record_id||"",
        profile_id:r.profile_id,credential_id:r.credential_id,enabled:r.enabled,include_future:!!r.include_future});

    const deviceName=d=>[d.name,d.ip].filter(Boolean).join(" · ");

    function configurationActions(device){
        if(!permitted()||inheritance.disabled_devices?.[device.device_type]?.includes(String(device.id)))return [];
        const title="Configurer la collecte";
        return [{id:"device:collection",icon:"settings",title,label:title,rowAction:true}];
    }

    async function configureDevice(device,refresh){
        const subject=state.sessionSubject;
        const valid=()=>subject===state.sessionSubject;
        const notify=window.NMPSharedUi.notifications;
        try{
            const offer=await deviceDeployment(device,valid,refresh);
            if(!valid())return;
            if(offer?.open)return offer.open();
            await loadTargets();
            refresh();
            notify.show({key:"collector",kind:"info",message:offer?.note||"Aucune affectation disponible."});
        }catch(error){
            notify.show({key:"collector",kind:"error",message:error.message});
        }
    }

    async function deviceDeployment(device,valid,reload=()=>{}){
        if(!permitted()||!valid())return null;
        const options={showGlobalLoading:false,errorPresentation:"inline"};
        const [catalog,config]=await Promise.all(["catalog","status"].map(key=>requestJson("/collectors/"+key,options)));
        if(!valid())return null;
        if(config.revision!==catalog.revision)throw new Error("Les affectations ont changé. Actualisez la liste.");
        const module=device.device_type, record=String(device.id);
        if(config.disabled_devices?.[module]?.includes(record))
            return {note:"Collecte désactivée sur la fiche. Sélectionnez Automatique pour la réactiver."};
        const context={state:config,requestJson,valid,reload};
        for(const [id,plan] of Object.entries(catalog.deployments||{})){
            const target=plan.targets.find(t=>String(t.id)===record&&t.ip===device.ip);
            if(!target)continue;
            const rule=config.os_rules[Number(id.slice(4))];
            if(!rule||rule.module!==module)continue;
            if(target.configured)return {note:"Jeton de collecte existant conservé."};
            const row={id,rule,target:deviceName(device),account:accessName(config,rule.credential_id)};
            return {note:plan.label,label:"Déployer la collecte",open:()=>deployment(row,{
                ...context,plans:{[id]:{...plan,targets:[target]}}
            })};
        }
        if(assigned(device))return {note:"Collecte déjà configurée."};
        const selected=catalog.devices.find(d=>d.module===module&&String(d.id)===record&&d.ip===device.ip);
        if(!selected)return {note:"Vérifiez l’adresse et les droits sur cet équipement."};
        return {note:"Préparation terminée. Choisissez le profil et le compte technique.",label:"Configurer la collecte",
            open:()=>assignmentPanel({...context,catalog,host:document.body,selected})};
    }

    function deployment(row,{plans,state,requestJson,valid,reload}){
        const {shell,formControls:ui,notifications,dialogs}=window.NMPSharedUi;
        const plan=plans[row.id], escape=window.NMPSharedApi.escapeHtml;
        let revision=state.revision;
        const modal=shell.createChildModal({
            title:"Déployer la collecte · "+row.target,presentation:"dialog",width:"min(780px, 96vw)",
            bodyMarkup:'<form class="modal-form"><p>'+escape(plan.label)+' · '+escape(row.account)+
                '</p><p>'+escape(plan.prerequisite||'')+' Les jetons existants sont conservés. Seuls les jetons créés par ITops peuvent être renouvelés.</p>'+
                '<div data-deploy-list></div>'+
                ui.createModalActionsMarkup({buttons:[
                    {name:"inspect",type:"button",label:"Analyser"},
                    {name:"deploy",type:"button",label:"Déployer la sélection",className:"primary-btn"},
                    {name:"finish",type:"button",label:"Fermer"}
                ]})+'</form>',
            onClose:async()=>{
                notifications.dismiss("deploy-collector");
                if(revision!==state.revision&&valid()){await loadTargets();await reload();}
            }
        });
        const form=modal.body.querySelector("form");
        const list=form.querySelector("[data-deploy-list]");
        const targets=plan.targets.map(t=>({...t,status:t.managed?"Géré par ITops":t.configured?"Jeton externe conservé":"À préparer"}));
        const tree=renderResults(list,"Équipements concernés",{name:"Équipement",ip:"Adresse",status:"État"},targets,"",{
            selectable:true,selectedRowKeys:targets.filter(t=>!t.configured).map(t=>t.id),
            rowActions:([t])=>t.managed?[{id:"rotate",icon:"refresh",label:"Renouveler le jeton géré par ITops"}]:[],
            onTreeAction:({rows:[t]})=>run([t],"rotate")
        });
        form.elements.finish.onclick=()=>modal.close();
        form.elements.inspect.onclick=()=>run(tree.getSelectedRows().filter(t=>!t.configured||t.managed),"inspect");
        form.elements.deploy.onclick=()=>run(tree.getSelectedRows().filter(t=>!t.configured),"deploy");

        async function follow(target,action,report,update,planSteps=null,reason=""){
            const render=(data,actions)=>{
                if(!planSteps&&data.steps)planSteps=data.steps;
                const check=action==="inspect";
                let note=reason;
                if(check&&reason){
                    note+=" "+(data.error?"Le contrôle a échoué. Les étapes suivantes restent en attente.":
                        data.done?"Contrôles réussis. Revenez à la sélection pour confirmer le déploiement.":
                        "Nouvelle analyse en cours, sans déploiement.");
                }else if(data.error&&data.completed===0){
                    note="Aucune modification de collecte sur cet hôte.";
                }
                update({...data,steps:planSteps||data.steps,note,
                    label:deviceName(target)+(check?" · Analyse":"")},actions);
            };
            const options={showGlobalLoading:false,errorPresentation:"inline"};
            const active=()=>report.body.isConnected&&form.isConnected&&valid();
            const recheck=async(reason="Contrôle demandé.")=>{
                if(!active())return;
                report.setBusy(true);
                notifications.dismiss("deploy-collector");
                try{
                    update({label:deviceName(target)+" · Analyse",steps:planSteps,note:reason+" Nouvelle analyse en cours."});
                    await follow(target,"inspect",report,update,planSteps,reason);
                }finally{report.setBusy(false);}
            };
            const retry={name:"retrySSH",label:"Réanalyser",run:()=>recheck()};
            try{
                const start=session_password=>active()?requestJson("/collectors/deployments",{...options,method:"POST",
                    body:JSON.stringify({action,assignment:row.id,revision,id:target.id,ip:target.ip,confirmed:action!=="inspect",session_password})}):null;
                const poll=async status=>{
                    const path="/collectors/deployments/"+encodeURIComponent(status.job);
                    while(!status.done&&active()){
                        render(status);
                        await new Promise(resolve=>setTimeout(resolve,500));
                        status=await requestJson(path,options);
                    }
                    return status;
                };
                let status=await poll(await start());
                if(active()&&status.remedy==="elevate"){
                    const confirmed=await window.NMPSharedUi.credentialDialogs.requestWithSessionPassword({
                        prompt:{title:"Élévation temporaire · "+deviceName(target),
                            help:"Confirmez votre mot de passe ITops pour "+(action==="inspect"?"analyser cet hôte":"modifier la collecte sur cet hôte")+" avec sudo restreint. La session sera fermée à la fin.",
                            submit:"Autoriser pour cet hôte"},
                        request:start
                    });
                    if(confirmed?.job)status=await poll(confirmed);
                    else status={...status,error:"Élévation annulée. Aucune commande exécutée."};
                }
                if(!active())return false;
                revision=status.revision;
                const actions=[];
                if(status.error&&status.completed===0){
                    const remedy=status.remedy||"setup";
                    if(remedy==="policy")actions.push({name:"policySSH",label:"Configurer la politique SSH",run:()=>configureSSH(target,report,recheck,"policy")});
                    if(remedy==="restricted")actions.push({name:"prepareCollection",label:"Préparer Linux · sudo restreint",run:()=>configureSSH(target,report,recheck,"restricted")});
                    if(remedy==="setup")actions.push({name:"configureSSH",label:"Configurer l’accès SSH",run:()=>configureSSH(target,report,recheck)});
                    if(remedy==="settings"||remedy==="setup")actions.push({name:"settingsSSH",label:"Droits et clé d’hôte",run:()=>configureSSH(target,report,recheck,true)});
                }
                if(status.error&&(action==="inspect"||status.completed===0))actions.push(retry);
                if(!status.error&&action!=="inspect")target.configured=target.managed=true;
                target.status=status.error?"À vérifier":action==="inspect"?"Prêt":"Collecte testée";
                render(status,actions);
                return !status.error;
            }catch(error){
                target.status="À vérifier";
                render({error:error.message},action==="inspect"?[retry]:[]);
                return false;
            }finally{if(active())tree.render();}
        }

        async function configureSSH(target,report,recheck,settings=false){
            const active=()=>report.body.isConnected&&form.isConnected&&valid();
            const repo=window.NMPDeviceRepository.create({requestJson});
            const typeCode=row.rule.module;
            const id=target.id;
            report.setBusy(true);
            try{
                const device=await repo.load(typeCode,id,{errorPresentation:"inline",showGlobalLoading:false});
                if(!active())return;
                if(device.ip!==target.ip||device.device_type!==typeCode||String(device.id)!==String(id))
                    throw Error("La fiche a changé. Actualisez les affectations.");
                if(settings==="policy"){
                    await window.NMPDeviceEditorController.openPersonalSSH({
                        form:report.body,credentialRepository:repo,typeCode,id,name:device.name,
                        wizard:true,collectionAddress:device.ip,normalizeErrorMessage:window.NMPSharedApi.normalizeErrorMessage,
                        onSaved:()=>recheck("Politique SSH enregistrée."),
                        onPrepare:()=>active()&&configureSSH(target,report,recheck,"restricted")
                    });
                }else if(settings==="restricted"){
                    if(await window.NMPSharedTerminal.prepareCollection(repo,device,active)&&active())
                        await recheck("Préparation Linux vérifiée.");
                }else if(settings){
                    await window.NMPDeviceEditorController.openTerminalConfig({form:report.body,
                        credentialRepository:repo,typeCode,id,onSaved:()=>recheck("Paramètres SSH enregistrés."),
                        normalizeErrorMessage:window.NMPSharedApi.normalizeErrorMessage});
                }else if(await window.NMPSharedTerminal.configureDevice(repo,device,active,"deploy-ssh")&&active()){
                    await recheck("Assistant SSH terminé. L’accès du terminal et celui du déploiement sont vérifiés séparément.");
                }
            }catch(error){
                notifications.show({key:"deploy-ssh",kind:"error",message:error.message});
            }finally{report.setBusy(false);}
        }

        async function run(selection,action){
            const key="deploy-collector";
            if(!selection.length){
                notifications.show({key,kind:"error",message:"Sélectionnez au moins un équipement éligible."});
                return;
            }
            if(action!=="inspect"&&!await dialogs.showConfirm({
                title:action==="rotate"?"Renouveler le jeton":"Confirmer le déploiement",
                message:plan.label+" · "+row.account+" · "+(action==="rotate"?
                    "Tester le nouveau jeton avant de remplacer et révoquer l’ancien.":
                    "Créer le compte et un jeton sur chaque hôte. Vérifier le certificat HTTPS via SSH."),
                details:selection.map(deviceName),confirmLabel:"Confirmer"
            }))return;
            if(!valid()||!form.isConnected)return;
            await ui.runSubmission(form,async()=>{
                list.inert=true;
                form.elements.finish.disabled=form.elements.inspect.disabled=form.elements.deploy.disabled=true;
                const report=window.NMPSharedUi.progress.createModal({
                    title:action==="inspect"?"Suivi de l’analyse":action==="rotate"?"Suivi du renouvellement":"Suivi du déploiement",
                    width:"min(620px, 96vw)",closeLabel:"Retour à la sélection",
                    onClose:()=>{notifications.dismiss(key);notifications.dismiss("deploy-ssh");}
                });
                report.setBusy(true);
                let failures=0;
                try{
                    for(const target of selection){
                        if(!form.isConnected||!valid())break;
                        const render=report.track(deviceName(target));
                        if(!await follow(target,action,report,render))failures++;
                    }
                }finally{
                    report.setBusy(false);
                    list.inert=false;
                    form.elements.finish.disabled=form.elements.inspect.disabled=form.elements.deploy.disabled=false;
                    if(action!=="inspect")tree.clearSelection();
                }
                notifications.show({key,kind:failures?"error":"success",message:failures?
                    failures+" équipement(s) à vérifier.":action==="inspect"?"Analyse terminée.":"Déploiement terminé."});
            });
        }
    }

    function assignmentPanel({state,catalog,host,requestJson,valid,reload,openLegacy,selected}){
        const {shell,formControls:ui,notifications,dialogs}=window.NMPSharedUi;
        const {types,devices}=catalog;
        const isApi=id=>(catalog.token_protocols||[]).includes(state.profiles.find(p=>p.code===id)?.protocol);
        const tokens=new Map(Object.entries(catalog.proxmox_targets||{}).map(([code,id])=>["server:"+id,code]));
        const groups=catalog.token_sets||{};
        const tokenFor=(d,selected)=>d && (selected?(groups[selected]?.includes(deviceKey(d))?selected:null):tokens.get(deviceKey(d)));
        const typeName=m=>types.find(t=>t.code===m)?.label||m;
        const matches=(r,d)=>r.module===d.module && (scopeOf(r)==="type" ||
            (scopeOf(r)==="device"?d.id===r.record_id:!!osRule({os_rules:[r]},d.module,d.type)));
        const describe=r=>[typeName(r.module),r.os_name|| (r.record_id?
            deviceName(devices.find(d=>matches(r,d))||{name:r.record_id}):"")].filter(Boolean).join(" · ");
        const rows=state.os_rules.map((r,i)=>{
            const applied=state.bindings.filter(b=>b.source==="device" && b.module===r.module &&
                originOf(b)===scopeOf(r) && (scopeOf(r)==="os"?!!osRule({os_rules:[r]},r.module,b.os_name):
                    scopeOf(r)==="type" || (b.origin && b.record_id===r.record_id)));
            return {id:"rule"+i,rule:r,scope:scopeNames[scopeOf(r)],target:describe(r),
                profile:profileName(state,r.profile_id),account:isApi(r.profile_id)?(accessName(state,r.credential_id)||"Par hyperviseur"):accessName(state,r.credential_id||state.defaults?.credential_id)||"À renseigner",
                count:applied.length,status:!r.enabled?"Désactivée":!r.owner?"À confirmer":r.include_future?"Actuelle et future":"Cibles enregistrées"};
        });
        for(const b of state.bindings.filter(b=>!b.origin && (!b.os_name||b.mappings && Object.keys(b.mappings).length||b.group||b.condition||b.credential_id))){
            rows.push({id:"binding"+b.code,binding:b,scope:b.source==="custom"?"Module":"Équipement",
                target:bindingName(state,b),profile:profileName(state,b.profile_id),
                account:accessName(state,b.credential_id||state.defaults?.credential_id)||"Hérité",count:1,status:b.enabled?"Individuelle":"Désactivée"});
        }
        const post=(op,body)=>requestJson("/collectors/"+op,{method:"POST",body:JSON.stringify(body),errorPresentation:"inline"});
        async function save(value,remove=false,toggle=false){
            const affected=devices.filter(d=>matches(value,d) && !state.disabled_devices?.[d.module]?.includes(d.id));
            const message=toggle?(value.enabled?"Activer":"Désactiver")+" la règle "+describe(value)+" sans modifier son périmètre ?":describe(value)+" · "+affected.length+" équipement(s) correspondant à la cible, hors exceptions désactivées. "+
                (remove?"La règle moins spécifique éventuelle reprendra effet.":(value.enabled?"Les règles plus spécifiques restent prioritaires.":"Cette règle bloque la collecte sur ses cibles.")+
                (value.include_future?" Les futurs équipements et changements d’adresse seront inclus.":" Les adresses actuelles sont retenues."));
            if(!await dialogs.showConfirm({title:remove?"Supprimer l’affectation":"Confirmer l’affectation",
                message:message+(isApi(value.profile_id)&&!remove?" "+affected.filter(d=>!tokenFor(d,value.credential_id)).length+" sans jeton seront ignorés.":""),
                confirmLabel:remove?"Supprimer":"Confirmer",danger:remove})||!valid()) return false;
            const {module,scope,os_name,record_id,enabled}=value;
            await post("assignments",{revision:state.revision,value:toggle?{module,scope,os_name,record_id,enabled}:value,remove});
            await loadTargets();
            if(valid()) await reload();
            notifications.show({key:"collector",kind:"success",message:remove?"Affectation supprimée.":"Affectation enregistrée."});
            return true;
        }
        function edit(rule,testing=false){
            const field=ui.createFieldMarkup;
            const options=(items,label)=>[{value:"",label},...items];
            const select=(key,label,value,items,disabled=false)=>field({key,label,value,options:items,disabled,required:true});
            const check=(key,label,checked)=>field({key,label,checked,inputType:"checkbox",uncheckedValue:null});
            const locked=!!rule||!!selected;
            const value=rule?assignmentValue(rule):selected?
                {scope:"device",module:selected.module,record_id:selected.id,enabled:true,include_future:false}:
                {scope:"os",module:types[0]?.code||"",enabled:true,include_future:true};
            if(rule && !rule.owner && !testing)value.include_future=true;
            const accounts=state.credentials.filter(k=>state.account_codes?.includes(k)||k===rule?.credential_id);
            let unregister;
            const modal=shell.createChildModal({onClose:()=>unregister?.(),title:testing?"Tester la connexion":rule?"Modifier l’affectation":"Nouvelle affectation",
                bodyMarkup:'<form class="modal-form"><div data-target></div>'+
                ui.createFormSectionMarkup({title:"Collecte",columns:2,fields:[
                    select("profile_id","Profil de collecte",value.profile_id||"",options(state.profiles.map(p=>({value:p.code,label:p.label})),"Choisir un profil"),testing),
                    select("credential_id","Compte technique",value.credential_id||state.defaults?.credential_id||"",
                        options(accounts.map(k=>({value:k,label:accessName(state,k)})),accounts.length?"Choisir un compte":"Créer un compte dans Comptes techniques"),testing),
                    ...(testing?[]:[check("enabled","Activer la collecte",value.enabled)])]})+
                '<div data-probe></div><p role="status"></p>'+
                ui.createModalActionsMarkup({buttons:[{name:"cancel",type:"button",label:"Fermer"},
                    {name:"probe",type:"button",label:"Tester la connexion"},
                    ...(testing?[]:[{type:"submit",className:"primary-btn",label:"Enregistrer l’affectation"}])]})+'</form>'});
            const form=modal.body.querySelector("form"),feedback=form.querySelector("[role=status]");
            unregister=shell.registerViewDisposer(host,()=>modal.close("navigation"));
            const close=()=>{unregister?.();modal.close("saved");};
            const get=k=>form.elements.namedItem(k);
            const read=()=>({...value,profile_id:get("profile_id").value,credential_id:get("credential_id").value||null,
                enabled:get("enabled")?.checked??value.enabled,include_future:get("include_future")?.checked??false});
            function syncToken(){
                const api=isApi(get("profile_id").value), account=get("credential_id");
                account.disabled=testing;
                account.required=!api;
                for(const option of account.options){
                    const shared=Object.hasOwn(groups,option.value);
                    option.hidden=option.disabled=!!option.value && (api?!shared:shared||Object.hasOwn(catalog.proxmox_targets||{},option.value));
                }
                if(account.selectedOptions[0]?.disabled)account.value="";
                account.options[0].text=api?"Automatique par équipement":"Choisir un compte";
                if(api){
                    const d=devices.find(d=>d.module===value.module && d.id===get("probe_id").value);
                    const code=tokenFor(d,account.value);
                    feedback.textContent=code?"Jeton de "+accessName(state,code):"Jeton absent pour cette cible · Comptes techniques";
                }
            }
            get("profile_id").addEventListener("change",syncToken);
            get("credential_id").addEventListener("change",syncToken);
            function probeChoices(){
                const targets=devices.filter(d=>matches(value,d) && d.ip && !state.disabled_devices?.[d.module]?.includes(d.id));
                shell.replaceContent(form.querySelector("[data-probe]"),field({key:"probe_id",label:"Cible du test ponctuel",
                    options:targets.length?targets.map(d=>({value:d.id,label:deviceName(d)})):[{value:"",label:"Aucune adresse disponible"}]}));
                get("probe_id").onchange=syncToken;
                feedback.textContent="";
                syncToken();
                get("probe").disabled=!targets.length;
            }
            function draw(){
                const type=types.find(t=>t.code===value.module);
                const choices=[select("scope","Affecter à",value.scope,Object.entries(scopeNames).map(([v,label])=>({value:v,label})),locked),
                    select("module","Type d’équipement",value.module,types.map(t=>({value:t.code,label:t.label})),locked)];
                if(value.scope==="os") choices.push(select("os_name","OS",value.os_name||"",
                    options((type?.systems||[]).map(label=>({value:label,label})),"Choisir un OS"),locked));
                if(value.scope==="device") choices.push(select("record_id","Équipement",value.record_id||"",
                    options(devices.filter(d=>d.module===value.module).map(d=>({value:d.id,label:deviceName(d)})),"Choisir un équipement"),locked));
                else if(!testing) choices.push(check("include_future","Inclure les futurs équipements",value.include_future));
                shell.replaceContent(form.querySelector("[data-target]"),ui.createFormSectionMarkup({title:"Cible",columns:2,fields:choices}));
                for(const key of ["module","scope","os_name","record_id","include_future"]){
                    const input=get(key);
                    if(input) input.onchange=()=>{
                        value[key]=input.type==="checkbox"?input.checked:input.value;
                        if(["module","scope"].includes(key)){value.os_name="";value.record_id="";draw();}
                        else probeChoices();
                    };
                }
                probeChoices();
            }
            draw();
            get("cancel").onclick=close;
            get("probe").onclick=async()=>{
                const d=devices.find(d=>d.module===value.module && d.id===get("probe_id").value);
                const v=read();
                if(isApi(v.profile_id) && !tokenFor(d,v.credential_id)){feedback.textContent="Associez le jeton à cet équipement dans Comptes techniques.";return;}
                if(!d||(!v.credential_id&&!isApi(v.profile_id))||!v.profile_id){feedback.textContent="Sélectionnez un profil, un compte et une cible.";return;}
                get("probe").disabled=true;
                feedback.textContent="Test de "+d.ip+" en cours…";
                try{
                    const target={module:d.module,record_id:d.id,ip:d.ip,credential_id:v.credential_id,profile_id:v.profile_id};
                    let result=await post("probe",target);
                    if(!form.isConnected)return;
                    if(result.certificate){
                        if(result.revision!==state.revision)throw Error("Configuration modifiée. Rouvrez les affectations.");
                        const cert=result.certificate;
                        const changed=!!result.previous;
                        feedback.textContent=qualityName(result.quality);
                        const accepted=await dialogs.showConfirm({
                            title:changed?"Le certificat Proxmox a changé":"Approuver le certificat Proxmox ?",
                            message:"Vérifiez l’empreinte sur la console Proxmox avant d’approuver. La confiance sera enregistrée pour cet équipement et cette IP, même si vous annulez ensuite l’affectation.",
                            details:[deviceName(d)+" · HTTPS 8006",qualityName(result.quality),
                                "Nom présenté : "+(cert.name||"—")+" · Expiration : "+cert.expires,
                                changed?"Ancienne empreinte : "+result.previous:"",
                                "Empreinte présentée (SHA-256) : "+cert.fingerprint],
                            confirmLabel:changed?"Remplacer et tester":"Approuver et tester",cancelLabel:"Annuler",danger:changed
                        });
                        if(!accepted||!form.isConnected)return;
                        feedback.textContent="Vérification du certificat et test de connexion…";
                        result=await post("probe",{...target,revision:result.revision,approve_certificate:cert.fingerprint});
                        if(result.revision)state.revision=result.revision;
                    }
                    feedback.textContent=d.ip+" · "+(result.quality==="ok"?"Connexion réussie"+(result.model?" · "+result.model:""):qualityName(result.quality));
                }catch(e){feedback.textContent=e.message;}
                finally{get("probe").disabled=false;}
            };
            form.onsubmit=event=>{
                event.preventDefault();
                if(testing)return;
                const v=read();
                if(!rule && state.os_rules.some(r=>scopeOf(r)===v.scope && r.module===v.module &&
                    (v.scope==="os"?osRule({os_rules:[r]},v.module,v.os_name):v.scope==="type"||r.record_id===v.record_id))){
                    feedback.textContent="Cette cible possède déjà une affectation. Modifiez la ligne existante.";return;
                }
                return ui.runSubmission(form,async()=>{
                    try{if(await save(v))close();}
                    catch(e){feedback.textContent=e.message;}
                });
            };
        }
        if(selected){
            const existing=state.os_rules.find(r=>scopeOf(r)==="device"&&matches(r,selected));
            return edit(existing);
        }
        const plans=catalog.revision===state.revision?catalog.deployments||{}:{};
        const scripts=catalog.revision===state.revision?catalog.agent_scripts||{}:{};
        renderResults(host,"Affectations",{scope:"Priorité",target:"Cible",profile:"Profil",account:"Compte technique",count:"Équipements",status:"État"} ,rows,"",{
            rowActions:([row])=>[
                ...(plans[row.id]?[{id:"deploy",label:"Déployer la collecte",icon:"play"}]:[]),
                ...(scripts[row.id]?[{id:"agentScript",label:"Générer le script de configuration SNMPv3",icon:"download"}]:[]),
                ...(row.binding?[{id:"legacy",label:"Modifier",icon:"edit"}]:[
                {id:"probe",label:"Tester la connexion",icon:"bolt"},{id:"edit",label:"Modifier",icon:"edit"},
                {id:"toggle",label:row.rule.enabled?"Désactiver":"Activer",icon:row.rule.enabled?"ban":"play"},
                {id:"delete",label:"Supprimer",icon:"trash",danger:true}])],
            onTreeAction:async({actionId,rows:[row]})=>{
                if(!valid())return;
                if(actionId==="deploy")return deployment(row,{plans,state,requestJson,valid,reload});
                if(actionId==="agentScript")return agentScript(row);
                if(row.binding)return openLegacy(row.binding.code);
                if(["edit","probe"].includes(actionId))return edit(row.rule,actionId==="probe");
                const v=assignmentValue(row.rule);
                if(actionId==="toggle")v.enabled=!v.enabled;
                await save(v,actionId==="delete",actionId==="toggle");
            }
        },{description:"Priorité : équipement spécifique, puis OS, puis type. La désactivation sur la fiche reste prioritaire.",
            inventoryActions:{create:{name:"add",label:"Ajouter une affectation"}}});
        function agentScript(row){
            let unregister;
            const target=scripts[row.id];
            const modal=shell.createChildModal({title:"Configurer un agent SNMPv3",onClose:()=>unregister?.(),
                bodyMarkup:'<form class="modal-form">'+ui.createFormSectionMarkup({title:"Installation sur un nouvel hôte",columns:1,fields:[
                    ui.createFieldMarkup({key:"system",label:"Système cible",readOnly:true,value:target.system==="linux"?"Linux (Debian ou Ubuntu)":"Proxmox VE"}),
                    ui.createFieldMarkup({key:"account",label:"Compte technique SNMPv3",readOnly:true,value:accessName(state,target.credential_id)}),
                    ui.createFieldMarkup({key:"source_ip",label:"IPv4 source du serveur ITops vue par l’hôte",required:true})
                ]})+'<p>Exécutez le fichier avec sudo bash sur l’hôte. Les deux mots de passe y seront demandés. Le script installe Net-SNMP et filtre le port UDP 161 avec nftables. Il conserve les configurations personnalisées.</p><p role="status"></p>'+
                ui.createModalActionsMarkup({buttons:[{type:"button",name:"cancel",label:"Fermer"},
                    {type:"submit",className:"primary-btn",label:"Télécharger le script"}]})+'</form>'});
            unregister=shell.registerViewDisposer(host,()=>modal.close("navigation"));
            const form=modal.body.querySelector("form"),feedback=form.querySelector("[role=status]");
            form.elements.namedItem("cancel").onclick=()=>modal.close("cancel");
            form.onsubmit=async event=>{
                event.preventDefault();
                const submit=form.querySelector('[type="submit"]');
                submit.disabled=true;
                feedback.textContent="";
                try{
                    const data=await post("agent_script",{assignment:row.id,source_ip:form.elements.source_ip.value,revision:state.revision});
                    if(!form.isConnected)return;
                    if(data.error){feedback.textContent=data.error;return;}
                    await window.NMPSharedDownload.saveBlob(new Blob([data.script],{type:"text/plain"}),"itops-snmp.sh");
                    modal.close("saved");
                    notifications.show({key:"collector",kind:"success",message:"Script SNMP généré sans mot de passe."});
                }catch(e){feedback.textContent=e.message;}
                finally{submit.disabled=false;}
            };
        };
        host.querySelector("[name=add]").onclick=()=>edit();
    }

    const scheduleDate=stamp=>stamp?new Date(stamp*1000).toLocaleString("fr-FR"):"—";
    const durationLabel=seconds=>seconds%3600===0?seconds/3600+" h":
        (seconds/60).toLocaleString("fr-FR",{maximumFractionDigits:3})+" min";

    function supervisionPanel(host,state,items,refreshList){
        const rows=items.flatMap(item=>{
            const b=state.bindings.find(b=>b.code===item.code);
            if(!b)return [];
            return [{id:b.code,b,name:item.name||b.record_id,ip:b.approved_ip,profile:profileName(state,b.profile_id),
                origin:b.source==="custom"?"Module":scopeNames[originOf(b)],
                last:scheduleDate(item.started),next:scheduleDate(item.next_collection),
                status:item.disabled?"Désactivée":({success:"OK",partial:"Partiel",error:"Erreur"}[item.outcome]||"En attente"),
                disabled:item.disabled}];
        });
        renderResults(host,"Supervision",{name:"Équipement",ip:"Adresse IP",profile:"Profil",origin:"Origine",last:"Dernier relevé",next:"Prochaine collecte",status:"État"},rows,"",{
            rowActions:([r])=>r.disabled?[]:[{id:"details",icon:"telemetry",label:"Détails"},{id:"diagnostic",icon:"alert",label:"Diagnostic"},
                ...(!state.paused?[{id:"refresh",icon:"restore",label:"Actualiser"}]:[])],
            onTreeAction:async({actionId,rows:[r]})=>{
                const row={device_type:r.b.module,id:r.b.record_id,name:r.name,ip:r.ip};
                const module=r.b.source==="custom"?r.b.module:undefined;
                if(actionId==="refresh"){await refresh([row],module);await refreshList();return;}
                return details(row,module,{code:r.id,diagnostic:actionId==="diagnostic"});
            }
        },{description:state.paused?"Planification suspendue · Les tests ponctuels restent disponibles.":"Dernière collecte enregistrée par équipement.",
            inventoryActions:{actions:[{name:"refreshList",label:"Actualiser la liste"}]}});
        host.querySelector("[name=refreshList]").onclick=refreshList;
    }

    async function mount({root, requestJson,initial="profiles"}) {
        const {shell,formControls:ui} = window.NMPSharedUi;
        shell.replaceContent(root,'<section data-shared-surface="workspace" data-snmp-workspace>Chargement…</section>');
        const host = root.querySelector("[data-snmp-workspace]");
        let state;
        try {
            state = await requestJson("/collectors/status");
        } catch (error) {
            if (!host.isConnected) return;
            host.textContent = "Impossible de charger la configuration de collecte.";
            throw error;
        }
        if (!host.isConnected) return;
        const shared = window.NMPSharedUi;
        const titles = {
            profiles:"Profils de collecte", paused:"Paramètres du moteur de collecte",
            credentials:"Identifiants", bindings:"Affectations", runs:"Tableau de bord et journal",
            preview:"Tester sans enregistrer", refresh:"Actualiser maintenant", latest:"Dernières valeurs",
            history:"Historique", events:"Alertes et rétablissements"
        };
        const inventories = {
            profiles:{label:"Nom",protocol:"Protocole",parent:"Héritage",manufacturer:"Constructeur",device_type:"Type",count:"Métriques",usage:"Affectations",active:"Actives"},
            credentials:{label:"Nom de l’accès",count:"Affectations"},
            bindings:{module:"Module",approved_ip:"Adresse IP",profile_id:"Profil",status:"État"}
        };
        const settings = ["paused","credentials"];
        const monitoring = ["runs","latest","history","events","refresh","preview"];
        const filters = {usage:"",type:"",query:""};
        let version = 0;
        function show(op = "profiles",legacyCode="") {
            if (settings.includes(op) && !state.privileged) return;
            const profiles = op === "profiles";
            const pages = settings.includes(op) ? settings : monitoring.includes(op)||op==="supervision" ? monitoring : [];
            const tabs=[["profiles","Profils"],...(state.privileged?[["assignments","Affectations"]]:[]),["supervision","Supervision"]];
            const navigation=shared.inventory.createActionsMarkup({actions:tabs.map(([value,label])=>({
                name:"navigate",value,label,primary:value===op
            }))});
            const tools=pages.length?shared.inventory.createActionsMarkup({actions:pages.filter(key=>key!==op).map(key=>({
                name:"navigate",value:key,label:titles[key]
            }))}):"";
            shell.replaceContent(host,'<div class="snmp-switcher">'+navigation+'</div><div data-snmp-content></div>'+
                (tools?'<div class="shared-inventory-actions">'+tools+'</div>':""));
            const content = host.querySelector("[data-snmp-content]");
            host.querySelectorAll("[name=navigate]").forEach(button=>button.onclick=()=>show(button.value));
            host.querySelectorAll(".snmp-switcher [name=navigate]").forEach(button=>{
                button.setAttribute("aria-pressed",String(button.value===(pages===monitoring?"supervision":op==="bindings"?"assignments":settings.includes(op)?"profiles":op)));
            });
            const current = ++version;
            const valid = () => host.isConnected && current === version;
            const title = titles[op];
            const reload = async () => {
                if (!host.isConnected) return;
                const next = await requestJson("/collectors/status");
                if (!host.isConnected || next.revision < state.revision) return;
                state = next;
                if (valid()) show(op==="bindings"?"assignments":op);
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
            if(op==="assignments" || op==="supervision"){
                const assignments=op==="assignments";
                const path=assignments?"/collectors/catalog":"/collectors/supervision";
                content.textContent="Chargement…";
                requestJson(path,{errorPresentation:"inline"}).then(data=>{
                    if(!valid())return;
                    if(assignments)assignmentPanel({state,catalog:data,host:content,requestJson,valid,reload,openLegacy:code=>show("bindings",code)});
                    else supervisionPanel(content,state,data.items,reload);
                }).catch(error=>{if(valid())content.textContent=error.message;});
                return;
            }
            if (inventories[op]) {
                const rows = state[op].filter(item=>op!=="bindings"||item.code===legacyCode).map(item => {
                    if (op === "credentials") return {id:item,code:item,label:accessName(state,item),count:state.bindings.filter(b=>(b.credential_id||(b.os_name && osRule(state,b.module,b.os_name)?.credential_id)||state.defaults?.credential_id)===item).length};
                    if (profiles) {
                        const links = state.bindings.filter(b=>b.profile_id===item.code);
                        const base=state.inherited?.[item.code]||[];
                        const all=new Map([...base,...item.metrics].map(m=>[m.key,m]));
                        return {id:item.code,code:item.code,label:item.label,
                            protocol:item.protocol==="proxmox"?"API Proxmox":"SNMP",
                            parent:item.parent_code?profileName(state,item.parent_code)+(item.switch_family?" · "+state.switch_models[item.switch_family]:""):item.detect_switch?"Détection automatique":"—",manufacturer:item.manufacturer,device_type:item.device_type,count:[...all.values()].filter(m=>m.enabled!==false).length,
                            usage:links.length,active:links.filter(b=>b.enabled).length,
                            table:[...all.values()].some(m=>m.kind==="table")};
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
                    description:op==="credentials"?"Créez ou modifiez les identifiants dans la fiche du compte technique. Les anciens accès non rattachés restent modifiables ici.":profiles ? "Planification "+(state.paused?"suspendue":"active") : "",
                    inventoryActions:{
                        create:state.privileged && profiles ? {name:"add",label:profiles?"Créer un profil":"Ajouter"} : null,
                        actions:profiles ? [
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
                if (state.privileged && profiles) list.querySelector("[name=add]").onclick = ()=>edit();
                if(op==="bindings" && legacyCode) edit(legacyCode);
                if (profiles) {
                    if (state.privileged) list.querySelector("[name=settings]").onclick = ()=>show("paused");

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
        show(initial==="assignments" && state.privileged?"assignments":"profiles");
    }

    async function removeItem({op,code,state,requestJson,done,valid}) {
        const {dialogs,notifications} = window.NMPSharedUi;
        if (op==="profiles" && (state.bindings.some(b=>b.profile_id===code)||state.os_rules?.some(r=>r.profile_id===code))) {
            notifications.show({key:"collector",kind:"error",message:"Retirez les affectations de ce profil avant de le supprimer."});
            return;
        }
        if (!await dialogs.showConfirm({title:"Suppression",message:"Supprimer « "+displayName(state,op,code)+" » ?",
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
        function duration(key,label,seconds,inherit=false){
            const presets=[60,300,900,1800,3600,21600,43200,86400];
            const custom=!!seconds && !presets.includes(seconds);
            return field({key,label,value:custom?"custom":String(seconds||""),options:[
                ...(inherit?[{value:"",label:"Hériter"}]:[]),
                ...presets.map(v=>({value:String(v),label:durationLabel(v)})),
                {value:"custom",label:"Personnalisée"}]})+
                ui.createConditionalFieldsMarkup({name:key,value:"custom",active:custom,fields:[
                    field({key:key+"_minutes",label:"Durée personnalisée (minutes)",inputType:"number",required:true,
                        min:0.5,max:1440,step:"any",value:custom?Number((seconds/60).toFixed(6)):"",help:"De 0,5 à 1 440 minutes."})]});
        }
        const readDuration=(v,key)=>v[key]==="custom"?Math.round(Number(v[key+"_minutes"])*60):Number(v[key])||null;
        const timing = (data,global=false)=>[
            duration("interval_s",global?"Fréquence par défaut":"Fréquence",data.interval_s,!global),
            field({key:"history",label:"Historisation",value:data.history==null?"":String(data.history),
                options:[...global?[]:[{value:"",label:"Hériter"}],{value:"true",label:"Active"},{value:"false",label:"Inactive"}]})
        ];
        const transport = (data,global=false)=>[
            numeric(data,"port","Port UDP",1,65535,global),numeric(data,"timeout_s","Délai (secondes)",1,10,global),
            numeric(data,"retries","Tentatives supplémentaires",0,3,global)
        ];
        const readSettings = v=>({credential_id:v.credential_id||null,history:v.history===""?null:v.history==="true",
            interval_s:readDuration(v,"interval_s"),...Object.fromEntries(["port","timeout_s","retries"].map(k=>[k,v[k]?Number(v[k]):null]))});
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
                const api=data.protocol==="proxmox";
                const parent=state.profiles.find(p=>p.code===data.parent_code);
                const inherited=parent?[...(state.inherited?.[parent.code]||[]),...parent.metrics]:[];
                const base=new Map(inherited.map(m=>[m.key,m]));
                const model=parent?.detect_switch?[input("switch_family","Application automatique",data.switch_family||"",
                    [{value:"",label:"Affectation manuelle"},...Object.entries(state.switch_models).map(([value,label])=>({value,label}))])]:[];
                fields.insertAdjacentHTML("beforeend",group("Informations générales",[
                    input("protocol_display","Protocole",api?"API Proxmox VE · HTTPS 8006":"SNMP",null,{readOnly:true}),
                    ...(parent?[input("parent_display","Profil parent",parent.label,null,{readOnly:true})]:[]),...model,
                    input("label","Nom",data.label,null,required),input("manufacturer","Constructeur",data.manufacturer),
                    input("device_type","Type d’appareil",data.device_type),input("description","Description",data.description)
                ])+(parent?fold("Mesures héritées",group("Profil parent",[input("inherited","Informations héritées",Array.from(base.values(),m=>m.label).join(" · "),null,{readOnly:true})])):"")+'<div data-metrics></div>'+fold("Fréquence et historisation",
                    group("Réglages du profil",timing(data))));
                const container = fields.querySelector("[data-metrics]");
                for(const key of ["history","interval_s","interval_s_minutes"])form.elements.namedItem(key).addEventListener("change",draw);
                function draw(){
                    const extra=api?state.templates.find(t=>t.code==="proxmox_api")?.metrics.filter(t=>!metrics.some(m=>m.key===t.key)):[];
                    const current=Object.fromEntries(new FormData(form));
                    const interval=readDuration(current,"interval_s");
                    const archive=current.history===""?defaults.history:current.history==="true";
                    const rows=metrics.map((m,i)=>({id:String(i),label:m.label,unit:m.unit,
                        history:archive && ["inherit","performance"].includes(m.policy||"inherit")?"Oui":"Non",
                        enabled:m.enabled===false?"Non":"Oui",frequency:m.interval_s?durationLabel(m.interval_s):m.policy==="inventory"?"24 h":interval?durationLabel(interval):
                            ["monitoring","performance"].includes(m.policy)?"5 min":"Héritée · "+durationLabel(defaults.interval_s)}));
                    renderResults(container,parent?"Mesures spécifiques":"Informations à collecter",{enabled:"Collecter",label:"Information",unit:"Unité",frequency:"Fréquence",history:"Historisation"},rows,"",{
                        rowActions:([row])=>[
                            {id:"toggle",label:row.enabled==="Oui"?"Désactiver":"Activer",icon:row.enabled==="Oui"?"ban":"play"},
                            ...(api?[]:[{id:"edit",label:"Modifier",icon:"edit"},
                            {id:"delete",label:"Retirer",icon:"delete",danger:true}])],
                        onTreeAction:async ({actionId,rows:[row]})=>{
                            const i=Number(row.id);
                            if(actionId==="edit") return metricEditor(i);
                            if(actionId==="toggle") metrics[i].enabled=metrics[i].enabled===false;
                            if(actionId==="delete" && await window.NMPSharedUi.dialogs.showConfirm({
                                title:"Retirer la métrique",message:"Retirer "+row.label+" du profil ?",confirmLabel:"Retirer"})) metrics.splice(i,1);
                            if(container.isConnected) draw();
                        }
                    },{inventoryActions:{create:api?undefined:{id:"add-metric",label:"Ajouter une métrique"},
                        actions:extra?.length?[{name:"extendPve",label:"Ajouter les mesures Proxmox manquantes"}]:data.code==="synology_dsm" && state.templates.some(t=>t.code===data.code)?
                            [{name:"applyTiming",label:"Appliquer les fréquences Synology"}]:[]}});
                    const extend=container.querySelector("[name=extendPve]");
                    if(extend)extend.onclick=()=>{metrics.push(...structuredClone(extra));draw();};
                    const apply=container.querySelector("[name=applyTiming]");
                    if(apply)apply.onclick=async()=>{
                        const template=state.templates.find(t=>t.code===data.code);
                        if(!await window.NMPSharedUi.dialogs.showConfirm({title:"Fréquences Synology",
                            message:"Appliquer les usages et les intervalles recommandés aux OID reconnus et activer les courbes du profil ? Vérifiez le brouillon avant d’enregistrer.",
                            confirmLabel:"Appliquer"}))return;
                        for(const m of metrics){
                            const source=template.metrics.find(t=>t.key===m.key && t.oid===m.oid);
                            if(source) Object.assign(m,{policy:source.policy,interval_s:source.interval_s});
                        }
                        form.elements.history.value="true";
                        draw();
                    };
                    if(!api)container.querySelector("#add-metric").onclick=()=>metricEditor(metrics.length);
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
                        duration(n+"interval_s","Fréquence",m.interval_s,true),
                        ]);
                    const advanced = group("Conversion et seuils",[
                        input(n+"policy","Usage de la mesure",m.policy||"inherit",[
                            {value:"inherit",label:"Hériter du profil"},{value:"inventory",label:"Inventaire · quotidien"},
                            {value:"monitoring",label:"Supervision · état actuel"},{value:"performance",label:"Performance · courbes si activées"}]),
                        input(n+"category","Rubrique",m.category||"",null,{maxlength:48,placeholder:"Automatique"}),
                        input(n+"display_order","Ordre d’affichage",m.display_order||0,null,{inputType:"number",min:0,max:999}),
                        input(n+"highlight","Afficher dans le résumé",String(highlighted(m)),[{value:"false",label:"Non"},{value:"true",label:"Oui"}]),
                        input(n+"below","Alerte sous",m.threshold?.below,null,{inputType:"number",step:"any"}),
                        input(n+"recovery","Rétablissement à partir de",m.threshold?.recovery,null,{inputType:"number",step:"any"}),
                        input(n+"consecutive","Mesures consécutives",m.threshold?.consecutive ?? 2,null,{inputType:"number",min:1,max:100}),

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
                            policy:values[n+"policy"],category:values[n+"category"].trim(),display_order:Number(values[n+"display_order"]),highlight:values[n+"highlight"]==="true",
                            kind:values[n+"kind"],type:values[n+"type"],unit:values[n+"unit"],
                            interval_s:readDuration(values,n+"interval_s"),conversion};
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
                    if(v.switch_family && metrics.some(m=>base.has(m.key)))throw Error("Choisissez des clés distinctes des métriques héritées.");
                    return {protocol:data.protocol||"snmp",detect_switch:!!data.detect_switch,parent_code:data.parent_code||null,switch_family:v.switch_family||null,interval_s:readDuration(v,"interval_s"),history:v.history===""?null:v.history==="true",port:data.port,timeout_s:data.timeout_s,retries:data.retries,code:identifier,label:v.label,manufacturer:v.manufacturer,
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
                const schedule=state.schedule||{};
                const section=(title,fields,description="")=>ui.createFormSectionMarkup({title,columns:2,fields,description});
                const info=(key,label,value)=>field({key,label,readOnly:true,value});
                const toggle=(key,label,enabled)=>field({key,label,inputType:"checkbox",checked:enabled,uncheckedValue:null});
                const [frequency,history]=timing(defaults,true);
                const windowField=(key,label,fallback)=>field({key,label,inputType:"time",value:defaults[key]||fallback,required:true});
                const launch=ui.createActionButtonMarkup({name:"collectNow",type:"button",label:"Lancer une collecte maintenant"})+
                    '<div data-cycle-progress></div>';
                fields.innerHTML=section("Planification automatique",[
                    toggle("automatic","Activer la collecte automatique",!state.paused),frequency,
                    field({key:"window",label:"Plage horaire",value:defaults.window_start?"range":"all",
                        options:[{value:"all",label:"Toute la journée"},{value:"range",label:"Plage personnalisée"}]}),
                    ui.createConditionalFieldsMarkup({name:"window",value:"range",active:!!defaults.window_start,fields:[
                        windowField("window_start","Début","08:00"),windowField("window_end","Fin","18:00")]}),
                    info("count","Équipements concernés",String(schedule.targets??0)),
                    info("last_cycle","Dernier cycle",scheduleDate(schedule.last_cycle)),
                    info("next_cycle","Prochain contrôle",schedule.running?"En cours":scheduleDate(schedule.next_cycle)),
                    info("next_read","Prochaine collecte",scheduleDate(schedule.next_collection)),launch
                ],"Plage en heure du serveur ("+(schedule.timezone||"locale")+"). Les échéances sont affichées en heure locale du navigateur.")+
                section("Actualisation à la consultation",[
                    toggle("smart_refresh","Actualisation intelligente",defaults.smart_refresh??true),
                    duration("freshness_s","Seuil de fraîcheur",defaults.freshness_s??300)])+
                section("Historisation",[history,numeric(defaults,"retention_days","Conservation (jours)",1,365,true)])+
                fold("Paramètres avancés",section("Connexion et charge",[
                    access(defaults,true),...transport(defaults,true),
                    numeric({concurrency:defaults.concurrency??8},"concurrency","Interrogations simultanées",1,32,true)]));
                const run=form.elements.collectNow;
                let launching=false,refreshing=false;
                const syncCycle=async()=>{
                    if(refreshing || !form.isConnected || document.hidden)return;
                    refreshing=true;
                    try{
                        const latest=await requestJson("/collectors/schedule",{showGlobalLoading:false,errorPresentation:"inline"});
                        if(!form.isConnected || !latest.schedule)return;
                        if(latest.revision!==state.revision){
                            run.disabled=true;
                            error.textContent="Configuration modifiée. Rouvrez les paramètres avant d’enregistrer.";
                            return;
                        }
                        Object.assign(schedule,latest.schedule);
                        form.elements.last_cycle.value=scheduleDate(schedule.last_cycle);
                        form.elements.next_cycle.value=schedule.running?"En cours":scheduleDate(schedule.next_cycle);
                        form.elements.next_read.value=scheduleDate(schedule.next_collection);
                        form.elements.namedItem("count").value=String(schedule.targets);
                        run.disabled=launching || !!latest.paused || !schedule.targets || !!schedule.running;
                    }catch{
                        if(form.isConnected)form.elements.next_cycle.value="Indisponible";
                    }finally{refreshing=false;}
                };
                run.disabled=!!state.paused || !schedule.targets || !!schedule.running;
                const timer=setInterval(syncCycle,15000);
                window.NMPSharedUi.shell.registerViewDisposer(form,()=>clearInterval(timer));
                syncCycle();
                run.onclick=async()=>{
                    if(!await window.NMPSharedUi.dialogs.showConfirm({title:"Lancer une collecte maintenant",
                        message:"Interroger les "+schedule.targets+" équipements avec les réglages enregistrés, même hors plage horaire ? Les mesures et correspondances seront appliquées.",
                        confirmLabel:"Lancer"}) || !form.isConnected)return;
                    const key="snmp-cycle",notifications=window.NMPSharedUi.notifications;
                    launching=true;run.disabled=true;
                    const progress=form.querySelector("[data-cycle-progress]");
                    window.NMPSharedUi.progress.render(progress,{label:"Collecte en cours…"});
                    try{
                        const result=await requestJson("/collectors/cycle",{method:"POST",body:JSON.stringify({revision:state.revision}),showGlobalLoading:false,errorPresentation:"inline"});
                        notifications.show({key,kind:result.error?"error":"success",message:result.ok+" réussies, "+result.error+" en erreur ou partielles, "+result.skipped+" ignorées."});
                    }catch(e){notifications.show({key,kind:"error",message:e.message});}
                    finally{
                        window.NMPSharedUi.shell.replaceContent(progress,"");
                        launching=false;run.disabled=false;await syncCycle();
                    }
                };
                return;
            }
            const editing = ["profiles","bindings","credentials"].includes(op);
            const items = state[editing ? op : "bindings"];
            const options = editing && !context ? [] : items.map(item => ({value:item.code,label:bindingName(state,item)}));
            const template = op==="profiles" && !items.some(row=>row.code===code);
            if (template && imported) options.push({value:"",label:"Profil importé"});
            if (template) options.push(...state.templates.map(t => ({
                value:"template:"+t.code, label:t.protocol==="proxmox"?t.label+" · API REST":t.label
            })));
            if(template)options.push(...state.profiles.filter(p=>!p.switch_family && p.protocol==="snmp")
                .map(p=>({value:"inherit:"+p.code,label:"Hériter de "+p.label})));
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
                const parent=template && state.profiles.find(p=>"inherit:"+p.code===code);
                const value = parent ? {parent_code:parent.code,protocol:"snmp",label:"",metrics:[],device_type:parent.device_type} : items.find(row => row.code === code)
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
                        if(data.window==="range" && data.window_start===data.window_end)throw Error("Le début et la fin doivent être différents.");
                        body.value={paused:!form.elements.automatic.checked,defaults:{...readSettings(data),
                            window_start:data.window_start||null,window_end:data.window_end||null,concurrency:Number(data.concurrency),
                            smart_refresh:form.elements.smart_refresh.checked,freshness_s:readDuration(data,"freshness_s"),retention_days:Number(data.retention_days)}};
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
                            error.textContent="Authentification refusée. Vérifiez les identifiants du compte et ses droits.";
                            window.NMPSharedUi.shell.replaceContent(output,"");
                            return false;
                        }
                        renderResults(output,"Mesures",{date:"Date",field:"Champ",instance:"Instance",
                            value:"Valeur",unit:"Unité",quality:"Qualité"},lines,op === "history" ? historySummary(result,Object.fromEntries(metrics.map(m=>[m.key,m]))) : "");
                    }
                    notifications.show({key:"collector",kind:"success",message:"Opération de collecte terminée."});
                } catch (e) {
                    error.textContent = e instanceof SyntaxError ? "Définition JSON invalide." : e.message;
                }
            });
        };
        if (op === "runs") form.requestSubmit();
    }
    const qualityName = quality=>({ok:"Disponible",auth_error:"Authentification refusée",timeout:"Délai dépassé",
        tls_changed:"Certificat différent de celui approuvé. Connexion bloquée.",
        tls_untrusted:"Autorité du certificat HTTPS non reconnue. Vérifiez la chaîne de confiance sur le serveur ITops.",
        tls_identity:"Le certificat HTTPS ne couvre pas l’adresse IP de cet équipement.",
        tls_expired:"Certificat HTTPS expiré ou pas encore valide.",
        tls_invalid:"Certificat HTTPS invalide. Vérifiez le certificat de l’équipement.",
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
        if(row.unit==="epoch")return new Date(row.value*1000).toLocaleString("fr-FR");
        if(row.unit==="s" && ["uptime","guest_uptime"].includes(row.metric)){
            const s=Number(row.value);
            return s<60?s+" s":[Math.floor(s/86400)+" j",Math.floor(s/3600)%24+" h",Math.floor(s/60)%60+" min"].join(" ");
        }
        const oid=metric?.oid||"";
        if(/^1\.3\.6\.1\.4\.1\.6574\.1\.(1|3|4\.1)\.0$/.test(oid) && [1,2].includes(row.value))
            return row.value===1?"Normal":"Défaillance";
        if(/^1\.3\.6\.1\.4\.1\.6574\.(2\.1\.1\.5|3\.1\.1\.3)$/.test(oid) && row.value===1) return "Normal";
        if(/^1\.3\.6\.1\.4\.1\.6574\.3\.1\.1\.[45]$/.test(oid) && !row.unit && Number.isFinite(Number(row.value)))
            return capacity(Number(row.value));
        if(row.unit==="Kio" && Number.isFinite(row.value) && row.value>=1024){
            const gib=row.value>=1048576;
            return (row.value/(gib?1048576:1024)).toLocaleString("fr-FR",{maximumFractionDigits:2})+(gib?" Gio":" Mio");
        }
        if(row.unit==="%" && Number.isFinite(row.value))return row.value.toLocaleString("fr-FR",{maximumFractionDigits:2})+" %";
        return String(row.value)+(row.unit?" "+row.unit:"");
    }
    function detailData(group) {
        const tabs=new Map([["Général",[]]]),summary=[],issues=[];
        const rows=group.values.filter(r=>!r.skipped).sort((a,b)=>(group.metrics[a.metric]?.display_order||0)-(group.metrics[b.metric]?.display_order||0));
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
        if(group.protocol==="proxmox" && tabs.size>1 && !tabs.get("Général").length)tabs.delete("Général");
        return {summary,tabs,issues};
    }
    // Group table columns by SNMP index, independently of the labels and order in the profile.
    function deviceDashboard(group,data){
        const esc=window.NMPSharedApi.escapeHtml, icon=window.NMPSharedIcons.markup;
        const items=[...data.summary,...Array.from(data.tabs.values()).flat()];
        const byKey=new Map(items.filter(i=>!i.row.instance).map(i=>[i.row.metric,i]));
        const series=(branch,keys)=>{
            const rows=new Map();
            for(const item of items){
                const oid=group.metrics[item.row.metric]?.oid||"";
                const prefix="1.3.6.1.4.1.6574."+branch+".1.1.";
                const col=oid.startsWith(prefix)?keys[oid.slice(prefix.length)]:null;
                if(!col || item.row.instance==null || item.row.instance==="")continue;
                const id=String(item.row.instance);
                if(!rows.has(id))rows.set(id,{id});
                rows.get(id)[col]=item;
            }
            return Array.from(rows.values()).sort((a,b)=>a.id.localeCompare(b.id,"fr",{numeric:true}));
        };
        const disks=series(2,{2:"name",3:"model",5:"state",6:"temperature"});
        const volumes=series(3,{2:"name",3:"state",4:"free",5:"total"});
        const indicator=item=>item?'<span class="snmp-indicator" data-state="'+(item.warning?"warn":item.value==="Normal"?"ok":"info")+'">'+
            esc(item.value)+(item.warning && item.warning!==item.value?" · "+esc(item.warning):"")+'</span>':"";
        const title=(image,text)=>'<h3>'+icon(image)+esc(text)+'</h3>';
        const ring=(ratio,image)=>'<div class="snmp-ring" aria-hidden="true"><svg viewBox="0 0 80 80"><circle cx="40" cy="40" r="34"/>'+
            '<circle cx="40" cy="40" r="34" pathLength="100" stroke-dasharray="'+ratio+' 100"/></svg>'+icon(image)+'</div>';
        const kpis=[];
        const sections=Array.from(data.tabs.keys());
        function tile(label,value,description,visual,tone,section,related){
            const destination=data.tabs.has(section)?section:sections.find(name=>name!=="Général" &&
                data.tabs.get(name).some(item=>related.includes(item.row.metric)));
            const link=destination?window.NMPSharedUi.createActionButtonMarkup({
                name:"section",value:String(sections.indexOf(destination)),type:"button",className:"snmp-kpi-link",
                title:"Ouvrir "+destination,ariaLabel:label+" · "+value+" · Ouvrir "+destination
            }):"";
            return '<article class="snmp-kpi" data-tone="'+tone+'"><div><span>'+esc(label)+'</span><strong>'+
                esc(value)+'</strong><small>'+esc(description)+'</small></div>'+visual+link+'</article>';
        }
        const featured=new Set();
        if(group.protocol==="proxmox"){
            const first=key=>items.find(i=>i.row.metric===key);
            for(const [key,label,image,tone,hint] of [
                ["cpu","Processeur","telemetry","blue","processor"],["memory","Mémoire","server","violet","total_ram"],
                ["storage","Partition racine","server","gold","version"],["uptime","En fonctionnement","telemetry","blue","kernel"]
            ]){
                const item=first(key);
                if(item)kpis.push(tile(label,item.value,first(hint)?.value||item.row.instance,
                    key==="uptime"?icon(image):ring(Number(item.row.value),image),tone,"Nœuds",[key]));
            }
            const guests=items.filter(i=>i.row.metric==="guest_status");
            if(guests.length)kpis.push(tile("VM et LXC",guests.filter(i=>i.row.value==="running").length+" / "+guests.length,
                "En fonctionnement",icon("server"),"blue","VM et LXC",["guest_status"]));
        }
        for(const [key,label,image,tone,section,related] of [
            ["cpu","Processeur","telemetry","blue","Processeurs",["cores"]],
            ["memory","Mémoire RAM","server","violet","Mémoire",["ram_total","ram_cached","ram_buffers"]],
            ["temperature","Température","telemetry","gold","Disques",["disk_temp"]]
        ]){
            const item=byKey.get(key);
            if(!item || (key==="temperature"?!["°C","°F"].includes(item.row.unit):item.row.unit!=="%"))continue;
            const n=Number(item.row.value);
            const percent=item.row.unit==="%" && Number.isFinite(n) && n>=0 && n<=100;
            const temps=disks.map(d=>d.temperature).filter(i=>i && i.row.unit==="°C" && !i.warning && Number.isFinite(Number(i.row.value)));
            const hint=key==="temperature" && item.row.unit==="°C" && temps.length?"Disque le plus chaud · "+Math.max(...temps.map(i=>Number(i.row.value)))+" °C":
                key==="memory" && byKey.has("ram_total")?"Total · "+byKey.get("ram_total").value:item.label;
            const thermometer='<svg class="snmp-thermo" aria-hidden="true" viewBox="0 0 48 64"><path d="M17 37V12a7 7 0 0 1 14 0v25a13 13 0 1 1-14 0Z M38 12h6 M38 21h4 M38 30h6"/><path d="M24 24v24"/><circle cx="24" cy="48" r="5"/></svg>';
            kpis.push(tile(label,item.value,item.warning||hint,percent?ring(n,image):key==="temperature"?thermometer:icon(image),item.warning?"warn":tone,section,related));
            featured.add(item);
        }
        const pools=[];
        for(const v of volumes){
            const free=Number(v.free?.row.value),total=Number(v.total?.row.value);
            const valid=!v.free?.warning && !v.total?.warning && !v.free?.row.unit && !v.total?.row.unit && Number.isFinite(total) && total>0 && free>=0 && free<=total;
            const name=v.name?.value||"RAID "+v.id;
            const used=valid?Math.round(100*(1-free/total)):0;
            if(valid && kpis.length<4)kpis.push(tile(name,used+" %",capacity(free)+" libres",ring(used,"database"),"green","Stockage",[v.total.row.metric]));
            pools.push('<div class="snmp-pool"><div><b>'+esc(name)+'</b>'+indicator(v.state)+'</div>'+
                (valid?'<div><span>'+esc(capacity(total-free)+" utilisés sur "+capacity(total))+'</span><b>'+used+' %</b></div>'+
                '<progress data-usage max="100" aria-label="'+esc(name)+'" value="'+used+'"></progress><small>'+esc(capacity(free))+' libres</small>':
                '<small>'+esc(v.free?.warning||v.total?.warning||"Capacité indisponible")+'</small>')+'</div>');
        }
        const drives=disks.map(d=>'<article class="snmp-drive"><div class="snmp-bay" aria-hidden="true">'+icon("server")+'</div><div><b>'+
            esc(d.name?.value||"Disque "+d.id)+'</b><small>'+esc(d.model?.value||"Index "+d.id)+'</small></div><div>'+
            (d.temperature?'<b>'+esc(d.temperature.value)+'</b>':"")+indicator(d.state)+(d.temperature?.warning?'<small>'+esc(d.temperature.warning)+'</small>':"")+'</div></article>').join("");
        const cores=items.filter(i=>group.metrics[i.row.metric]?.oid==="1.3.6.1.2.1.25.3.3.1.2" &&
            !i.warning && Number.isFinite(i.row.value) && i.row.value>=0 && i.row.value<=100);
        const load=cores.map(i=>'<div class="snmp-core"><span>CPU '+esc(String(i.row.instance))+'</span>'+
            '<progress max="100" aria-label="'+esc("CPU "+i.row.instance)+'" value="'+i.row.value+'"></progress><b>'+i.row.value+' %</b></div>').join("");
        // The DSM memory percentage excludes cache and buffers. Show the remaining
        // physical memory as an estimate because this percentage is rounded.
        const parts=["memory","ram_total","ram_cached","ram_buffers"].map(k=>byKey.get(k));
        let ram="";
        if(parts.every(i=>i && !i.warning && Number.isFinite(i.row.value) && i.row.value>=0) &&
            parts[0].row.unit==="%" && parts.slice(1).every(i=>i.row.unit==="Kio") &&
            group.metrics.memory?.oid==="1.3.6.1.4.1.2021.4.6.0"){
            const [percent,total,cache,buffers]=parts.map(i=>i.row.value);
            const used=total*percent/100,free=total-used-cache-buffers;
            if(total>0 && free>=0){
                let x=0;
                const amounts=[["Utilisée",used],["Cache",cache],["Tampons",buffers],["Libre ≈",free]];
                const segments=amounts.map(([,v])=>{
                    const start=x,width=v/total*100;
                    x+=width;
                    return '<rect x="'+start+'" y="0" height="10" width="'+width+'"/>';
                }).join("");
                ram='<svg class="snmp-memory" role="img" aria-label="Répartition de la mémoire physique" viewBox="0 0 100 10" preserveAspectRatio="none">'+segments+'</svg>'+
                    '<div class="snmp-legend">'+amounts.map(([name,v])=>'<span>'+name+' <b>'+esc((v/1024).toLocaleString("fr-FR",{maximumFractionDigits:1}))+' Mio</b></span>').join("")+'</div>';
            }
        }
        const hardware=data.summary.filter(i=>!featured.has(i));
        const health=hardware.map(i=>'<div class="snmp-health"><span>'+esc(i.label)+'</span>'+indicator(i)+'</div>').join("");
        const panel=(name,image,body)=>body?'<section class="snmp-block">'+title(image,name)+body+'</section>':"";
        const diskPanel=panel("Disques physiques · "+disks.length,"server",drives);
        const poolPanel=panel("Occupation du stockage","database",pools.join(""));
        const identity=["model","dsm","serial"].map(k=>byKey.get(k)).filter(i=>i && !data.summary.includes(i));
        const identityBar=identity.length?'<div class="snmp-identity">'+icon("server")+identity.map(i=>'<span>'+esc(i.label)+'<b>'+esc(i.value)+(i.warning?" · "+esc(i.warning):"")+'</b></span>').join("")+'</div>':"";
        const processorPanel=panel("Charge par processeur","telemetry",load?'<div class="snmp-cores">'+load+'</div>':"");
        const memoryPanel=panel("Mémoire physique","server",ram);
        const resources=processorPanel||memoryPanel?'<div class="snmp-overview">'+processorPanel+memoryPanel+'</div>':"";
        return {top:identityBar+(kpis.length?'<div class="snmp-kpis">'+kpis.join("")+'</div>':""),
            overview:'<div class="snmp-overview">'+panel("État du matériel","shield",health)+poolPanel+diskPanel+'</div>'+resources,
            diskPanel,poolPanel,featured,identity};
    }

    async function details(row,module,options={}) {
        const {shell,formControls:ui,notifications}=window.NMPSharedUi;
        const escape=window.NMPSharedApi.escapeHtml;
        const params={source:module?"custom":"device",module:module||row.device_type,record_id:String(row.id)};
        const subject=state.sessionSubject;
        const explorer=Symbol("oids");
        let groups,index=0,selected="Général",tree,expanded=false;
        const modal=shell.createChildModal({expandInContent:true,onClose:()=>tree?.destroy?.(),title:"Détails de collecte · "+(row.name||row.label||row.ip||row.id),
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
        const read=(op,code,smart=false)=>requestJson("/collectors/"+op,{
            method:"POST",body:JSON.stringify(smart?{code,smart}:{code}),showGlobalLoading:false,errorPresentation:"inline"
        });
        async function reload(code,group,smart=false){
            if(group.loading || !current() || !permitted()) return;
            group.loading=true;
            group.chartRequest=null;
            group.error="";
            draw();
            if(!smart) notifications.show({key,kind:"loading",message:"Lecture en cours…"});
            try{
                const values=await read("preview",code,smart);
                if(smart && !values.length)return;
                const received=values.some(r=>r.quality==="ok");
                if(received || !group.values.length){
                    const rowKey=item=>JSON.stringify([item.metric,item.instance ?? ""]);
                    const previous=new Map(group.values.map(item=>[rowKey(item),item]));
                    const updated=new Set(values.map(item=>item.metric));
                    const unchanged=smart?group.values.filter(item=>!updated.has(item.metric)):[];
                    const failed=new Set(values.filter(v=>v.quality!=="ok").map(v=>v.metric));
                    const receivedKeys=new Set(values.map(rowKey));
                    for(const last of group.values){
                        if(failed.has(last.metric) && !receivedKeys.has(rowKey(last)))
                            unchanged.push({...last,quality:"unavailable",stale:true});
                    }
                    group.values=unchanged.concat(values.map(item=>{
                        const last=previous.get(rowKey(item));
                        if(!last) return item;
                        const result={...item,alert:last.alert};
                        if(item.quality!=="ok" && last.value!=null){
                            Object.assign(result,{value:last.value,unit:last.unit,last_success:last.last_success,stale:true});
                        }
                        return result;
                    }));
                    group.previewAt=values.reduce((stamp,v)=>Math.max(stamp,v.attempt||0),0)||Date.now()/1000;
                }
                if(!received){
                    group.error="Aucune valeur reçue. "+(values.length?qualityName(values[0].quality):"");
                }
            }catch(e){group.error=e.message||"Lecture impossible.";}
            finally{
                group.loading=false;
                if(!smart) notifications.show({key,kind:group.error?"error":"success",message:group.error||"Lecture terminée."});
                if(current() && groups[index][1]===group) draw();
            }
        }
        async function charts(code,group,node){
            if(!group.chartRequest){
                group.chartRequest=read("history",code).then(samples=>{
                    return historySummary(samples,group.metrics)||'<div class="snmp-history-note">'+window.NMPSharedIcons.markup("telemetry")+
                        '<span>Les courbes apparaîtront après deux relevés numériques historisés pour une même mesure.'+
                        (group.paused?" La planification est suspendue.":"")+'</span></div>';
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
            if(permitted() && group.refresh_due!==false && !group.attempted){
                group.attempted=true;
                return reload(code,group,true);
            }
            draw();
        }
        function draw(){
            tree?.destroy?.();
            tree=null;
            const [code,group]=groups[index];
            const data=detailData(group);
            const {tabs,summary,issues}=data;
            const dashboard=expanded?deviceDashboard(group,data):null;
            const names=[...tabs.keys(),...(group.protocol==="proxmox"?[]:[explorer]),null];
            let highlights=summary;
            if(!expanded && group.protocol==="proxmox"){
                const items=[...tabs.values()].flat();
                const main=items.filter(({row})=>["cpu","memory","storage","uptime","version","total_ram"].includes(row.metric));
                highlights=(main.length?main:items).slice(0,8).map(item=>({...item,label:[item.row.instance,item.label].filter(Boolean).join(" · ")}));
            }else if(!expanded && !summary.length){
                highlights=[...tabs.values()].flat().filter(item=>!item.row.instance).slice(0,4);
            }
            const count=group.values.filter(r=>!r.skipped && r.quality==="ok").length;
            const status=group.loading?"Actualisation en cours…":group.error?
                group.error+(count?" Dernières valeurs conservées.":""):!permitted()?"Consultation des mesures enregistrées.":"";

            if(!names.includes(selected)) selected=names[0];
            const date=group.previewAt||group.values.reduce((t,v)=>Math.max(t,v.attempt||v.last_success||0),0);
            const info=[row.ip,group.label,group.paused?"Planification suspendue":"",
                group.values.find(r=>r.model && r.quality==="ok")?.model,date?new Date(date*1000).toLocaleString("fr-FR"):"",
                group.values.length?count+" valeurs reçues":"Aucune mesure enregistrée",
                group.previewAt?"Lecture sans enregistrement":""].filter(Boolean).join(" · ");
            const controls=ui.createModalActionsMarkup({buttons:[...(expanded?[]:[{name:"dismiss",label:"Fermer",type:"button"}]),
                ...(permitted()?[{name:"reload",label:"Actualiser",type:"button"}]:[]),
                {name:"expand",label:expanded?"Retour au résumé":"Voir la fiche complète",type:"button",className:"primary-btn"}]});
            const selectors=(items,field)=>'<div class="snmp-switcher">'+items.map((name,i)=>button(field,name,i)).join("")+'</div>';
            shell.replaceContent(host,(groups.length>1?selectors(groups.map(([,g])=>g.label),"profile"):"")+
                '<div class="snmp-reading"><span class="muted">'+escape(info)+'</span>'+(expanded?controls:"")+'</div>'+
                (status?'<div role="status">'+escape(status)+'</div>':"")+
                (expanded?dashboard.top:cards(highlights))+
                (expanded?selectors(names.map(n=>n===explorer?"Explorateur OID":n==="Général"?"Vue d’ensemble":n??"Diagnostic ("+issues.length+")"),"section")+
                    '<div data-results></div>'+(permitted()?'<div data-charts>Chargement des courbes…</div>':""):
                    (issues.length?'<div>'+escape(issues.length+(issues.length===1?" anomalie · ":" anomalies · ")+issues.slice(0,3).map(i=>i.label+" — "+i.warning).join(" · "))+'</div>':""))+
                (expanded?"":controls));
            const output=host.querySelector("[data-results]");
            if(expanded && permitted()){
                const node=host.querySelector("[data-charts]");
                if(selected===names[0])charts(code,group,node);
                else node.remove();
            }
            if(expanded && selected===null){
                tree=renderResults(output,"Diagnostic",{label:"Information",instance:"Instance",warning:"État",value:"Valeur"},issues);
            }else if(expanded && selected===explorer){
                const readings=new Map();
                for(const r of group.values){
                    if(!readings.has(r.metric))readings.set(r.metric,[]);
                    readings.get(r.metric).push(r);
                }
                const values=Object.entries(group.metrics).flatMap(([key,metric])=>{
                    const matches=readings.get(key)||[];
                    if(matches.some(r=>r.skipped))return [];
                    return (matches.length?matches:[{}]).map((r,i)=>({
                        id:key+"-"+i,label:metric.label||key,oid:metric.oid?metric.oid+(r.instance!=null && r.instance!==""?"."+r.instance:""):"—",
                        kind:metric.kind==="table"?"Table":"Scalaire",value:displayValue(r,metric),
                        quality:r.stale?"Périmé":qualityName(r.quality)||"Non relevé"}));
                });
                tree=renderResults(output,"Explorateur OID",{label:"Information",oid:"OID",kind:"Nature",value:"Valeur",quality:"État"},values,"",{
                    rowActions:([r])=>r.oid==="—"?[]:[{id:"copy",icon:"copy",label:"Copier l’OID"}],
                    onTreeAction:({rows:[r]})=>copyCollectorValue(
                        r.oid,key,"OID copié.","Copie indisponible. Sélectionnez l’OID dans le tableau."
                    )
                },{searchThreshold:0});
            }else if(expanded){
                const items=tabs.get(selected),instances=new Map(),columns={instance:"Instance"};
                const fields=[];
                for(const item of items){
                    if(dashboard.identity.includes(item)||dashboard.featured.has(item))continue;
                    const {row,label,value,warning}=item;
                    if(group.metrics[row.metric]?.kind!=="table"){fields.push(item);continue;}
                    const id=String(row.instance||"—"),col="m_"+row.metric;
                    columns[col]=label;
                    if(!instances.has(id)) instances.set(id,{id,instance:id});
                    instances.get(id)[col]=value+(warning?" · "+warning:"");
                }
                const values=Array.from(instances.values()).sort((a,b)=>a.id.localeCompare(b.id,"fr",{numeric:true}));
                const intro=(selected==="Général"?dashboard.overview:selected==="Disques"?dashboard.diskPanel:
                    selected==="Stockage"?dashboard.poolPanel:"")+cards(fields);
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
                        const tab=host.querySelector('.snmp-switcher [name=section][aria-pressed=true]');
                        tab?.focus({preventScroll:true});
                        if(node.classList.contains("snmp-kpi-link"))tab?.scrollIntoView({block:"nearest"});
                    }
                };
            });
            if(!expanded)host.querySelector("[name=dismiss]").onclick=()=>modal.close();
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
            index=Math.max(0,groups.findIndex(([key])=>key===options.code));
            if(options.diagnostic){expanded=true;selected=null;modal.setExpanded(true);}
            if(groups.length) await openProfile();
            else host.textContent=!module && osRule(inheritance,row.device_type,row.device_subtype||row.type)
                ?"Vérifiez la cible, le profil et le compte dans Synchronisation → Collecte → Affectations."
                :"Aucune affectation de collecte accessible pour cette fiche.";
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
        const description=[group.paused?"Collecte suspendue":"",authFailed?"Authentification refusée. Vérifiez le protocole et les identifiants.":group.values.length?"":"Aucune mesure"].filter(Boolean).join(" · ");
        const summary=ui.createFormSectionMarkup({title:"Collecte · "+group.label,description,columns:3,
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
                                title:"Proposition de collecte",message:action.body.accept ?
                                    "Enregistrer cette valeur dans la fiche ?" : "Refuser cette valeur ?"
                            })) return;
                            await requestJson("/collectors/"+action.op,{method:"POST",body:JSON.stringify(action.body)});
                            if (current()) await this.load(generation,false);
                            window.NMPSharedUi.notifications.show({key:"snmp-record",kind:"success",message:"Opération de collecte terminée."});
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
                                modal = window.NMPSharedUi.shell.createChildModal({title:"Affectation de collecte",bodyMarkup});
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
                        !group.paused && group.refresh_due!==false && (!group.values.length || group.values.some(v=>v.stale)));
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
            return [{id:"snmp:configure",label:"Configurer la collecte",icon:"telemetry",
                title:"Ouvrir Synchronisation → Collecte → Affectations",
                className:"inventory-action-btn is-muted"}];
        }
        return [{id:"snmp:details",label:"Détails de collecte",title:"Détails de collecte",icon:"telemetry"}];
    }
    function actions(rows,module) {
        if(paused || !permitted() || owner!==state.sessionSubject || !rows.some(row=>assigned(row,module))) return [];
        return [{id:"snmp:refresh",label:"Actualiser la collecte",title:"Actualiser la collecte",icon:"settings"}];
    }
    async function refresh(rows,module) {
        const targets = rows.map(row=>({source:module ? "custom" : "device",
            module:module || row.device_type,record_id:String(row.id)}));
        const key = "snmp-batch";
        const report = (message,kind) => window.NMPSharedUi.notifications.show({message,kind,key});
        if (targets.length>100) return report("Sélectionnez au maximum 100 fiches.","error");
        report("Actualisation en cours…","loading");
        try {
            const result = await requestJson("/collectors/batch",{method:"POST",
                body:JSON.stringify({targets}),errorPresentation:"inline"});
            if (!result.length) return report("Aucune affectation de collecte active pour cette sélection.","info");
            const ok = result.filter(r=>r.quality==="ok").length;
            report(ok+" collecte(s) réussie(s) sur "+result.length,ok === result.length ? "success" : "error");
        } catch(e) { report(e.message,"error"); }
    }
    window.NMPCollectors = {configurationActions,configureDevice,deviceDeployment,deviceMode,mount,enrichAccounts,secretActions,markup,attach,actions,detailActions,details,refresh,loadTargets};
})();
