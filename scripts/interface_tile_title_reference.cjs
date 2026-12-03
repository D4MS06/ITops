/* Shared tile typography; no API mutations or real session. */
exports.seed=`
const row=state.moduleAccess.find(row=>row.code==='service_demo');row.label='Commandes informatiques';row.icon='shopping-cart';row.color='#8492a6';
portalOverviewSummary={'entity:mairie:service_demo':{status:'ready',total:6,indicators:[]}};
renderModuleCards(state.moduleAccess);await ensurePortalDashboardEditor().refresh();ensurePortalDashboardEditor().setSection('mairie');
window.titleGridNormalWidth=cardsGrid.clientWidth;
cardsGrid.style.width='240px';cardsGrid.style.maxWidth='100%';
await document.fonts.ready;
`;
exports.check=async({scenario,evaluate:runtimeEvaluate,waitUntil,capture})=>{
 if(scenario!=='tile-titles')return null;
 const evaluate=source=>runtimeEvaluate(`(async()=>{${source}})()`);
 const fits=`(()=>{const title=document.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"] .dash-card-title');return title.clientWidth>0&&title.scrollWidth<=title.clientWidth&&parseFloat(getComputedStyle(title).fontSize)<parseFloat(getComputedStyle(document.documentElement).fontSize);})()`;
 await waitUntil(fits);
 await evaluate(`const title=document.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"] .dash-card-title');if(title.textContent!=='Commandes informatiques'||title.title!==title.textContent||getComputedStyle(title).whiteSpace!=='nowrap')throw Error('Title was truncated or lost its accessible full text');const range=document.createRange();range.selectNodeContents(title);if(range.getBoundingClientRect().height>parseFloat(getComputedStyle(title).fontSize)*1.6)throw Error('Compact title wraps');window.compactTitleSize=parseFloat(getComputedStyle(title).fontSize);`);
 await capture('compact');
 await evaluate(`cardsGrid.style.width=Math.min(980,titleGridNormalWidth)+'px';`);
 await waitUntil(`(()=>{const title=document.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"] .dash-card-title');return !title.style.fontSize&&title.scrollWidth<=title.clientWidth;})()`);
 await capture('large');
 await evaluate(`const title=document.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"] .dash-card-title');title.textContent='Gestion des commandes et des équipements informatiques';`);
 await waitUntil(fits);
 await evaluate(`const title=document.querySelector('[data-dashboard-card-id="entity:mairie:service_demo"] .dash-card-title');if(title.title!==title.textContent)throw Error('Tooltip did not follow renamed title');ensurePortalDashboardEditor().setSection('ecole');ensurePortalDashboardEditor().setSection('mairie');`);
 await waitUntil(fits);
 await capture('renomme');
 return {singleLine:true,shrinksToAvailableWidth:true,restoresCssFontSize:true,renameObserved:true,hiddenThenShown:true,fullTextPreserved:true,loadedFontMeasured:true};
};
