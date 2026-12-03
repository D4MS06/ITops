const assert=require('node:assert/strict');
const test=require('node:test');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/portal.js'),'utf8');
function policy(allowed=true){
 const start=source.indexOf('function noCodeRecordMailConfig(');
 const end=source.indexOf('\nfunction buildNoCodeRecordEditorMarkup(',start);
 const context={hasNoCodeServicePermission:(code,permission)=>allowed&&Boolean(code)&&permission==='update'};
 vm.runInNewContext(source.slice(start,end)+'\nthis.check=canPreviewNoCodeRecordMail;',context);
 return context.check;
}

test('record mail follows module opt-in rather than a business module code',()=>{
 const check=policy();const saved={mode:'edit',recordId:'42'};
 for(const code of ['demandes_de_devis','personnel_scolaire','other']){
  assert.equal(check({code},saved),false);
  assert.equal(check({code,tile_config:{record_mail:{enabled:false}}},saved),false);
  const service={code,tile_config:{record_mail:{enabled:true,template_code:'example'}}};
  assert.equal(check(service,saved),true);
  assert.equal(check(service,{mode:'create',recordId:'42'}),false);
  assert.equal(check(service,{mode:'edit',recordId:''}),false);
  assert.equal(policy(false)(service,saved),false);
 }
 assert.equal(check(null,saved),false);
});
