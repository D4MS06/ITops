const assert=require('node:assert/strict');
const test=require('node:test');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');

test('an expired request cannot disconnect or alert a replacement session',async()=>{
 let token='old',respond,authFailures=0,dialogs=0;
 const window={NMPSharedUi:{dialogs:{reportActionError(){dialogs++;}}}};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_api.js'),'utf8'),{window,fetch:()=>new Promise(resolve=>respond=resolve)});
 const context={token,getToken:()=>token,onAuthFailure:()=>authFailures++};
 const pending=window.NMPSharedApi.requestJson('/auth/me',{method:'PUT'},context);
 token='replacement';respond({ok:false,status:401,json:async()=>({detail:'Invalid or expired session'})});
 await assert.rejects(pending,error=>error.isAuthFailure);
 assert.equal(authFailures,0);assert.equal(dialogs,0);
 const current=window.NMPSharedApi.requestJson('/auth/me',{}, {...context,token});
 respond({ok:false,status:401,json:async()=>({detail:'Invalid or expired session'})});
 await assert.rejects(current);assert.equal(authFailures,1);
});

test('les erreurs de champ sont affichables sans transmettre de données sensibles ni doubler les alertes', async()=>{
    let dialogs=0, received;
    const window={NMPSharedUi:{dialogs:{reportActionError(){dialogs++;}}}};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/shared_api.js'),'utf8'),{window,fetch:async(_path,options)=>{
        received=options;
        return {ok:false,status:422,json:async()=>({detail:[{loc:['body','login'],msg:'Identifiant invalide',input:'secret-do-not-copy'}]})};
    }});
    await assert.rejects(window.NMPSharedApi.requestJson('/devices',{method:'PUT',errorPresentation:'inline'}),error=>{
        assert.equal(error.status,422); assert.equal(error.fieldErrors.login,'Identifiant invalide');
        assert.doesNotMatch(JSON.stringify(error.fieldErrors),/secret-do-not-copy/); return true;
    });
    assert.equal('errorPresentation' in received,false); assert.equal(dialogs,0);
    await assert.rejects(window.NMPSharedApi.requestJson('/devices',{method:'PUT'}));
    assert.equal(dialogs,1);
});
