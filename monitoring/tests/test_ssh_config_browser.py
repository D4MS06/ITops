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
        p.evaluate("""async()=>{
        const schema={fields:['name','ip','device_subtype','device_login','device_password'].map(field_key=>({field_key})),actions:[{action_key:'ssh',target_kind:'builtin',target_value:'ssh',os_scope:'Linux'}]};
        const repository={load:async()=>null,loadSchema:async()=>schema,
        accessCredentials:async()=>({items:[{access:'ssh',login:'test',has_password:true}],can_manage:true,can_configure_ssh:true}),
        terminalConfig:async()=>({address:'127.0.0.1',trust_mode:'trusted',approved_key:'',roles:[],eligible_roles:['tech'],port:22,policy:'confirm',version_token:'v1'}),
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
        p.add_script_tag(path=web/"shared_ssh_accounts.js")
        p.evaluate("""async () => {
            const row = {dtype:"switch", device_id:"1",name:"SW-Test", account_id:"abc",
                login:"tech",keys:[],roles:["tech"],version_token:"v1",host_enabled:true,enabled:true};
            await NMPSharedSSHAccounts.mount(root, {
                loadAll:async()=>[{device_type:"switch",id:"1",name:"SW-Test",ip:"127.0.0.1",device_subtype:"Linux"}],
                loadSchema:async()=>null,
                getSchema:()=>({actions:[{action_key:"ssh",target_kind:"builtin",target_value:"ssh",os_scope:"Linux"}]}),
                sshAccounts: async()=>[row],
                terminalConfig:async()=>({eligible_roles:["tech"],trust_mode:"manual"}),
                changeSshAccount: async(r, data)=>{ window.change=data;return {ok:true}; }
            });
        }""")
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
