const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function fixture(load, {missingCesium = false, subscribe} = {}) {
    let viewer, picker;
    const previewState={};
    const node=()=>({value:'',hidden:false,disabled:false,textContent:'',events:{},addEventListener(k,fn){this.events[k]=fn;},removeEventListener(k){delete this.events[k];}});
    const nodes=new Map();const root={events:{},querySelector:s=>{if(!nodes.has(s))nodes.set(s,node());return nodes.get(s);},addEventListener(k,fn){this.events[k]=fn;},removeEventListener(k){delete this.events[k];}};
    class Viewer {
        constructor(_root, options){viewer=this;this.options=options;this.rows=new Map();this.zoomCalls=0;this.scene={screenSpaceCameraController:{minimumZoomDistance:50,maximumZoomDistance:5000},globe:{},canvas:node(),requestRender(){},pick:()=>this.picked};this.camera={positionCartographic:{height:1000},zoomIn:distance=>{this.camera.positionCartographic.height-=distance;},zoomOut:distance=>{this.camera.positionCartographic.height+=distance;},setView:options=>{this.viewOptions=options;},moveStart:{addEventListener:()=>()=>{}}};
            this.entities={add:e=>{this.rows.set(e.id,e);return e;},remove:e=>this.rows.delete(e.id)};}
        get imageryLayers(){return {addImageryProvider:provider=>{this.provider=provider;return provider;},remove(){}};}
        zoomTo(rows){this.zoomCalls++;this.zoomTarget=rows;}
        destroy(){this.destroyed=true;}
    }
    const C={Viewer,Ion:{},EllipsoidTerrainProvider:class{},ScreenSpaceEventHandler:class{constructor(){picker=this;this.handlers={};}setInputAction(fn,key){this.handlers[key]=fn;}destroy(){}},
        CreditDisplay:{},Credit:class{constructor(html,showOnScreen){Object.assign(this,{html,showOnScreen});}},
        Rectangle:{fromDegrees:(...bounds)=>bounds},UrlTemplateImageryProvider:class{constructor(options){Object.assign(this,options);this.errorEvent={addEventListener:()=>()=>{}};}},
        WebMercatorTilingScheme:class{},SingleTileImageryProvider:class{constructor(options){Object.assign(this,options);}},
        ScreenSpaceEventType:{LEFT_CLICK:1,MOUSE_MOVE:2},Cartesian3:{fromDegrees:(x,y)=>[x,y]},Cartesian2:class{},
        Color:{GRAY:'gray',WHITE:'white',fromCssColorString:color=>color},HeadingPitchRange:class{},Math:{toRadians:x=>x}};
    const window={Cesium:C,NMPSharedUi:{createFieldMarkup:spec=>JSON.stringify(spec),formControls:{setFeedbackState:(n,o)=>{n.textContent=o.message;}},shell:{createLegendMarkup:items=>JSON.stringify(items),createRecordPreviewMarkup:spec=>JSON.stringify(spec),createRecordPreview:()=>({containsPointer:p=>previewState.visible && p.x>0 && p.y>0,show:record=>{previewState.record=record;previewState.visible=true;},hide:()=>{previewState.visible=false;},destroy:()=>{previewState.destroyed=true;}}),replaceContent:(n,markup)=>{n.markup=markup;},registerViewDisposer:()=>()=>{}}}};
    window.NMPSharedApi={escapeHtml:value=>value};
    if(missingCesium)delete window.Cesium;
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_cartography.js'),'utf8'),{window,document:{currentScript:{src:'http://local/web/shared_cartography.js'},head:{append:node=>node.onerror?.()},createElement:()=>({remove(){},getContext:()=>({fillRect(){}}),toDataURL:()=>"data:image/png;base64,fixture"})},URL});
    const opened=[];
    const controller=window.NMPSharedCartography.createController({root,load,subscribe,openRecord(id){opened.push(id);},onInventory(){}});
    return {controller,get viewer(){return viewer;},get picker(){return picker;},previewState,root,opened,validate:window.NMPSharedCartography.validateCollection};
}
const feature=(id,x=7.13)=>({type:'Feature',id,geometry:{type:'Point',coordinates:[x,43.63]},properties:{record_id:id,label:id}});
const collection=features=>({type:'FeatureCollection',features,metadata:{missing:0,invalid:0,loaded_at:'fixture'}});

