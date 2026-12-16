/* Aggregate report with on-demand record details. */
(function () {
    function recordReminder(context, recordId) {
        const reminder=context?.maintenanceReminder;
        if(!reminder || reminder.id!==String(recordId) || reminder.module!==context.service?.code)return null;
        return reminder;
    }

    function reminderMarkup(reminder, visibleLabel="") {
        if(!reminder)return "";
        const ui=window.NMPSharedUi;
        const fields=[ui.formControls.createFeedbackMarkup({
            message:reminder.title+"\n"+reminder.advice, data:{"maintenance-reminder":true}
        })];
        if(visibleLabel)fields.push(ui.createActionButtonMarkup({
            action:"service:record:focus-maintenance-field",type:"button",className:"toolbar-btn",
            label:"Aller au champ « "+visibleLabel+" »"
        }));
        return ui.formControls.createFormSectionMarkup({
            title:"Audit de maintenance · "+reminder.level,compact:true,columns:1,fields
        });
    }

    function openBackup({download, plan, description="", onSaved, onCancel}) {
        const ui = window.NMPSharedUi;
        const controls = ui.formControls;
        const escape = window.NMPSharedApi.escapeHtml;
        const field = controls.createFieldMarkup;
        const actions = label => ui.createModalActionsMarkup({buttons:[
            {preset:"cancel"}, {preset:"save",label}
        ]});
        const password = (key,label) => field({key,label,inputType:"password",required:true,
            minlength:12,maxlength:1024,autocomplete:"new-password"});
        const deleting=plan?.action.kind==="delete_record";
        const modal = ui.shell.createChildModal({
            onClose:reason=>{if(!["saved","parent-closed"].includes(reason))onCancel?.();},
            title: plan ? "Sauvegarde obligatoire avant traitement" : "Sauvegarde complète",
            presentation:"dialog",width:"min(560px, 96vw)",
            bodyMarkup:`<form class="modal-form">
                ${description ? `<strong>${escape(description)}</strong>` : ""}
                <p>Le fichier chiffré contient la base complète, le coffre et sa clé. Conservez le mot de passe séparément. Il est indispensable à la restauration.</p>
                ${plan ? "<p>Après téléchargement, sélectionnez le fichier enregistré pour autoriser ce seul traitement pendant 15 minutes.</p>" : ""}
                ${password("password","Mot de passe de sauvegarde (12 caractères minimum)")}
                ${password("repeat","Confirmer le mot de passe")}
                ${controls.createFeedbackMarkup({data:{feedback:true}})}
                ${actions("Télécharger la sauvegarde")}
            </form>`
        });
        const form=modal.body.querySelector("form");
        controls.createController({form,loadingMessage:"Création de la sauvegarde…",onSubmit:async()=>{
            const secret=form.elements.password.value;
            if(secret!==form.elements.repeat.value)throw Error("Les mots de passe ne correspondent pas.");
            if(plan && !window.crypto?.subtle)throw Error("Ouvrez ITops en HTTPS pour vérifier le fichier de sauvegarde.");
            const file=await download({password:secret,plan});
            form.reset();
            if(!form.isConnected)return;
            if(!plan){
                modal.close("saved");
                ui.notifications.show({kind:"success",message:"Téléchargement de la sauvegarde lancé."});
                return;
            }
            ui.shell.replaceContent(modal.body,`<form class="modal-form">
                <strong>${escape(description)}</strong>
                <p>Sélectionnez la sauvegarde ${escape(file.filename)} enregistrée sur votre poste. Seule son empreinte sera transmise.</p>
                ${field({key:"archive",label:"Sauvegarde complète",inputType:"file",accept:".itops-backup",required:true})}
                ${field({key:"confirm",label:"Je confirme avoir conservé le fichier et son mot de passe et souhaite appliquer ce traitement.",inputType:"checkbox",required:true,uncheckedValue:null})}
                ${controls.createFeedbackMarkup({data:{feedback:true}})}
                ${actions(deleting ? "Vérifier et supprimer la fiche" : "Vérifier et appliquer")}
            </form>`);
            const verify=modal.body.querySelector("form");
            controls.createController({form:verify,loadingMessage:"Vérification et traitement…",onSubmit:async()=>{
                const archive=verify.elements.archive.files[0];
                if(!archive || archive.size!==file.size)throw Error("Sélectionnez le fichier qui vient d’être téléchargé.");
                const bytes=await window.crypto.subtle.digest("SHA-256",await archive.arrayBuffer());
                const digest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");
                if(!verify.isConnected)return;
                await onSaved(digest);
                modal.close("saved");
            }});
            modal.focusFirst();
        }});
    }

    function mount({root, requestJson, formatSize, backup, canEdit, canDelete, onDeleted, openRecord}) {
        const ui = window.NMPSharedUi;
        const escape = window.NMPSharedApi.escapeHtml;
        class MaintenanceTree extends ui.treeView.SharedTreeView {}
        const action = ui.createActionButtonMarkup;
        const controls = ui.formControls;
        const button = (label, name, primary=false) => action({label, type:"button",
            className:primary ? "toolbar-btn primary-btn" : "toolbar-btn", data:{maintenance:name}});
        ui.shell.replaceContent(root, `<section data-shared-surface="workspace" data-maintenance-root>
            <p>Analyse en lecture seule des tables MariaDB, fiches, coordonnées GPS, relations, historiques et index de recherche. Chaque traitement est précédé d’une sauvegarde complète obligatoire et d’une confirmation.</p>
            <div class="modal-actions">${button("Sauvegarder la base","backup")}${button("Lancer l’audit","run",true)}</div>
            ${controls.createFeedbackMarkup({data:{feedback:true}})}
            <div data-report></div>
        </section>`);
        const host = root.querySelector("[data-maintenance-root]");
        const run = host.querySelector('[data-maintenance="run"]');
        const feedback = host.querySelector("[data-feedback]");
        const report = host.querySelector("[data-report]");
        const notice = Symbol("maintenance");
        let revision = 0;
        ui.shell.registerViewDisposer(host, () => {
            revision++;
            ui.notifications.dismiss(notice);
        });

        const levels = {error:"À corriger",review:"À vérifier",info:"Information"};
        const operations = {
            legacy_duplicates:"Mettre à la corbeille les doublons confirmés de ce constat, même hors recherche",
            legacy_gps:"Supprimer les anciennes coordonnées hors configuration identiques à la position GPS",
            empty_legacy:"Supprimer les anciennes clés vides hors configuration",
            orphan_links:"Retirer tous les liens admissibles, même hors recherche, sans supprimer de fiche ni de compte",
            orphan_indexes:"Supprimer les entrées de recherche sans fiche",
            reindex:"Reconstruire les entrées de recherche absentes ou mal associées",
        };
        async function prepare(row,child,item=null,onCancel) {
            const action = item ? {kind:"delete_record",module:row.records.module,
                record_id:item.id,record_version:item.record_version} : row.action;
            const current=revision;
            const result=await requestJson("/admin/database/maintenance/preview",{
                method:"POST",body:JSON.stringify(action),errorPresentation:"inline"});
            if(!host.isConnected || current!==revision)return;
            const plan={action,version:result.version};
            const description=item
                ? `${row.scope} — ${result.trash ? "Placer dans la corbeille la fiche synchronisée" : "Supprimer définitivement la fiche"} « ${item.label} »${result.trash ? "." : " avec ses liens et son historique. Cette action est irréversible."}`
                : `${row.scope} · ${row.title} — ${operations[action.kind]} (${result.count} élément(s) admissible(s) sur ${row.count}).`;
            if(!child.body.isConnected)return;
            child.close('saved');
            openBackup({download:backup,plan,description,onCancel,onSaved:async digest=>{
                if(!host.isConnected || current!==revision)throw Error("L’audit a changé. Relancez le traitement.");
                const response=await requestJson("/admin/database/maintenance/apply",{
                    method:"POST",errorPresentation:"inline",body:JSON.stringify({...plan,backup_sha256:digest})});
                if(!host.isConnected)return;
                ui.notifications.show({kind:"success",message:`Traitement terminé. ${response.updated} élément(s) traité(s).`});
                if(item || action.kind==="legacy_duplicates")onDeleted(action.module);
                run.click();
            }});
        }
        async function showRecords(child,row,saved) {
            const body=child.body;
            const detailFeedback=body.querySelector("[data-feedback]");
            const selector=row.records;
            const params=new URLSearchParams(selector);
            const items=await requestJson("/admin/database/maintenance/records?"+params,{
                cache:"no-store",errorPresentation:"inline"});
            if(!body.isConnected)return;
            const links=selector.kind==="orphan_links";
            const legacy=selector.kind==="legacy";
            if(links || legacy){
                const start=body.querySelector('[data-maintenance="prepare"]');
                const count=items.filter(item=>item.eligible).length;
                if(count)row.action.record_version=items[0].comparison_version;
                start.disabled=!count || (legacy && !canDelete(selector.module));
                if(legacy)start.textContent=count ? `Prévisualiser la mise à la corbeille (${count})` : "Aucun doublon admissible";
                else start.textContent=count ? `Prévisualiser le retrait automatique (${count})` : "Aucun lien admissible";
            }
            const edit=!links && canEdit(selector.module) && selector.kind!=="legacy";
            const query=body.querySelector("#maintenance-records-search");
            query.value=saved.search || "";
            controls.setFeedbackState(detailFeedback,{kind:"info",message:links
                ? `${items.length} lien(s). Les liens obligatoires, historisés, inactifs ou ambigus sont protégés.`
                : items.length
                ? `${items.length} fiche${items.length>1?"s":""} concernée${items.length>1?"s":""}${selector.kind==="duplicate"?" (premières occurrences incluses)":""}.`
                : "Aucune fiche ne correspond encore à ce constat."});
            const columns=links ? [
                {key:"label",label:"Source · "+selector.module,priority:"primary"},
                {key:"value",label:"Destination · "+selector.target},
                {key:"missing",label:"Fiche absente dans"},
                {key:"treatment",label:"Traitement"}
            ] : [{key:"label",label:"Fiche",priority:"primary"}];
            if(legacy)columns.push({key:"treatment",label:"Décision"},{key:"keeper",label:"Fiche conservée"});
            if(!links && items.some(item=>item.value))columns.push({key:"value",label:"Valeur constatée"});
            if(!links)columns.push({key:"actions",label:"Actions",actions:true,sortable:false,hideable:false});
            const tree=new MaintenanceTree({
                headElement:body.querySelector("#maintenance-records-head"),
                bodyElement:body.querySelector("#maintenance-records-body"),tableElement:body.querySelector("table"),
                searchInput:query,getSearchQuery:()=>query.value,sortState:saved.sortState || {},
                getRows:()=>items,getRowKey:item=>item.id,searchText:item=>[item.label,item.value,item.treatment,item.keeper].join(" "),
                getColumns:()=>columns,
                rowActions:([item])=>links ? [] : [
                    {id:"record",label:edit?"Modifier":"Consulter",icon:edit?"edit":"open",presentation:"text"},
                    ...(!legacy && item.record_version && canDelete(selector.module)
                        ? [{id:"delete",label:"Supprimer",title:"Supprimer la fiche",icon:"delete",danger:true}] : [])
                ],
                onTreeAction:async({actionId,rows:[item]})=>{
                    if(!["delete","record"].includes(actionId))return;
                    const context={search:query.value,sortState:{...tree.sortState},position:ui.shell.captureViewState(body)};
                    const restore=()=>{
                        if(!host.isConnected)return;
                        if(edit && actionId==="record")controls.setFeedbackState(feedback,{
                            kind:"info", message:"Les totaux correspondent au dernier audit. Relancez-le pour les actualiser."
                        });
                        showDetail(row,context);
                    };
                    if(actionId==="delete")return prepare(row,child,item,restore);
                    child.close("record");
                    const reminder={module:selector.module,id:String(item.id),title:row.title,level:row.level,
                        advice:row.advice,field:selector.target || selector.field};
                    try { await openRecord(selector.module,item.id,edit,restore,reminder); }
                    catch(error){restore();throw error;}
                }
            });
            tree.render();
            if(saved.position)ui.shell.restoreViewState(body,saved.position);
        }
        function showDetail(row,saved={}) {
            const links=row.records?.kind==="orphan_links";
            const batch=links || row.records?.kind==="legacy";
            const section=row.records ? controls.createFeedbackMarkup({data:{feedback:true},message:"Chargement…"})+
                ui.treeView.buildSectionMarkup({title:links?"Liens concernés":"Fiches concernées",headId:"maintenance-records-head",
                    bodyId:"maintenance-records-body",searchId:"maintenance-records-search",searchPlaceholder:links?"Rechercher un lien":"Rechercher une fiche"}) : "";
            const child=ui.shell.createChildModal({title:row.title, presentation:row.records?"sheet":"dialog",sheetWidth:"max(65vw, 760px)",
                bodyMarkup:`<p><strong>${escape(row.scope)}</strong> · ${escape(row.level)} · Occurrences lors de l’audit · ${row.count}</p>
                <h3>Recommandation</h3><p>${escape(row.advice)}</p>
                ${batch?"":section}
                ${row.action ? `<p>${escape(operations[row.action.kind])}. Une sauvegarde chiffrée sera exigée.${batch?"":" Les fiches synchronisées sont exclues du nettoyage de champs."}</p>
                <div class="modal-actions">${button("Prévisualiser le traitement","prepare",true)}</div>` :
                '<p class="muted">Vérification manuelle requise. Aucune correction automatique.</p>'}
                ${batch?section:""}`});
            if(row.records)showRecords(child,row,saved).catch(error=>{
                if(child.body.isConnected)controls.setFeedbackState(child.body.querySelector("[data-feedback]"),{kind:"error",message:error.message});
            });
            const start=child.body.querySelector('[data-maintenance="prepare"]');
            if(batch && start)start.disabled=true;
            start?.addEventListener("click",async()=>{
                start.disabled=true;
                try { await prepare(row,child); }
                catch(error) { start.disabled=false; ui.dialogs.reportActionError(error); }
            });
        }
        function table(id, rows, columns, detail=false) {
            const query = selector => report.querySelector("#maintenance-"+id+"-"+selector);
            let search = "";
            const body = query("body");
            const tree = new MaintenanceTree({
                headElement:query("head"),bodyElement:body,tableElement:body.closest("table"),
                searchInput:query("search"),getSearchQuery:()=>search,onSearchChanged:value=>{search=value;},
                getRows:()=>rows,getRowKey:row=>row.id,searchText:row=>Object.values(row).join(" "),
                getColumns:()=>columns,
                rowActions:detail ? ([row])=>[{id:"detail",label:row.action?.kind==="legacy_duplicates"?"Comparer":row.action?"Traiter…":"Consulter",icon:"open",presentation:"text"}] : [],
                onTreeAction:({actionId,rows:[row]})=>{if(actionId==='detail' && row)showDetail(row);},
            });
            tree.render();
        }
        function render(data) {
            const {stats, findings, tables} = data;
            const size = tables.reduce((sum,row)=>sum+row.data+row.indexes,0);
            const section = (id,title,description) => ui.treeView.buildSectionMarkup({
                title,description,headId:"maintenance-"+id+"-head",bodyId:"maintenance-"+id+"-body",
                searchId:"maintenance-"+id+"-search",searchLabel:"Rechercher"});
            const summary = Object.entries(levels).map(([key,label]) =>
                label+" ("+findings.filter(row=>row.level===key).length+")").join(" · ");
            ui.shell.replaceContent(report, `
                <h3>Audit du ${escape(new Date(data.completed_at).toLocaleString("fr-FR"))}</h3>
                <p>Modules · ${data.modules} — Fiches hors corbeille · ${stats.records} — Liens · ${stats.links} — Tables · ${tables.length} — Volume · ${escape(formatSize(size))}</p>
                ${stats.external_links ? `<p class="muted">Liens avec un annuaire externe · ${stats.external_links}. Seules les références locales sont contrôlées.</p>` : ""}
                ${stats.invalid_records ? `<p class="muted">Fiches illisibles exclues des contrôles de champs · ${stats.invalid_records}</p>` : ""}
                ${findings.length ? section("issues","Points à examiner",summary) : "<p>Aucune anomalie détectée sur les contrôles exécutés.</p>"}
                ${section("sizes","Volume des tables","Estimations MariaDB incluant les index. Le volume occupé ne représente pas un gain récupérable.")}`);
            if (findings.length) {
                table("issues",findings.map((row,id)=>({...row,id:String(id+1),level:levels[row.level]})),[
                    {key:"level",label:"Priorité"},{key:"area",label:"Domaine"},
                    {key:"scope",label:"Périmètre"},{key:"title",label:"Constat",priority:"primary"},
                    {key:"count",label:"Occurrences"},{key:"actions",label:"Actions",actions:true,sortable:false,hideable:false}
                ],true);
            }
            const bytes = (key,label) => ({key,label,sortValue:row=>row[key],
                renderCell:row=>row[key] ? escape(formatSize(row[key])) : "0 o"});
            table("sizes",tables.map(row=>({...row,id:row.name,total:row.data+row.indexes})),[
                {key:"name",label:"Table",priority:"primary"},bytes("data","Données"),
                bytes("indexes","Index"),bytes("total","Total")]);
        }
        host.querySelector('[data-maintenance="backup"]').addEventListener("click",()=>openBackup({download:backup}));
        run.addEventListener("click",async()=>{
            if(run.disabled)return;
            const current=++revision;
            run.disabled=true;
            const active=()=>current===revision && host.isConnected;
            controls.setFeedbackState(feedback,{kind:"loading",message:"Analyse de la base en cours…"});
            ui.notifications.show({key:notice,kind:"loading",message:"Audit des données en cours…"});
            try {
                const data=await requestJson("/admin/database/maintenance/audit",{method:"POST",errorPresentation:"inline"});
                if(!active())return;
                render(data);
                run.textContent='Relancer l’audit';
                controls.setFeedbackState(feedback,{message:""});
                ui.notifications.show({key:notice,kind:"success",message:`Audit terminé. ${data.findings.length} point${data.findings.length>1?"s":""} à examiner.`});
            } catch(error) {
                if(!active())return;
                const suffix=report.childElementCount ? " Le rapport précédent reste affiché." : "";
                const message=error.status===404
                    ? "L’API de maintenance est introuvable. Vérifiez la version du serveur ITops et redémarrez-le après mise à jour."
                    : error.message;
                controls.setFeedbackState(feedback,{kind:"error",message:message+suffix});
                ui.notifications.show({key:notice,kind:"error",message});
            } finally {
                if(active())run.disabled=false;
            }
        });
    }
    window.NMPDatabaseMaintenance = Object.freeze({mount,openBackup,recordReminder,reminderMarkup});
})();
