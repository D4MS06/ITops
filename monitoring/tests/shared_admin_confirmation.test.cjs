const assert=require('node:assert/strict');
const test=require('node:test');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

test('une confirmation asynchrone annulée ne déclenche aucune suppression',async()=>{
    class Button {constructor(){this.dataset={action:'admin-user-delete',userSubject:'demo'};}}
    const window={};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_admin_controller.js'),'utf8'),{window,HTMLElement:Button});
    let writes=0, release;
    const options={documentRef:{},requestJson:async()=>{writes++;},confirmFn:()=>new Promise(resolve=>release=resolve)};
    const pending=window.NMPSharedAdminController.handleModalClick(new Button(),options);
    assert.equal(writes,0);release(false);await pending;assert.equal(writes,0);
    const confirmed=window.NMPSharedAdminController.handleModalClick(new Button(),options);
    assert.equal(writes,0);release(true);await confirmed;assert.equal(writes,1);
});