test('missing server assets report dependency repair without blaming workstation WebGL',async()=>{
    const f=fixture(async()=>collection([]),{missingCesium:true});
    await f.controller.ready;
    const feedback=f.root.querySelector('[data-feedback]').textContent;
    assert.match(feedback,/ressources Cesium locales.*dépendances ITops/);
    assert.doesNotMatch(feedback,/install_cesium.ps1|WebGL/);
    f.controller.destroy();
});

test('module changes during a map load queue one refresh and unsubscribe on close',async()=>{
    let notify, release, calls=0;
    const f=fixture(async()=>{
        calls++;
        if(calls===2)await new Promise(resolve=>{release=resolve;});
        return collection([feature(calls===3?'current':'old')]);
    },{subscribe(fn){notify=fn;return ()=>{notify=null;};}});
    await f.controller.ready;
    const pending=notify();
    notify();notify();
    release();
    await pending;
    await new Promise(resolve=>setImmediate(resolve));
    assert.equal(calls,3);
    assert.equal(f.viewer.rows.has('current'),true);
    assert.equal(f.viewer.zoomCalls,1);
    f.controller.destroy();
    assert.equal(notify,null);
});

test('refresh reconciles stable ids and positions without moving the camera; invalid replies retain the snapshot',async()=>{
    let data=collection([feature('a'),feature('b')]);const f=fixture(async()=>data);await f.controller.ready;
    const b=f.viewer.rows.get('b');assert.equal(f.viewer.zoomCalls,1);
    assert.equal(f.viewer.options.baseLayer,false);assert.equal(f.viewer.options.geocoder,false);
    data=collection([feature('b',7.15),feature('c')]);await f.controller.refresh();
    assert.equal(f.viewer.rows.size,2);assert.equal(f.viewer.rows.has('a'),false);assert.equal(f.viewer.rows.get('b'),b);
    assert.deepEqual(Array.from(b.position),[7.15,43.63]);assert.equal(f.viewer.zoomCalls,1);
    data=collection([feature('d'),feature('d')]);await f.controller.refresh();
    assert.equal(f.viewer.rows.has('b'),true);assert.equal(f.viewer.rows.has('d'),false);
    assert.match(f.root.querySelector('[data-feedback]').textContent,/conservées/);
    f.controller.destroy();assert.equal(f.viewer.destroyed,true);
});

test('default aerial framing stays vertical and refresh applies configured colours without resetting the camera',async()=>{
    const data=collection([feature('a')]);
    data.view_bounds=[7.048569,43.614898,7.148305,43.679063];
    data.backgrounds=[{id:'photo',label:'Vue aerienne IGN',url:'cartography-data/test/photo/{z}/{x}/{y}.jpg',bounds:[7,43,8,44],minimumLevel:10,maximumLevel:16}];
    data.features[0].properties.color='#84cc16';
    const f=fixture(async()=>data);await f.controller.ready;
    assert.deepEqual(Array.from(f.viewer.viewOptions.destination),data.view_bounds);
    assert.equal(f.viewer.viewOptions.orientation.pitch,-90);
    assert.equal(f.viewer.rows.get('a').point.color,'#84cc16');
    assert.match(f.viewer.provider.url,/photo/);
    const view=f.viewer.viewOptions;
    data.features[0].properties.color='#ef4444';await f.controller.refresh();
    assert.equal(f.viewer.rows.get('a').point.color,'#ef4444');
    assert.equal(f.viewer.viewOptions,view);
    f.viewer.viewOptions={destination:[0,0,1,1]};
    await f.root.events.click({target:{closest:()=>({dataset:{action:'map:vertical'}})}});
    assert.deepEqual(Array.from(f.viewer.viewOptions.destination),data.view_bounds);
    assert.equal(f.viewer.viewOptions.orientation.pitch,-90);
    assert.equal(f.viewer.zoomCalls,0);
    f.controller.destroy();
});

