/* Shared layout acceptance. Every action is intercepted in memory. */
exports.sheet=`
openModal('Fiche adaptative','<form class="modal-form"><div id="layout-fields" class="modal-grid">'+NMPSharedUi.createFieldMarkup({key:'layout_draft',label:'Nom',value:'Brouillon conserve'})+'</div><div id="layout-related"></div></form>',{inlineHost:'portal'});
`;
exports.check=async({scenario,width,evaluate,capture})=>{
 if(scenario==='monitoring-consumer') {
  await evaluate(`for(const cell of document.querySelectorAll('#monitoring-native-tree-body .shared-treeview-actions-cell')){
   const buttons=[...cell.querySelectorAll('button')];
   const hasRemote=Boolean(cell.querySelector('[data-tree-action^="remote:"]'));
   if(buttons.length!==(hasRemote?3:2)||cell.querySelector('.ui-action-btn-label'))throw Error('Monitoring actions are not icon-only');
   if(hasRemote&&!buttons[0].dataset.treeAction.startsWith('remote:'))throw Error('Remote action must come first');
   let previous=null;const c=cell.getBoundingClientRect();
   for(const button of buttons){const r=button.getBoundingClientRect();if(!button.getAttribute('aria-label')||r.left<c.left||r.right>c.right||previous&&r.left<previous.right&&r.top<previous.bottom)throw Error('Monitoring actions overlap or overflow');previous=r;}
  }`);
  await capture('actions');
  return {monitoringActionsContained:true,accessibleIconOnlyActions:true};
 }
 if(scenario!=='adaptive-sheet')return null;
 const geometry=()=>evaluate(`(()=>{const r=appModalPanel.getBoundingClientRect();if(appModalBody.scrollWidth>appModalBody.clientWidth+1||r.right>innerWidth+1||r.left<0)throw Error('Sheet overflow');return r.width;})()`);
 const compact=await geometry();
 if(Math.abs(compact-Math.min(width,560))>1)throw Error('Simple sheet is not compact');
 await evaluate(`const fields=document.getElementById('layout-fields');for(let i=0;i<9;i++)fields.insertAdjacentHTML('beforeend',NMPSharedUi.createFieldMarkup({key:'extra_'+i,label:'Champ '+(i+1),value:'Valeur de demonstration'}));`);
 const form=await geometry();
 if(width>960&&form<=compact)throw Error('Dense form did not expand');
 await capture('form');
 await evaluate(`document.getElementById('layout-related').innerHTML=NMPSharedUi.treeView.buildSectionMarkup({title:'Equipements lies',headId:'layout-head',bodyId:'layout-body'});
 window.layoutClicks=[];
 window.layoutTree=new NMPSharedUi.treeView.SharedTreeView({headElement:document.getElementById('layout-head'),bodyElement:document.getElementById('layout-body'),tableElement:document.getElementById('layout-body').closest('table'),renderHead:true,
 getColumns:()=>[{key:'name',label:'Nom',priority:'primary'},{key:'site',label:'Site'},{key:'description',label:'Description'},{key:'actions',label:'Actions',actions:true,sortable:false,hideable:false}],
 getRows:()=>[{id:1,name:'Poste de demonstration',site:'Site principal',description:'Equipement rattache a la fiche'}],getRowKey:row=>String(row.id),
 rowActions:[{id:'open',icon:'edit',label:'Ouvrir cet equipement dans son module'},{id:'delete',icon:'delete',label:'Retirer cet equipement',disabled:true}],onTreeAction:({actionId})=>layoutClicks.push(actionId)});layoutTree.render();`);
 const tree=await geometry();
 if(width>960&&tree<=form)throw Error('Embedded TreeView did not expand sheet: '+JSON.stringify(await evaluate(`({form:${form},tree:${tree},html:document.getElementById('layout-related').outerHTML.slice(0,600),matched:appModalPanel.matches(':has(:is(.shared-treeview-section, .shared-treeview-table, .shared-treeview-wrap):not([hidden], [hidden] *, details:not([open]) *))'),hidden:document.getElementById('layout-body').closest('[hidden]')?.outerHTML.slice(0,200),width:getComputedStyle(appModalPanel).getPropertyValue('--sheet-content-width')})`)));
 await evaluate(`document.querySelector('[data-tree-action="delete"]').click();document.querySelector('[data-tree-action="open"]').click();`);
 await evaluate(`if(layoutClicks.join(',')!=='open')throw Error('Disabled action was dispatched');if(document.querySelector('[name="layout_draft"]').value!=='Brouillon conserve')throw Error('Resize lost draft');`);
 await capture('tree');
 await evaluate(`document.getElementById('layout-related').hidden=true;`);
 if(Math.abs(await geometry()-form)>1)throw Error('Hidden table still expands the sheet');
 await evaluate(`const related=document.getElementById('layout-related');related.hidden=false;const details=document.createElement('details');details.id='layout-disclosure';const summary=document.createElement('summary');summary.textContent='Relations';details.append(summary,...related.childNodes);related.append(details);`);
 if(Math.abs(await geometry()-form)>1)throw Error('Collapsed table still expands the sheet');
 await evaluate(`document.getElementById('layout-disclosure').open=true;`);
 if(Math.abs(await geometry()-tree)>1)throw Error('Opening a section did not expand the sheet');
 await evaluate(`window.layoutChild=NMPSharedUi.shell.createChildModal({title:'Fiche enfant avec tableau',bodyMarkup:'<form>'+NMPSharedUi.treeView.buildSectionMarkup({title:'Relations'})+'</form>'});const panel=document.querySelector('[data-shared-child-modal] .app-modal-panel');if(panel.getBoundingClientRect().width!==appModalPanel.getBoundingClientRect().width)throw Error('Child sheet does not inherit sizing');layoutChild.close();layoutTree.destroy();document.getElementById('layout-related').replaceChildren();`);
 const restoredForm=await geometry();
 if(Math.abs(restoredForm-form)>1)throw Error('Removing TreeView did not restore form width');
 await evaluate(`document.querySelectorAll('#layout-fields > :not(:first-child)').forEach(node=>node.remove());`);
 if(Math.abs(await geometry()-compact)>1)throw Error('Simple form width not restored');
 return {compact,form,tree,dynamicContentSizing:true,draftPreserved:true,childInheritsSizing:true,disabledActionsRespected:true};
};
