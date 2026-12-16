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
    const eligible = (fields,source) => readable(fields).filter(f=>source==='audits' ? f.field_kind==='list' : f.track_history);
    const readable = (fields, extraKinds=[]) => fields.filter(f=>["list","text","date","decimal",...extraKinds].includes(f.field_kind || "text") && f.field_key && !/password|login|secret|token|api_key|mot_de_passe|mdp/i.test(f.field_key));
    function sourceColumns(source, fields) {
        if (source === "records") return Object.fromEntries(readable(fields).map(f=>[`field:${f.field_key}`,f.label || f.field_key]));
        if (source === "history") return {...columns,new_value:"Nouvelle valeur",changed_at:"Modifié le",changed_by:"Modifié par"};
        return columns;
    }
    const sourceDefaults = (source,fields) => source === 'records' ? Object.keys(sourceColumns(source,fields)) : source === 'history' ? defaults.filter(k=>!['audit_comment','result'].includes(k)) : defaults;

    function editorMarkup(fields, views = []) {
        const editorFields=readable(fields).map(({field_key,label,field_kind,track_history})=>({field_key,label,field_kind,track_history}));
        return `<div data-module-views-editor data-module-view-fields="${escape(JSON.stringify(editorFields))}">
            ${controls.createFeedbackMarkup({message:"Ajoutez une activité pour consulter les fiches du module, suivre les changements ou enregistrer des contrôles. Les options dépendent de la source choisie."})}
            ${views.map((view,index)=>{
                const source=view.source || 'audits';
                const choices=eligible(fields,source).map(f=>({value:f.field_key,label:f.label || f.field_key}));
                return `<section class="shared-form-section" data-module-view-row="${escape(view.id)}">
                ${controls.createFormSectionMarkup({title:`Activité ${index+1}`,columns:1,fields:[
                    controls.createFormSectionMarkup({title:"Source et organisation",columns:2,fields:[
                    field({key:`mv_${index}_label`,label:"Nom de l’activité",value:view.label,data:{mv:"label"},required:true,maxlength:120}),
                    field({key:`mv_${index}_source`,label:"Source des données",inputType:"select",value:source,options:[{value:"records",label:"Fiches du module"},{value:"history",label:"Historique des changements"},{value:"audits",label:"Contrôles de champs (y compris valeur inchangée)"}],data:{mv:"source"}}),
                    ...(source === 'records' ? [] : [field({key:`mv_${index}_field`,label:source==='audits' ? "Champ à contrôler" : "Champ historisé",inputType:"select",value:view.field_key,options:[{value:"",label:"Choisir un champ"},...choices],data:{mv:"field_key"},required:true,help:source === 'audits' ? "Chaque contrôle est enregistré, même si la valeur reste identique. Les options d’historisation et de modification dans l’inventaire sont indépendantes." : "Choisissez le champ dont vous souhaitez consulter les changements."}),
                    field({key:`mv_${index}_group`,label:"Regrouper les événements",inputType:"select",value:view.group_by || "week_author",options:[{value:"week_author",label:"Par semaine et auteur"},{value:"week",label:"Par semaine"},{value:"none",label:"Liste chronologique"}],data:{mv:"group_by"}})]),
                    ]}),
                    controls.createFormSectionMarkup({title:"Colonnes du tableau",description:source === 'records' ? "Choisissez les champs de ce module à afficher dans l’activité." : "Choisissez les informations à afficher pour chaque événement.",columns:3,fields:Object.entries(sourceColumns(source,fields)).map(([key,label])=>field({key:`mv_${index}_col_${key.replace(':','_')}`,label,inputType:"checkbox",checked:(view.columns || sourceDefaults(source,fields)).includes(key),uncheckedValue:null,data:{mv_column:key}}))}),
                    controls.createFormSectionMarkup({title:"Accès et actions",columns:2,fields:[
                    field({key:`mv_${index}_enabled`,label:"Afficher cette activité dans le module",inputType:"checkbox",checked:view.enabled !== false,uncheckedValue:null,data:{mv:"enabled"}}),
                    ...(source === 'audits' ? [field({key:`mv_${index}_create`,label:"Autoriser l’enregistrement de contrôles",inputType:"checkbox",checked:view.allow_create !== false,uncheckedValue:null,data:{mv:"allow_create"},help:"La saisie reste limitée aux utilisateurs ayant le droit de modifier les fiches."})] : []),
                    ]}),
                    `<div class="modal-actions">${button({preset:"delete",label:"Retirer cette activité",data:{mv_action:"remove"}})}</div>`,
                ]})}</section>`;}).join("")}
            <div class="modal-actions">${button({preset:"add",label:"Ajouter une activité liée",disabled:!editorFields.length || views.length>=20,data:{mv_action:"add"}})}</div>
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
        else if (views.length < 20) views.push({id:`view-${newId()}`,label:"Nouvelle activité",source:"records",field_key:"",group_by:"none",columns:sourceDefaults('records',fields),enabled:true,allow_create:false});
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
        const choices=eligible(fields,view.source);
        view.field_key=view.source === 'records' ? '' : choices.find(f=>f.field_key === view.field_key)?.field_key || choices[0]?.field_key || '';
        view.group_by=view.source === 'records' ? 'none' : 'week_author';
        view.allow_create=view.source === 'audits';
        ui.shell.replaceContent(editor.parentElement,editorMarkup(fields,views));
    });

    function activityHint(view){return view.source === "records" ? "Cette activité présente les fiches du module avec les colonnes configurées." : view.source === "audits" ? "Les mises à jour individuelles et les contrôles du parc alimentent le même suivi." : "Cette activité présente les changements du champ historisé sélectionné.";}

    function markup(view, {canUpdate = false} = {}) {
        return `<section data-shared-surface="workspace" data-module-view-runtime>
            <div class="modal-actions">${view.source === 'audits' && view.allow_create && canUpdate ? button({preset:'add',label:'Saisir les contrôles du parc',disabled:true,data:{mv_runtime:'audit'}}):''}${button({label:'Actualiser',data:{mv_runtime:'refresh'}})}${button({label:'Revenir à l’inventaire',data:{mv_runtime:'inventory'}})}</div>
            ${view.source === "audits" && view.allow_create && canUpdate ? `<div data-audit-work hidden>
                ${button({label:"Masquer la saisie",data:{mv_runtime:"hide"}})}
                ${controls.createFeedbackMarkup({data:{"audit-feedback":true},message:"L’audit valide toutes les fiches du module, y compris celles dont la valeur est inchangée ou que la recherche masque."})}
                ${ui.treeView.buildSectionMarkup({title:"Fiches à contrôler",searchId:"mv-audit-search",searchPlaceholder:"Rechercher une fiche",headId:"mv-audit-head",bodyId:"mv-audit-body",footerActionsMarkup:`<div class="shared-tree-action-bar"><span data-audit-count></span>${button({preset:"save",label:"Enregistrer l’audit",data:{mv_runtime:"save-audit"}})}</div>`})}
            </div>` : ""}
            ${controls.createFeedbackMarkup({data:{feedback:true},message:activityHint(view)})}
            ${view.source === 'records' ? '' : `<div class="modal-settings-grid">${field({key:"mv_from",label:"Du",inputType:"date"})}${field({key:"mv_to",label:"Au",inputType:"date"})}${field({key:"mv_author",label:"Auteur",placeholder:"Compte de l’auteur (vide : tous)"})}</div>`}
            ${grouped(view) ? ui.treeView.buildSectionMarkup({title:"Synthèse des semaines",searchId:"mv-group-search",
                searchPlaceholder:"Rechercher une semaine ou un auteur",headId:"mv-group-head",bodyId:"mv-group-body"}) : eventSection(view)}
        </section>`;
    }

    const grouped = view => view.source !== 'records' && view.group_by !== 'none';

    function eventSection(view) {
        return ui.treeView.buildSectionMarkup({title:view.source === 'records' ? 'Fiches' : view.source === 'history' ? 'Changements' : 'Contrôles',searchId:"mv-search",searchPlaceholder:view.source === 'records' ? 'Rechercher une fiche' : "Rechercher une fiche ou un commentaire",headId:"mv-event-head",bodyId:"mv-event-body",footerActionsMarkup:`<span data-mv-count role="status"></span>${button({label:"Précédent",data:{mv_page:"previous"}})}${button({label:"Suivant",data:{mv_page:"next"}})}`});
    }

    class ModuleViewTree extends ui.treeView.SharedTreeView {}

    function createController({root,service,view,load,openRecord,createRecordTree,loadAuditRecords,formatDate,confirmAudit,saveBatch,canUpdate,onInventory}) {
        let destroyed=false, sequence=0, page={items:[],groups:[],total:0}, sheet=null;
        const summary=grouped(view);
        const filters=()=>view.source==='records' ? {} : {
            date_from:root.querySelector('[name="mv_from"]').value,
            date_to:root.querySelector('[name="mv_to"]').value,
            author:root.querySelector('[name="mv_author"]').value.trim()
        };
        let applied={};
        function eventValue(row,key) {
            if(key==='changed_at')return new Date(String(row.changed_at).replace(' ','T')+'Z').toLocaleString('fr-FR');
            if(view.source==='audits' && key==='changed_by' && row.audit_performed_by){
                return row.audit_performed_by+' (validé par '+row.changed_by+')';
            }
            return row[key];
        }

        function eventList(host,week=null,group=null,saved={}){
            let offset=saved.offset || 0, revision=0, disposed=false, resultFilter=saved.resultFilter || '';
            let page={items:[],total:0};
            const search=host.querySelector('#mv-search');
            const feedback=host.querySelector('[data-feedback]');
            const previous=host.querySelector('[data-mv-page="previous"]');
            const next=host.querySelector('[data-mv-page="next"]');
            const count=host.querySelector('[data-mv-count]');
            if(week)search.value=saved.search || '';
            previous.hidden=next.hidden=true;
            const labels=sourceColumns(view.source,service.fields || []);
            const fallbackColumns=(view.columns || []).map(key=>({key,label:labels[key]}));
            function eventColumns(){
                const columns=(page.columns || fallbackColumns)
                    .filter(column=>column.key!=='changed_at' || !group?.audit_dates?.length)
                    .map((column,index)=>({
                        ...column,
                        value:row=>eventValue(row,column.key),
                        priority:index===0 || (week && ['old_value','new_value'].includes(column.key)) ? 'primary' : 'secondary'
                    }));
                columns.push({key:'actions',label:'Actions',actions:true,sortable:false,hideable:false});
                return columns;
            }
            const tree=new ModuleViewTree({
                sortState:saved.sortState,
                headElement:host.querySelector('#mv-event-head'),bodyElement:host.querySelector('#mv-event-body'),
                getRows:()=>page.items,getRowKey:row=>row.id,
                getRowFormatting:()=>view.source==='records' ? null : service.tile_config?.row_formatting,
                getRowValues:row=>({[view.field_key]:row.observed_value}),
                getColumns:eventColumns,
                rowActions:()=>[{id:"record",label:"Consulter la fiche",icon:"open"},
                    ...(!week && canUpdate && view.source==="audits" && view.allow_create ?
                        [{id:"audit",label:"Ouvrir la saisie du parc sur cette fiche",icon:"edit"}]:[])],
                onTreeAction:({actionId,rows:[row]})=>{
                    if(actionId==='audit')return openAudit(row.record_id);
                    if(!week)return openRecord(row.record_id);
                    const state={offset,resultFilter,search:search.value,sortState:{...tree.sortState},
                        position:ui.shell.captureViewState(host)};
                    return openRecord(row.record_id,()=>openWeek(group,state));
                }
            });
            async function refreshList(reset=false){
                if(disposed || destroyed)return;
                if(reset)offset=0;
                const current=++revision;
                previous.disabled=next.disabled=true;
                controls.setFeedbackState(feedback,{message:"Chargement de l’activité…",kind:"loading"});
                try{
                    const result=await load({...(week || filters()),search:search.value.trim(),limit:50,offset,
                        ...(week ? {result_filter:resultFilter} : {})});
                    if(disposed || destroyed || current!==revision)return;
                    if(offset && offset>=result.total){
                        offset=Math.max(0,Math.floor((result.total-1)/50)*50);
                        return refreshList();
                    }
                    page=result;
                    if(!week)enableAudit(result);
                    tree.render();
                    count.textContent=`${page.total ? offset+1:0}–${Math.min(offset+50,page.total)} / ${page.total}`;
                    previous.hidden=next.hidden=page.total<=50 && !offset;
                    previous.disabled=offset===0;
                    next.disabled=offset+50>=page.total;
                    const empty=week && !page.total && !search.value.trim() && resultFilter==='changed';
                    controls.setFeedbackState(feedback,{message:empty ? 'Aucune valeur modifiée. Sélectionnez « Toutes » pour consulter la semaine.' : week ? '' : activityHint(view),kind:'info'});
                }catch(error){
                    if(disposed || destroyed || current!==revision)return;
                    page={...page,items:[],total:0};
                    tree.render();
                    count.textContent='';
                    previous.hidden=next.hidden=true;
                    controls.setFeedbackState(feedback,{message:error.message,kind:'error'});
                }
            }
            tree.setFilters([{element:search,event:"input",debounceMs:300,onChange:()=>refreshList(true)},
                ...(!week ? dateFilters(()=>refreshList(true)) : [])]);
            const handleClick=event=>{
                const direction=event.target.closest('[data-mv-page]')?.dataset.mvPage;
                if(direction){offset=Math.max(0,offset+(direction==='next'?50:-50));void refreshList();}
                const selected=event.target.closest('[data-mv-filter]')?.dataset.mvFilter;
                if(!selected || !week)return;
                resultFilter=selected;
                for(const option of host.querySelectorAll('[data-mv-filter]')){
                    const active=option.dataset.mvFilter===selected;
                    option.setAttribute('aria-pressed',String(active));
                    option.classList.toggle('primary-btn',active);
                    option.classList.toggle('toolbar-btn',!active);
                }
                void refreshList(true);
            };
            host.addEventListener('click',handleClick);
            return {refresh:refreshList,destroy(){disposed=true;host.removeEventListener('click',handleClick);tree.destroy();}};
        }

        async function openWeek(row,saved={}){
            if(destroyed)return;
            const end=new Date(row.week+'T12:00:00Z');
            end.setUTCDate(end.getUTCDate()+6);
            const sunday=end.toISOString().slice(0,10);
            const week={
                date_from:applied.date_from>row.week ? applied.date_from : row.week,
                date_to:applied.date_to && applied.date_to<sunday ? applied.date_to : sunday,
                author:view.group_by==='week' ? applied.author : row.changed_by
            };
            const title=view.source==='audits'?'Détail des contrôles':'Détail des changements';
            const options=[['changed','Modifiées',row.changes],['unchanged','Inchangées',row.unchanged],['all','Toutes',row.total]];
            const selected=saved.resultFilter || 'all';
            const dates=row.audit_dates?.map(date=>formatDate(date)) || [];
            const authorLabel=week.author ? 'Auteur : '+week.author
                : view.group_by==='week' ? 'Tous les auteurs' : 'Auteur non renseigné';
            const period=dates.length ? (dates.length===1?'Réalisé le ':'Réalisé les ')+dates.join(', ')
                : 'Du '+formatDate(week.date_from)+' au '+formatDate(week.date_to);
            const buttons=options.map(([id,label,total])=>button({type:'button',label:`${label} (${total})`,
                className:id===selected?'primary-btn':'toolbar-btn',attrs:{'aria-pressed':String(id===selected)},data:{mv_filter:id}}));
            sheet?.close('replace');
            let list;
            sheet=ui.shell.createChildModal({
                title:`${title} · Semaine du ${formatDate(row.week)}`,sheetWidth:'max(65vw, 760px)',
                bodyMarkup:`<p class="muted"><strong>${escape(view.label)}</strong> · ${escape(period)} · ${escape(authorLabel)}</p>
                    <div class="modal-actions" role="group" aria-label="Filtrer par évolution">${buttons.join('')}</div>
                    ${controls.createFeedbackMarkup({data:{feedback:true}})}
                    ${eventSection(view)}`,
                onClose:()=>{list?.destroy();sheet=null;}
            });
            const body=sheet.body;
            list=eventList(body,week,row,{...saved,resultFilter:selected});
            await list.refresh();
            if(saved.position && body.isConnected)ui.shell.restoreViewState(body,saved.position);
        }

        function dateFilters(onChange){
            return (view.source==='records' ? [] : [['mv_from','change'],['mv_to','change'],['mv_author','input']])
                .map(([name,event])=>({element:root.querySelector(`[name="${name}"]`),event,debounceMs:event==='input'?300:0,onChange}));
        }
        function enableAudit(result){
            page=result;
            const start=root.querySelector('[data-mv-runtime="audit"]');
            if(start)start.disabled=false;
        }
        const events=summary ? null : eventList(root);
        const groupTree=summary ? new ModuleViewTree({
            headElement:root.querySelector('#mv-group-head'),bodyElement:root.querySelector('#mv-group-body'),
            getRows:()=>page.groups,getRowKey:row=>row.id,
            searchInput:root.querySelector('#mv-group-search'),searchThreshold:0,
            searchText:row=>[row.week,formatDate(row.week),row.changed_by].join(' '),
            getColumns:()=>[{key:"week",label:"Semaine du",value:row=>formatDate(row.week),priority:"primary"},{key:"changed_by",label:"Auteur"},{key:"total",label:view.source === "audits"?"Contrôles":"Changements"},{key:"changes",label:"Valeurs modifiées"},{key:"unchanged",label:"Valeurs inchangées"},{key:"actions",label:"Actions",actions:true,sortable:false,hideable:false}],
            rowActions:[{id:"week",label:"Consulter",presentation:"text",icon:"open"}],
            onTreeAction:({rows:[row]})=>openWeek(row)
        }) : null;
        groupTree?.setFilters(dateFilters(()=>refresh()));
        async function refresh(){
            if(destroyed)return;
            if(events)return events.refresh();
            const current=++sequence, request=filters();
            const feedback=root.querySelector('[data-feedback]');
            controls.setFeedbackState(feedback,{message:"Chargement de l’activité…",kind:"loading"});
            try{
                const result=await load({...request,result_filter:'summary'});
                if(destroyed || current!==sequence)return;
                applied=request;
                enableAudit(result);
                groupTree.render();
                controls.setFeedbackState(feedback,{message:activityHint(view),kind:'info'});
            }catch(error){
                if(!destroyed && current===sequence)controls.setFeedbackState(feedback,{message:error.message,kind:'error'});
            }
        }
        const click=event=>{
            const action=event.target.closest('[data-mv-runtime]')?.dataset.mvRuntime;
            if(action==='refresh')void refresh();
            if(action==='save-audit')void saveAudit();
            if(action==='hide' && work)work.hidden=true;
            if(action==='inventory')void Promise.resolve(onInventory()).catch(ui.dialogs.reportActionError);
            if(action==='audit')void openAudit().catch(ui.dialogs.reportActionError);
        };
        root.addEventListener('click',click);

        const work=root.querySelector('[data-audit-work]');
        const tracked=service.fields?.find(f=>f.field_key === view.field_key);
        const drafts=new Map();
        let auditTree, loading, saving=false, commentKey='';
        const noticeKey=Symbol("audit");
        const changed=new Set();
        let missingId;
        const feedback=(message,kind='info')=>ui.notifications.show({key:noticeKey,message,kind});
        function updateCount(){
            const count=work.querySelector('[data-audit-count]');
            count.textContent=`${drafts.size} fiche${drafts.size>1?'s':''} à contrôler · ${changed.size} modifiée${changed.size>1?'s':''}`;
        }
        function remember(event) {
            const {auditId,auditPart}=event.target.dataset;
            const row=drafts.get(auditId);
            if(row && ['value','note'].includes(auditPart) && !saving){
                row[auditPart]=event.target.value;
                if(row.id===missingId && row.value){
                    ui.notifications.dismiss(noticeKey);
                    missingId=undefined;
                }
                if(row.value!==row.initial || row.note!==row.initialNote)changed.add(row.id);
                else changed.delete(row.id);
                updateCount();
                if(auditPart==='note' && commentKey)row.values[commentKey]=row.note;
                if(auditPart==='value'){
                    row.values[view.field_key]=row.value;
                    if(event.type==='change')auditTree.render();
                }
            }
        }
        async function saveAudit() {
            if(saving || destroyed || !auditTree)return;
            const rows=[...drafts.values()];
            if(!rows.length)return feedback("Aucune fiche à contrôler.");
            const missing=rows.find(row=>!row.value);
            missingId=missing?.id;
            if(missing)return feedback("Choisissez une valeur pour "+missing.label+".","error");
            const submit=work.querySelector('[data-mv-runtime="save-audit"]');
            saving=true;
            submit.disabled=true;
            auditTree.render();
            try {
                const decision=await confirmAudit(rows.map(row=>({label:row.label,
                    oldValue:ui.listValues.label(tracked,row.initial),newValue:ui.listValues.label(tracked,row.value)})));
                if(destroyed || decision.decision!=='history')return;
                const items=rows.map(row=>({record_id:row.id,value:row.value,comment:row.note,
                    version_token:row.version_token,request_id:row.requestId ||= newId()}));
                feedback("Enregistrement de l’audit en cours…","loading");
                const result=await saveBatch({items,comment_field_key:commentKey,history_changed_at:decision.changedAt,performed_by:decision.performedBy || ''});
                if(destroyed)return;
                const auditDate=new Date(decision.changedAt).toLocaleDateString('sv-SE',{timeZone:'Europe/Paris'});
                for(const item of result.items){
                    const row=drafts.get(item.id);
                    row.initial=row.value=row.values[view.field_key]=item.value;
                    row.version_token=item.version_token;
                    row.requestId=null;
                    row.note=commentKey ? (item.comment ?? row.note) : '';
                    row.initialNote=row.note;
                    if(commentKey)row.values[commentKey]=row.note;
                    if(auditDate>row.lastAuditDate)row.lastAuditDate=auditDate;
                }
                const modified=changed.size;
                changed.clear();
                updateCount();
                feedback(`Audit enregistré pour le ${formatDate(auditDate)}. ${rows.length} fiche${rows.length>1?'s':''} contrôlée${rows.length>1?'s':''} · ${modified} modifiée${modified>1?'s':''} · ${rows.length-modified} inchangée${rows.length-modified>1?'s':''}.`,"success");
                await refresh();
            } catch(error) {
                if(!destroyed)feedback(error.message,'error');
            } finally {
                saving=false;
                if(!destroyed){
                    submit.disabled=false;
                    auditTree.render();
                }
            }
        }
        async function openAudit(recordId = "") {
            if(!work || !tracked || !canUpdate || !view.allow_create || destroyed)return;
            work.hidden=false;
            if(!auditTree){
                loading ||= loadAuditRecords().finally(()=>{loading=null;});
                const records=await loading;
                if(destroyed)return;
                if(!auditTree){
                    commentKey=page.view?.comment_field_key || '';
                    const rows=records.map(record=>{
                        const initial=String(record.values?.[view.field_key] ?? '');
                        const row={version_token:record.version_token,values:{...record.values},id:String(record.id),label:record.label || record.id,initial,value:initial,note:commentKey ? String(record.values?.[commentKey] ?? '') : '',
                            lastAuditDate:record.history_summary?.[view.field_key]?.last_audit_date || ''};
                        row.initialNote=row.note;
                        drafts.set(row.id,row);
                        return row;
                    });
                    const editor=(row,part,spec)=>field({...spec,treeCell:true,label:spec.label+' · '+row.label,value:row[part],
                        disabled:saving,data:{audit_id:row.id,audit_part:part}});
                    const options=[{value:'',label:'Choisir une valeur'},...ui.listValues.options(tracked)];
                    const allowed=new Set(readable(service.fields,['gps']).map(f=>'field:'+f.field_key));
                    const status={key:'field:'+view.field_key,label:tracked.label || view.field_key,priority:'primary',hideable:false,
                        renderCell:row=>editor(row,'value',{label:tracked.label || view.field_key,inputType:'select',options})};
                    const comment={key:commentKey ? 'field:'+commentKey : 'audit_comment',label:'Commentaire',
                        priority:'primary',hideable:false,sortable:false,
                        renderCell:row=>editor(row,'note',{label:'Commentaire',placeholder:'Ajouter un commentaire',maxlength:4000})};
                    auditTree=createRecordTree({
                        headElement:work.querySelector('#mv-audit-head'),bodyElement:work.querySelector('#mv-audit-body'),
                        searchInput:work.querySelector('#mv-audit-search'),getRows:()=>rows,
                        adaptColumns:columns=>{
                            const visible=columns.filter(column=>allowed.has(column.key));
                            const fields=visible.map(column=>column.key===status.key ? status : column.key===comment.key ? comment : column);
                            if(!fields.some(column=>column!==status && column!==comment))fields.unshift({key:'label',label:'Fiche',priority:'primary',value:row=>row.label});
                            if(!fields.includes(status))fields.push(status);
                            if(!fields.includes(comment))fields.push(comment);
                            return [...fields,
                                {key:'lastAuditDate',label:'Dernière inspection',sortable:false,value:row=>formatDate(row.lastAuditDate)}];
                        },
                    });
                    updateCount();
                    work.addEventListener('input',remember);
                    work.addEventListener('change',remember);
                }
            }
            const search=work.querySelector('#mv-audit-search');
            search.value=drafts.get(String(recordId))?.label || '';
            auditTree.render();
            work.scrollIntoView({block:'start'});
        }
        function dispose(){
            destroyed=true;
            sequence++;
            ui.notifications.dismiss(noticeKey);
            work?.removeEventListener('input',remember);
            work?.removeEventListener('change',remember);
            auditTree?.destroy();
            sheet?.close('parent-closed');
            events?.destroy();
            groupTree?.destroy();
            root.removeEventListener('click',click);
        }
        const unregister=ui.shell.registerViewDisposer(root,dispose);
        return {refresh,openAudit,destroy(){unregister();dispose();},onInventory};
    }
    function individualTracking(service) {
        const fields=service?.fields || [];
        const keys=new Set((service?.tile_config?.linked_views || [])
            .filter(view=>(view.source || 'audits')==='audits' && view.enabled!==false && view.allow_create!==false)
            .map(view=>view.field_key));
        const comments=readable(fields).filter(f=>(f.field_kind || 'text')==='text' && f.show_in_list!==false &&
            (f.field_key==='commentaire' || String(f.label || '').trim().toLowerCase()==='commentaire'));
        const commentKey=comments.length===1 ? comments[0].field_key : '';
        return {keys,commentKey,includes:key=>keys.has(key) || (keys.size===1 && !!commentKey && key===commentKey)};
    }
    window.NMPModuleViews={editorMarkup,readEditor,markup,createController,individualTracking};
})();
