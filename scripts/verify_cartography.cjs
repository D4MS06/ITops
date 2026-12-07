/* Real Cesium/WebGL on an isolated local fixture, without an ITops session. */
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const manifestPath=path.join(root,'.map-data','manifest.json');
const backgrounds=fs.existsSync(manifestPath)?JSON.parse(fs.readFileSync(manifestPath,'utf8')).layers.map(layer=>({...layer,url:'cartography-data/'+layer.url})):[];
const boundary=backgrounds.length?{url:'cartography-data/'+backgrounds[0].url.split('/')[1]+'/commune.geojson',label:'Limite communale',color:'#e5641b'}:null;
const html = `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/web/app.css">
<script src="/web/shared_api.js"></script><script src="/web/shared_icons.js"></script><script src="/web/shared_ui.js"></script><script src="/web/shared_cartography.js"></script>
<main id="host"></main><script>
window.mapInputs={};
document.addEventListener('load',event=>{
 if(event.target.tagName!=='SCRIPT'||!event.target.src.endsWith('/Cesium.js'))return;
 const original=Cesium.ScreenSpaceEventHandler.prototype.setInputAction;
 Cesium.ScreenSpaceEventHandler.prototype.setInputAction=function(fn,type,...rest){window.mapInputs[type]=fn;return original.call(this,fn,type,...rest)};
 const render=Cesium.Scene.prototype.render;
 Cesium.Scene.prototype.render=function(...args){window.fixtureScene=this;return render.apply(this,args)};
},true);
const feature = (id, longitude=7.13) => ({type:'Feature',id,geometry:{type:'Point',coordinates:[longitude,43.63]},properties:{record_id:id,label:'Fixture '+id,category:'Démonstration'}});
window.data={type:'FeatureCollection',features:[feature('a'),feature('b',7.14)],metadata:{missing:1,invalid:0,loaded_at:'fixture'}};
window.data.backgrounds=${JSON.stringify(backgrounds)};
window.data.boundary=${JSON.stringify(boundary)};
window.data.view_bounds=${fs.existsSync(manifestPath)?JSON.stringify(JSON.parse(fs.readFileSync(manifestPath,'utf8')).view_bounds || null):'null'};
window.data.items=[...data.features.map(f=>({id:f.id,...f.properties,location:'located'})),{id:'missing',record_id:'missing',label:'Sans position',location:'missing'}];
window.data.items[0].summary=[{label:'Matricule',value:'FIXTURE-001'},{label:'Statut',value:'Actif'}];
document.getElementById('host').innerHTML=NMPSharedCartography.markup();
window.controller=NMPSharedCartography.createController({root:document.querySelector('.shared-cartography'),load:async()=>{if(window.failure)throw Error('fixture error');return window.data;},openRecord:async id=>{window.opened=id},onInventory:()=>{}});
controller.ready.then(()=>{window.ready=true});
</script>`;
const server = http.createServer((req,res)=>{
    if(req.url==='/'){res.setHeader('Content-Type','text/html');return res.end(html);}
    const map=req.url.startsWith('/web/cartography-data/');
    const allowed=map?path.join(root,'.map-data'):path.join(root,'monitoring','web');
    const file = path.resolve(allowed,decodeURIComponent(req.url.split('?')[0]).replace(map?/^\/web\/cartography-data\//:/^\/web\//,''));
    if(!file.startsWith(allowed+path.sep) || !fs.existsSync(file)){res.writeHead(404);return res.end();}
    res.setHeader('Content-Type',({'.js':'text/javascript','.css':'text/css','.json':'application/json','.geojson':'application/geo+json','.png':'image/png','.jpg':'image/jpeg','.wasm':'application/wasm'})[path.extname(file)] || 'application/octet-stream');
    fs.createReadStream(file).pipe(res);
});
(async()=>{
    let chrome, socket;
    try {
        await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
        const origin=`http://127.0.0.1:${server.address().port}`;
        const profile=path.join(root,'.cache','cesium','browser-'+Date.now());
        chrome=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--use-angle=swiftshader','--enable-unsafe-swiftshader','--no-first-run',`--user-data-dir=${profile}`,'--remote-debugging-port=0','about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
        const endpoint=await new Promise((resolve,reject)=>{let log='';chrome.stderr.on('data',d=>{log+=d;const match=log.match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match)resolve(match[1]);});chrome.on('error',reject);setTimeout(()=>reject(Error('Chrome timeout')),15000).unref();});
        socket=new WebSocket(endpoint);await new Promise(resolve=>socket.addEventListener('open',resolve,{once:true}));
        let next=0;const pending=new Map(),external=[],errors=[];
        socket.addEventListener('message',e=>{const message=JSON.parse(e.data);if(message.id){const p=pending.get(message.id);pending.delete(message.id);message.error?p.reject(Error(message.error.message)):p.resolve(message.result);}else if(message.method==='Network.requestWillBeSent'&&!message.params.request.url.startsWith(origin)&&/^https?:/.test(message.params.request.url))external.push(message.params.request.url);else if(message.method==='Runtime.exceptionThrown')errors.push(message.params.exceptionDetails.text);});
        const call=(method,params={},sessionId)=>new Promise((resolve,reject)=>{const id=++next;pending.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})}));});
        const {targetInfos}=await call('Target.getTargets');const {sessionId}=await call('Target.attachToTarget',{targetId:targetInfos.find(t=>t.type==='page').targetId,flatten:true});
        await call('Network.enable',{},sessionId);await call('Runtime.enable',{},sessionId);
        await call('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false},sessionId);
        await call('Page.navigate',{url:origin},sessionId);
        const evaluate=async expression=>{const result=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true},sessionId);if(result.exceptionDetails)throw Error(JSON.stringify(result.exceptionDetails));return result.result.value;};
        const settleImagery=()=>evaluate(`new Promise((resolve,reject)=>{
            const deadline=setTimeout(()=>{remove?.();reject(Error('Local imagery did not settle'))},15000);
            const scene=window.fixtureScene;let frames=0;
            const remove=scene.postRender.addEventListener(()=>{frames=scene.globe.tilesLoaded?frames+1:0;if(frames>=2){clearTimeout(deadline);remove();resolve(true)}else scene.requestRender()});scene.requestRender();
        })`);
        for(let i=0;i<100;i++){if(await evaluate('window.ready===true'))break;await new Promise(r=>setTimeout(r,200));}
        assert.equal(await evaluate('window.ready'),true);
        const distance=await evaluate('window.fixtureScene.camera.positionCartographic.height');
        await evaluate(`document.querySelector('[data-action="map:zoom-in"]').click()`);
        assert.ok(await evaluate('window.fixtureScene.camera.positionCartographic.height')<distance);
        await evaluate(`document.querySelector('[data-action="map:zoom-out"]').click()`);
        await evaluate(`document.querySelector('[data-action="map:zoom-in"]').click();document.querySelector('[data-action="map:vertical"]').click()`);
        assert.ok(Math.abs((await evaluate('window.fixtureScene.camera.positionCartographic.height'))-distance)<1,'Vertical view must restore the initial town framing after zooming');
        assert.match(await evaluate('document.querySelector("[data-map-legend]").textContent'),/Équipements/,await evaluate('document.querySelector("[data-feedback]").textContent'));
        if(backgrounds.length){
            assert.equal(await evaluate('window.fixtureScene.imageryLayers.length'),2);
            assert.equal(await evaluate('window.fixtureScene.imageryLayers.get(1).isBaseLayer()'),false);
            assert.ok(await evaluate('Math.abs(window.fixtureScene.camera.pitch+Math.PI/2)<0.01'));
            assert.equal(await evaluate('document.querySelector("[name=map_background]").value'),'photo');
            await evaluate(`new Promise((resolve,reject)=>{const end=performance.now()+10000;function check(){if(document.querySelector('[data-map-legend]').textContent.includes('Limite communale'))return resolve();if(performance.now()>end)return reject(Error('Local boundary missing'));requestAnimationFrame(check)}check()})`);
            await settleImagery();
            const overview=await call('Page.captureScreenshot',{format:'png'},sessionId);
            fs.writeFileSync(path.join(root,'.cache','cesium','cartography-territory-1440.png'),Buffer.from(overview.data,'base64'));
            await evaluate(`document.querySelector('[name=map_background]').value='plan';document.querySelector('[name=map_background]').dispatchEvent(new Event('change',{bubbles:true}))`);
            await settleImagery();
            assert.equal(await evaluate('window.fixtureScene.imageryLayers.get(1).isBaseLayer()'),false);
            const plan=await call('Page.captureScreenshot',{format:'png'},sessionId);
            fs.writeFileSync(path.join(root,'.cache','cesium','cartography-plan-1440.png'),Buffer.from(plan.data,'base64'));
            assert.equal(await evaluate('document.querySelector("[name=map_background]").options.length'),2);
            assert.match(await evaluate('document.querySelector("[data-map-layer-status]").textContent'),/Fond local/);
            await evaluate(`document.querySelector('[name=map_background]').value='photo';document.querySelector('[name=map_background]').dispatchEvent(new Event('change',{bubbles:true}))`);
            assert.match(await evaluate('document.querySelector("[data-map-layer-status]").textContent'),/Vue aérienne/);
        }
        assert.ok(await evaluate(`Boolean(document.querySelector('[name=map_equipment]').compareDocumentPosition(document.querySelector('[name=map_search]')) & Node.DOCUMENT_POSITION_FOLLOWING)`));
        assert.equal(await evaluate(`(()=>{const panel=document.createElement('div');panel.innerHTML='<header class="app-modal-head"><span></span><button>Fermer</button></header>';panel.dataset.presentation='workspace';const modal=NMPSharedUi.shell.createModalController({modal:panel,panelNode:panel});modal.setWorkspaceActions([{id:'map',label:'Cartographie 3D',primary:true}],()=>{});return panel.querySelector('[data-workspace-action="map"]').classList.contains('primary-btn')})()`),true);
        await evaluate(`(()=>{const original=Cesium.Scene.prototype.pick;try{Cesium.Scene.prototype.pick=()=>({id:{id:'a'}});mapInputs[Cesium.ScreenSpaceEventType.MOUSE_MOVE]({endPosition:{x:20,y:20}});mapInputs[Cesium.ScreenSpaceEventType.LEFT_CLICK]({position:{x:20,y:20}})}finally{Cesium.Scene.prototype.pick=original}})()`);
        assert.equal(await evaluate('window.opened'),'a');
        await evaluate(`(()=>{const original=Cesium.Scene.prototype.pick;try{Cesium.Scene.prototype.pick=()=>({id:{id:'a'}});mapInputs[Cesium.ScreenSpaceEventType.MOUSE_MOVE]({endPosition:{x:20,y:20}})}finally{Cesium.Scene.prototype.pick=original}})()`);
        assert.match(await evaluate('document.querySelector(".shared-record-preview").textContent'),/FIXTURE-001/);
        assert.equal(await evaluate('document.querySelector(".shared-record-preview").getAttribute("aria-hidden")'),'false');
        const anchor=await evaluate(`document.querySelector('.shared-record-preview').style.left`);
        await evaluate(`(()=>{const original=Cesium.Scene.prototype.pick;try{Cesium.Scene.prototype.pick=()=>({id:{id:'a'}});mapInputs[Cesium.ScreenSpaceEventType.MOUSE_MOVE]({endPosition:{x:24,y:24}})}finally{Cesium.Scene.prototype.pick=original}})()`);
        assert.equal(await evaluate(`document.querySelector('.shared-record-preview').style.left`),anchor);
        await evaluate(`(()=>{const original=Cesium.Scene.prototype.pick;try{Cesium.Scene.prototype.pick=()=>undefined;const panel=document.querySelector('.shared-record-preview');mapInputs[Cesium.ScreenSpaceEventType.MOUSE_MOVE]({endPosition:{x:parseFloat(panel.style.left)+10,y:parseFloat(panel.style.top)+10}})}finally{Cesium.Scene.prototype.pick=original}})()`);
        assert.equal(await evaluate('document.querySelector(".shared-record-preview").getAttribute("aria-hidden")'),'false');
        assert.notEqual(await evaluate('getComputedStyle(document.querySelector(".shared-record-preview")).transitionDuration'),'0s');
        await call('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]},sessionId);
        assert.equal(await evaluate('getComputedStyle(document.querySelector(".shared-record-preview")).transitionDuration'),'0s');
        await call('Emulation.setEmulatedMedia',{features:[]},sessionId);
        await evaluate(`document.querySelector('[data-map-canvas]').dispatchEvent(new Event('pointerleave'))`);
        assert.equal(await evaluate('document.querySelector(".shared-record-preview").getAttribute("aria-hidden")'),'true');
        assert.match(await evaluate('document.querySelector("[data-map-count]").textContent'),/2 géolocalisé/);
        assert.equal(await evaluate('document.querySelector("[name=map_equipment]").options.length'),4);
        await evaluate(`document.querySelector('[name=map_equipment]').value='a';document.querySelector('[name=map_equipment]').dispatchEvent(new Event('change',{bubbles:true}))`);
        assert.equal(await evaluate('document.querySelector("[data-map-selection]").hidden'),false);
        assert.match(await evaluate('document.querySelector("[data-map-label]").textContent'),/Fixture a/);
        await evaluate(`document.querySelector('[name=map_search]').value='Fixture a';document.querySelector('[name=map_search]').dispatchEvent(new Event('input',{bubbles:true}))`);
        assert.equal(await evaluate('document.querySelector("[name=map_equipment]").options.length'),2);
        await evaluate(`document.querySelector('[name=map_search]').value='';document.querySelector('[name=map_search]').dispatchEvent(new Event('input',{bubbles:true}))`);
        for(const [width,height] of [[1440,900],[390,844]]){
            await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false},sessionId);
            assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'),true);
            assert.ok(await evaluate('document.querySelector("[data-map-canvas]").getBoundingClientRect().width')<=1180);
            assert.ok(await evaluate('document.querySelector("[data-map-canvas]").getBoundingClientRect().height')<=620);
            assert.equal(await evaluate('document.querySelector(".shared-cartography-scene-header")'),null);
            assert.equal(await evaluate('getComputedStyle(document.querySelector(".shared-cartography-scene")).borderRadius'),'0px');
            assert.equal(await evaluate('getComputedStyle(document.querySelector(".shared-cartography-scene")).boxShadow'),'none');
            assert.notEqual(await evaluate('getComputedStyle(document.querySelector("[data-map-canvas]")).borderTopLeftRadius'),'0px');
            assert.equal(await evaluate('document.querySelector("[data-map-credits]").querySelectorAll("img").length'),0);
            assert.match(await evaluate('document.querySelector("[data-map-credits]").textContent'),/CesiumJS/);
            assert.equal(await evaluate(`(()=>{const credit=document.querySelector('[data-map-credits]').getBoundingClientRect();const caption=document.querySelector('.shared-cartography-scene-caption').getBoundingClientRect();return credit.left>=caption.left&&credit.right<=caption.right&&credit.top>=caption.top&&credit.bottom<=caption.bottom})()`),true);
            if(backgrounds.length)assert.match(await evaluate('document.querySelector("[data-map-credits]").textContent'),/IGN/);
            const searchWidth=await evaluate('document.querySelector("[name=map_search]").getBoundingClientRect().width');
            assert.ok(searchWidth<=(width>640?321:width),`Search width ${searchWidth} at viewport ${width}`);
            if(backgrounds.length)await settleImagery();
            const screenshot=await call('Page.captureScreenshot',{format:'png'},sessionId);
            fs.writeFileSync(path.join(root,'.cache','cesium',`cartography-${width}.png`),Buffer.from(screenshot.data,'base64'));
            const light=await evaluate('getComputedStyle(document.querySelector(".shared-cartography-scene-caption")).backgroundColor');
            await evaluate('document.documentElement.dataset.uiTheme="dark"');
            assert.notEqual(await evaluate('getComputedStyle(document.querySelector(".shared-cartography-scene-caption")).backgroundColor'),light);
            const dark=await call('Page.captureScreenshot',{format:'png'},sessionId);
            fs.writeFileSync(path.join(root,'.cache','cesium',`cartography-dark-${width}.png`),Buffer.from(dark.data,'base64'));
            await evaluate('document.documentElement.dataset.uiTheme="light"');
        }
        await evaluate(`(async()=>{window.data.features=[feature('b',7.15),feature('c')];delete window.data.items;await controller.refresh()})()`);
        assert.match(await evaluate('document.querySelector("[data-map-count]").textContent'),/2 géolocalisé/);
        await evaluate('(async()=>{window.failure=true;await controller.refresh()})()');
        assert.match(await evaluate('document.querySelector("[data-feedback]").textContent'),/conservées/);
        await evaluate('NMPSharedUi.shell.replaceContent(document.getElementById("host"),"<p>Fermé</p>")');
        assert.equal(await evaluate('document.querySelectorAll("canvas").length'),0);
        assert.deepEqual(external,[]);assert.deepEqual(errors,[]);
        console.log('Cesium réel : chargement local, WebGL, actualisation, erreur conservant les données et destruction OK ; aucun appel tiers.');
    } finally {socket?.close();chrome?.kill();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
