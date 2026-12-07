const assert = require('node:assert/strict');
const test = require('node:test');
const { loadSharedUi } = require('./shared_ui_test_helpers.cjs');

test('an auxiliary search can skip native validation while record submissions still validate',async()=>{
    const controls=loadSharedUi().formControls;
    let runs=0, validations=0;
    const form={dataset:{},isConnected:true,reportValidity:()=>{validations++;return false;},querySelector:()=>null,querySelectorAll:()=>[],setAttribute(){},removeAttribute(){}};
    assert.equal(await controls.runSubmission(form,async()=>{runs++;}),false);
    assert.equal(await controls.runSubmission(form,async()=>{runs++;},{validate:false}),true);
    assert.equal(validations,1);
    assert.equal(runs,1);
});

test('la couleur personnalisee utilise un controle natif accessible dans la palette, y compris en lecture seule', () => {
    const controls = loadSharedUi().formControls;
    const markup = controls.createFieldMarkup({key:'color',id:'custom-color',label:'Couleur',inputType:'color',value:'#123456'});
    assert.match(markup, /<label class="shared-color-custom" for="custom-color">[^<]+<input class="shared-color-native" type="color"/);
    assert.doesNotMatch(markup, /tabindex="-1"|aria-hidden="true"/);
    assert.match(markup, /name="color"[^>]+value="#123456"/);
    const readonly = controls.createFieldMarkup({key:'color',label:'Couleur',inputType:'color',value:'#123456',readOnly:true});
    assert.match(readonly, /class="shared-color-native"[^>]+ disabled/);
    assert.match(readonly, /type="hidden" name="color" value="#123456"/);
});

test('les groupes conditionnels échappent le parent et démarrent masqués sans supprimer les champs', () => {
    const controls = loadSharedUi().formControls;
    const markup = controls.createConditionalFieldsMarkup({name:'parent" onclick="alert(1)',fields:[
        controls.createFieldMarkup({key:'draft',label:'Brouillon',value:'Valeur conservée'}),
    ]});
    assert.match(markup, /<fieldset [^>]+ hidden disabled>/);
    assert.doesNotMatch(markup, / onclick="/);
    assert.match(markup, /name="draft"/);
    assert.match(markup, /value="Valeur conservée"/);
    const inline = controls.createConditionalFieldsMarkup({name:'scan_mode',value:'vlan',active:true,inline:true,fields:['<input name="vlan">']});
    assert.match(inline, /class="shared-conditional-fields modal-grid is-inline"/);
    assert.doesNotMatch(inline, /hidden disabled/);
    assert.match(inline, /name="vlan"/);
});

test('les champs conservent zéro et faux, les listes comparent les valeurs et échappent les données', () => {
    const ui = loadSharedUi();
    assert.match(ui.createFieldMarkup({key:'count',label:'Quantité',value:0}), /value="0"/);
    assert.match(ui.createFieldMarkup({key:'flag',label:'Etat',value:false}), /value="false"/);
    const select = ui.createFieldMarkup({key:'choice',label:'Choix',value:'0',options:[{value:0,label:'<script>test</script>'}]});
    assert.match(select, /<select /); assert.match(select, /value="0" selected/);
    assert.match(select, /&lt;script&gt;/); assert.doesNotMatch(select, /<script>/);
    assert.doesNotMatch(ui.createFieldMarkup({key:'x',data:{'x" onclick':'bad'}}), /onclick/);
});

test('aide, erreurs et lecture seule passent par le contrat des champs', () => {
    const ui = loadSharedUi();
    const field = ui.createFieldMarkup({key:'name',label:'Nom',value:'Exemple',required:true,help:'Aide',error:'Erreur'});
    assert.match(field, /aria-describedby="[^"]+-help [^"]+-error"/);
    assert.match(field, /aria-invalid="true"/); assert.match(field, /data-field-error role="alert"/);
    const select = ui.createFieldMarkup({key:'role',label:'Rôle',inputType:'select',value:'reader',readOnly:true,options:['reader']});
    assert.match(select, /type="hidden" name="role" value="reader"/); assert.match(select, /<select [^>]+ disabled/);
    assert.match(ui.createFieldMarkup({key:'flag',label:'Etat',inputType:'checkbox',value:false,readOnly:true}), /type="hidden" name="flag" value="false"/);
});

test('une soumission en cours ne peut pas être doublée et restaure les boutons', async () => {
    const controls = loadSharedUi().formControls;
    const buttons = [{disabled:false},{disabled:true}];
    const feedback = {textContent:'',dataset:{},setAttribute(){}};
    const form = {dataset:{},isConnected:true,reportValidity:()=>true,querySelector:()=>feedback,querySelectorAll:selector=>selector.startsWith('button')?buttons:[],setAttribute(){},removeAttribute(){}};
    let release, calls=0;
    const pending = controls.runSubmission(form, async()=>{calls++;await new Promise(resolve=>release=resolve);});
    assert.equal(form.dataset.sharedFormBusy,'true'); assert.equal(buttons[0].disabled,true);
    assert.equal(await controls.runSubmission(form,async()=>{calls++;}),false);
    release(); assert.equal(await pending,true); assert.equal(calls,1);
    assert.deepEqual(buttons.map(b=>b.disabled),[false,true]); assert.equal(feedback.dataset.feedbackKind,'success');
    assert.equal(form.dataset.sharedFormBusy,undefined);
});

test('un refus reste dans le formulaire et une nouvelle tentative peut réussir', async () => {
    const controls=loadSharedUi().formControls;
    const feedback={textContent:'',dataset:{},setAttribute(){}};
    const form={dataset:{},reportValidity:()=>true,querySelector:()=>feedback,querySelectorAll:()=>[],setAttribute(){},removeAttribute(){}};
    assert.equal(await controls.runSubmission(form,async()=>{throw new Error('Droit refusé');}),false);
    assert.equal(feedback.textContent,'Droit refusé'); assert.equal(feedback.dataset.feedbackKind,'error');
    assert.equal(await controls.runSubmission(form,async()=>{}),true);
    assert.equal(feedback.dataset.feedbackKind,'success');
    form.reportValidity=()=>false;
    assert.equal(await controls.runSubmission(form,async()=>{throw new Error('Must not run');}),false);
});
