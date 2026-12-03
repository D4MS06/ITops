/* Repeatable local gate: syntax, behavioral tests and isolated browser suites. */
const fs=require('node:fs'),path=require('node:path'),{spawnSync}=require('node:child_process');
const root=path.resolve(__dirname,'..'),quick=process.argv.includes('--quick');
const output=path.join(root,'docs/interface-reference/consolidation');fs.mkdirSync(output,{recursive:true});
const result={startedAt:new Date().toISOString(),mode:quick?'quick':'full',status:'running',steps:[],fixtureOnly:true};
const save=()=>fs.writeFileSync(path.join(output,'verification.json'),JSON.stringify(result,null,2));
function run(name,args){
 const started=Date.now();console.log(name);
 const processResult=spawnSync(process.execPath,args,{cwd:root,encoding:'utf8',windowsHide:true,maxBuffer:32*1024*1024});
 const step={name,status:processResult.status===0?'passed':'failed',durationMs:Date.now()-started};result.steps.push(step);save();
 if(processResult.status!==0)throw Error(name+'\n'+(processResult.error?.message || '')+processResult.stdout+processResult.stderr);
 if(processResult.stdout)console.log(processResult.stdout.trim().split('\n').slice(-9).join('\n'));
}
try{
 save();
 const files=fs.readdirSync(path.join(root,'monitoring/web')).filter(file=>file.endsWith('.js'));
 for(const file of files)run('Syntax '+file,['--check','monitoring/web/'+file]);
 run('JavaScript contracts',['--test','monitoring/tests/*.test.cjs']);
 const suites=quick?[['consolidation','consolidation']]:[
  ['layout'],['entities','entities'],['role-entities','role-entities'],['interface','interface'],['native-tiles','native-tiles'],
  ['tile-titles','tile-titles'],['interface-polish','interface-polish'],['loading','loading'],['tree-ergonomics','tree-ergonomics'],
  ['mail','mail-visibility'],['mail-config','module-mail'],['consolidation','consolidation'],
 ];
 for(const suite of suites){
  run('Browser '+suite[0],['scripts/capture_interface_reference.cjs',...suite]);
  const directory=path.join(root,'docs/interface-reference',suite[0]);
  const metadata=JSON.parse(fs.readFileSync(path.join(directory,'metadata.json'),'utf8'));
  const views=JSON.parse(fs.readFileSync(path.join(directory,'report.json'),'utf8'));
  if(metadata.status!=='passed' || views.some(view=>view.runtimeErrors?.length || view.scroll>view.width))throw Error('Invalid browser report: '+suite[0]);
  Object.assign(result.steps.at(-1),{views:views.length,captures:metadata.captures.length});save();
 }
 result.status='passed';result.finishedAt=new Date().toISOString();save();console.log('UI verification passed. Report: docs/interface-reference/consolidation/verification.json');
}catch(error){result.status='failed';result.error=error.message;save();console.error(error);process.exitCode=1;}
