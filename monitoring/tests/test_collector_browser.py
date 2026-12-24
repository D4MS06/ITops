"""Run with Playwright and an installed Chrome, without starting ITops."""

from pathlib import Path
import asyncio
import shutil
import pytest


@pytest.fixture
def browser_loop():
    original = asyncio.get_event_loop_policy()
    if hasattr(asyncio, "WindowsProactorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    try:
        yield
    finally:
        asyncio.set_event_loop_policy(original)


def test_shared_forms(browser_loop):
    playwright = pytest.importorskip("playwright.sync_api")
    web = Path(__file__).parents[1] / "web"
    chrome = (
        shutil.which("chrome")
        or "C:/Program Files/Google/Chrome/Application/chrome.exe"
    )
    if not Path(chrome).exists():
        pytest.skip("Chrome unavailable")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome)
        page = browser.new_page()
        page.route("**/*", lambda route: route.abort())
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route(
            "https://fixture.invalid/",
            lambda route: route.fulfill(
                content_type="text/html", body='<main id="root"></main>'
            ),
        )
        page.goto("https://fixture.invalid/")
        page.add_style_tag(path=str(web / "app.css"))
        for name in (
            "shared_api",
            "shared_icons",
            "shared_menu",
            "shared_auth",
            "shared_ui",
            "shared_download",
            "shared_remote_actions",
            "shared_device_repository",
            "shared_terminal",
            "shared_ssh_policies",
            "shared_collectors",
            "shared_device_editor",
            "shared_device_editor_controller",
        ):
            page.add_script_tag(path=str(web / (name + ".js")))
        portal = (web / "portal.js").read_text(encoding="utf-8")
        helpers = portal[
            portal.index("const DIRECTORY_ACCOUNT_FIELDS") : portal.index(
                "function noCodeRecordEditorFields"
            )
        ]
        start = portal.index(
            'const technical=service.code==="technical_accounts";',
            portal.index("function buildNoCodeRecordEditorMarkup"),
        )
        markup = portal[
            start : portal.index("const fields = noCodeRecordEditorFields", start)
        ]
        page.evaluate(
            """() => {
            const service = {code:"technical_accounts",fields:[{field_key:"upn",label:"UPN"}]};
            const noCodeCustomServiceFields = service => service.fields;
            """
            + helpers
            + """
            for (const values of [{}, {ad_object_guid:"test",upn:"ad@example.test"}]) {
                const editor = {values};
                """
            + markup
            + """
                const root = document.createElement("div");
                root.innerHTML = originMarkup + directoryMarkup;
                const details = root.querySelector("details");
                if (values.upn) {
                    if (!details || details.open || details.querySelector("input:disabled").value !== values.upn)
                        throw Error("AD fields");
                } else if (details || root.querySelector("input").value !== "Local ITops")
                    throw Error("Local origin");
            }
        }"""
        )
        assert not errors
        page.evaluate("""async () => {
            window.WebSocket = null;
            Object.defineProperty(crypto,"randomUUID",{value:undefined});
            window.state = {sessionSubject:"sa"};
            window.writes=[];
            window.requestJson = async (path,options) =>
                path==="/devices/server/p3" ? {device_type:"server",id:"p3",ip:"192.0.2.9",name:"PVE3"} :
                path==="/devices/server/p3/terminal-setup" ? (JSON.parse(options.body).enrollment==="preview"
                    ? {step:"enrollment",allow_admin:true,address:"192.0.2.9",port:22,token:"test"}
                    : (window.remedy="elevate",{step:"ready",method:"personal"})) :
                path==="/devices/server/p3/terminal-config" ? {address:"192.0.2.9",port:22,roles:[],eligible_roles:["admin"],personal_roles:{},admin_eligible:["admin"]} :
                path==="/devices/server/p3/ssh-personal" ? (window.policySaved=JSON.parse(options.body),window.remedy="restricted",{ok:true}) :
                path==="/devices/server/p1" ? {device_type:"server",id:"p1",ip:"192.0.2.7",name:"PVE1"} :
                path==="/devices/server/p1/terminal-setup" ? (window.setupCalled=true,window.failSSH=false,{step:"ready",method:"key"}) :
                path==="/devices/server/p1/terminal-config" ? {address:"192.0.2.7",port:22,roles:[],eligible_roles:[]} :
                path.endsWith("/agent_script") ?
                {script:options.body} : ["/collectors/profiles","/collectors/settings","/collectors/assignments","/collectors/credentials","/collectors/device_mode"].includes(path) ?
                (writes.push(JSON.parse(options.body)),{revision:2}) : path.endsWith("/cycle") ? (window.cycleRequest=JSON.parse(options.body),{ok:1,error:0,skipped:0}) :
                path.endsWith("/schedule") ? {revision:1,paused:false,schedule:{targets:1,last_cycle:100,next_cycle:115,next_collection:160}} :
                path.endsWith("/deployments") ? (window.deployed=JSON.parse(options.body),
                    {job:"test",steps:deployed.action==="inspect"?["SSH","API"]:["SSH","API","Coffre"],completed:0,done:false}) :
                path.endsWith("/deployments/test") && (window.failSSH||(window.deployed.id==="p3"&&!deployed.session_password)) ? {steps:["SSH","API"],completed:0,done:true,error:"Accès SSH refusé",remedy:window.remedy||"setup",revision:1} :
                path.endsWith("/deployments/test") ? {steps:deployed.action==="inspect"?["SSH","API"]:["SSH","API","Coffre"],completed:deployed.action==="inspect"?2:3,done:true,revision:1} :
                path.endsWith("/catalog") ? {revision:1,deployments:{rule1:{label:"Lecture seule",targets:[
                    {id:"p1",name:"PVE1",ip:"192.0.2.7",configured:false},{id:"p3",name:"PVE3",ip:"192.0.2.9",configured:false},{id:"p2",name:"PVE2",ip:"192.0.2.8",configured:true}
                ]}},agent_scripts:{rule1:{system:"proxmox",credential_id:"vault"}},types:[{code:"switch",label:"Switch",systems:["Synology DSM","Linux"]}], devices:[{module:"switch",type:"Synology DSM",id:"x",ip:"192.0.2.1",name:"Syno-Info"}]} : path.endsWith("/supervision")?{items:[{code:"fixture",name:"Syno-Info",outcome:"success",started:42}]}: path.endsWith("/probe")?(JSON.parse(options.body).approve_certificate==="AB:CD"?{quality:"ok",revision:2}:
                {quality:"tls_untrusted",certificate:{name:"pve.test",expires:"2030-01-01",fingerprint:"AB:CD"},revision:1}): path.includes("runs") ?
                {summary:{success:{count:1,average_ms:10}},runs:[{code:"fixture",started:1,duration_ms:10,outcome:"success"}]} :
                path.includes("history") ? [3,2,1].map(n=>({observed_at:n,values:[
                    {attempt:n,value:n,field:"Ink",quality:n===2?"timeout":"ok"}]})) :
                path.includes("record") ?
                {b:{label:"Test",metrics:{disk:{label:"Disque",kind:"table",oid:"1.3.6.1.4.1.6574.2.1.1.2"}},
                values:window.failed?[{quality:"auth_error"},{quality:"auth_error"}]:[
                    {field:"Ink",quality:"ok",value:"<img src=x>"},{metric:"disk",instance:"1",quality:"ok",value:"SSD"}]}} :
                {revision:1,privileged:!window.readOnly,switch_models:{"6000":"Aruba CX 6000"},profiles:Array.from({length:7},(_,i)=>({protocol:"snmp",detect_switch:!i,code:i?"other"+i:"saved",label:i?"other"+i:"saved",metrics:i===1?[{kind:"table"}]:[]})),
                os_rules:[{module:"switch",os_name:"Synology DSM",profile_id:"saved",credential_id:"vault",enabled:true},{module:"server",os_name:"ProxmoxVE",profile_id:"other2",credential_id:"vault",enabled:true}],bindings:[{code:"fixture",module:"switch",record_id:"x",source:"device",os_name:"Synology DSM",enabled:true,approved_ip:"192.0.2.1",profile_id:"saved",mappings:{},modes:{}}],account_codes:["vault"],credentials:["vault","legacy"],templates:[{code:"p",label:"P",metrics:[]},{code:"proxmox_api",protocol:"proxmox",port:8006,label:"Proxmox VE",device_type:"Hyperviseur",description:"Supervision des hyperviseurs Proxmox VE",metrics:[{key:"cpu",label:"Processeur",kind:"table",unit:"%"}]},{code:"synology_dsm",label:"Synology DSM",history:false,metrics:[{key:"cpu",oid:"1.3.6.1",label:"CPU",policy:"performance"}]}]};
            await NMPCollectors.mount({root,requestJson});
        }""")
        page.set_default_timeout(4000)
        assert "saved" in page.locator("#snmp-body").inner_text()
        assert page.locator("[data-snmp-workspace]").count() == 1
        assert not page.locator("[role=dialog]").count()
        assert not page.locator("[name=section]").count()
        assert page.get_by_role("button", name="Créer un profil").count() == 1
        assert (
            page.locator(
                ".shared-inventory-actions [name=resetFilters] + [name=settings]:last-child svg"
            ).count()
            == 1
        )
        page.select_option("#snmp-usage", "yes")
        assert page.locator("#snmp-body tr").count() == 1
        page.get_by_role("button", name="Supprimer", exact=True).first.click()
        assert not page.locator("[data-itops-confirm-ok]").count()
        page.click("[name=resetFilters]")
        page.select_option("#snmp-type", "yes")
        assert "other1" in page.locator("#snmp-body").inner_text()
        page.get_by_role("button", name="Supprimer", exact=True).first.click()
        page.click("[data-itops-confirm-cancel]")
        assert page.evaluate("writes") == []
        page.get_by_role("button", name="Supprimer", exact=True).first.click()
        page.click("[data-itops-confirm-ok]")
        page.wait_for_function("writes.length===1")
        assert page.evaluate("writes[0]") == {
            "revision": 1,
            "remove": True,
            "value": "other1",
        }
        page.click("[name=resetFilters]")
        page.fill("#snmp-search", "saved")
        page.locator("#snmp-body").get_by_text("other1", exact=True).wait_for(
            state="hidden"
        )
        page.get_by_role("button", name="Modifier", exact=True).first.click()
        assert not page.locator("[name=code]").count()
        page.click("[name=back]")
        assert page.input_value("#snmp-search") == "saved"
        page.click("[name=resetFilters]")
        page.select_option("#snmp-type", "yes")
        page.get_by_role("button", name="Modifier", exact=True).first.click()
        page.fill("[name=label]", "Modifié")
        page.click("#collector-editor button[type=submit]")
        page.wait_for_function("writes.length===2")
        assert page.evaluate("writes.pop().value.code") == "other1"
        page.get_by_role("button", name="Fermer la notification").click()
        page.click("[name=resetFilters]")
        page.fill("#snmp-search", "saved")
        page.click("[name=add]")
        assert not page.locator("[name=code]").count()
        page.select_option("[name=item]", "template:proxmox_api")
        assert "HTTPS" in page.input_value("[name=protocol_display]",timeout=3000)
        assert page.input_value("[name=label]")=="Proxmox VE"
        assert page.input_value("[name=device_type]")=="Hyperviseur"
        assert page.input_value("[name=description]")=="Supervision des hyperviseurs Proxmox VE"
        assert not page.locator("#add-metric").count()
        page.select_option("[name=item]", "inherit:saved")
        assert page.input_value("[name=parent_display]",timeout=3000)=="saved"
        page.select_option("[name=switch_family]", "6000")
        assert page.locator("#add-metric").count()==1
        page.select_option("[name=item]", "template:synology_dsm")
        page.click("[name=applyTiming]")
        page.click("[data-itops-confirm-ok]")
        assert page.input_value("[name=history]") == "true"
        assert "5 min" in page.locator("[data-metrics]").inner_text()
        page.select_option("[name=item]", index=0)
        page.fill("[name=label]", "Saved")
        assert not page.locator("[name=credential_id]").count()
        page.click("#add-metric")
        assert page.locator("[name=m0_oid]").count() == 1
        page.fill("[name=m0_oid]", "1.3.6.1.2.1.1.5.0")
        page.fill("[name=m0_key]", "name")
        page.fill("[name=m0_label]", "Nom")
        page.select_option("[name=m0_interval_s]", "3600")
        page.select_option("[name=m0_interval_s]", "")
        page.get_by_text("Valider la métrique", exact=True).click()
        assert "Héritée" in page.locator("#metric-body").inner_text()
        actions = page.locator("#metric-body .shared-treeview-row-actions button")
        assert actions.locator(".ui-action-btn-icon").count() == 3
        assert not actions.locator(".ui-action-btn-label").count()
        assert (
            actions.evaluate_all("buttons => new Set(buttons.map(b=>b.offsetTop)).size")
            == 1
        )
        page.get_by_role("button", name="Désactiver", exact=True).click()
        page.get_by_role("button", name="Activer", exact=True).click()
        page.click("#collector-editor button[type=submit]")
        page.wait_for_function("writes.length===2")
        assert page.evaluate("writes[1].value.metrics[0].key") == "name"
        assert page.evaluate("writes[1].value.code") == "saved_2"
        page.click("[name=settings]")
        assert page.locator("[name=automatic]").count() == 1
        page.get_by_role("button", name="Fermer la notification").click()
        page.click("[name=collectNow]")
        page.click("[data-itops-confirm-ok]")
        page.wait_for_function("window.cycleRequest?.revision===1")
        assert page.input_value("[name=next_read]") != "—"
        page.get_by_role("button", name="Fermer la notification").click()
        page.check("[name=automatic]")
        page.select_option("[name=window]", "range")
        page.fill("[name=window_start]", "22:30")
        page.fill("[name=window_end]", "05:45")
        page.select_option("[name=interval_s]", "custom")
        page.fill("[name=interval_s_minutes]", "7.5")
        assert not page.locator("[name=port]").is_visible()
        page.get_by_text("Paramètres avancés", exact=True).click()
        assert page.locator("#collector-editor").evaluate("""form =>
            form.querySelector(".modal-actions button").getBoundingClientRect().top -
            form.querySelector("[name=retries]").getBoundingClientRect().bottom >= 12
        """)
        page.fill("[name=port]", "1161")
        page.click("#collector-editor button[type=submit]")
        page.wait_for_function("writes.length===3")
        assert page.evaluate("writes[2].value.defaults.port") == 1161
        assert page.evaluate("writes[2].value.defaults.interval_s") == 450
        assert page.evaluate("writes[2].value.defaults.window_start") == "22:30"
        assert page.evaluate("writes[2].value.defaults.window_end") == "05:45"
        assert not page.evaluate("writes[2].value.paused")
        assert page.evaluate("writes[2].value.defaults.smart_refresh") is True
        assert page.evaluate("writes[2].value.defaults.freshness_s") == 300
        page.get_by_role("button", name="Fermer la notification").click()
        page.click("[name=navigate][value=credentials]")
        assert not page.locator("[name=add]").count()
        page.get_by_role("button", name="Modifier", exact=True).first.click()
        page.check("[name=replaceAccess]")
        assert page.locator("input[type=password]:visible").count() == 2
        assert page.input_value("[name=auth_protocol]") == "sha256"
        page.select_option("[name=auth_protocol]", "sha1")
        page.fill("[name=auth]", "test-only")
        keys = "el=>Array.from(new FormData(el.form).keys())"
        page.select_option("[name=version]", "v2c")
        assert page.locator("input[type=password]:visible").count() == 1
        assert page.locator("[name=community]").is_visible()
        assert set(page.locator("[name=version]").evaluate(keys)) == {
            "version",
            "label",
            "networkMode",
            "community",
            "replaceAccess",
        }
        page.fill("[name=community]", "fixture")
        page.select_option("[name=version]", "v3")
        assert "community" not in page.locator("[name=version]").evaluate(keys)
        assert page.input_value("[name=auth_protocol]") == "sha1"
        page.get_by_text("Fermer", exact=True).first.click()
        assert "vault" in page.locator("#snmp-body").inner_text()
        page.get_by_role("button", name="Modifier", exact=True).first.click()
        assert not page.locator("[name=version]").is_visible()
        page.check("[name=replaceAccess]")
        assert page.locator("[name=username]").is_visible()
        page.uncheck("[name=replaceAccess]")
        assert set(page.locator("[name=replaceAccess]").evaluate(keys)) == {"label"}
        page.check("[name=replaceAccess]")
        assert not page.locator("[name=networks]").is_visible()
        page.fill("[name=username]", "fixture")
        page.select_option("[name=auth_protocol]", "sha1")
        page.fill("[name=auth]", "test-only-auth")
        page.fill("[name=privacy]", "test-only-privacy")
        page.get_by_role("button", name="Enregistrer les identifiants").click()
        page.click("[data-itops-confirm-ok]")
        page.wait_for_function("writes.length===4")
        access = page.evaluate("writes.pop().value")
        assert access["auth_protocol"] == "sha1" and access["code"] == "legacy"
        assert "networks" not in access and "networkMode" not in access
        assert "community" not in access and "replaceAccess" not in access
        page.get_by_role("button", name="Fermer la notification").click()
        page.click("[name=navigate][value=profiles]")
        assert page.input_value("#snmp-search") == "saved"
        page.click("[name=navigate][value=supervision]")
        page.click("[name=navigate][value=runs]")
        page.click("[name=navigate][value=preview]")
        page.click("[name=test]")
        assert page.locator("[data-shared-child-modal] [name=item]").count() == 1
        page.get_by_text("Fermer", exact=True).first.click()
        page.click("[name=navigate][value=profiles]")
        page.click("[name=settings]")
        page.click("[name=navigate][value=assignments]")
        assert not page.locator("[name=agentScript]").count()
        page.click('[data-tree-action="deploy"]')
        assert page.locator("#deploy-body [data-tree-select-row]").first.is_checked()
        assert not page.locator("#deploy-body [data-tree-select-row]").last.is_checked()
        assert not page.locator("#deploy-body [data-tree-action=rotate]").count()
        page.evaluate("window.failSSH=true")
        page.click("[name=deploy]")
        page.click("[data-itops-confirm-ok]")
        report=page.get_by_role("dialog").filter(has_text="Suivi du déploiement")
        page.wait_for_function("document.querySelectorAll('[data-step=failed]').length===2")
        first=report.locator("[data-operation-log] > div").first
        assert not page.locator("[data-deploy-list]").locator("xpath=ancestor::form").locator("[data-step]").count()
        first.locator("[name=settingsSSH]").click()
        page.get_by_role("dialog").filter(has_text="Configurer le terminal SSH").get_by_role("button",name="Annuler").click()
        first.locator("[name=configureSSH]").click()
        page.get_by_role("button",name="Préparer la connexion",exact=True).click()
        page.wait_for_function("window.setupCalled")
        page.wait_for_function("document.querySelectorAll('[data-step=done]').length===2")
        assert page.evaluate("deployed.action")=="inspect" and page.evaluate("deployed.id")=="p1"
        assert first.locator("[data-step=waiting]").count()==1
        assert first.locator("[data-step=active]").count()==0
        assert "Contrôles réussis" in first.inner_text()
        assert not first.locator("[data-step=failed],[name=configureSSH],[name=settingsSSH]").count()
        assert report.locator("[name=configureSSH]").count()==1
        assert report.locator("[data-step=failed]").count()==1
        second=report.locator("[data-operation-log] > div").last
        page.evaluate("window.remedy='manual'")
        second.locator("[name=retrySSH]").click()
        second.locator("[name=configureSSH]").wait_for(state="detached")
        second.locator("[data-step=failed]").wait_for()
        assert second.locator("[data-step=waiting]").count()==2
        assert "Le contrôle a échoué" in second.inner_text()
        assert not second.locator("[name=configureSSH],[name=settingsSSH]").count()
        assert second.locator("[name=retrySSH]").count()==1
        page.evaluate("window.remedy='policy'")
        second.locator("[name=retrySSH]").click()
        second.locator("[name=policySSH]").click()
        page.locator("[name=personal_0]").select_option("admin")
        page.locator("[name=prepareLinux]").uncheck()
        page.get_by_role("dialog").filter(has_text="Configurer l’accès SSH · PVE3").get_by_role("button",name="Enregistrer",exact=True).click()
        page.locator(".credential-prompt-dialog [name=session_password]").fill("test-only")
        page.locator(".credential-prompt-dialog").get_by_role("button",name="Enregistrer",exact=True).click()
        second.locator("[name=policySSH]").wait_for(state="detached")
        assert page.evaluate("policySaved.roles.admin===true && deployed.action==='inspect' && deployed.id==='p3'")
        assert first.locator("[data-step=done]").count()==2
        second.locator("[name=prepareCollection]").wait_for()
        assert not second.locator("[name=configureSSH],[name=settingsSSH]").count()
        page.evaluate("window.remedy='policy'")
        second.locator("[name=retrySSH]").click()
        second.locator("[name=policySSH]").click()
        page.locator("[name=personal_0]").select_option("admin")
        assert page.locator("[name=prepareLinux]").is_checked()
        page.get_by_role("dialog").filter(has_text="Configurer l’accès SSH · PVE3").get_by_role("button",name="Enregistrer",exact=True).click()
        page.fill(".credential-prompt-dialog input", "session")
        page.press(".credential-prompt-dialog input", "Enter")
        page.fill("[name=itops_prompt_value]", "installer")
        page.press("[name=itops_prompt_value]", "Enter")
        for password in ("temporary", "session"):
            page.fill(".credential-prompt-dialog input", password)
            page.press(".credential-prompt-dialog input", "Enter")
        page.wait_for_function("window.remedy==='elevate'")
        page.locator(".credential-prompt-dialog [name=session_password]").fill("test-only")
        page.get_by_role("button", name="Autoriser pour cet hôte").click()
        second.locator("[data-step=done]").first.wait_for()
        assert page.evaluate("deployed.id==='p3' && deployed.session_password==='test-only'")
        assert first.locator("[data-step=done]").count()==2
        report.get_by_role("button",name="Retour à la sélection").click()
        page.locator("#deploy-body [data-tree-select-row]").first.check()
        page.click('[name=deploy]')
        page.click("[data-itops-confirm-ok]")
        page.wait_for_function("document.querySelectorAll('[data-step=done]').length===3")
        assert page.evaluate("deployed")==dict(assignment="rule1",revision=1,id="p1",ip="192.0.2.7",action="deploy",confirmed=True)
        page.get_by_role("button",name="Retour à la sélection").click()
        page.click("[name=finish]")
        page.evaluate("""async () => {
            window.setupSteps=[];
            const device={device_type:"server",device_subtype:"ProxmoxVE",id:"p1",name:"PVE1",ip:"192.0.2.7"};
            const access=[{code:"network_equipment",granted:true,permissions:[
                "ssh_manage_keys","ssh_manage_privileges","credentials_manage","ssh_verify_hosts","ssh_connect","ssh_elevate","ssh_deploy_keys"
            ]}];
            const actions=[{target_kind:"builtin",target_value:"ssh",action_key:"ssh"}];
            const policy={dtype:"server",os:"ProxmoxVE",linux_server:true,id:"p1",ip:device.ip,configured:true,enabled:true,enrollment:true};
            const repo={getSchema:()=>({actions}),loadSchema:async()=>{},sshPolicies:async()=>({devices:[policy]}),
                prepareTerminal:async (d,p)=>{
                setupSteps.push(p.enrollment);
                if(!p.restricted_setup || p.login!=="installer")throw Error("scope");
                if(p.enrollment==="preview")return {step:"enrollment",allow_admin:true,address:d.ip,port:22,token:"test"};
                if(p.password!=="temporary"||p.session_password!=="session"||p.scope!=="test")throw Error("credentials");
                if(!p.install_sudo)return {step:"sudo_required",address:d.ip,port:22,token:"test",
                    target:{distribution:"debian",version:"13",codename:"trixie",arch:"amd64"},bundles:["a".repeat(64)]};
                if(p.offline_bundle!=="a".repeat(64))throw Error("offline");
                return {step:"ready",method:"personal"};
            }};
            const ssh=NMPSharedSSHPolicies;
            await ssh.loadPreparationTargets(repo,access);
            if(ssh.preparationActions(device,actions,access)[0]?.id!=="ssh-prepare"||
                ssh.preparationActions(device,actions,[]).length||ssh.preparationActions(device,[],access).length||
                ssh.preparationActions({...device,device_subtype:"Windows"},actions,access).length||
                ssh.preparationActions({...device,ip:"192.0.2.10"},actions,access).length)throw Error("Eligibility");
            window.currentActions=()=>ssh.preparationActions(device,actions,access,NMPCollectors.detailActions([device]));
            window.prepared=ssh.prepareDevice(repo,device,access,document.body,()=>window.redrawn=true);

        }""")
        page.fill("[name=itops_prompt_value]", "installer")
        page.press("[name=itops_prompt_value]", "Enter")
        for password in ("temporary", "session"):
            page.fill(".credential-prompt-dialog input", password)
            page.press(".credential-prompt-dialog input", "Enter")
        assert page.locator("select[name=bundle]").input_value()=="a"*64
        assert "trixie amd64" in page.locator("[name=command]").input_value()
        page.locator("form").filter(has=page.locator("select[name=bundle]")).locator("button[type=submit]").click()
        page.get_by_role("button",name="Installer sudo et continuer").click()
        page.evaluate("prepared")
        page.click("[name=deployPrepared]")
        assert page.locator("[data-deploy-list] [data-tree-select-row]").count()==1
        assert "PVE1" in page.locator("[data-deploy-list]").inner_text()
        page.click("[name=finish]")
        assert page.evaluate("setupSteps")==["preview","install","install"]
        assert page.evaluate("redrawn && currentActions().map(a=>a.id)")==["device:collection"]
        page.evaluate("""async () => {
            const original=window.requestJson;
            window.restoreRequests=()=>{window.requestJson=original;};
            window.requestJson=(path,options)=>path.endsWith("/catalog")?
                {revision:1,devices:[{module:"server",id:"p1",name:"PVE1",ip:"192.0.2.7"}],
                    types:[{code:"server",label:"Serveur",systems:["Linux"]}]}:
                path.endsWith("/visible-targets")?{targets:[["device","server","p1"]]}:original(path,options);
            await NMPCollectors.configureDevice({device_type:"server",id:"p1",ip:"192.0.2.7"},()=>{});
        }""")
        assert page.locator("[data-target] [name=record_id]").input_value()=="p1"
        assert page.locator("[data-target] [name=record_id]").is_disabled()
        page.locator("form").filter(has=page.locator("[data-target]")).locator("[name=cancel]").click()
        page.evaluate("NMPCollectors.loadTargets()")
        assert page.evaluate("currentActions().map(a=>a.id)")==["snmp:details"]
        page.evaluate("restoreRequests()")
        page.evaluate("NMPSharedUi.notifications.dismiss('deploy-ssh')")
        page.evaluate("""() => {
            const box=document.createElement("div");
            NMPSharedUi.progress.render(box,{label:"Test",total:5,completed:3});
            if(box.querySelector("progress").value!==3)throw Error("progress");
            NMPSharedUi.progress.render(box,{label:"Test",steps:["SSH","API","Coffre"],completed:1,error:"Échec"});
            if(!box.querySelector("[data-step=failed]")||!box.querySelector("[data-step=waiting]"))throw Error("steps");
        }""")
        icon=page.locator('[data-tree-action="agentScript"]')
        icon.wait_for(timeout=4000)
        assert icon.count()==1
        icon.click()
        assert page.input_value("[name=system]")=="Proxmox VE"
        assert not page.locator("[name=system]").is_editable()
        assert not page.locator("[name=account]").is_editable()
        page.fill("[name=source_ip]", "192.0.2.7")
        with page.expect_download(timeout=5000) as pending:
            page.get_by_text("Télécharger le script", exact=True).click()
        download = pending.value
        assert download.suggested_filename == "itops-snmp.sh"
        import json

        params = json.loads(download.path().read_text(encoding="utf-8"))
        assert params["source_ip"] == "192.0.2.7"
        assert params["assignment"]=="rule1" and "credential_id" not in params
        page.click("[name=add]")
        page.select_option("[name=scope]", "device")
        assert page.locator("[name=record_id]").count() == 1
        page.click("[name=cancel]")
        page.click("[name=navigate][value=profiles]")
        page.click("[name=navigate][value=supervision]")
        page.click("[name=navigate][value=runs]")
        page.click("#collector-editor button[type=submit]")
        assert "192.0.2.1" in page.locator("#snmp-body").inner_text(timeout=3000)
        page.click("[name=navigate][value=history]")
        page.click("#collector-editor button[type=submit]")
        path = page.locator(".shared-measure-series path").get_attribute(
            "d", timeout=3000
        )
        assert path.count("M") == 2 and "L" not in path
        page.get_by_role("button", name="Fermer la notification").click()
        page.click("[name=navigate][value=assignments]")
        page.get_by_role("button", name="Modifier", exact=True).first.click()
        assert page.input_value("[name=profile_id]") == "saved"
        page.click("[name=probe]")
        page.get_by_text("AB:CD",exact=False).wait_for(timeout=4000)
        page.click("[data-itops-confirm-ok]")
        page.get_by_text("Connexion réussie", exact=False).wait_for(timeout=4000)
        page.get_by_text("Enregistrer l’affectation", exact=True).click()
        page.get_by_role("button", name="Confirmer", exact=True).click()
        page.wait_for_function("writes.length===4")
        assert page.evaluate(
            "writes.at(-1).revision===2 && writes.at(-1).value.credential_id==='vault'"
        )
        assert page.evaluate("writes.at(-1).value.os_name") == "Synology DSM"
        page.get_by_role("button", name="Fermer la notification").click()
        page.evaluate("""async () => {
            window.state={sessionSubject:"admin",sessionRoleCode:""};
            const controller=NMPDeviceEditorController.create({
                repository:{load:async()=>({}),loadSchema:async()=>({fields:[
                    {field_key:"type",label:"OS",options:"Windows,Synology DSM"}
                ]}),accessCredentials:async()=>({items:[],can_manage:true})},
                workflow:{updateDevice:async()=>{}}
            });
            window.openFixture=()=>controller.openEdit({device:{device_type:"switch",name:"Syno-Info",id:"x",ip:"192.0.2.1",device_subtype:"Synology DSM"},
                deviceId:"x",present:({bodyMarkup})=>{root.innerHTML=bodyMarkup;return {body:root};}});
            await openFixture();
        }""")
        assert page.locator("itops-measures input").first.input_value() == "<img src=x>"
        assert not page.locator("itops-measures img").count()
        page.get_by_text("Disques", exact=True).click()
        assert page.locator("itops-measures details input").input_value() == "SSD"
        page.evaluate(
            "async()=>{window.failed=true;const el=document.querySelector('itops-measures'); await el.load(el.generation,false)}"
        )
        assert (
            page.locator("itops-measures")
            .inner_text()
            .count("Authentification refusée")
            == 1
        )
        assert not page.locator("itops-measures input").count()
        assert not page.locator("[name=configure_snmp]").count()
        assert (
            "SNMP" not in page.locator("[data-device-access-credentials]").inner_text()
        )
        assert page.locator("[name=snmp_mode]").is_visible()
        assert page.input_value("[name=snmp_mode]") == "auto"
        assert "saved" in page.locator("[name=snmp_mode]").locator("..").inner_text()
        page.select_option("[name=snmp_mode]", "off")
        page.select_option("[name=device_subtype]", "Windows")
        assert page.input_value("[name=snmp_mode]") == "off"
        page.click("#shared-device-editor-form button[type=submit]")
        page.wait_for_function("writes.length===5")
        assert page.evaluate("writes.at(-1).value") == dict(
            module="switch", record_id="x", disabled=True
        )
        page.evaluate("async()=>{window.readOnly=true; await openFixture()}")
        assert page.locator("[name=snmp_mode]").is_disabled()
        assert "Droits" in page.locator('[data-shared-field="snmp_mode"]').inner_text()
        page.evaluate("""async()=>{
            const original=window.requestJson;
            window.requestJson=(path,...args)=>path==="/collectors/status"?Promise.reject(Error()):original(path,...args);
            try { await openFixture(); } finally { window.requestJson=original; }
        }""")
        assert page.locator("[name=snmp_mode]").is_disabled()
        assert (
            "Chargement SNMP impossible"
            in page.locator('[data-shared-field="snmp_mode"]').inner_text()
        )
        page.evaluate(
            "async () => { window.readOnly=true; await NMPCollectors.mount({root,requestJson}); }"
        )
        assert not page.locator("[name=settings],[name=add]").count()
        assert not page.get_by_role("button", name="Modifier", exact=True).count()
        page.click("[name=navigate][value=supervision]")
        page.click("[name=navigate][value=runs]")
        assert "192.0.2.1" in page.locator("#snmp-body").inner_text()
        page.click("[name=navigate][value=preview]")
        page.click("[name=test]")
        page.evaluate("NMPSharedUi.shell.replaceContent(root,'Autre rubrique')")
        assert not page.locator("[data-shared-child-modal]").count()
        assert not errors
        page.evaluate("""()=>{
            window.readOnly=false;
            window.state={sessionSubject:"sa"};
            root.innerHTML='<form><input name="record_field_adresse_ip" value="192.0.2.9">'+
                NMPCollectors.markup("custom","copieur","demo","adresse_ip")+'</form>';
        }""")
        page.locator("[name=configure_snmp]").click(timeout=3000)
        assert page.input_value("[name=address_field]", timeout=3000) == "adresse_ip"
        assert page.input_value("[name=approved_ip]") == "192.0.2.9"
        page.get_by_text("Fermer", exact=True).first.click(timeout=3000)
        page.evaluate("""async()=>{
            const rows=[{id:"one"},{id:"two"},{id:"three"}];
            await NMPCollectors.enrichAccounts(rows,async()=>[
                {record_id:"one",id:"v",version:"v3",systems:"Synology DSM"},
                {record_id:"two",id:"c",version:"v2c"}]);
            window.accountTypes=rows.map(row=>row.technicalIdentity.version);
            window.accountActions=rows.map(row=>NMPCollectors.secretActions(row.technicalIdentity).map(a=>a.id));
            await NMPCollectors.enrichAccounts(rows,async()=>{throw Error("Accès refusé")});
            window.denied=NMPCollectors.secretActions(rows[0].technicalIdentity);
        }""")
        assert page.evaluate("accountTypes") == ["v3", "v2c", "standard"]
        assert page.evaluate("accountActions") == [
            ["credential:auth", "credential:privacy"],
            ["credential:community"],
            [],
        ]
        assert page.evaluate("denied") == []
        page.evaluate("""async()=>{
            window.identityWrites=[];
            window.requestJson=async(path,options)=>options?.method==="PUT" ?
                identityWrites.push(JSON.parse(options.body)) :
                path.endsWith("/catalog")?{hypervisors:["host"],owners:{"lab:blocked":"other"},types:[{code:"server",label:"Serveur"}],devices:[{module:"lab",id:"blocked",name:"Reserved",type:"Linux"},{module:"lab",type:"Linux",id:"two",name:"Other",ip:"192.0.2.4"},{module:"server",type:"ProxmoxVE",id:"host",name:"PVE",ip:"192.0.2.3",web_url:"https://192.0.2.3:8006"}]}:
                {revision:3,version:"v3",code:"v",username:"fixture",auth_protocol:"sha1"};
            window.revealSnmpSecret=(code,field)=>window.lastReveal=[code,field];
            root.innerHTML='<form><itops-technical-identity data-record="id" data-edit="true"></itops-technical-identity>'+
                '<div class="modal-settings-grid" data-standard-credentials><input name="record_credential_login"></div></form>';
            window.identity=root.querySelector("itops-technical-identity");
            await identity.ready;
        }""")
        assert page.input_value("[name=credential_type]", timeout=3000) == "v3"
        assert not page.locator("[name=record_credential_login]").is_visible()
        assert page.input_value("[name=snmp_auth_protocol]") == "sha1"
        assert page.input_value("[name=snmp_auth]") == ""
        assert page.evaluate("identity.prepare()") is None
        page.locator("[data-snmp-reveal=privacy]").click(timeout=3000)
        assert page.evaluate("lastReveal") == ["v", "privacy"]
        assert page.locator("[name=credential_type] option").count() == 4
        page.select_option("[name=credential_type]", "api_token")
        page.select_option("[name=snmp_device_id]", "server:host",timeout=3000)
        page.check("[name=multi_token]",timeout=3000)
        page.fill("[name=snmp_username]","test@pve!read")
        assert not page.locator("[name=token_type],[name=token_os],[name=token_target],[name=token_secret]").count()
        page.click("[data-token-list] [name=add_token]",timeout=3000)
        page.select_option("[name=token_type]", "server")
        page.click("[name=cancel_token]")
        assert not page.locator("[data-token-editor]").count()
        page.click("[name=add_token]")
        assert page.input_value("[name=token_type]") == ""
        assert page.input_value("[name=token_target]") == ""
        assert page.locator('[role="dialog"] [data-token-editor]').is_visible()
        assert page.locator("[name=token_target] option").count() == 3
        assert page.is_hidden("[name=open_interface]")
        page.select_option("[name=token_target]", "server:host")
        assert page.is_visible("[name=open_interface]")
        page.select_option("[name=token_target]", "lab:two")
        assert page.is_hidden("[name=open_interface]")
        page.select_option("[name=token_type]", "server")
        page.select_option("[name=token_os]", "ProxmoxVE")
        assert page.locator("[name=token_target] option").count() == 2
        page.select_option("[name=token_target]", "server:host")
        page.fill("[name=token_secret]", "first-fixture")
        page.evaluate("() => {window.open=(...args)=>window.opened=args;}")
        page.evaluate("""() => Object.defineProperty(navigator, "clipboard", {
            configurable:true, value:{writeText:async value=>{window.copied=value;}}
        }) && true""")
        page.click("[name=copy_login]", timeout=3000)
        assert page.evaluate("window.copied") == "test@pve!read"
        page.evaluate("() => { delete navigator.clipboard; }")
        page.click("[name=open_interface]")
        assert page.evaluate("window.opened") == ["https://192.0.2.3:8006/", "_blank", "noopener,noreferrer"]
        assert page.input_value("[name=token_secret]") == "first-fixture"
        page.click("[name=confirm_token]")
        assert not page.locator("[data-token-editor]").count()
        page.click("[name=add_token]")
        assert page.input_value("[name=token_secret]") == ""
        page.select_option("[name=token_type]", "lab")
        assert page.input_value("[name=token_os]") == ""
        page.select_option("[name=token_os]", "Linux")
        page.select_option("[name=token_target]", "lab:two")
        assert page.is_hidden("[name=open_interface]")
        page.fill("[name=token_secret]", "token.with+symbols")
        page.click("[name=confirm_token]")
        assert not page.locator("[data-token-editor]").count()
        page.evaluate("()=>{identity.prepare().then(save=>save())}")
        page.click("[data-itops-confirm-ok]",timeout=3000)
        page.wait_for_function("identityWrites.length===1",timeout=3000)
        assert page.evaluate("identityWrites.pop().value") == {
            "version":"api_token","username":"test@pve!read","multi_token":True,
            "filter_type":"lab","filter_os":"Linux","remove_ids":[],
            "tokens":{"server:host":"first-fixture","lab:two":"token.with+symbols"}
        }
        assert page.is_disabled("[name=multi_token]")
        assert page.locator("[name=snmp_auth]").count()==1
        assert not page.locator("[name=snmp_privacy],[name=snmp_auth_protocol]").count()
        page.select_option("[name=credential_type]", "standard")
        assert page.locator("[name=record_credential_login]").is_visible()
        assert not page.locator("[name=snmp_auth]").count()
        page.select_option("[name=credential_type]", "v2c")
        page.fill("[name=snmp_community]", "fixture-v2")
        page.evaluate("()=>{identity.prepare().then(save=>save())}")
        page.click("[data-itops-confirm-ok]", timeout=3000)
        page.wait_for_function("identityWrites.length===1", timeout=3000)
        assert page.evaluate("identityWrites[0].value") == {
            "version": "v2c",
            "community": "fixture-v2",
        }
        page.evaluate("""async()=>{
            const previous=window.requestJson;
            window.requestJson=async(path,options)=>path.endsWith("/identity")?
                {revision:4,version:"api_token",username:"test@pve!read",code:"shared",multi_token:true,device_ids:["server:host"]}:
                previous(path,options);
            await identity.load();
            await identity.targets;
        }""")
        assert page.input_value("[name=credential_type]")=="api_token"
        assert page.evaluate("identity.prepare()") is None
        page.locator("[data-token-list] [data-tree-action=reveal]").click(timeout=3000)
        assert page.evaluate("lastReveal")==["shared","token-server:host"]
        page.click("[data-token-list] [data-tree-action=edit]",timeout=3000)
        assert page.is_disabled("[name=token_target]")
        assert page.is_visible("[name=open_interface]")
        assert not page.locator("[name=token_type]").count()
        page.evaluate("() => {Object.defineProperty(navigator,'clipboard',{configurable:true,value:null});}")
        page.click("[name=copy_login]", timeout=3000)
        assert page.locator("[name=token_login]").evaluate(
            "el => el.readOnly && el.selectionStart === 0 && el.selectionEnd === el.value.length && !!el.value"
        )
        page.evaluate("() => {delete navigator.clipboard;}")
        page.fill("[name=token_secret]", "replacement-fixture")
        page.click("[name=confirm_token]")
        assert page.evaluate("identity.readTokens().tokens")=={"server:host":"replacement-fixture"}
        assert not page.locator("[data-token-editor]").count()
        page.click("[name=add_token]")
        assert page.locator("[name=token_target] option").count()==2
        page.select_option("[name=token_target]", "lab:two")
        page.fill("[name=token_secret]","test-fixture")
        page.click("[name=confirm_token]")
        assert not page.locator("[data-token-editor]").count()
        assert page.is_disabled("[name=add_token]")
        assert "test-fixture" not in page.locator("[data-token-list]").inner_text()
        page.locator("[data-token-list] [data-tree-action=delete]").last.click(timeout=3000)
        page.click("[data-itops-confirm-ok]",timeout=3000)
        page.locator("[name=add_token]").wait_for(timeout=3000)
        assert page.is_enabled("[name=add_token]")
        page.evaluate("""async()=>{
            window.requestJson=async(path,options)=>options?.method==="PUT" ?
                identityWrites.push({path,...JSON.parse(options.body)}) : {revision:4,version:"standard"};
            root.innerHTML='<form><itops-technical-identity data-record="" data-edit="true"></itops-technical-identity>'+
                '<div data-standard-credentials><input name="record_credential_login"></div></form>';
            window.identity=root.querySelector("itops-technical-identity");
            await identity.ready;
        }""")
        assert page.input_value("[name=credential_type]", timeout=3000) == "standard"
        page.select_option("[name=credential_type]", "v2c")
        page.fill("[name=snmp_community]", "new-fixture")
        page.evaluate(
            "async()=>{const save=await identity.prepare(); await save('created')}"
        )
        assert (
            page.evaluate("identityWrites.at(-1).path")
            == "/collectors/accounts/created/identity"
        )
        page.evaluate("""async()=>{
            window.state={sessionSubject:"sa"};
            const row={device_type:"switch",id:"x",name:"Syno-Info",ip:"192.0.2.1"};
            window.requestJson=async(path,options)=>{
                if(path.endsWith("visible-targets")) return {paused:true,targets:[["device","switch","x"]],
                    os_rules:[{module:"server",os_name:"Synology DSM"}],disabled_devices:{server:["z"]}};
                if(path.includes("/record?")) return {b:{paused:true,label:"Synology DSM",values:[],metrics:{
                    system:{label:"État système",oid:"1.3.6.1.4.1.6574.1.1.0"},
                    temperature:{label:"Température"},missing:{label:"Indisponible"},
                    memory:{label:"Mémoire",oid:"1.3.6.1.4.1.2021.4.6.0"},
                    ram_total:{label:"Mémoire physique",category:"Mémoire"},
                    ram_cached:{label:"Cache",category:"Mémoire"},
                    ram_buffers:{label:"Tampons",category:"Mémoire"},
                    cores:{label:"Charge",category:"Processeurs",kind:"table",oid:"1.3.6.1.2.1.25.3.3.1.2"},
                    raid_free:{kind:"table",label:"Libre",oid:"1.3.6.1.4.1.6574.3.1.1.4"},
                    raid_total:{kind:"table",label:"Total",oid:"1.3.6.1.4.1.6574.3.1.1.5"},
                    disk:{kind:"table",label:"Disque",category:"Disques",oid:"1.3.6.1.4.1.6574.2.1.1.2"},cpu:{label:"CPU"}}}};
                if(path.endsWith("/history")) return [3,2,1].map(t=>({observed_at:t,
                    values:[{metric:"cpu",attempt:t,value:t===2?null:10*t,quality:t===2?"timeout":"ok"}]}));
                if(path.endsWith("/preview")) window.previewCount=(window.previewCount||0)+1;
                if(path.endsWith("/preview") && JSON.parse(options.body).code==="b") return [
                    {metric:"memory",quality:"ok",value:27,unit:"%"},
                    {metric:"ram_total",quality:"ok",value:1024000,unit:"Kio"},
                    {metric:"ram_cached",quality:"ok",value:204800,unit:"Kio"},
                    {metric:"ram_buffers",quality:"ok",value:102400,unit:"Kio"},
                    {metric:"cores",instance:"1",quality:"ok",value:13,unit:"%"},
                    {metric:"system",quality:"ok",value:1},{metric:"disk",instance:"1",quality:"ok",value:"<img src=x>"},
                    {metric:"raid_free",instance:"0",quality:"ok",value:"250000000000"},
                    {metric:"raid_total",instance:"0",quality:"ok",value:"1000000000000"},
                    {metric:"cpu",quality:"ok",value:18,unit:"%"},
                    {metric:"temperature",quality:"ok",value:35,unit:"°C"},
                    {metric:"missing",quality:"unsupported"}];
                throw Error(path);
            };
            await NMPCollectors.loadTargets();
            if(NMPCollectors.detailActions([row])[0].id!=="snmp:details" || NMPCollectors.actions([row]).length ||
               NMPCollectors.detailActions([{...row,id:"y"}]).length) throw Error("actions");
            const inherited={device_type:"server",type:"Synology DSM",id:"y"};
            if(!NMPCollectors.detailActions([inherited]).length ||
               NMPCollectors.detailActions([{...inherited,id:"z"}]).length ||
               NMPCollectors.detailActions([{...inherited,type:"Linux"}]).length) throw Error("inheritance");
            const tree=NMPSharedUi.treeView;
            root.innerHTML=tree.buildSectionMarkup({title:"Serveurs",headId:"head",bodyId:"body",searchId:"search"});
            class Devices extends tree.SharedTreeView {}
            new Devices({headElement:root.querySelector("#head"),bodyElement:root.querySelector("#body"),
                getRows:()=>[row,inherited],getRowKey:item=>item.id,getColumns:()=>[{key:"actions",label:"Actions",actions:true}],
                rowActions:rows=>NMPCollectors.detailActions(rows),
                onTreeAction:({actionId,rows})=>actionId==="snmp:configure"?
                    window.configureId=rows[0].id:NMPCollectors.details(rows[0])}).render();
        }""")
        pending = page.locator('[data-tree-action="snmp:configure"].is-muted')
        assert pending.is_enabled()
        pending.click(timeout=3000)
        assert page.evaluate("window.configureId") == "y"
        assert not page.locator(".snmp-details").count()
        page.evaluate("""()=>{
            const frame=document.createElement("div");
            frame.className="shared-page-shell";
            frame.innerHTML='<aside class="shared-page-sidebar"><a href="#other">Navigation</a></aside><div class="shared-page-content"></div>';
            root.before(frame);
            root.classList.add("workspace");
            frame.lastElementChild.append(root);
        }""")
        page.locator('[data-tree-action="snmp:details"] svg').click(timeout=3000)
        panel = page.locator(".snmp-details")
        panel.get_by_text("Normal", exact=True).wait_for(timeout=3000)
        assert page.evaluate("window.previewCount") == 1
        assert not panel.locator("[name=section]").count()
        panel.locator("[name=expand]").click(timeout=3000)
        panel.locator(".shared-measure-series svg").wait_for(timeout=3000)
        assert panel.locator(".shared-measure-series circle").count() == 2
        assert panel.locator(".snmp-kpi").count() == 4
        assert panel.locator(".snmp-kpi").first.bounding_box()["height"] <= 100
        assert panel.locator(".snmp-kpi strong").first.evaluate(
            "node => parseFloat(getComputedStyle(node).fontSize) <= 21"
        )
        assert "1 000 Mio" in panel.locator(".snmp-kpis").inner_text()
        assert not panel.locator("[name=dismiss]").count()
        assert "430 Mio" in panel.locator(".snmp-legend").inner_text()
        assert panel.locator(".snmp-memory rect").count() == 4
        assert panel.locator(".snmp-core progress").get_attribute("value") == "13"
        assert panel.locator(".snmp-drive").count() == 1
        assert not panel.locator("img").count()
        assert panel.locator(".snmp-pool progress").get_attribute("value") == "75"
        assert "L" not in panel.locator(".shared-measure-series path").get_attribute(
            "d"
        )
        assert page.evaluate("window.previewCount") == 1
        for label, target in [
            ("Processeur", "Processeurs"),
            ("Mémoire RAM", "Mémoire"),
            ("Température", "Disques"),
            ("RAID 0", "Stockage"),
        ]:
            tile = panel.locator(".snmp-kpi", has_text=label)
            if target == "Mémoire":
                tile.locator("button").press("Enter")
            else:
                tile.click()
            assert (
                panel.locator('.snmp-switcher [aria-pressed="true"]').inner_text()
                == target
            )
        assert page.evaluate("window.previewCount") == 1
        panel.get_by_role("button", name="Vue d’ensemble", exact=True).click()
        content = page.locator(".shared-page-content")
        detail = content.locator(".app-modal-panel:has(.snmp-details)")
        assert detail.bounding_box()["x"] >= content.bounding_box()["x"] > 0
        assert detail.bounding_box()["width"] <= content.bounding_box()["width"]
        page.locator(".shared-page-sidebar a").click(trial=True)
        page.set_viewport_size({"width": 800, "height": 720})
        assert detail.bounding_box()["width"] <= 800
        page.set_viewport_size({"width": 1280, "height": 720})
        panel.locator("[name=reload]").click(timeout=3000)
        assert "Normal" in panel.inner_text()
        panel.get_by_text("Disques", exact=True).click(timeout=3000)
        assert "<img src=x>" in panel.inner_text()
        assert not panel.locator("img").count()
        panel.get_by_text("Stockage", exact=True).click(timeout=3000)
        assert panel.locator("progress[data-usage]").get_attribute("value") == "75"
        assert "250 Go" in panel.inner_text()
        panel.get_by_role("button", name="Explorateur OID", exact=True).click()
        panel.locator("#snmp-detail-search").fill("1.3.6.1.4.1.6574.3.1.1.4.0")
        assert "250 Go" in panel.locator("#snmp-detail-body").inner_text()
        assert not panel.locator("img").count()
        panel.get_by_text("Diagnostic (1)", exact=True).click(timeout=3000)
        assert "Non pris en charge" in panel.inner_text()
        panel.locator("[name=expand]").click(timeout=3000)
        assert not panel.locator("[name=section]").count()
        page.evaluate("""() => {
            const original = window.requestJson;
            window.requestJson = async (path,options) => {
                if(path.endsWith("/preview")) throw Error("Lecture impossible");
                if(path.endsWith("/history")) return [];
                return original(path,options);
            };
        }""")
        panel.locator("[name=reload]").click(timeout=3000)
        assert not errors, (errors, panel.inner_text())
        panel.get_by_text("Dernières valeurs conservées").wait_for(timeout=3000)
        assert "Normal" in panel.inner_text()
        panel.locator("[name=dismiss]").click(timeout=3000)
        page.evaluate('NMPCollectors.details({device_type:"switch",id:"x"})')
        panel.locator("[name=expand]").click(timeout=3000)
        panel.get_by_text("deux relevés").wait_for(timeout=3000)
        page.locator(".shared-page-sidebar a").click()
        assert not panel.count()
        assert page.locator('[data-tree-action="snmp:details"]').first.is_visible()
        page.evaluate("""async()=> {
            window.requestJson=async(path)=> {
                if(!path.includes("/record?")) throw Error("Unexpected request");
                return {b:{refresh_due:false,label:"Récent",metrics:{},values:[]}};
            };
            await NMPCollectors.details({device_type:"switch",id:"x"});
        }""")
        assert "Lecture impossible" not in panel.inner_text()
        assert "Unexpected request" not in panel.inner_text()
        assert panel.locator("[name=reload]").is_visible()
        for button in page.get_by_role("button", name="Fermer la notification").all():
            button.click()
        panel.locator("[name=dismiss]").click()
        page.evaluate("""async()=> {
            state.sessionSubject="reader";
            window.requestJson=async(path)=> {
                if(!path.includes("/record?")) throw Error("Unexpected request");
                return {b:{label:"Lecture",metrics:{},values:[]}};
            };
            await NMPCollectors.details({device_type:"switch",id:"x"});
        }""")
        assert "Consultation des mesures enregistrées" in panel.inner_text()
        assert not panel.locator("[name=reload]").count()
        panel.locator("[name=dismiss]").click()
        page.evaluate("""async()=> {
            state.sessionSubject="sa";
            window.requestJson=async(path)=>path.endsWith("/history")?[2,1].map(t=>({observed_at:t,
                values:[{metric:"cpu",instance:"pve",attempt:t,value:t,quality:"ok",unit:"%"}]})):
                ({b:{label:"Proxmox",refresh_due:false,protocol:"proxmox",metrics:{
                cpu:{label:"CPU",category:"Nœuds",kind:"table"},uptime:{label:"Durée",category:"Nœuds",kind:"table"},
                guest_status:{label:"État",category:"VM et LXC",kind:"table"}},
                values:[{metric:"cpu",instance:"pve",quality:"ok",unit:"%",value:25},
                {metric:"uptime",instance:"pve",quality:"ok",unit:"s",value:90000},
                {metric:"guest_status",instance:"qemu/101",quality:"ok",value:"running"}]}});
            await NMPCollectors.details({device_type:"switch",id:"x"});
        }""")
        assert "1 j 1 h" in panel.inner_text()
        panel.locator("[name=expand]").click(timeout=3000)
        panel.locator("[data-charts] .shared-measure-series").wait_for(timeout=3000)
        panel.locator(".snmp-kpi-link").last.click(timeout=3000)
        assert "qemu/101" in panel.inner_text()
        panel.locator("[name=expand]").click(timeout=3000)
        assert panel.locator("[name=reload]").is_visible()
        panel.locator("[name=dismiss]").click(timeout=3000)
        assert not errors
        browser.close()