test('destroying during a load prevents publishing into a removed workspace',async()=>{
    let resolve;const f=fixture(()=>new Promise(r=>{resolve=r;}));
    await new Promise(r=>setImmediate(r));f.controller.destroy();resolve(collection([feature('late')]));await f.controller.ready;
    assert.equal(f.viewer.rows.size,0);assert.equal(f.viewer.destroyed,true);
});

test('refresh rebuilds the visible equipment index and keeps the active search', async()=>{
    let data=collection([feature('a'),feature('b')]);
    const f=fixture(async()=>data);
    await f.controller.ready;
    const search=f.root.querySelector('[name="map_search"]');
    search.value='A';
    search.events.input();
    f.viewer.picked={id:{id:'b'}};
    f.picker.handlers[1]({position:{x:1,y:2}});
    assert.deepEqual(f.opened,[]);
    data=collection([feature('b')]);
    data.features[0].properties.label='Avenue 2';
    data.features[0].properties.record_id='updated';
    await f.controller.refresh();
    assert.equal(f.viewer.rows.get('b').show,true);
    f.picker.handlers[2]({endPosition:{x:1,y:2}});
    assert.equal(f.previewState.record.title,'Avenue 2');
    f.picker.handlers[1]({position:{x:1,y:2}});
    assert.deepEqual(f.opened,['updated']);
    f.controller.destroy();
});

test('equipment list filters names, focuses a marker and keeps non-geolocated records consultable',async()=>{
    const data=collection([feature('b'),feature('a')]);
    data.items=[{id:'b',record_id:'b',label:'b',location:'located'},{id:'missing',record_id:'m',label:'Sans position',location:'missing'},{id:'a',record_id:'a',label:'a',location:'located'}];
    const f=fixture(async()=>data);await f.controller.ready;
    const picker=()=>JSON.parse(f.root.querySelector('[data-map-picker]').markup);
    assert.deepEqual(picker().options.map(o=>o.value),['','a','b','missing']);
    assert.equal(f.viewer.rows.get('a').label.show,false);
    const select=f.root.querySelector('[name="map_equipment"]');select.value='a';
    await f.root.events.change({target:select});
    assert.equal(f.viewer.zoomTarget[0].id,'a');assert.equal(f.viewer.rows.get('a').label.show,true);
    select.value='missing';const before=f.viewer.zoomCalls;await f.root.events.change({target:select});
    assert.equal(f.viewer.zoomCalls,before);assert.match(f.root.querySelector('[data-map-label]').textContent,/sans position GPS/);
    await f.root.events.click({target:{closest:()=>({dataset:{action:'map:record'}})}});assert.deepEqual(f.opened,['m']);
    const search=f.root.querySelector('[name="map_search"]');search.value='b';search.events.input();
    assert.deepEqual(picker().options.map(o=>o.value),['','b']);assert.equal(f.viewer.rows.get('a').show,false);
    assert.equal(f.root.querySelector('[data-map-selection]').hidden,true);
    f.controller.destroy();
});

