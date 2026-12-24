"""Optional offline Chrome smoke test. Uses a stub repository and the real shared editor."""
import asyncio
import sys
from pathlib import Path

import pytest


@pytest.fixture
def browser_loop():
    # The Windows selector used by ITops cannot start the Playwright driver.
    if sys.platform != "win32":
        yield
        return
    original = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    try:
        yield
    finally:
        asyncio.set_event_loop_policy(original)


def test_ssh_config_form(browser_loop):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    web = Path(__file__).resolve().parents[1] / "web"
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel=None if sys.platform.startswith("linux") else "chrome", headless=True)
        except Exception as exc:
            if "not found" in str(exc) or "doesn't exist" in str(exc):
                pytest.skip("Chrome unavailable")
            raise
        p = b.new_page(viewport={"width":1280,"height":920})
        p.set_default_timeout(5000)
        p.route("**/*",lambda route:route.abort())
        errors = []
        p.on('pageerror', lambda e: errors.append(str(e)))
        p.route('https://test.invalid/',lambda r:r.fulfill(content_type='text/html',body='<main id="root"></main>'))
        p.goto('https://test.invalid/')
        p.add_style_tag(path=web/'app.css')
        for name in ['shared_api','shared_icons','shared_ui','shared_remote_actions','shared_device_editor','shared_device_editor_controller','shared_terminal']:
            p.add_script_tag(path=web/(name+'.js'))
        p.add_script_tag(path=web/"shared_admin_ui.js")
        p.evaluate("""()=>{
            const ui = NMPSharedAdminUi;
            root.innerHTML = ui.buildRoleFormMarkup({modules:[{code:"network_equipment",is_active:true}],
                role:{code:"tech",module_codes:["network_equipment"],
                    module_permissions:{network_equipment:["read","ssh_connect"]}}});
            const form = root.querySelector("form");
            window.roleRights = () => ui.parseRoleForm(form).payload.module_permissions.network_equipment;
            form.onchange = event=>ui.syncRolePermissionCheckbox(form,event.target);
        }""")
        level = p.locator('[name=role_ssh_level]')
        assert level.input_value() == "ssh_connect"
        level.select_option("ssh_role_admin")
        assert set(p.evaluate("roleRights()")) == {"read", "ssh_connect", "ssh_elevate", "ssh_role_admin"}
        level.select_option("ssh_elevate")
        assert set(p.evaluate("roleRights()")) == {"read", "ssh_connect", "ssh_elevate"}
        level.select_option("none")
        assert p.evaluate("roleRights()") == ["read"]
        p.evaluate("root.replaceChildren()")
        p.evaluate("""async()=>{
        const schema={fields:['name','ip','device_subtype','device_login','device_password'].map(field_key=>({field_key})),actions:[{action_key:'ssh',target_kind:'builtin',target_value:'ssh',os_scope:'Linux'}]};
        const repository={load:async()=>null,loadSchema:async()=>schema,
        accessCredentials:async()=>({items:[{access:'ssh',login:'test',has_password:true}],can_manage:true,can_configure_ssh:true,can_manage_privileges:true}),
        terminalConfig:async()=>({address:'127.0.0.1',trust_mode:'trusted',approved_key:'',personal_roles:{},admin_eligible:['tech'],enrollment_key:'ssh-ed25519 sample',roles:[],eligible_roles:['tech'],port:22,policy:'confirm',version_token:'v1'}),
        savePersonalSSH:async(t,id,data)=>{window.personal=data;return {ok:true}},
        saveHostTrust:async(t,id,data)=>{window.trust=data;return {ok:true}},
        saveTerminalConfig:async(t,id,data)=>{window.saved=data;return {ok:true}}};
        await NMPDeviceEditorController.create({repository,workflow:{updateDevice:async()=>null}}).openEdit({
        device:{device_type:'switch',id:'1',name:'test',ip:'127.0.0.1',device_subtype:'Linux'},
        present:({bodyMarkup})=>{root.innerHTML=bodyMarkup;return {body:root}}
        });
        }""")
        p.locator('[data-tree-action="hostTrust"]').click()
        mode = p.locator('[name=mode]')
        assert mode.input_value() == "tofu"
        assert p.locator('[name=reference]').is_disabled()
        p.locator("form").filter(has=mode).locator("button[type=submit]").click()
        p.get_by_role("button", name="Accepter la première empreinte", exact=True).click()
        p.locator("[name=session_password]").fill("temporary")
        p.locator(".credential-prompt-dialog button[type=submit]").click()
        p.wait_for_function("window.trust?.mode === 'tofu'")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        p.locator('[data-tree-action="personalSSH"]').click()
        personal = p.locator('[name=personal_0]')
        assert personal.input_value() == "none"
        personal.select_option("user")
        p.locator("form").filter(has=personal).locator("button[type=submit]").click()
        p.locator("[name=session_password]").fill("temporary")
        p.locator(".credential-prompt-dialog button[type=submit]").click()
        p.wait_for_function("window.personal?.roles.tech === false && window.personal.version_token === 'v1'")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        btn = p.locator('[data-tree-action="terminalConfig"]')
        btn.click()
        p.locator('form').filter(has=p.locator('[name=hostKey]')).locator('button[type=submit]').wait_for()
        p.locator('[name=hostKey]').fill("ssh-ed25519 test")
        p.locator('[name=role_0]').check()
        p.locator('[name=enabled]').check()
        p.locator('form').filter(has=p.locator('[name=hostKey]')).locator('button[type=submit]').click()
        assert p.locator('.credential-prompt-dialog h3').inner_text() == 'Confirmer la configuration SSH'
        p.locator('[name=session_password]').fill('temporary')
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function('window.saved !== undefined')
        assert p.evaluate("saved.enabled && saved.roles.join(',') === 'tech' && saved.port === 22 && saved.policy === 'confirm'")
        assert not p.locator('[name=hostKey]').count()
        p.add_script_tag(path=web/"shared_ssh_policies.js")
        p.add_script_tag(path=web/"shared_admin_controller.js")
        p.evaluate("""async()=>{
            const host=document.createElement("section");
            document.body.append(host);
            const role={code:"admin",label:"Admin",version_token:"v1",sort_order:3,module_codes:["network_equipment","other"],
                module_permissions:{network_equipment:["read","ssh_connect"],other:["read"]}};
            const previous=window.fetch;
            const required={ssh_manage_privileges:"Configurer les accès nominatifs et sudo",ssh_verify_hosts:"Valider les empreintes SSH"};
            window.fetch=async(path,options)=>{
                if(path==="/ssh/policies"){
                    const detail=Object.entries(required).filter(([code])=>!role.module_permissions.network_equipment.includes(code))
                        .map(([code,msg])=>({loc:["permissions",code],msg}));
                    return Response.json({detail},{status:403});
                }
                if(path!=="/admin/roles/admin"||options.method!=="PUT")throw Error("unexpected");
                window.grant=JSON.parse(options.body);
                Object.assign(role,window.grant);
                return Response.json(role);
            };
            const repo={sshPolicies:opts=>NMPSharedApi.requestJson("/ssh/policies",opts)};
            const mount=async(admin)=>{
                host.innerHTML="<section>Chargement</section>";
                await NMPSharedSSHPolicies.mount(host,repo,{configurePermissions:admin?(missing,active)=>
                    NMPSharedAdminController.openPermissionGrant({missing,role,active,moduleCode:"network_equipment",
                        moduleLabel:"Équipements réseau",requestJson:NMPSharedApi.requestJson,invalidateAdminData:()=>{},
                        onSaved:()=>mount(true)}):null});
            };
            host.innerHTML="<section>Chargement</section>";
            await NMPSharedSSHPolicies.mount(host,{sshPolicies:async()=>{throw Error("Service indisponible");}});
            if(host.textContent!=="Service indisponible"||host.querySelector("button"))throw Error("wrong fallback");
            await mount(false);
            if(host.querySelector("button")||!host.textContent.includes(required.ssh_verify_hosts))throw Error("permissions");
            await mount(true);
            window.finishGrant=()=>{host.remove();window.fetch=previous;};
        }""")
        p.locator('[data-action="configure-permissions"]').click()
        assert not p.locator('[name=grant_0]').is_checked()
        p.locator('[name=grant_0]').check()
        p.locator('form').filter(has=p.locator('[name=grant_0]')).locator('button[type=submit]').click()
        p.wait_for_function("window.grant && !document.querySelector('[name=grant_0]')")
        assert p.evaluate("grant.version_token==='v1' && grant.sort_order===3 && grant.module_permissions.other.join()==='read'")
        assert p.evaluate("grant.module_permissions.network_equipment.join()==='read,ssh_connect,ssh_manage_privileges'")
        assert p.get_by_text("Valider les empreintes SSH",exact=True).count()==1
        assert not p.get_by_text("Configurer les accès nominatifs et sudo",exact=True).count()
        p.evaluate("finishGrant()")
        p.evaluate("""async () => {
            const state = {eligible_roles:["tech"],admin_eligible:[],version_token:"v1",rules:[],
                devices:[{id:"1",name:"Test",dtype:"server",os:"Linux",ip:"127.0.0.1",
                    enabled:true,configured:true,enrollment:true,linux_server:true,primary_enabled:true,verified_key:true,
                    inherited:{tech:"user"},overrides:{}},
                    {id:"2",name:"Printer",dtype:"printer",os:"Other",ip:"127.0.0.2",inherited:{},overrides:{}}]};
            await NMPSharedSSHPolicies.mount(root, {
                loadSchema:async()=>null,
                getSchema:type=>({actions:type==="server" ? [{action_key:"ssh",target_kind:"builtin",os_scope:"Linux"}] : []}),
                sshPolicies:async()=>state,
                sshWithdrawal:async(row,p)=>{
                    if(!p) return {address:row.ip,port:22,phase:row.withdrawal||"",accounts:1,keys:1,version_token:"withdraw"};
                    if(p.session_password!=="temporary" || p.version_token!=="withdraw") throw Error("invalid");
                    window.withdrawn=p.action;
                    row.withdrawal=p.action==="withdraw"?"withdrawn":"";
                    row.enabled=false;
                    row.configured=false;
                    return {ok:true};
                },
                prepareTerminal:async(d,p)=>{
                    if(p.enrollment==="preview") return {step:"enrollment",address:"127.0.0.1",
                        port:22,login:window.apt ? "root" : "operator",sudo:!window.apt,allow_admin:true,token:"test"};
                    if(window.native) {
                        if(!p.native_accounts) return {step:"native",token:"plan",root_token:window.apt ? "dual" : null,users:["alice","bob"],
                            su_path:"/bin/su",address:"127.0.0.1",port:22};
                        window.dual=p.scope==="dual" && p.root_keys && !p.password && p.session_password==="temporary";
                        window.prepared=p.scope==="plan" && p.session_password==="temporary" &&
                            p.password==="linux" && !p.install_sudo;
                        return {method:"personal"};
                    }
                    if(window.apt) {
                        if(!p.install_sudo) return {step:"sudo_required",token:"package",address:"127.0.0.1",port:22};
                        window.approved=p.scope==="package" && p.session_password==="temporary";
                        return {method:"personal"};
                    }
                    window.repaired=p.scope==="test" && p.session_password==="temporary" && d.id==="1";
                    return {method:"personal"};
                },
                changeSSHPolicy:async data=>{window.policy=data;state.rules=[{...data,id:"1"}];return {ok:true}},
                terminalConfig:async()=>window.first ? {...state,personal_roles:{},roles:["tech"],inherited:{}}
                    : {...state,personal_roles:{},enrollment_key:"public",inherited:{tech:"user"}},
                savePersonalSSH:async(t,id,data)=>{window.override=data;return {ok:true}}
            });
        }""")
        assert "Printer" not in p.locator("#root").inner_text()
        assert "Clé vérifiée" in p.locator("#root").inner_text()
        assert "À finaliser" in p.locator("#root").inner_text()
        p.locator('[name=showAll]').check()
        assert "Printer" in p.locator("#root").inner_text()
        assert p.locator('[data-tree-action="configureSSH"]').count() == 1
        p.locator('[name=showAll]').uncheck()
        p.evaluate("""async () => {
            const device={device_type:"server",id:"3",name:"Nouveau",ip:"127.0.0.3"};
            window.setupRun=NMPSharedTerminal.configureDevice({
                prepareTerminal:async(d,p)=>{
                    if (p.preview_progress) return {step:"preparing",initial:true};
                    window.initialSetup=d.id;return {step:"ready",method:"key",generated:true};
                }
            },device,()=>true);
        }""")
        p.get_by_role("button", name="Préparer la connexion", exact=True).click()
        assert p.evaluate("window.setupRun") and p.evaluate("window.initialSetup==='3'")
        assert not p.locator(".ssh-screen").count()
        report = p.get_by_role("dialog").filter(has_text="Nouvelle clé générée")
        assert "Aucune console ouverte" in report.inner_text()
        report.get_by_role("button", name="Fermer").click()

        def prepare_linux():
            p.locator('[data-tree-action="configureSSH"]').click()
            p.locator('form').filter(has=p.locator('[name=prepareLinux]')).locator('button[type=submit]').click()

        prepare_linux()
        assert "operator avec sudo" in p.locator(".credential-prompt-help").inner_text()
        p.locator("[name=session_password]").fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.repaired")
        p.evaluate("window.apt=true")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        prepare_linux()
        p.locator("[name=session_password]").fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.get_by_role("button", name="Installer sudo et continuer").click()
        p.wait_for_function("window.approved")
        p.evaluate("window.apt=false;window.native=true")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        prepare_linux()
        p.locator("[name=session_password]").fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.get_by_role("button", name="Préparer les comptes").click()
        p.locator(".credential-prompt-dialog input[autocomplete=off]").fill("linux")
        p.get_by_role("button", name="Préparer avec su").click()
        p.wait_for_function("window.prepared")
        p.evaluate("window.apt=true")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        prepare_linux()
        p.locator("[name=session_password]").fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.get_by_role("button", name="Activer les deux clés").click()
        p.wait_for_function("window.dual")
        p.evaluate("window.first=true; window.native=false; window.apt=false; window.repaired=false")
        p.locator('[data-tree-action="configureSSH"]').click()
        p.locator('[name=personal_0]').select_option("user")
        p.locator('form').filter(has=p.locator('[name=prepareLinux]')).locator('button[type=submit]').click()
        assert "tech" in p.locator(".credential-prompt-help").inner_text()
        p.locator('[name=session_password]').fill("temporary")
        p.get_by_role("button", name="Transférer et enregistrer").click()
        p.wait_for_function("window.override?.transfer_primary && override.roles.tech===false")
        p.locator('[name=session_password]').fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.repaired")
        p.evaluate("window.first=false")
        p.locator('[data-action="new-policy"]').click()
        p.locator('[name=policyName]').fill("Lab")
        p.locator('[name=dtype]').fill("server")
        assert "Test" in p.locator('[data-preview]').inner_text()
        p.locator('form').filter(has=p.locator('[name=dtype]')).locator('button[type=submit]').click()
        p.locator('[name=session_password]').fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.policy?.role==='tech' && policy.dtype==='server' && policy.level==='user'")
        p.locator('[data-tree-action="configureSSH"]').click()
        p.locator('[name=personal_0]').select_option("deny")
        p.locator('form').filter(has=p.locator('[name=personal_0]')).locator('button[type=submit]').click()
        p.locator('[name=session_password]').fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.override?.denied_roles[0]==='tech' && !override.prepare")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        for action, confirm, send, result in [
            ("withdrawSSH", "Continuer le retrait", "Supprimer l’accès SSH", "withdraw"),
            ("resetSSH", "Réautoriser", "Réautoriser la connexion", "reset"),
        ]:
            if action == "resetSSH":
                search = p.locator("[name=devices]")
                search.fill("introuvable")
                assert not p.locator('[data-tree-action="resetSSH"]').count()
                for query in ("test", "127.0.0.1", "SSH retiré"):
                    search.fill(query)
                    assert p.locator('[data-tree-action="resetSSH"]').count() == 1
                search.fill("test")
            p.locator('[data-tree-action="' + action + '"]').click()
            p.get_by_role("button", name=confirm, exact=True).click()
            p.locator("[name=session_password]").fill("temporary")
            p.locator(".credential-prompt-dialog").get_by_role("button", name=send).click()
            p.wait_for_function("window.withdrawn === '" + result + "'")
        p.locator(".shared-notification").first.wait_for(state="hidden", timeout=15000)
        p.add_script_tag(path=web/"shared_ssh_accounts.js")
        p.evaluate("""async () => {
            const row = {dtype:"switch", device_id:"1",name:"SW-Test", account_id:"abc",
                address:"127.0.0.1",login:"tech",keys:[{state:"revoked",id:"old",fingerprint:"old-print"}],roles:["tech"],version_token:"v1",host_enabled:true,enabled:true};
            await NMPSharedSSHAccounts.mount(root, {
                loadAll:async()=>[{device_type:"switch",id:"1",name:"SW-Test",ip:"127.0.0.1",device_subtype:"Linux"}],
                loadSchema:async()=>null,
                getSchema:()=>({actions:[{action_key:"ssh",target_kind:"builtin",target_value:"ssh",os_scope:"Linux"}]}),
                sshAccounts: async()=>[row],
                sshWithdrawal:async(r,data)=>{
                    if(!data) return {phase:"",address:r.address,port:22,keys:1,accounts:1,version_token:"clean"};
                    window.cleanup=data.action;
                    return {ok:true,report:{checked:1,rejected:0,accounts:1,keys:1}};
                },
                terminalConfig:async()=>({eligible_roles:["tech"],trust_mode:"manual"}),
                changeSshAccount: async(r, data)=>{ window.change=data;return {ok:true}; }
            });
        }""")
        p.locator("[name=sshSearch]").fill("sw-test")
        assert p.locator('[data-tree-action="reinitializeSSH"]').count() == 1
        assert "old-print" not in p.locator("#root").inner_text()
        assert not p.locator('[data-tree-action="revoke"]').count()
        icons = p.locator('#root [data-tree-action]').evaluate_all("buttons=>buttons.map(b=>b.innerHTML.trim())")
        assert len(icons) == len(set(icons)) and all(icons)
        p.locator("[name=showRevoked]").check()
        assert "old-print" in p.locator("#root").inner_text()
        p.locator("[name=showRevoked]").uncheck()
        assert p.locator('[data-tree-action="withdrawSSH"]').count() == 1
        p.locator('[data-tree-action="reinitializeSSH"]').click()
        p.get_by_role("button", name="Continuer la réinitialisation").click()
        p.locator("[name=session_password]").fill("temporary")
        p.locator(".credential-prompt-dialog button[type=submit]").click()
        p.wait_for_function("window.cleanup==='reinitialize'")
        report = p.get_by_role("dialog").filter(has_text="Réinitialisation SSH terminée")
        assert "Aucune clé active à tester" in report.inner_text()
        report.get_by_role("button", name="Fermer").click()
        p.locator('[data-tree-action="generate"]').click()
        p.locator('[name=days]').fill("120")
        p.locator('form').filter(has=p.locator('[name=days]')).locator('button[type=submit]').click()
        p.locator('[name=session_password]').fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.change?.days===120 && window.change?.action==='generate'")
        p.locator('[data-tree-action="add"]').click()
        p.locator('[name=login]').fill("other")
        p.locator('[name=password]').fill("temporary")
        p.locator('[name=role0]').check()
        p.locator('form').filter(has=p.locator('[name=login]')).locator('button[type=submit]').click()
        p.locator('[name=session_password]').fill("temporary")
        p.locator('.credential-prompt-dialog button[type=submit]').click()
        p.wait_for_function("window.change.action==='add' && window.change.roles[0]==='tech'")
        p.locator('[data-action="ssh-trust"]').click()
        p.locator('form').filter(has=p.locator('[name=device]')).locator('button[type=submit]').click()
        assert p.locator('[name=mode]').input_value() == "manual"
        assert not errors
        b.close()
