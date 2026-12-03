/* Navigation configuration adapts the shared tree, form, modal and JSON contracts. */
(function () {
    async function mount({root,requestJson,onSaved}) {
        const ui = window.NMPSharedUi;
        const escape = window.NMPSharedApi.escapeHtml;
        let documentState = await requestJson('/admin/navigation/entities');
        let catalog = documentState.catalog || [];
        const listState = {query:'',sort:{column:'',direction:'asc'}};
        const Tree = ui.treeView.SharedTreeView;
        const field = ui.createFieldMarkup;
        const action = ui.createActionButtonMarkup;
        async function persist(entities) {
            const result = await requestJson('/admin/navigation/entities',{method:'PUT',body:JSON.stringify({revision:documentState.revision,entities})});
            documentState = {...result,catalog};
            render();
            await onSaved?.();
        }
        function edit(entity = null) {
            const code = entity?.code || `entity-${Array.from(crypto.getRandomValues(new Uint32Array(2)),n=>n.toString(36)).join('-')}`;
            const filters = new Map((entity?.modules || []).map(view=>[view.module_code,{...view.filters}]));
            const child = ui.shell.createChildModal({title:entity ? 'Modifier l’entité' : 'Créer une entité',bodyMarkup:
                `<form class="modal-form">${field({key:'label',label:'Nom de l’entité',value:entity?.label || '',required:true,maxlength:100,placeholder:'Mairie, École…'})}
                ${field({key:'color',label:'Couleur de l’entité',inputType:'color',value:entity?.color || (entity?.code==='ecole'?'#eab308':'#1f5fae'),help:'Un fond léger sera décliné dans le menu et le dashboard.'})}
                <p class="muted">Sélectionnez les modules de cette entité. Un même module peut appartenir à plusieurs entités, avec des filtres d’ouverture différents. Les filtres disponibles proviennent des filtres rapides déclarés dans les paramètres du module.</p>
                ${ui.treeView.buildSectionMarkup({title:'Modules de l’entité',headId:'navigation-assignment-head',bodyId:'navigation-assignment-body',searchId:'navigation-assignment-search',searchLabel:'Rechercher un module'})}
                ${ui.formControls.createFeedbackMarkup({data:{feedback:''}})}${ui.createModalActionsMarkup({buttons:[{preset:'cancel'},{preset:'save',label:'Enregistrer l’entité'}]})}</form>`});
            const form = child.body.querySelector('form');
            class AssignmentTree extends Tree {}
            const table = new AssignmentTree({headElement:form.querySelector('thead'),bodyElement:form.querySelector('tbody'),tableElement:form.querySelector('table'),searchInput:form.querySelector('#navigation-assignment-search'),
                selectionEnabled:true,selectedRowKeys:(entity?.modules || []).map(view=>view.module_code),getRows:()=>catalog,getRowKey:row=>row.code,searchText:row=>row.label,
                getColumns:()=>[{key:'label',label:'Module',priority:'primary'},
                    {key:'filters',label:'Filtres par défaut',renderCell:row=>escape(Object.keys(filters.get(row.code) || {}).length ? 'Filtres personnalisés' : 'Filtres habituels du module')},
                    {key:'actions',label:'Actions',actions:true,sortable:false,hideable:false}],
                rowActions:([row])=>[{id:'filters',icon:'settings',label:row.fields?.length ? 'Configurer les filtres par défaut' : 'Aucun filtre rapide déclaré dans ce module',disabled:!row.fields?.length},
                    {id:'clear-filters',icon:'refresh',label:'Revenir aux filtres habituels du module',disabled:!Object.keys(filters.get(row.code) || {}).length}],
                onTreeAction:({actionId,rows:[row]})=>{
                    if(actionId==='clear-filters'){filters.set(row.code,{});table.render();return;}
                    return editFilters(row);
                },
            });
            function editFilters(module) {
                const values = filters.get(module.code) || {};
                const filterChild = ui.shell.createChildModal({title:`Filtres d’ouverture — ${module.label}`,bodyMarkup:`<form class="modal-form"><p class="muted">Ces filtres sont modifiables dans l’inventaire et ne remplacent pas les permissions. Cochez les filtres à remplacer ; une valeur vide signifie « Tout afficher ».</p>
                    ${module.fields.map((column,index)=>ui.formControls.createFormSectionMarkup({title:column.label,fields:[
                        field({key:`override_${index}`,label:'Remplacer le filtre habituel',inputType:'checkbox',checked:Object.hasOwn(values,column.key),uncheckedValue:null}),
                        field({key:`value_${index}`,label:'Valeur à l’ouverture',value:values[column.key] || '',...(column.options?.length ? {inputType:'select',options:[{value:'',label:'Tout afficher'},...column.options.map(value=>({value,label:column.option_labels?.[value] || value}))]} : {})}),
                    ]})).join('')}${ui.createModalActionsMarkup({buttons:[{preset:'cancel'},{preset:'save',label:'Appliquer les filtres'}]})}</form>`});
                const filterForm = filterChild.body.querySelector('form');
                ui.formControls.createController({form:filterForm,onSubmit:()=>{
                    filters.set(module.code,Object.fromEntries(module.fields.filter((_column,index)=>filterForm.elements[`override_${index}`].checked).map((column,index)=>[column.key,filterForm.elements[`value_${module.fields.indexOf(column)}`].value])));
                    table.selectedRowKeys.add(module.code);table.render();filterChild.close('saved');
                }});
            }
            ui.formControls.createController({form,onSubmit:async()=>{
                const color=entity && !entity.color && form.elements.color.value==='#1f5fae' ? '' : form.elements.color.value;
                const edited = {code,label:form.elements.label.value.trim(),color,modules:table.getSelectedRows().map(row=>({module_code:row.code,filters:filters.get(row.code) || {}}))};
                await persist(entity ? documentState.entities.map(row=>row.code===code?edited:row) : [...documentState.entities,edited]);
                child.close('saved');
            }});
            table.render();
        }
        function render() {
            ui.shell.replaceContent(root,ui.treeView.buildSectionMarkup({title:'Entités et navigation',description:'Organisez les accès aux modules par entité, sans dupliquer les modules ni modifier les droits.',headId:'navigation-entities-head',bodyId:'navigation-entities-body',searchId:'navigation-entities-search',searchLabel:'Rechercher une entité',titleActionsMarkup:action({label:'Créer une entité',action:'navigation:entity:create',className:'toolbar-btn primary-btn'})+action({label:'Recharger',action:'navigation:refresh'})}));
            root.querySelector('[data-action="navigation:entity:create"]').addEventListener('click',()=>edit());
            root.querySelector('[data-action="navigation:refresh"]').addEventListener('click',async()=>{
                try {documentState=await requestJson('/admin/navigation/entities');catalog=documentState.catalog || [];render();}
                catch(error){ui.dialogs.reportActionError(error);}
            });
            root.querySelector('#navigation-entities-search').value = listState.query;
            class EntitiesTree extends Tree {}
            new EntitiesTree({headElement:root.querySelector('thead'),bodyElement:root.querySelector('tbody'),tableElement:root.querySelector('table'),searchInput:root.querySelector('#navigation-entities-search'),getSearchQuery:()=>listState.query,onSearchChanged:query=>{listState.query=query;},sortState:listState.sort,getRows:()=>documentState.entities,getRowKey:row=>row.code,searchText:row=>row.label,
                getColumns:()=>[{key:'label',label:'Entité',priority:'primary'},{key:'modules',label:'Modules',renderCell:row=>escape(row.modules.map(view=>catalog.find(module=>module.code===view.module_code)?.label || view.module_code).join(', ') || 'Aucun module affecté')},{key:'actions',label:'Actions',actions:true,sortable:false,hideable:false}],
                rowActions:([row])=>[{id:'edit',icon:'edit',label:'Modifier l’entité'},{id:'up',icon:'upload',label:'Monter',disabled:documentState.entities.indexOf(row)===0},{id:'down',icon:'download',label:'Descendre',disabled:documentState.entities.indexOf(row)===documentState.entities.length-1},{id:'delete',icon:'delete',label:'Supprimer l’entité',danger:true}],
                onTreeAction:async({actionId,rows:[row]})=>{
                    if(actionId==='edit')return edit(row);
                    if(actionId==='delete') {
                        if(await ui.dialogs.showConfirm({title:'Supprimer cette entité ?',message:'Les modules et leurs données seront conservés.',confirmLabel:'Supprimer',danger:true}))await persist(documentState.entities.filter(entity=>entity.code!==row.code));
                        return;
                    }
                    const next=documentState.entities.slice(), index=next.indexOf(row), target=index+(actionId==='up'?-1:1);
                    if(target>=0&&target<next.length){[next[index],next[target]]=[next[target],next[index]];await persist(next);}
                },
            }).render();
        }
        render();
    }
    window.NMPNavigationEntities = Object.freeze({mount});
})();