test('hover previews the record and one marker click opens consultation',async()=>{
    const data=collection([feature('a')]);data.features[0].properties.summary=[{label:'Statut',value:'Actif'}];
    const f=fixture(async()=>data);await f.controller.ready;
    f.viewer.picked={id:{id:'a'}};f.picker.handlers[2]({endPosition:{x:12,y:15}});
    assert.equal(f.previewState.visible,true);assert.equal(f.previewState.record.fields[0].value,'Actif');
    f.viewer.picked=undefined;f.picker.handlers[2]({endPosition:{x:20,y:20}});
    assert.equal(f.previewState.visible,true);
    f.viewer.picked={id:{id:'a'}};
    f.picker.handlers[1]({position:{x:12,y:15}});
    assert.deepEqual(f.opened,['a']);assert.equal(f.previewState.visible,false);
    await new Promise(r=>setImmediate(r));
    f.viewer.picked=undefined;f.picker.handlers[2]({endPosition:{x:0,y:0}});
    assert.equal(f.previewState.visible,false);f.picker.handlers[1]({position:{x:0,y:0}});
    assert.deepEqual(f.opened,['a']);f.controller.destroy();assert.equal(f.previewState.destroyed,true);
});

test('shared record preview escapes titles, labels and values',()=>{
    const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');
    const markup=loadSharedUi().shell.createRecordPreviewMarkup({title:'<img onerror=alert(1)>',fields:[{label:'<b>',value:'<script>bad()</script>'}]});
    assert.ok(!markup.includes('<script>'));assert.ok(!markup.includes('<img '));assert.match(markup,/&lt;script&gt;/);
});

test('local backgrounds switch without moving the camera and reject remote providers',async()=>{
    const data=collection([feature('a')]);
    data.backgrounds=['plan','photo'].map(id=>({id,label:id,url:`cartography-data/test/${id}/{z}/{x}/{y}.png`,bounds:[7,43,8,44],minimumLevel:12,maximumLevel:16}));
    const f=fixture(async()=>data);await f.controller.ready;
    const before=f.viewer.zoomCalls;
    assert.match(f.viewer.provider.url,/http:\/\/local\/web\/cartography-data\/test\/photo/);
    assert.equal(f.viewer.viewOptions.orientation.pitch,-90);
    const select=f.root.querySelector('[name="map_background"]');select.value='plan';await f.root.events.change({target:select});
    assert.match(f.viewer.provider.url,/plan/);assert.equal(f.viewer.zoomCalls,before);
    await f.controller.refresh();assert.match(f.viewer.provider.url,/plan/);assert.equal(f.viewer.zoomCalls,before);
    data.backgrounds[0].url='https://example.test/{z}/{x}/{y}.png';
    assert.throws(()=>f.validate(data),/Fond local/);f.controller.destroy();
});

test('shared map legend escapes labels and rejects CSS injection in colors',()=>{
    const {loadSharedUi}=require('./shared_ui_test_helpers.cjs');
    const markup=loadSharedUi().shell.createLegendMarkup([{label:'<script>bad()</script>',color:'red;background:url(x)',count:2}]);
    assert.ok(!markup.includes('<script>'));assert.ok(!markup.includes('url(x)'));assert.match(markup,/#64748b/);
});

test('a geographic boundary cannot intercept the equipment below it',async()=>{
    const f=fixture(async()=>collection([feature('a')]));await f.controller.ready;
    f.viewer.picked={id:{id:'boundary'}};
    f.viewer.scene.drillPick=()=>[f.viewer.picked,{id:{id:'a'}}];
    f.picker.handlers[1]({position:{x:12,y:15}});
    assert.deepEqual(f.opened,['a']);f.controller.destroy();
});

test('zoom buttons change camera distance within its limits',async()=>{
    const f=fixture(async()=>collection([feature('a')]));await f.controller.ready;
    const click=action=>f.root.events.click({target:{closest:()=>({dataset:{action}})}});
    await click('map:zoom-in');assert.equal(f.viewer.camera.positionCartographic.height,500);
    await click('map:zoom-out');assert.equal(f.viewer.camera.positionCartographic.height,1000);
    f.viewer.camera.positionCartographic.height=60;await click('map:zoom-in');assert.equal(f.viewer.camera.positionCartographic.height,50);
    f.viewer.camera.positionCartographic.height=4900;await click('map:zoom-out');assert.equal(f.viewer.camera.positionCartographic.height,5000);
    f.controller.destroy();
});
