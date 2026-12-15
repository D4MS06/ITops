const assert = require('node:assert/strict');
const {execFileSync,spawnSync} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const project = path.resolve(__dirname,'../..');
const bash = process.platform === 'win32' ? 'C:/Program Files/Git/bin/bash.exe' : 'bash';
const shellPath = value => value.replaceAll('\\','/');

function fixture(t) {
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'itops-dependencies-'));
 t.after(()=>{
  assert.ok(path.resolve(root).startsWith(path.resolve(os.tmpdir())+path.sep));
  assert.ok(path.basename(root).startsWith('itops-dependencies-'));
  fs.rmSync(root,{recursive:true,force:true});
 });
 fs.mkdirSync(path.join(root,'.venv/bin'),{recursive:true});
 fs.mkdirSync(path.join(root,'deployment'));
 fs.copyFileSync(path.join(project,'deployment/debian-packages.txt'),path.join(root,'deployment/debian-packages.txt'));
 const stub=path.join(root,'.venv/bin/python');
 fs.writeFileSync(stub,`#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$TASK_LOG"
if [[ "$*" == *"$FAIL_AT"* && -n "$FAIL_AT" ]]; then exit 7; fi
`,{mode:0o755});
 const helper=path.join(root,'runtime_dependencies.sh');
 fs.writeFileSync(helper,fs.readFileSync(path.join(project,'scripts/linux/runtime_dependencies.sh'),'utf8').replaceAll('\r\n','\n'));
 const env={...process.env,TASK_ROOT:shellPath(root),TASK_HELPER:shellPath(helper),TASK_LOG:shellPath(path.join(root,'calls.log')),FAIL_AT:''};
 return {root,env,log:()=>fs.readFileSync(path.join(root,'calls.log'),'utf8').trim().split(/\r?\n/)};
}

test('bootstrap and upgrade source the same prerequisite engine before service activation',()=>{
 for(const [file,start] of [['bootstrap_debian.sh','systemctl enable --now itops'],['upgrade_itops.sh','systemctl restart']]){
  const source=fs.readFileSync(path.join(project,'scripts/linux',file),'utf8');
  assert.match(source,/\. "\$\{APP_DIR\}\/scripts\/linux\/runtime_dependencies\.sh"/);
  assert.match(source,/ensure_itops_system_dependencies "\$\{APP_DIR\}"/);
  assert.ok(source.indexOf('ensure_itops_application_dependencies "${APP_DIR}"')<source.indexOf(start));
  execFileSync(bash,['-n'],{input:source.replaceAll('\r\n','\n')});
 }
});

test('system prerequisites include network probes and are shared with initial installation',t=>{
 const f=fixture(t);
 execFileSync(bash,['-c',`set -euo pipefail
. "$TASK_HELPER"
apt-get() { printf '%s\\n' "$*" >> "$TASK_LOG"; }
ensure_itops_system_dependencies "$TASK_ROOT"
`],{env:f.env});
 const calls=f.log();
 assert.equal(calls[0],'update -y');
 const packages=calls[1].split(' ');
 for(const name of ['python3-venv','mariadb-client','ca-certificates','iputils-ping','iproute2','net-tools','traceroute','dnsutils','snmp','cifs-utils','openssh-client'])assert.ok(packages.includes(name),name);
 assert.ok(!packages.includes('dist-upgrade'));
});

test('application prerequisites check Python consistency before verifying browser assets',t=>{
 const f=fixture(t);
 execFileSync(bash,['-c','set -euo pipefail; . "$TASK_HELPER"; ensure_itops_application_dependencies "$TASK_ROOT"'],{env:f.env});
 const calls=f.log();
 assert.equal(calls[0],'-m pip install --upgrade pip');
 assert.ok(calls[1].includes('-m pip install -r '));
 assert.equal(calls[2],'-m pip check');
 assert.ok(calls[3].includes('/scripts/install_runtime_assets.py --root '));
 assert.equal(calls[4],'-m scripts.prepare_local_maps --ensure');
});

