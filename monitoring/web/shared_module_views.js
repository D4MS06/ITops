(function () {
    const ui = window.NMPSharedUi;
    const controls = ui.formControls;
    const field = controls.createFieldMarkup;
    const button = ui.createActionButtonMarkup;
    const escape = window.NMPSharedApi.escapeHtml;
    const columns = {week:"Semaine",record_label:"Fiche",field_label:"Champ",old_value:"Valeur précédente",new_value:"Valeur constatée",changed_at:"Date du contrôle",changed_by:"Réalisé par",audit_comment:"Commentaire",result:"Évolution"};
    const defaults = ["record_label","old_value","new_value","changed_at","changed_by","audit_comment","result"];
    const newId = () => typeof crypto.randomUUID === 'function' ? crypto.randomUUID()
        : [...crypto.getRandomValues(new Uint8Array(16))].map(byte=>byte.toString(16).padStart(2,'0')).join('');
    const eligible = fields => fields.filter(f=>f.track_history && ["list","text","date","decimal"].includes(f.field_kind || "text") && !/password|login|secret|token|api_key|mot_de_passe|mdp/i.test(f.field_key || ""));
    const readable = fields => fields.filter(f=>["list","text","date","decimal"].includes(f.field_kind || "text") && f.field_key && !/password|login|secret|token|api_key|mot_de_passe|mdp/i.test(f.field_key));
    function sourceColumns(source, fields) {
        if (source === "records") return Object.fromEntries(readable(fields).map(f=>[`field:${f.field_key}`,f.label || f.field_key]));
        if (source === "history") return {...columns,new_value:"Nouvelle valeur",changed_at:"Modifié le",changed_by:"Modifié par"};
        return columns;
    }
    const sourceDefaults = (source,fields) => source === 'records' ? Object.keys(sourceColumns(source,fields)) : source === 'history' ? defaults.filter(k=>!['audit_comment','result'].includes(k)) : defaults;

    function editorMarkup(fields, views = []) {
        const editorFields=readable(fields).map(({field_key,label,field_kind,track_history})=>({field_key,label,field_kind,track_history}));
        return `<div data-module-views-editor data-module-view-fields="${escape(JSON.stringify(editorFields))}">
            ${controls.createFeedbackMarkup({message:"Créez des vues adaptées à ce module : fiches avec les champs de votre choix, historique des changements ou contrôles enregistrés. Les options dépendent de la source choisie."})}
            ${views.map((view,index)=>{
                const source=view.source || 'audits';
                const choices=eligible(fields).filter(f=>source !== 'audits' || f.field_kind === 'list').map(f=>({value:f.field_key,label:f.label || f.field_key}));
                return `<section class="shared-form-section" data-module-view-row="${escape(view.id)}">
                ${controls.createFormSectionMarkup({title:`Vue ${index+1}`,columns:1,fields:[
                    controls.createFormSectionMarkup({title:"Source et organisation",columns:2,fields:[
                    field({key:`mv_${index}_label`,label:"Nom de la vue",value:view.label,data:{mv:"label"},required:true,maxlength:120}),
                    field({key:`mv_${index}_source`,label:"Source des données",inputType:"select",value:source,options:[{value:"records",label:"Fiches du module"},{value:"history",label:"Historique des changements"},{value:"audits",label:"Contrôles de champs (y compris valeur inchangée)"}],data:{mv:"source"}}),
                    ...(source === 'records' ? [] : [field({key:`mv_${index}_field`,label:"Champ historisé",inputType:"select",value:view.field_key,options:[{value:"",label:"Choisir un champ"},...choices],data:{mv:"field_key"},required:true,help:source === 'audits' ? "Choisissez une liste avec l’historisation activée. Un contrôle peut conserver la même valeur." : "Choisissez le champ dont vous souhaitez consulter les changements."}),
                    field({key:`mv_${index}_group`,label:"Regrouper les événements",inputType:"select",value:view.group_by || "week_author",options:[{value:"week_author",label:"Par semaine et auteur"},{value:"week",label:"Par semaine"},{value:"none",label:"Liste chronologique"}],data:{mv:"group_by"}})]),
                    ]}),
                    controls.createFormSectionMarkup({title:"Colonnes du tableau",description:source === 'records' ? "Choisissez les champs de ce module à afficher dans la vue." : "Choisissez les informations à afficher pour chaque événement.",columns:3,fields:Object.entries(sourceColumns(source,fields)).map(([key,label])=>field({key:`mv_${index}_col_${key.replace(':','_')}`,label,inputType:"checkbox",checked:(view.columns || sourceDefaults(source,fields)).includes(key),uncheckedValue:null,data:{mv_column:key}}))}),
                    controls.createFormSectionMarkup({title:"Accès et actions",columns:2,fields:[
                    field({key:`mv_${index}_enabled`,label:"Afficher cette vue dans le module",inputType:"checkbox",checked:view.enabled !== false,uncheckedValue:null,data:{mv:"enabled"}}),
                    ...(source === 'audits' ? [field({key:`mv_${index}_create`,label:"Autoriser l’enregistrement de contrôles",inputType:"checkbox",checked:view.allow_create !== false,uncheckedValue:null,data:{mv:"allow_create"},help:"La saisie reste limitée aux utilisateurs ayant le droit de modifier les fiches."})] : []),
                    ]}),
                    `<div class="modal-actions">${button({preset:"delete",label:"Retirer cette vue",data:{mv_action:"remove"}})}</div>`,
                ]})}</section>`;}).join("")}
            <div class="modal-actions">${button({preset:"add",label:"Ajouter une vue liée",disabled:!editorFields.length || views.length>=20,data:{mv_action:"add"}})}</div>
            ${editorFields.length ? "" : '<p class="muted">Ajoutez d’abord un champ dans l’étape Champs.</p>'}
        </div>`;
    }

    function readEditor(root) {
        const editor = root?.querySelector("[data-module-views-editor]");
        if (!editor) return undefined;
        return [...editor.querySelectorAll("[data-module-view-row]")].map(row=>{
            const value=key=>row.querySelector(`[data-mv="${key}"]`);
            return {id:row.dataset.moduleViewRow,label:value("label").value.trim(),source:value("source").value,
                field_key:value("field_key")?.value || '',group_by:value("group_by")?.value || 'none',
                enabled:value("enabled").checked,allow_create:value("source").value === "audits" && !!value("allow_create")?.checked,
                columns:[...row.querySelectorAll("[data-mv-column]:checked")].map(input=>input.dataset.mvColumn)};
        });
    }

    document.addEventListener("click", event=>{
        const action=event.target.closest?.("[data-mv-action]");
        if (!action) return;
        const editor=action.closest("[data-module-views-editor]");
        if (!editor || action.disabled) return;
        event.preventDefault();
        const fields=JSON.parse(editor.dataset.moduleViewFields);
        const views=readEditor(editor.parentElement);
        if (action.dataset.mvAction === "remove") views.splice([...editor.querySelectorAll("[data-module-view-row]")].indexOf(action.closest("[data-module-view-row]")),1);
        else if (views.length < 20) views.push({id:`view-${newId()}`,label:"Nouvelle vue",source:"records",field_key:"",group_by:"none",columns:sourceDefaults('records',fields),enabled:true,allow_create:false});
        ui.shell.replaceContent(editor.parentElement,editorMarkup(fields,views));
    });
    document.addEventListener('change',event=>{
        if(!event.target.matches?.('[data-mv="source"]'))return;
        const row=event.target.closest('[data-module-view-row]');
        const editor=row.closest('[data-module-views-editor]');
        const fields=JSON.parse(editor.dataset.moduleViewFields);
        const views=readEditor(editor.parentElement);
        const view=views.find(v=>v.id === row.dataset.moduleViewRow);
        view.columns=sourceDefaults(view.source,fields);
        view.field_key=view.source === 'records' ? '' : eligible(fields).filter(f=>view.source !== 'audits' || f.field_kind === 'list').find(f=>f.field_key === view.field_key)?.field_key || eligible(fields).find(f=>view.source !== 'audits' || f.field_kind === 'list')?.field_key || '';
        view.group_by=view.source === 'records' ? 'none' : 'week_author';
        view.allow_create=view.source === 'audits';
        ui.shell.replaceContent(editor.parentElement,editorMarkup(fields,views));
    });

    function markup(view, {canUpdate = false} = {}) {
        return `<section data-shared-surface="workspace" data-module-view-runtime>
            <div class="modal-actions">${view.source === 'audits' && view.allow_create && canUpdate ? button({preset:'add',label:'Enregistrer un contrôle',data:{mv_runtime:'audit'}}):''}${button({label:'Actualiser',data:{mv_runtime:'refresh'}})}${button({label:'Revenir à l’inventaire',data:{mv_runtime:'inventory'}})}</div>
            ${controls.createFeedbackMarkup({data:{feedback:true},message:view.source === "records" ? "Cette vue présente les fiches du module avec les colonnes configurées." : view.source === "audits" ? "Chaque ligne correspond à un contrôle enregistré, même si la valeur est inchangée. Les anciens changements ne sont pas convertis en contrôles." : "Cette vue présente les changements du champ historisé sélectionné."})}
            ${view.source === 'records' ? '' : `<div class="modal-settings-grid">${field({key:"mv_from",label:"Du",inputType:"date"})}${field({key:"mv_to",label:"Au",inputType:"date"})}${field({key:"mv_author",label:"Auteur",placeholder:"Compte de l’auteur (vide : tous)"})}</div>`}
            <div data-mv-groups-wrap>${ui.treeView.buildSectionMarkup({title:"Synthèse des semaines",headId:"mv-group-head",bodyId:"mv-group-body"})}</div>
            ${ui.treeView.buildSectionMarkup({title:view.source === 'records' ? 'Fiches' : view.source === 'history' ? 'Changements' : 'Contrôles',searchId:"mv-search",searchPlaceholder:view.source === 'records' ? 'Rechercher une fiche' : "Rechercher une fiche ou un commentaire",headId:"mv-event-head",bodyId:"mv-event-body",footerActionsMarkup:`<span data-mv-count role="status"></span>${button({label:"Précédent",data:{mv_page:"previous"}})}${button({label:"Suivant",data:{mv_page:"next"}})}`})}
        </section>`;
    }

    class ModuleViewTree extends ui.treeView.SharedTreeView {}

    function createController({root,service,view,load,openRecord,getRecord,searchRecords,saveRecord,canUpdate,onInventory}) {
        let destroyed=false, sequence=0, page={items:[],groups:[],total:0}, offset=0;
        const query = () => ({...(view.source === 'records' ? {} : {date_from:root.querySelector('[name="mv_from"]').value,date_to:root.querySelector('[name="mv_to"]').value,author:root.querySelector('[name="mv_author"]').value.trim()}),search:root.querySelector('#mv-search').value.trim(),limit:50,offset});
        const eventTree = new ModuleViewTree({headElement:root.querySelector('#mv-event-head'),bodyElement:root.querySelector('#mv-event-body'),getRows:()=>page.items,getRowKey:row=>row.id,
            getColumns:()=>[...(page.columns || view.columns.map(key=>({key,label:sourceColumns(view.source,service.fields || [])[key]}))).map((column,index)=>({...column,value:row=>column.key === 'changed_at' ? new Date(String(row.changed_at).replace(' ','T')+'Z').toLocaleString('fr-FR') : row[column.key],priority:index === 0?'primary':'secondary'})),{key:"actions",label:"Actions",actions:true,sortable:false,hideable:false}],
            rowActions:()=>[{id:"record",label:"Consulter la fiche",icon:"open"},...(canUpdate && view.source === "audits" && view.allow_create?[{id:"audit",label:"Enregistrer un nouveau contrôle",icon:"edit"}]:[])],
            onTreeAction:({actionId,rows:[row]})=>actionId === "record" ? openRecord(row.record_id) : openAudit(row.record_id)});
        const groupTree = new ModuleViewTree({headElement:root.querySelector('#mv-group-head'),bodyElement:root.querySelector('#mv-group-body'),getRows:()=>page.groups,getRowKey:row=>row.id,
            getColumns:()=>[{key:"week",label:"Semaine du",priority:"primary"},{key:"changed_by",label:"Auteur"},{key:"total",label:view.source === "audits"?"Contrôles":"Changements"},{key:"changes",label:"Valeurs modifiées"},{key:"unchanged",label:"Valeurs inchangées"},{key:"actions",label:"Actions",actions:true,sortable:false,hideable:false}],
            rowActions:()=>[{id:"week",label:"Consulter cette semaine",icon:"open"}],onTreeAction:async({rows:[row]})=>{
                root.querySelector('[name="mv_from"]').value=row.week;
                const end=new Date(row.week+'T12:00:00Z');end.setUTCDate(end.getUTCDate()+6);
                root.querySelector('[name="mv_to"]').value=end.toISOString().slice(0,10);
                root.querySelector('[name="mv_author"]').value=row.changed_by;
                offset=0;await refresh();
            }});
        async function refresh() {
            if (destroyed) return;
            const current=++sequence;
            controls.setFeedbackState(root.querySelector('[data-feedback]'),{message:"Chargement de la vue…",kind:"loading"});
            try {
                const result=await load(query());
                if (destroyed || current !== sequence) return;
                page=result;
                root.querySelector('[data-mv-groups-wrap]').hidden=view.source === 'records' || view.group_by === "none";
                eventTree.render();groupTree.render();
                root.querySelector('[data-mv-count]').textContent=`${page.total ? offset+1:0}–${Math.min(offset+50,page.total)} / ${page.total}`;
                root.querySelector('[data-mv-page="previous"]').disabled=offset === 0;
                root.querySelector('[data-mv-page="next"]').disabled=offset+50 >= page.total;
                controls.setFeedbackState(root.querySelector('[data-feedback]'),{message:view.source === 'records' ? 'Fiches du module.' : view.source === 'audits'?'Contrôles enregistrés uniquement, y compris les valeurs inchangées.':'Historique des changements.',kind:"info"});
            } catch(error) {
                if (!destroyed && current === sequence) controls.setFeedbackState(root.querySelector('[data-feedback]'),{message:error.message,kind:"error"});
            }
        }
        eventTree.setFilters((view.source === 'records' ? [] : [['mv_from','change'],['mv_to','change'],['mv_author','input']]).map(([name,event])=>({element:root.querySelector(`[name="${name}"]`),event,debounceMs:event==='input'?300:0,onChange:()=>{offset=0;return refresh();}})).concat([{element:root.querySelector('#mv-search'),event:"input",debounceMs:300,onChange:()=>{offset=0;return refresh();}}]));
        const click=event=>{
            const direction=event.target.closest('[data-mv-page]')?.dataset.mvPage;
            if(direction){offset=Math.max(0,offset+(direction==='next'?50:-50));void refresh();}
            const action=event.target.closest('[data-mv-runtime]')?.dataset.mvRuntime;
            if(action==='refresh')void refresh();
            if(action==='inventory')void Promise.resolve(onInventory()).catch(ui.dialogs.reportActionError);
            if(action==='audit')void openAudit().catch(ui.dialogs.reportActionError);
        };
        root.addEventListener('click',click);

        async function openAudit(recordId = "") {
            const tracked=(service.fields || []).find(f=>f.field_key === view.field_key);
            let record=recordId ? await getRecord(recordId) : null;
            if (destroyed) return;
            const requestId=newId();
            const now=new Date(),local=new Date(now-now.getTimezoneOffset()*60000).toISOString().slice(0,16);
            const child=ui.shell.createChildModal({title:`Enregistrer un contrôle · ${tracked.label || tracked.field_key}`,bodyMarkup:`<form class="modal-form" data-mv-audit-form>
                ${recordId ? '' : `<div class="modal-grid">${field({key:"audit_search",label:"Rechercher une fiche",inputType:"search"})}${button({label:"Rechercher",data:{audit_search:true}})}</div>`}
                ${field({key:"audit_record",label:"Fiche contrôlée",inputType:"select",value:record?.id || "",options:record?[{value:record.id,label:record.label || record.id}]:[{value:"",label:"Recherchez puis sélectionnez une fiche"}],required:true,disabled:!!recordId})}
                <p class="muted" data-audit-before></p>
                ${field({key:"audit_value",label:tracked.label || tracked.field_key,inputType:"select",value:record?.values?.[view.field_key] || "",options:[{value:'',label:'Choisir une valeur'},...ui.listValues.options(tracked)],required:true})}
                ${field({key:"audit_date",label:"Date du contrôle",inputType:"datetime-local",value:local,required:true})}
                ${field({key:"audit_note",label:"Commentaire",multiline:true,maxlength:4000})}
                ${controls.createFeedbackMarkup({data:{feedback:true},message:"Le compte connecté sera enregistré comme auteur. Un contrôle avec une valeur inchangée reste historisé."})}
                ${ui.createModalActionsMarkup({buttons:[{preset:"cancel",type:"button",data:{audit_cancel:true}},{preset:"save",type:"submit",label:"Enregistrer le contrôle"}]})}
                </form>`});
            const form=child.body.querySelector('form'),select=form.elements.audit_record;
            let selectionSequence=0;
            const showBefore=()=>{form.querySelector('[data-audit-before]').textContent=record ? `Valeur précédente : ${ui.listValues.label(tracked,record.values?.[view.field_key] || '')}` : 'Sélectionnez une fiche.';if(record)form.elements.audit_value.value=record.values?.[view.field_key] || '';};
            showBefore();
            select.addEventListener('change',async()=>{
                const current=++selectionSequence;
                record=null;showBefore();
                if(!select.value)return;
                try{
                    const next=await getRecord(select.value);
                    if(current!==selectionSequence || !form.isConnected)return;
                    record=next;showBefore();
                }catch(error){
                    if(current===selectionSequence && form.isConnected)
                        controls.setFeedbackState(form.querySelector('[data-feedback]'),{message:error.message,kind:'error'});
                }
            });
            child.body.addEventListener('click',async event=>{
                if(event.target.closest('[data-audit-cancel]'))child.close('cancel');
                if(event.target.closest('[data-audit-search]')){
                    event.preventDefault();
                    await controls.runSubmission(form,async()=>{
                        const current=++selectionSequence;
                        record=null;showBefore();
                        const result=await searchRecords(form.elements.audit_search.value.trim());
                        if(current!==selectionSequence || !form.isConnected)return false;
                        const options=[{value:'',label:'Sélectionner une fiche'},...result.items.map(r=>({value:r.id,label:r.label || r.id}))];
                        ui.shell.replaceContent(select,options.map(o=>`<option value="${escape(o.value)}">${escape(o.label)}</option>`).join(''));
                        record=null;showBefore();
                        controls.setFeedbackState(form.querySelector('[data-feedback]'),{message:`${result.items.length} fiche(s) proposée(s) sur ${result.total}. Affinez la recherche si nécessaire.`,kind:'info'});
                        return false;
                    },{validate:false});
                }
            });
            form.addEventListener('submit',async event=>{
                event.preventDefault();
                await controls.runSubmission(form,async()=>{
                    if(!record)throw Error('Sélectionnez une fiche et attendez son chargement.');
                    await saveRecord(record.id,{values:{[view.field_key]:form.elements.audit_value.value},children:record.children || [],version_token:record.version_token,
                        audit_view_id:view.id,audit_comment:form.elements.audit_note.value,audit_request_id:requestId,
                        history_changed_at:new Date(form.elements.audit_date.value).toISOString(),confirm_history_changes:true});
                    child.close('saved');await refresh();
                });
            });
        }
        const unregister=ui.shell.registerViewDisposer(root,()=>{destroyed=true;sequence++;eventTree.destroy();groupTree.destroy();root.removeEventListener('click',click);});
        return {refresh,openAudit,destroy(){unregister();destroyed=true;sequence++;eventTree.destroy();groupTree.destroy();root.removeEventListener('click',click);},onInventory};
    }
    window.NMPModuleViews={editorMarkup,readEditor,markup,createController};
})();