test('the map prerequisite can run alone without pip or Cesium',t=>{
 const f=fixture(t);
 execFileSync(bash,['-c','set -euo pipefail; . "$TASK_HELPER"; ensure_itops_map_dependencies "$TASK_ROOT" ""'],{env:f.env});
 assert.deepEqual(f.log(),['-m scripts.prepare_local_maps --ensure']);
});

test('the map setup receives the service environment path without sourcing its contents',t=>{
 const f=fixture(t);
 fs.writeFileSync(path.join(f.root,'service.env'),'exit 19\n');
 execFileSync(bash,['-c','set -euo pipefail; . "$TASK_HELPER"; ensure_itops_application_dependencies "$TASK_ROOT" "$TASK_ROOT/service.env"'],{env:f.env});
 assert.match(f.log().at(-1),/^-m scripts.prepare_local_maps --ensure --env-file .*service\.env$/);
});

test('a failed package index refresh prevents installation',t=>{
 const f=fixture(t);
 const result=spawnSync(bash,['-c',`set -euo pipefail
. "$TASK_HELPER"
apt-get() { printf '%s\\n' "$*" >> "$TASK_LOG"; return 9; }
ensure_itops_system_dependencies "$TASK_ROOT"
`],{env:f.env,encoding:'utf8'});
 assert.equal(result.status,9,result.stderr);
 assert.deepEqual(f.log(),['update -y']);
});

test('production upgrades disable even a previously configured development environment',t=>{
 for(const previous of ["APP_PORT=8080\n", "NMP_ENVIRONMENT='development'\nAPP_PORT=8080\n"]){
  const f=fixture(t),config=path.join(f.root,'service.env');
  fs.writeFileSync(config,previous);
  const command='. "$TASK_HELPER"; ensure_itops_production_environment "$TASK_ROOT/service.env"';
  execFileSync(bash,['-c',command],{env:f.env});
  execFileSync(bash,['-c',command],{env:f.env});
  const result=fs.readFileSync(config,'utf8');
  assert.match(result,/APP_PORT=8080/);
  assert.match(result,/NMP_ENVIRONMENT='production'/);
  assert.doesNotMatch(result,/development/);
  assert.equal((result.match(/NMP_ENVIRONMENT=/g)||[]).length,1);
 }
});

test('dependency failures stop the upgrade before service restart',t=>{
 for(const failure of ['pip install -r','pip check','install_runtime_assets.py','scripts.prepare_local_maps']){
  const f=fixture(t);
  const result=spawnSync(bash,['-c',`set -euo pipefail
. "$TASK_HELPER"
ensure_itops_application_dependencies "$TASK_ROOT"
printf 'restart\\n' >> "$TASK_LOG"
`],{env:{...f.env,FAIL_AT:failure},encoding:'utf8'});
  assert.equal(result.status,7,result.stderr);
  assert.ok(!f.log().includes('restart'));
  if(failure.startsWith('pip '))assert.ok(!f.log().some(line=>line.includes('/scripts/install_runtime_assets.py')));
 }
});

test('a missing virtual environment is recreated before installing requirements',t=>{
 const f=fixture(t),stub=path.join(f.root,'.venv/bin/python');
 fs.copyFileSync(stub,path.join(f.root,'python-stub'));
 fs.unlinkSync(stub);
 execFileSync(bash,['-c',`set -euo pipefail
. "$TASK_HELPER"
python3() {
 printf 'create venv\\n' >> "$TASK_LOG"
 cp "$TASK_ROOT/python-stub" "$TASK_ROOT/.venv/bin/python"
 chmod +x "$TASK_ROOT/.venv/bin/python"
}
ensure_itops_application_dependencies "$TASK_ROOT"
`],{env:f.env});
 assert.equal(f.log()[0],'create venv');
 assert.equal(f.log().at(-1),'-m scripts.prepare_local_maps --ensure');
});
