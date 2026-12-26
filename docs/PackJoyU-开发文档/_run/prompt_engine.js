/* One compiler serves the browser and dispatch export. Inputs are versioned facts. */
'use strict';
var HO = PR.handoff || {};
var HC = D.handoff || {};
var MAINT = window.MAINTENANCE || {pendingTasks:[],needsReview:[]};
var HDOCS=HO.docsPath, HREPO=HO.repo, HMAIN=HO.mainBranch, HPRE=HO.branchPrefix;
var RT=D.runtime || {status:'blocked',tasks:{}};
var TP=HC.effectivePaths || {}, BR=D.batchRecords || {};
// Pages opened from disk share one localStorage. The key carries the documentation root, so each worktree of a project keeps its own marks.
var SCOPE='unattended-run/'+D.project+'@'+(HDOCS||'');
var PKEY=SCOPE+'/progress', PTKEY=SCOPE+'/progress-time', LKEY=SCOPE+'/lanes', BKEY=SCOPE+'/batches-open', MKEY=SCOPE+'/sched-mode', VKEY=SCOPE+'/swim-view', FKEY=SCOPE+'/swim-scope';
var PG={}, PG_TIME={};
try { var saved=JSON.parse(localStorage.getItem(PKEY)||'{}'); Object.keys(saved).forEach(function(id){if(['doing','review'].indexOf(saved[id])>=0)PG[id]=saved[id];}); } catch(e) { PG={}; }
try { var savedT=JSON.parse(localStorage.getItem(PTKEY)||'{}'); if(savedT&&typeof savedT==='object')PG_TIME=savedT; } catch(e) { PG_TIME={}; }
var ST_NEXT={todo:'doing',doing:'review',review:'doing'};
var ST_TEXT={todo:'待派',doing:'进行中',review:'审查中',waiting_merge:'等待合并',done:'已落地',recheck:'已落地·待复验'};
function findBy(list,id){return (list||[]).find(function(x){return x.id===id;})||null;}
function taskById(id){return findBy(DT.tasks,id);}
function hBranch(id){return HPRE+id;}
function hTree(w){return HO.projectRoot+'/../'+HREPO+'-w'+w;}
function runtimeTask(id){return (RT.tasks||{})[id]||{status:'todo',githubState:'uncreated',dispatchable:false,binding:{}};}
function fileSt(id){return runtimeTask(id).status;}
function fileLanded(id){var r=runtimeTask(id);return r.status==='done'&&r.githubState==='MERGED';}
function progressOf(id){var s=fileSt(id);if(['done','waiting_merge'].indexOf(s)>=0)return s;return PG[id]==='review'||s==='review'?'review':PG[id]==='doing'||s==='doing'?'doing':'todo';}
function landedNeedsReview(id){return fileLanded(id)&&(MAINT.needsReview||[]).indexOf(id)>=0;}
function stOf(id){return landedNeedsReview(id)?'recheck':progressOf(id);}
function isLanded(id){return fileLanded(id);}
function setSt(id,value){if(['doing','review'].indexOf(value)<0||fileLanded(id))return false;PG[id]=value;PG_TIME[id]=Date.now();try{localStorage.setItem(PKEY,JSON.stringify(PG));localStorage.setItem(PTKEY,JSON.stringify(PG_TIME));}catch(e){return false;}return true;}
function contractPending(id){var r=(HC.readiness||{})[id];return !r||!r.ready;}
function contractBlocked(id){var r=(HC.readiness||{})[id];return !r||(r.blockers||[]).length>0||(MAINT.pendingTasks||[]).indexOf(id)>=0;}
function diagnostic(id,code,missing,source){return {subjectId:id,code:code,missing:missing,source:source,retry:'修正该来源后重新运行同一生成或派发入口'};}
function pathsOf(id){return TP[id]||[];}
function under(p,w){return p===w||p.indexOf(w.endsWith('/')?w:w+'/')===0;}
function clashOf(a,b){return memo('clash|'+a+'|'+b,function(){var A=pathsOf(a),B=pathsOf(b);for(var i=0;i<A.length;i++)for(var j=0;j<B.length;j++)if(under(A[i],B[j])||under(B[j],A[i]))return A[i];return null;});}
function rivalsOf(id){return memo('rivals|'+id,function(){return (DT.tasks||[]).filter(function(t){return t.id!==id&&clashOf(id,t.id);});});}
function dependentsOf(id){return (DT.tasks||[]).filter(function(t){return (t.deps||[]).indexOf(id)>=0;});}
// A repair task imported by a batch wrap-up sits outside the 19 节 graph, so its integration owner never lists it as a prerequisite. The owner
// waits for it here instead. An edge owner->repair is added only when it closes no cycle: not when the repair already reaches the owner through
// its own prerequisites, and not through edges accepted before it (taken in id order, so the result is stable).
function repairOwnerDeps(){return memo('repairOwnerDeps',function(){var ts=DT.tasks||[],by={},extra={},reps=[];ts.forEach(function(t){by[t.id]=t;if(t.repair)reps.push(t.id);});reps.sort(naturalIdCompare);
 function reaches(from,target){var seen={},stack=[from];while(stack.length){var cur=stack.pop();if(cur===target)return true;if(seen[cur])continue;seen[cur]=1;var t=by[cur];if(!t)continue;(t.deps||[]).concat(extra[cur]||[]).forEach(function(d){stack.push(d);});}return false;}
 reps.forEach(function(rid){var cx=((HC.contracts||{})[rid]||{}).context||{},owner=cx.integrationTask||(cx.definition||{}).integrationTask;if(!owner||owner===rid||!by[owner])return;if((by[owner].deps||[]).indexOf(rid)>=0||reaches(rid,owner))return;(extra[owner]=extra[owner]||[]).push(rid);});
 return extra;});}
function effDeps(t){var x=repairOwnerDeps()[t.id];return x&&x.length?(t.deps||[]).concat(x):(t.deps||[]);}
function waitingOn(t){return effDeps(t).filter(function(id){return !isLanded(id);});}
// Starting on a stack. prepare-task --parent-pr builds a task's worktree on an open pull request after reading that pull request on GitHub, and
// stores parent.pr in the binding; capture-head and the submit check read it again. Such a task does not wait for its one unlanded prerequisite.
// handoff.stackStart: false turns this off; {remindDepth, waive} set the depth from which a reminder is shown and the tasks that need none.
function stackSetting(){var s=HO.stackStart;if(s===false)return null;s=s&&typeof s==='object'?s:{};return {remindDepth:Number.isInteger(s.remindDepth)&&s.remindDepth>=2?s.remindDepth:3,waive:Array.isArray(s.waive)?s.waive:[]};}
function parentPr(id){var p=(runtimeTask(id).binding||{}).parent;return p&&Number.isInteger(p.pr)&&p.pr>0?p.pr:null;}
function stackParent(id){var t=taskById(id);if(!t||!stackSetting()||parentPr(id)===null)return null;var waiting=waitingOn(t);return waiting.length===1?waiting[0]:null;}
function stackChain(id){var chain=[],seen={},cur=id;while(cur&&!seen[cur]){seen[cur]=1;cur=stackParent(cur);if(cur)chain.push(cur);}return chain;}
function stackReminder(id){var set=stackSetting(),chain=stackChain(id);return set&&chain.length+1>=set.remindDepth&&set.waive.indexOf(id)<0?{depth:chain.length+1,chain:chain.slice().reverse().concat([id])}:null;}
function layerOf(ids,depsOf){var levels={};function visit(id,path){if(levels[id]!=null)return levels[id];if(path.indexOf(id)>=0)throw Error('DEPENDENCY_CYCLE:'+id);var deps=depsOf(id);levels[id]=deps.reduce(function(n,p){if(ids.indexOf(p)<0)throw Error('DEPENDENCY_MISSING:'+p);return Math.max(n,visit(p,path.concat(id))+1);},0);return levels[id];}ids.forEach(function(id){visit(id,[]);});return levels;}
// Wrap-up units ("batches"). handoff.checkpoints pins them: [{id, tasks}] in order, so a unit keeps its ID and its members when dependencies
// change. Without it a unit is a dependency layer, as before 3.1.0. A task the list does not name joins one unit appended at the end.
function pinnedCheckpoints(){return memo('checkpoints',function(){var list=HO.checkpoints;if(!Array.isArray(list)||!list.length)return null;var known={},names={},seen={},groups=[],bad=false;
 (DT.tasks||[]).forEach(function(t){if(!t.repair)known[t.id]=t;});
 list.forEach(function(item){if(bad||!item||typeof item.id!=='string'||!/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(item.id)||names[item.id]||!Array.isArray(item.tasks)){bad=true;return;}names[item.id]=1;var members=[];item.tasks.forEach(function(id){if(seen[id])bad=true;seen[id]=1;if(known[id])members.push(known[id]);});groups.push({id:item.id,tasks:members});});
 if(bad)return {invalid:true,groups:[],unassigned:[]};
 var rest=Object.keys(known).filter(function(id){return !seen[id];});if(rest.length)groups.push({id:names['CP-'+(groups.length+1)]?'CP-unassigned':'CP-'+(groups.length+1),tasks:rest.map(function(id){return known[id];})});
 return {invalid:false,groups:groups,unassigned:rest};});}
function batchLayers(){return memo('batchLayers',function(){var ts=(DT.tasks||[]).filter(function(t){return !t.repair;}),pinned=pinnedCheckpoints(),lv={},by={};
 if(pinned&&!pinned.invalid)pinned.groups.forEach(function(g,k){g.tasks.forEach(function(t){lv[t.id]=k;(by[k]=by[k]||[]).push(t);});});
 else{var ids=ts.map(function(t){return t.id;});lv=layerOf(ids,function(id){return (taskById(id).deps||[]).filter(function(d){return ids.indexOf(d)>=0;});});ts.forEach(function(t){(by[lv[t.id]]=by[lv[t.id]]||[]).push(t);});}
 Object.keys(by).forEach(function(k){by[k].sort(function(a,b){return a.id.localeCompare(b.id);});});return {lv:lv,by:by};});}
function checkpointId(k){var pinned=pinnedCheckpoints();return pinned&&!pinned.invalid&&pinned.groups[k]?pinned.groups[k].id:'CP-'+(k+1);}
function batchComplete(k){var ts=batchLayers().by[k]||[];return ts.length>0&&ts.every(function(t){return isLanded(t.id);});}
// The unit a wrap-up record belongs to: the one whose ID the record names, else the one that holds all of the record's tasks. A unit that has
// grown since keeps its records. A record whose tasks are now spread over several units belongs to none and is reported, not silently dropped.
function recordHome(r){var layers=batchLayers(),keys=Object.keys(layers.by).map(Number);if(r.checkpoint!=null)for(var i=0;i<keys.length;i++)if(checkpointId(keys[i])===r.checkpoint)return keys[i];var tasks=r.tasks||[];if(!tasks.length)return -1;var home=layers.lv[tasks[0]];return home!=null&&tasks.every(function(id){return layers.lv[id]===home;})?home:-1;}
function allRecords(){return Object.keys(BR).map(function(n){return Object.assign({recordId:n},BR[n]);});}
function batchRecordsOf(k){return memo('records|'+k,function(){return allRecords().filter(function(r){return recordHome(r)===k;}).sort(function(a,b){return a.round-b.round;});});}
function batchUncovered(k){var r=batchRecord(k);if(!r)return [];var covered=r.tasks||[];return (batchLayers().by[k]||[]).map(function(t){return t.id;}).filter(function(id){return covered.indexOf(id)<0;});}
function recordNotice(){var layers=batchLayers(),lost=allRecords().filter(function(r){return recordHome(r)<0;}),pinned=pinnedCheckpoints(),out='';
 if(lost.length)out+='　未归入任何批次的收口记录：'+lost.map(function(r){return r.recordId+'（'+(r.tasks||[]).map(function(id){return id+(layers.lv[id]!=null?'在第'+(layers.lv[id]+1)+'批':'已不存在');}).join('、')+'）';}).join('；');
 if(pinned&&pinned.invalid)out+='　handoff.checkpoints无效（ID重复、任务重复或格式不对），已按依赖层分批';
 if(pinned&&pinned.unassigned.length)out+='　未写入handoff.checkpoints的任务：'+pinned.unassigned.join('、')+'（暂归末尾一批）';
 return out;}
function batchRecord(k){var rs=batchRecordsOf(k);return rs.length?rs[rs.length-1]:null;}
function batchLabel(r){return !r?'尚未收口':({open:'有遗留',clean:'已收口',fixed:'已修复并收口'}[r.verdict]||'记录无效');}
function wrapupGateSkipped(k,r){return !!r&&r.verdict==='open'&&(HO.wrapupGateSkipRecords||{})[String(k+1)]===r.recordId;}
function wrapupBlocked(id){if(HO.wrapupGate===false)return null;var k=batchLayers().lv[id];if(!(k>0)||!batchComplete(k-1))return null;var r=batchRecord(k-1);
 if(r&&['clean','fixed','open'].indexOf(r.verdict)<0)return {batch:k,verdict:r.verdict};
 if(HO.wrapupGate==='strict')return !r||(r.verdict==='open'&&!wrapupGateSkipped(k-1,r))?{batch:k,verdict:r&&r.verdict}:null;
 // Graded gate: a batch that has not been wrapped up is a reminder (wrapupNotice). It blocks the next batch only while its latest
 // record is open and a repair task of the highest severity from that batch has not landed. wrapupGate "strict" keeps the old rule.
 return r&&r.verdict==='open'&&!wrapupGateSkipped(k-1,r)&&(DT.tasks||[]).some(function(t){return t.repair&&Number(t.sourceBatch)===k&&t.severity==='S1'&&!isLanded(t.id);})?{batch:k,verdict:'open',severity:'S1'}:null;}
function admission(id){var t=taskById(id),reasons=[];if(!t)return {allowed:false,reasons:[diagnostic(id,'TASK_MISSING',id,'tasks')]};if(RT.status!=='current')reasons.push(diagnostic(id,'RUNTIME_'+String(RT.status).toUpperCase(),'current runtime','_run/runtime-state.json'));if(stOf(id)!=='todo')reasons.push(diagnostic(id,'TASK_IN_PROGRESS',stOf(id),'runtime'));if(contractBlocked(id))reasons.push(diagnostic(id,'CONTRACT_BLOCKED',(HC.readiness||{})[id],'handoff.readiness'));if(!runtimeTask(id).dispatchable)reasons.push(diagnostic(id,'BINDING_BLOCKED',runtimeTask(id).diagnostic||'绑定待核验','_run/task-bindings/'+id+'.json'));var deps=waitingOn(t),stacked=stackParent(id)?stackChain(id):null;if(deps.length&&!stacked){var waiting=diagnostic(id,'DEPENDENCY_UNLANDED',deps,'tasks.deps');if(deps.length===1&&stackSetting())waiting.hint='前置已有开放PR时可以接在它上面起步：在主检出执行 prepare-task --task '+id+' --parent-pr <该PR编号>，再刷新';reasons.push(waiting);}var gate=wrapupBlocked(id);if(gate)reasons.push(diagnostic(id,'BATCH_OPEN',gate,'_run/batches'));rivalsOf(id).filter(function(x){return ['doing','review','waiting_merge'].indexOf(stOf(x.id))>=0&&!(stacked&&stacked.indexOf(x.id)>=0);}).forEach(function(x){reasons.push(diagnostic(id,'PATH_BUSY',{task:x.id,path:clashOf(id,x.id)},'effectivePaths'));});reasons=reasons.concat(memo('impl|'+id+'|'+stOf(id),function(){var ctx=selectContext(t,'impl');requirements(ctx);taskFacts(ctx);return ctx.issues;}));return {allowed:reasons.length===0,reasons:reasons};}
function implLocked(id){return !admission(id).allowed;}
function implLockTitle(id){return admission(id).reasons.map(function(r){return r.code+': '+JSON.stringify(r.missing)+(r.hint?'（'+r.hint+'）':'');}).join('；');}
function dispatchable(){var out=[];(DT.tasks||[]).forEach(function(t){if(admission(t.id).allowed&&!out.some(function(x){return clashOf(t.id,x.id);}))out.push(t);});return out;}
function wrapupNotice(){var keys=Object.keys(batchLayers().by).filter(function(k){var r=batchRecord(+k);return batchComplete(+k)&&(!r||r.verdict==='open'||batchUncovered(+k).length>0);});return (keys.length?'　待收口批次：'+keys.map(function(k){return +k+1;}).join('、'):'')+recordNotice();}
function batchOpenMap(){try{return JSON.parse(localStorage.getItem(BKEY)||'{}');}catch(e){return {};}}
function setBatchOpen(k,v){var x=batchOpenMap();x[String(k)]=!!v;localStorage.setItem(BKEY,JSON.stringify(x));}
function laneCount(){var n=Number(localStorage.getItem(LKEY));return Number.isInteger(n)&&n>=1&&n<=6?n:1;}
function setLaneCount(n){if(Number.isInteger(n)&&n>=1&&n<=6)localStorage.setItem(LKEY,String(n));}
function schedMode(){var m=localStorage.getItem(MKEY);return m==='rolling'?'rolling':'checkpoint_first';}
function setSchedMode(m){if(m==='checkpoint_first'||m==='rolling')localStorage.setItem(MKEY,m);}
function swimView(){var v=localStorage.getItem(VKEY);return v==='cards'?'cards':'timeline';}
function setSwimView(v){if(v==='timeline'||v==='cards')localStorage.setItem(VKEY,v);}
function handoffView(){var raw=null;try{raw=localStorage.getItem(FKEY);}catch(e){}if(raw==='all')return {scope:'all',from:null,to:null};if(raw==='focus'||!raw)return {scope:'focus',from:null,to:null};try{var obj=JSON.parse(raw);if(obj&&obj.scope==='all')return {scope:'all',from:null,to:null};if(obj&&obj.scope==='custom'&&Number.isInteger(obj.from)&&Number.isInteger(obj.to)&&obj.from>=0&&obj.to>=obj.from)return {scope:'custom',from:obj.from,to:obj.to};}catch(e){}return {scope:'focus',from:null,to:null};}
function setHandoffView(v){try{if(v==='all'||(v&&v.scope==='all')){localStorage.setItem(FKEY,'all');}else if(v==='focus'||!v||v.scope==='focus'){localStorage.setItem(FKEY,'focus');}else if(v.scope==='custom'&&Number.isInteger(v.from)&&Number.isInteger(v.to)){var f=Math.max(0,v.from),t=Math.max(f,v.to);localStorage.setItem(FKEY,JSON.stringify({scope:'custom',from:f,to:t}));}}catch(e){}}
function swimScope(){return handoffView().scope;}
function setSwimScope(s){if(s==='focus'||s==='all')setHandoffView(s);else if(s&&typeof s==='object')setHandoffView(s);}
function planLanes(n,opts){
 var winN=Number.isInteger(n)&&n>=1&&n<=6?n:laneCount();
 var S=computeSchedule(Object.assign({windowCount:winN},opts||{}));
 return {
  lanes:S.rawLanes,
  placed:S.placed,
  blocked:S.blocked,
  active:S.activeTasks,
  merged:S.mergedIds,
  span:S.metrics.spanDays,
  serial:S.metrics.serialDays,
  candidateCount:S.readyParallelIds.length,
  windowCount:S.windowCount,
  mode:S.mode,
  schedule:S
 };
}
function modeFor(t,role){var s=stOf(t.id);if(role==='bug')return '查bug';if(role==='resume')return '原任务续做';if(role==='impl')return '首次实施';if(role==='batch')return '批次收口';if(isLanded(t.id))return landedNeedsReview(t.id)?'已落地复验':'已落地审计';if(s==='todo')return '契约预审';var rt=runtimeTask(t.id);return ((rt.reviewRound||0)>0||!!rt.hasPriorRework)?'返工复核':'首次代码审查';}
function selectContext(t,role){var c=(HC.contracts||{})[t.id],issues=[],cx=c&&c.context,def=c&&c.context&&c.context.definition;function need(value,code,field){if(!value)issues.push(diagnostic(t.id,code,field,'task-contracts.json'));}
 need(D.schemaVersion===2,'SCHEMA_VERSION','schemaVersion=2');need(c&&cx&&def,'CONTRACT_MISSING',t.id);cx=cx||{};def=def||{};need(Array.isArray(cx.capabilities)&&cx.capabilities.length,'CAPABILITIES_MISSING','context.capabilities');['input','output','accept'].forEach(function(k){need(typeof t[k]==='string'&&t[k].trim(),'TASK_FIELD_MISSING',k);});need(c&&c.hash,'CONTRACT_HASH','hash');need(HDOCS&&HREPO&&HMAIN&&HPRE&&HO.projectRoot,'PROJECT_BINDING','docsPath/repo/mainBranch/projectRoot');need(pathsOf(t.id).length,'PATHS_MISSING','effectivePaths');
 var rules=cx.rules||cx.architectureRules||[],ids=def.ruleIds;if(!Array.isArray(ids))need(false,'RULE_SELECTION_MISSING','definition.ruleIds');else ids.forEach(function(id){need(rules.some(function(r){return r.id===id;}),'RULE_MISSING',id);});
 var selected=rules.filter(function(r){return (r.roles||[]).indexOf(role)>=0;});selected.forEach(function(r){need(r.id&&r.action&&r.text&&r.source&&r.source.path&&r.source.block&&r.source.version,'RULE_SOURCE_MISSING',r.id);});
 if(['review','batch'].indexOf(role)>=0&&(!HO.calibration||typeof HO.calibration.enabled!=='boolean'))need(false,'CALIBRATION_CONFIG_MISSING','handoff.calibration.enabled');var caps=cx.capabilities||[],stage=cx.acceptanceStage||def.stage,mode=modeFor(t,role),runtime=runtimeTask(t.id);need(['primitive','integration'].indexOf(stage)>=0,'ACCEPTANCE_STAGE',stage);if(stage==='primitive')need(def.integrationTask,'INTEGRATION_OWNER','integrationTask');
 var seen={};selected=selected.filter(function(r){var k=r.id+'|'+role+'|'+r.action;if(seen[k]){if(seen[k]!==r.text)issues.push(diagnostic(t.id,'RULE_CONFLICT',r.id,'ruleRegistry'));return false;}seen[k]=r.text;return true;});
 var archSelected=extractArchitectureRules(cx,caps,rules);
 if(role==='resume')need(runtime.binding&&runtime.binding.worktree&&runtime.binding.branch,'RESUME_BINDING','worktree/branch');if(mode!=='契约预审')need(runtime.binding&&/^[a-f0-9]{40,64}$/.test(runtime.binding.head||''),'HEAD_VERIFICATION_MISSING','capture-head');
 if(mode==='已落地复验')need(/^[a-f0-9]{40,64}$/.test(runtime.reviewHead||'')&&runtime.githubHead&&runtime.mergeCommit,'REVALIDATION_HEAD_MISSING','在已核验主检出capture-head取得reviewHead/githubHead/mergeCommit');var readOnly=mode==='契约预审'||mode==='已落地审计'||mode==='已落地复验'||(role==='bug'&&isLanded(t.id));var executionRoot=readOnly?HO.projectRoot:(runtime.binding||{}).worktree;var relative=D.docsRelative;need(typeof relative==='string'&&relative.length&&relative.split('/').indexOf('..')<0,'DOCS_MAPPING_MISSING','docsRelative');var docsRoot=readOnly?HDOCS:(executionRoot?(relative==='.'?executionRoot:executionRoot+'/'+relative):null);if(!readOnly)need(executionRoot&&docsRoot,'EXECUTION_ROOT_MISSING','binding.worktree/docsRelative');return {task:t,role:role,mode:mode,contract:c||{},definition:def,context:cx,rules:selected,architectureRules:archSelected,capabilities:caps,stage:stage,runtime:runtime,executionRoot:executionRoot,docsRoot:docsRoot,sourceDocs:HDOCS,issues:issues};}
function extractArchitectureRules(cx,caps,existingRules){
 var src=(cx&&cx.architecture&&typeof cx.architecture==='object'&&!Array.isArray(cx.architecture)&&Object.keys(cx.architecture).length)?cx.architecture:HO.architecture;
 if(!src||typeof src!=='object'||Array.isArray(src))return [];
 var fe=caps.indexOf('frontend')>=0||caps.indexOf('desktop')>=0;
 var be=caps.indexOf('backend')>=0||caps.indexOf('cli')>=0||(!fe&&caps.some(function(x){return x!=='docs';}));
 var domains=['shared'];if(fe)domains.push('frontend');if(be)domains.push('backend');
 var ruleTexts=(existingRules||[]).map(function(r){return String((r&&r.text)||'').replace(/\s+/g,' ').trim();}).filter(Boolean);
 var ruleBlocks=(existingRules||[]).map(function(r){return String(((r&&r.source)||{}).block||'').trim();}).filter(Boolean);
 var out=[],seen={};
 function pushOne(scope,block,raw){
  if(raw==null)return;
  var txt=typeof raw==='string'?raw:(typeof raw==='number'||typeof raw==='boolean'?String(raw):JSON.stringify(raw));
  txt=txt.replace(/\s+/g,' ').trim();
  if(!txt)return;
  if(ruleBlocks.some(function(b){return b===block||b.indexOf(block+'.')===0;}))return;
  if(ruleTexts.some(function(rt){return rt===txt||rt.indexOf(txt)>=0;}))return;
  var clipped=clipText(txt,180),key=scope+'|'+clipped;
  if(seen[key])return;
  seen[key]=1;out.push({scope:scope,text:clipped});
 }
 domains.forEach(function(dom){
  var val=src[dom];if(val==null)return;
  var baseBlock='handoff.architecture.'+dom;
  if(typeof val==='string')pushOne(dom,baseBlock,val);
  else if(Array.isArray(val))val.forEach(function(it){pushOne(dom,baseBlock,it);});
  else if(typeof val==='object')Object.keys(val).forEach(function(k){if(val[k]!=null&&val[k]!=='')pushOne(dom+'.'+k,baseBlock+'.'+k,val[k]);});
 });
 return out;
}
function skillApplies(s,c){if(c.mode==='契约预审'&&['dsh-code-review','dsh-prose-standard','dsh-find-simplifications','stylekit','typesafe-ai'].indexOf(s.name)<0)return false;if((c.mode==='已落地审计'||c.mode==='已落地复验'||(c.role==='bug'&&isLanded(c.task.id)))&&['gh-stack','dsh-pre-push-checks','dsh-merging-stacked-prs','dsh-trim-cot-leakage'].indexOf(s.name)>=0)return false;if(c.mode==='契约预审'&&s.condition==='productJudgment')return false;var caps=c.capabilities,fe=caps.indexOf('frontend')>=0||caps.indexOf('desktop')>=0;switch(s.condition){case 'always':case 'finiteFork':case 'duplicates':return true;case 'code':return caps.some(function(x){return x!=='docs';});case 'frontend':return fe;case 'frontendIntegration':return fe&&c.stage==='integration';case 'vibehub':return fe;case 'productJudgment':return caps.indexOf('productJudgment')>=0;default:return false;}}
function skillIdentity(s,role){return JSON.stringify([s.name,role,s.when,s.why,s.input,s.actions,s.forbidden,s.evidence,s.dependencyCheck,s.condition,s.path,s.version,s.status]);}
function requirements(c){var catalog=D.skillCatalog||[];if(!catalog.length)c.issues.push(diagnostic(c.task.id,'SKILL_CATALOG_MISSING','skill_requirements.json','runtime release'));var custom=(HO.taskSkills||{})[c.task.id]||[],out=[],seen={};if(!Array.isArray(custom)){c.issues.push(diagnostic(c.task.id,'SKILL_SCHEMA_INVALID','taskSkills array','presentation.json'));custom=[];}custom=custom.filter(function(item){if(!item||typeof item!=='object'||Array.isArray(item)){c.issues.push(diagnostic(c.task.id,'SKILL_SCHEMA_INVALID','structured skill record','presentation.json'));return false;}if(!Array.isArray(item.roles)||!item.roles.length||item.roles.some(function(role){return ['impl','review','resume','bug','batch'].indexOf(role)<0;}))c.issues.push(diagnostic(c.task.id,'SKILL_ROLE_INVALID',item.roles,'taskSkills'));return true;});var all=catalog.concat(custom);all.forEach(function(s){if(!s||!Array.isArray(s.roles)||s.roles.indexOf(c.role)<0)return;if(catalog.indexOf(s)>=0&&!skillApplies(s,c))return;var isCustom=custom.indexOf(s)>=0,entry=Object.assign({},s);if(c.mode==='契约预审'&&s.name==='stylekit'){entry.actions='只读核既定slug、规格字段、状态覆盖和本任务设计约束；不运行尚未实现页面的验收';entry.when='核前端契约时';entry.input='已保存的StyleKit规格与任务声明';entry.evidence='具体规格字段与对应验收条款';}if(isCustom){['name','when','why','input','actions','forbidden','evidence','dependencyCheck'].forEach(function(k){if(typeof s[k]!=='string'||!s[k].trim())c.issues.push(diagnostic(c.task.id,'SKILL_FIELD_MISSING',s.name+':'+k,'handoff.taskSkills'));});}
 if(s.name==='vibehub'&&!isCustom){var cfg=HO.vibehub;if(!cfg||cfg.enabled!==true)return;}
 var key=skillIdentity(s,c.role);if(seen[key])return;seen[key]=true;var av=(D.skillAvailability||{})[s.name];if(!av||av.status!=='available'||!av.path){c.issues.push(diagnostic(c.task.id,'SKILL_UNAVAILABLE',s.name,av&&av.path||'skillAvailability'));return;}entry.path=av.path;entry.version=av.version;entry.status='enabled';frontendFullText(entry,c);out.push(entry);});var baseIssue=frontendBaseIssue(c);if(baseIssue)c.issues.push(baseIssue);return out;}
function uniqueLines(values){return Array.from(new Set(values.filter(function(s){return s!==''&&s!=null;})));}
// Results that depend only on the payload, or on the payload and one task's own state, are computed once per page.
var MEMO={};
function memo(key,make){if(!Object.prototype.hasOwnProperty.call(MEMO,key))MEMO[key]=make();return MEMO[key];}
// Heavy front-end skills are read in full when the style is decided (S3) and by the first front-end task, which lays the base the others build on.
var HEAVY_FRONTEND=['stylekit'];
function frontendTaskIds(){return memo('frontendTasks',function(){return (DT.tasks||[]).filter(function(t){var caps=(((HC.contracts||{})[t.id]||{}).context||{}).capabilities||[];return !t.repair&&(caps.indexOf('frontend')>=0||caps.indexOf('desktop')>=0);}).map(function(t){return t.id;});});}
// One base for the whole project. handoff.design.foundationTask or handoff.frontendBase names it; otherwise it is the front-end task in the
// lowest dependency layer, and of several in that layer the one listed first in the task table. Two parallel front-end tasks never both set the style.
function configuredFrontendBase(){
 var df=HO.design&&HO.design.foundationTask!=null?String(HO.design.foundationTask).trim():'';
 if(df)return {id:df,source:'presentation.json#handoff.design.foundationTask'};
 var fb=HO.frontendBase!=null?String(HO.frontendBase).trim():'';
 if(fb)return {id:fb,source:'presentation.json#handoff.frontendBase'};
 return null;
}
function frontendBase(){return memo('frontendBase',function(){var ids=frontendTaskIds();if(!ids.length)return null;var cfg=configuredFrontendBase();if(cfg)return ids.indexOf(cfg.id)>=0?cfg.id:null;
 var lf=D.styleLedger&&D.styleLedger.foundationTask?String(D.styleLedger.foundationTask).trim():'';if(lf&&ids.indexOf(lf)>=0)return lf;
 var all=(DT.tasks||[]).filter(function(t){return !t.repair;}).map(function(t){return t.id;}),lv;try{lv=layerOf(all,function(id){return (taskById(id).deps||[]).filter(function(d){return all.indexOf(d)>=0;});});}catch(e){return ids[0];}
 var found=null;ids.forEach(function(id){if(found===null||lv[id]<lv[found])found=id;});return found;});}
function frontendBaseIssue(c){var cfg=configuredFrontendBase();return cfg&&frontendTaskIds().indexOf(c.task.id)>=0&&frontendTaskIds().indexOf(cfg.id)<0?diagnostic(c.task.id,'FRONTEND_BASE_INVALID',cfg.id,cfg.source):null;}
function dependsOn(id,target){return memo('dep|'+id+'|'+target,function(){var seen={},stack=[id];while(stack.length){var t=taskById(stack.pop()),deps=(t&&t.deps)||[];for(var i=0;i<deps.length;i++){if(deps[i]===target)return true;if(!seen[deps[i]]){seen[deps[i]]=1;stack.push(deps[i]);}}}return false;});}
function frontendFullText(entry,c){if(entry.fullText!=='frontendBase'&&HEAVY_FRONTEND.indexOf(entry.name)<0)return;var base=frontendBase();if(!base)return;entry.readWhen=base===c.task.id?'本任务为前端基座：开工前读全文，落token与基础组件':dependsOn(c.task.id,base)?'仅S3与基座 '+base+' 读全文；本任务按已存规格、样式卡及11节执行，新形态再读':'基座为 '+base+'（本任务未依赖）：等其落地或接其PR后再做界面，复用其token与组件，不读全文不另定调';}
// A prompt names its documentation root once, as the shell variable DOCS; commands and paths refer to it as $DOCS. Where the variable is
// not set a command fails at once. A path relative to the current directory would instead resolve inside whatever checkout that is:
// the main checkout has the same tools at the same relative path and accepts the commands of a task it prepared.
function rel(p){return '$DOCS/'+p;}
function runner(script){return 'node "$DOCS/_run/run.js" '+script;}
function maintain(){return runner('maintain_docs.py')+' "$DOCS"';}
function rootsLine(work,docs){return '工作根：'+work+'；文档根：DOCS="'+docs+'"（下列命令和路径里的$DOCS指它；shell不保留变量时，每次执行前先写这句赋值）';}
// A version is shown by its first eight characters; every check compares the whole value.
function shortVersion(v){v=String(v==null?'':v);return /^[a-f0-9]{16,}$/.test(v)?v.slice(0,8):v;}
function clipText(s,n){var txt=String(s==null?'':s).replace(/\s+/g,' ').trim();return txt.length<=n?txt:txt.slice(0,Math.max(1,n-1)).trim()+'…';}
function reworkRows(c,forReview){
 var items=(c.runtime&&c.runtime.reworkItems)||[],rid=c.runtime&&c.runtime.reviewRecordId,round=c.runtime&&c.runtime.reviewRound;
 if(!forReview&&!items.length&&rid&&c.runtime.reviewVerdict==='doc-issue'&&c.runtime.reviewEvidence&&c.runtime.reviewEvidence.length)
  return ['doc-issue（审查记录 '+rid+'，详见 $DOCS/_run/code-reviews.json）：'+clipText(c.runtime.reviewEvidence.join('；'),600)];
 if(!items.length||!rid)return [];
 var heavyFe=!!(c.capabilities&&(c.capabilities.indexOf('frontend')>=0||c.capabilities.indexOf('desktop')>=0)&&(c.rules||[]).length>=8);
 var capN=Math.min(items.length,6),perCap=items.length===1?1200:(heavyFe?Math.max(36,Math.floor(180/capN)):Math.max(52,Math.floor(300/capN)));
 var shown=items.slice(0,capN).map(function(it,idx){return (idx+1)+') '+clipText(it,perCap);}).join('；')+(items.length>capN?'；其余'+(items.length-capN)+'条见审查摘要':'');
 var roundTag=round?('，第'+round+'轮'):'';
 var rows=[(forReview?'上一轮返工条目（审查记录 '+rid+roundTag+'）逐条复核：':'返工条目（审查记录 '+rid+roundTag+'，共'+items.length+'条）：')+shown];
 var evs=(c.runtime&&c.runtime.reviewEvidence)||[],evCapN=heavyFe?1:2,evLineCap=heavyFe?60:80;
 if(evs.length)rows.push('审查证据：'+evs.slice(0,evCapN).map(function(e){return clipText(e,evLineCap);}).join('；')+(evs.length>evCapN?'；其余'+(evs.length-evCapN)+'条见摘要':''));
 rows.push('完整审查意见（结构化记录与审查会话末尾正文摘要，文件 '+rel('_run/local/review-digests/'+rid+'.md')+'）：执行 '+runner('read_context.py')+' "$DOCS" --review-digest '+rid+'，按页末提示加--page读完；摘要缺失时以上列条目为准。');
 return rows;
}
function ruleSourceHint(){return '规则的来源文件、区块与完整版本按需查：'+maintain()+' source-version --rule <规则ID>；“@”后是版本前8位。';}
// Section text is not carried in the prompt. The prompt cites each block; the first action reads them all, page by page, and the reader
// refuses a documentation root whose contract differs from the one the prompt was compiled with (the contract hash covers every cited version).
var REF_HEAD='引用区块（正文不在本提示词内；按“本轮动作”第1步读取，读取前不得开始依赖它们的动作）：';
var CONTEXT_ROW='CONTEXT：第1步末页的清单（路径 # 区块 @ 版本）';
function refLine(r){return r.path+' # '+r.block+' @ '+shortVersion(r.version);}
function readStep(pairs){return '第1步（先于其余动作）：执行 '+runner('read_context.py')+' "$DOCS" --task '+pairs.map(function(p){return p[0]+'@'+String(p[1]).slice(0,12);}).join(' ')+'；输出分页，按每页末行的提示加--page逐页读，读到末页的清单为止，读到的就是“必须满足”引用的全部区块。命令报错时停止，按诊断同步文档或重新生成本提示词后重试；不得凭记忆或其他版本代替。';}
var RULE_BUDGET_DEFAULT=2100,RULE_BUDGET_FRONTEND=560,RULE_BUDGET_FRONTEND_REWORK=460,ARCH_BUDGET_TOTAL=720;
function ruleId(r){return r.id+'@'+shortVersion((r.source||{}).version);}
function ruleRows(c){
 var fe=c.capabilities&&(c.capabilities.indexOf('frontend')>=0||c.capabilities.indexOf('desktop')>=0);
 var hasRework=!!(c.runtime&&c.runtime.reworkItems&&c.runtime.reworkItems.length&&(c.mode==='原任务续做'||c.mode==='返工复核'));
 var budget=fe?(hasRework?RULE_BUDGET_FRONTEND_REWORK:RULE_BUDGET_FRONTEND):RULE_BUDGET_DEFAULT;
 var rawRows=c.rules.map(function(r){return '规则 '+ruleId(r)+'：'+String(r.text||'');});
 var totalLen=rawRows.reduce(function(s,x){return s+x.length;},0),clippedAny=false,rows=rawRows;
 if(totalLen>budget&&c.rules.length){
  var minPer=fe&&c.rules.length>=8?36:40,minBody=fe&&c.rules.length>=8?12:18;
  var perMax=Math.max(minPer,Math.floor(budget/c.rules.length));
  rows=c.rules.map(function(r){
   var head='规则 '+ruleId(r)+'：',body=String(r.text||'').replace(/\s+/g,' ').trim(),lim=Math.max(minBody,perMax-head.length);
   if(body.length>lim){clippedAny=true;return head+clipText(body,lim);}
   return head+body;
  });
 }
 if(rows.length)rows.push(ruleSourceHint()+(clippedAny?'超长规则已摘要，全文按规则ID查对应章节/图谱。':''));
 var archs=c.architectureRules||[],archTotal=0;
 for(var i=0;i<archs.length;i++){
  var aLine='架构约束（'+archs[i].scope+'）：'+archs[i].text;
  if(archTotal+aLine.length>ARCH_BUDGET_TOTAL){rows.push('其余架构约束见 '+rel('_run/presentation.json')+'#handoff.architecture');break;}
  rows.push(aLine);archTotal+=aLine.length;
 }
 return rows;
}
function nextCommand(id,kind){return maintain()+' next --task '+id+' --after '+kind;}
function diffBase(c){var b=c.runtime.binding||{};return b.baseHead||('origin/'+(b.baseBranch||HMAIN));}
function definitionOf(id){var c=(HC.contracts||{})[id];return (c&&c.context&&c.context.definition)||{};}
function requiresOf(id){return (definitionOf(id).requires||[]).map(function(r){return typeof r==='string'?{task:r}:(r||{});});}
// The neighbourhood of a task, from relations the payload already holds: its module, what it unlocks, who consumes what it provides, who
// provides what it requires, and which tasks change the same files. A reviewer also gets what each dependent expects of it; a bug hunt gets
// the seams instead: what each supplier hands over and where, and what each dependent needs.
function neighbourhood(c){var t=c.task,rows=[],mod=findBy(DT.modules,t.module),after=dependentsOf(t.id),head=[];
 if(mod&&mod.role)head.push('模块 '+mod.id+'：'+mod.role);if(after.length)head.push('完成后解锁：'+after.map(function(x){return x.id;}).join('、'));
 if(head.length)rows.push('邻域｜'+head.join('；'));
 var from={},order=[];requiresOf(t.id).forEach(function(r){if(!r.task||!taskById(r.task))return;if(!from[r.task]){from[r.task]=[];order.push(r.task);}if(r.capability)from[r.task].push(r.capability);});
 if(c.role==='bug'){
  var supRefs={},supTotal=0,supWithRefs=0;
  order.forEach(function(id){var s=taskById(id),u=sanitizeCodeRefsList(s&&s.codeRefs);supRefs[id]=u;if(u.length){supTotal+=u.length;supWithRefs++;}});
  var supCap=supTotal<=BATCH_CODE_REFS_CAP?BATCH_CODE_REFS_CAP:Math.max(3,Math.floor(BATCH_CODE_REFS_CAP/Math.max(1,supWithRefs)));
  order.forEach(function(id){var s=taskById(id);rows.push('接缝｜上游 '+id+(from[id].length?'（'+from[id].join('、')+'）':'')+'：产出 '+s.output);var cr=formatCappedCodeRefs(supRefs[id],id,supCap);if(cr)rows.push(cr);});
  after.forEach(function(x){rows.push('接缝｜下游 '+x.id+' 需要：'+x.input);});
 }else{
  (definitionOf(t.id).provides||[]).forEach(function(cap){var users=(DT.tasks||[]).filter(function(x){return x.id!==t.id&&requiresOf(x.id).some(function(r){return r.capability===cap&&(!r.task||r.task===t.id);});}).map(function(x){return x.id;});if(users.length)rows.push('邻域｜供给 '+cap+' → '+users.join('、'));});
  order.forEach(function(id){if(from[id].length)rows.push('邻域｜需求 '+from[id].join('、')+' ← '+id);});
  if(c.role==='review'&&c.mode!=='契约预审')after.forEach(function(x){rows.push('下游期望 '+x.id+'：'+x.input);});
 }
 var rivals=rivalsOf(t.id).filter(function(x){return !x.repair;}).map(function(x){return x.id+'（'+clashOf(t.id,x.id)+'）';});
 if(rivals.length)rows.push('邻域｜同改文件：'+rivals.slice(0,6).join('、')+(rivals.length>6?' 等'+rivals.length+'个':''));
 var cn=(D.codeNeighbourhood||{})[t.id];
 if(cn){var cp=[];if(cn.imports&&cn.imports.length)cp.push('导入 '+cn.imports.slice(0,6).join('、'));if(cn.importedBy&&cn.importedBy.length)cp.push('被导入 '+cn.importedBy.slice(0,6).join('、'));if(cp.length)rows.push('邻域｜代码依赖：'+cp.join('；'));}
 return rows;}
var BATCH_CODE_REFS_CAP=16,CODE_REF_LINE_MAX=160,BATCH_REPEAT_MIN=120;
function sanitizeCodeRefsList(rawRefs,lineMax){
 if(!Array.isArray(rawRefs)||!rawRefs.length)return [];
 var lim=lineMax||CODE_REF_LINE_MAX,uniq=[],seen={};
 rawRefs.forEach(function(r){var s=String(r==null?'':r).replace(/[ \t]+/g,' ').trim();if(s&&!seen[s]){seen[s]=1;uniq.push(s.length>lim?clipText(s,lim):s);}});
 return uniq;
}
function formatCappedCodeRefs(uniq,id,cap){
 if(!uniq.length)return '';
 if(uniq.length>cap)return uniq.slice(0,cap).concat(['（另 '+(uniq.length-cap)+' 处代码位置见 '+rel('图谱/任务/'+id+'.md')+'）']).join('\n');
 return uniq.join('\n');
}
function taskLayoutBlueprints(c,ledger){
 if(!ledger||typeof ledger!=='object')return [];
 var map={},order=[];
 (ledger.pages||[]).forEach(function(p){if(p&&p.id&&p.layoutBlueprint&&typeof p.layoutBlueprint==='object'){map[p.id]=p.layoutBlueprint;order.push(p.id);}});
 var extra=ledger.layoutBlueprints;
 if(extra&&typeof extra==='object'&&!Array.isArray(extra))Object.keys(extra).forEach(function(k){if(extra[k]&&typeof extra[k]==='object'){if(!map[k])order.push(k);map[k]=extra[k];}});
 var bound=((c.context&&c.context.pages)||[]).map(function(p){return typeof p==='string'?p:(p&&p.id);}).filter(Boolean);
 if(!bound.length&&c.definition&&Array.isArray(c.definition.pages))bound=c.definition.pages.map(function(p){return typeof p==='string'?p:(p&&p.id);}).filter(Boolean);
 var picks=bound.length?bound.filter(function(id){return !!map[id];}):(map['*']?['*']:[]);
 if(!picks.length&&bound.length&&map['*'])return [{id:bound[0],bp:map['*']}];
 if(!picks.length&&(bound.length||!order.length)&&ledger.layoutBlueprint&&typeof ledger.layoutBlueprint==='object')return [{id:bound[0]||'default',bp:ledger.layoutBlueprint}];
 return picks.map(function(id){return {id:id,bp:map[id]};});
}
function frontendVisualReviewRule(c){
 var fe=c.capabilities.indexOf('frontend')>=0||c.capabilities.indexOf('desktop')>=0;
 if(!fe)return '';
 var base=(D.styleLedger&&D.styleLedger.foundationTask)||frontendBase();
 if(c.task.id!==base&&c.stage!=='integration')return '';
 return '四视口截图视觉复审：若存在本次生成的4张视口截图且当前审查模型支持读图，读取截图并按4项布局清单（主次焦点、重复指标/卡片堆砌、对齐基线、中窄屏变形）给出具体CSS级返工点。';
}
function formatStyleTerms(terms,maxTotal){
 if(!Array.isArray(terms)||!terms.length)return '';
 var cap=maxTotal||320,out=[],total=0;
 for(var i=0;i<terms.length&&out.length<8;i++){
  var it=terms[i],line='';
  if(typeof it==='string')line=it.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g,'$1').replace(/https?:\/\/\S+/g,'').replace(/\s+/g,' ').trim();
  else if(it&&typeof it==='object'){
   var tm=String(it.term||it.title||it.name||'').replace(/https?:\/\/\S+/g,'').replace(/\s+/g,' ').trim();
   var df=String(it.definition||it.tagline||it.summary||'').replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g,'$1').replace(/https?:\/\/\S+/g,'').replace(/\s+/g,' ').trim();
   if(tm)line=tm+(df?'：'+df:'');
  }
  if(!line)continue;
  line=clipText(line,80);
  var sep=out.length?1:0;
  if(total+sep+line.length>cap){var rem=cap-total-sep;if(rem>=8)out.push(clipText(line,rem));break;}
  out.push(line);total+=sep+line.length;
 }
 return out.join('；');
}
function taskFacts(c){
 var t=c.task,x=c.context,rows=[],seen={};
 function add(text,category){if(text&&!seen[text]){seen[text]=true;rows.push({text:text,category:category||'task'});}}
 if(c.mode==='契约预审'&&contractBlocked(t.id))add('待复核问题：'+JSON.stringify((HC.readiness||{})[t.id]));
 var hunting=c.role==='bug',judging=c.role==='review'&&c.mode!=='契约预审';if(!hunting&&!judging)add('输入：'+t.input);if(!hunting)add('产出：'+t.output);add('验收：'+t.accept);add('允许路径：'+pathsOf(t.id).join('、'));
 add('阶段：'+c.stage+(c.stage==='primitive'?'；最终集成owner：'+c.definition.integrationTask:''));
 (t.edges||[]).forEach(function(id){var e=findBy(DT.edges,id);if(!e)c.issues.push(diagnostic(t.id,'EDGE_MISSING',id,'13-边界'));else add(id+' '+e.scene+'；触发：'+e.trigger+'；期望：'+e.expect);});
 (x.interfaces||[]).forEach(function(e){add('接口：'+e.method+' '+e.path+'；参数：'+JSON.stringify(e.params||e.parameters||{})+'；响应：'+JSON.stringify(e.ret||e.response||{})+'；权限：'+JSON.stringify(e.auth||e.permissions||{})+(e.additionalFacts||[]).map(function(f){return '；'+f.name+'：'+JSON.stringify(f.value);}).join('')+(e.fieldContracts?'\n'+e.fieldContracts.join('\n'):''));});
 ['pages','routes'].forEach(function(k){(x[k]||[]).forEach(function(r){add(k+' '+r.id+'；owner：'+r.ownerTask+'；入口：'+r.entryType+'；声明：'+JSON.stringify(r));});});
 var wiringEvidence={backendRoutes:'真实路由可请求并返回业务数据',frontendRoutes:'声明页面已装配并按对应入口可达',container:'真实调用解析并使用已登记依赖',eventKinds:'事件从生产者到订阅者端到端可达',buildPipeline:'实际构建产物包含并加载对应功能或样式',sharedTypes:'真实消费者可导入并通过类型检查',repoExports:'导出由实际生产消费者使用',migrations:'真实数据库升级及失败恢复通过',jobs:'调度器真实触发并记录结果',shellBridge:'真实IPC与页面双向调用通过',judgments:'真实模型调用与已登记问题、阈值一致'};Object.keys(x.wiring||{}).forEach(function(k){add('注册点 '+k+'：'+JSON.stringify(x.wiring[k])+'；证据：'+wiringEvidence[k]);});
 if(hunting){if(c.rules.length)add((isLanded(t.id)?'适用规则（登记修复任务时写进它的rule-ids）：':'适用规则（修复时遵守；正文随 '+nextCommand(t.id,'fix')+' 打印）：')+c.rules.map(ruleId).join('、'),'projectArchitectureVisual');(c.architectureRules||[]).slice(0,6).forEach(function(a){add('架构约束（'+a.scope+'）：'+a.text,'projectArchitectureVisual');});}
 else ruleRows(c).forEach(function(row){add(row,'projectArchitectureVisual');});
 var isFeTask=c.capabilities.indexOf('frontend')>=0||c.capabilities.indexOf('desktop')>=0,depTotal=0;
 if(!hunting&&!judging){
  var depIds=t.deps||[],depRefs={},depWithRefs=0,refLineCap=(isFeTask&&c.rules.length>=8)?30:CODE_REF_LINE_MAX;
  depIds.forEach(function(id){var d=taskById(id),u=sanitizeCodeRefsList(d&&d.codeRefs,refLineCap);depRefs[id]=u;if(u.length){depTotal+=u.length;depWithRefs++;}});
  var depCap=(c.role==='batch'||depTotal<=BATCH_CODE_REFS_CAP)?BATCH_CODE_REFS_CAP:Math.max(3,Math.floor(BATCH_CODE_REFS_CAP/Math.max(1,depWithRefs)));
  depIds.forEach(function(id){var d=taskById(id);add('前置 '+id+'：'+(d?d.title:''));var cr=formatCappedCodeRefs(depRefs[id],id,depCap);if(cr)add(cr);});
 }
 var stackOn=stackParent(t.id);if(stackOn){add('栈上起步：本任务接在开放PR #'+parentPr(t.id)+' 之上（前置 '+stackOn+' 尚未合并），按gh-stack作为它上面的一层提交。父PR的head变动或合并后，capture-head与提交检查会返回STACK_PARENT_CHANGED等诊断，按诊断rebase并重新capture-head。');
  var deep=stackReminder(t.id);if(deep)add('栈深提醒（不阻断）：本任务在栈的第'+deep.depth+'层（'+deep.chain.join(' ← ')+'）。下层每变动一次，上面各层都要依次rebase；下层能先合并时，等它合并后从主干起步更省事。确认继续时在presentation.json的handoff.stackStart.waive登记本任务，即不再提醒。');}
 neighbourhood(c).forEach(function(row){add(row);});
 if(isFeTask){
  var design=HO.design||{},spec=(D.contextFiles||{})['_run/stylekit-spec.json'],ledger=D.styleLedger||null,baseFe=(ledger&&ledger.foundationTask)||frontendBase(),hasBaseTokens=!!(ledger&&ledger.card&&(ledger.tokensCount===undefined||ledger.tokensCount>0||(ledger.components&&ledger.components.length>0)));
  var heavyRules=c.rules.length>=8,inRework=!!(c.runtime&&c.runtime.reworkItems&&c.runtime.reworkItems.length&&(c.mode==='原任务续做'||c.mode==='返工复核')),denseLoad=heavyRules&&(inRework||depTotal>8);
  var cardCap=denseLoad?130:(heavyRules?280:(inRework?380:520)),compCap=denseLoad?96:(heavyRules?180:(inRework?280:380)),bpCap=denseLoad?150:(heavyRules?280:(inRework?420:600)),termCap=denseLoad?110:(heavyRules?200:320);
  if(!design.register||!design.style||String(design.style).indexOf('unverified')>=0||!spec||!spec.path||!spec.version)c.issues.push(diagnostic(t.id,'DESIGN_SPEC_MISSING','register/style/stylekit-spec path/version','design'));
  else if(hunting){
   add('视觉与组件台账'+(baseFe?'（基座 '+baseFe+'）':'')+'：'+spec.path+'（sha256='+shortVersion(spec.version)+'）'+(hasBaseTokens?' 及 '+rel('_run/style-ledger.json'):'')+'。','projectArchitectureVisual');
  }else if(hasBaseTokens&&baseFe&&t.id!==baseFe){
   add('样式卡（按基座 '+baseFe+' 落地）：'+(ledger.card.length>cardCap?clipText(ledger.card,cardCap)+'（完整见 '+rel('_run/style-ledger.json')+'）':ledger.card),'projectArchitectureVisual');
   if(ledger.components&&ledger.components.length){var compStr=ledger.components.slice(0,12).map(function(k){return k.name+'('+k.path+(k.states&&k.states.length?':'+k.states.join('/'):'')+(k.slots&&k.slots.length?'['+k.slots.join(',')+']':'')+')';}).join('；');add('已有组件清单（先复用，新增回填 '+rel('_run/style-ledger.json')+'）：'+(compStr.length>compCap?clipText(compStr,compCap):compStr),'projectArchitectureVisual');}
   add('完整规格 '+spec.path+'（sha256='+spec.version+'）仅在样式卡未覆盖时查阅；不重新搜索或更换slug。','projectArchitectureVisual');
  }else{
   add('先读 '+spec.path+'（sha256='+spec.version+'）核既定slug（失配停止）；不重新搜索或更换slug。','projectArchitectureVisual');
   if(ledger&&baseFe===t.id)add('本任务为设计基座：落 token 与基础组件后登记进 '+rel('_run/style-ledger.json')+'。','projectArchitectureVisual');
  }
  add('设计：register='+design.register+'；既定slug='+design.style+'（stylekit仅取皮肤Token，布局服从density.md与layoutBlueprint；禁输出术语科普或教学链接）','projectArchitectureVisual');
  if(!hunting){var stTerms=formatStyleTerms(ledger&&ledger.styleTerms,termCap);if(stTerms)add('视觉术语（S3校准，仅按此实现UI，禁止输出术语科普或教学链接）：'+stTerms,'projectArchitectureVisual');}
  taskLayoutBlueprints(c,ledger).forEach(function(item){var bpStr=JSON.stringify(item.bp);add('布局蓝图（页面 '+item.id+'）：'+(bpStr.length>bpCap?clipText(bpStr,bpCap):bpStr),'projectArchitectureVisual');});
  if(design.register==='product'){
   if(!design.spacing)c.issues.push(diagnostic(t.id,'DENSITY_CONTRACT_MISSING','design.spacing','presentation.json'));
   add('桌面密度与几何探针：'+JSON.stringify(design.spacing)+'；跑 '+rel('_run/density_probe.js')+'（默认四视口1440x900/1280x800/1024x768/390x844；可选 --screenshots-dir <目录>）实测D1–D6与内部排版几何'+(ledger&&ledger.densityWaivers&&Object.keys(ledger.densityWaivers).length?'（页级豁免加 --waivers '+rel('_run/style-ledger.json')+' --page <页面>）':'')+'。','projectArchitectureVisual');
  }
  if(hasBaseTokens&&!hunting)add('样式探针（只提醒不拦合并）：运行 node '+rel('_run/style_probe.js')+' <URL> --tokens '+rel('_run/style-ledger.json')+'，告警可在台账豁免。','projectArchitectureVisual');
 }
 c.refs=[];(x.sectionRefs||[]).forEach(function(r){if(!r.path||!r.block||!r.version)c.issues.push(diagnostic(t.id,'REFERENCE_INVALID',r,'sectionRefs'));else c.refs.push(r);});
 if(c.refs.length&&c.role!=='batch'){add(REF_HEAD,'projectArchitectureVisual');c.refs.forEach(function(r){add('引用 '+refLine(r),'projectArchitectureVisual');});}
 var note=(D.contextFiles||{})['图谱/任务/'+t.id+'.md'];
 if(c.mode!=='契约预审'&&['review','resume','bug'].indexOf(c.role)>=0&&(!note||!note.path||!note.version))c.issues.push(diagnostic(t.id,'TASK_NOTE_MISSING','图谱/任务/'+t.id+'.md','bound worktree contextFiles'));
 if(note&&(c.role==='review'||c.role==='resume'||c.role==='bug'))add((judging?'实施方笔记（列完自己的预期之后再读，只用于对照）：执行 ':hunting?'已有记录（用来定位入口，不当作结论）：执行 ':'先执行 ')+runner('read_context.py')+' "'+rel('图谱/任务/'+t.id+'.md')+'" --version '+note.version+' --blocks code notes verification，取得当前代码位置、实施沉淀和验证记录；只读取这些区块。');
 c.factRows=rows;
 return rows.map(function(r){return r.text;});
}

function skillRoot(s){var tail='/'+s.name+'/SKILL.md',p=String(s.path||'');return p.slice(-tail.length)===tail?p.slice(0,-tail.length):null;}
function skillText(s,shared){if(s.status==='disabled')return s.name+'：disabled；用途 '+s.why+'；来源 '+s.source;shared=shared||{};return s.name+'@'+shortVersion(s.version)+(shared.root&&skillRoot(s)===shared.root?'':'〔'+s.path+'〕')+'\n触发/时机：'+s.why+' / '+s.when+'；输入：'+s.input+'；动作：'+s.actions+'；禁止：'+s.forbidden+'；证据：'+s.evidence+(s.routine?'；常规路径：'+s.routine:'')+'；读全文：'+(s.readWhen||'执行该技能的动作时')+(shared.check&&s.dependencyCheck===shared.check?'':'；依赖检查：'+s.dependencyCheck)+'。';}
// The directory the skills share and the dependency check they share are written once, ahead of the entries. An entry is a card: it covers
// the routine path, and says when the skill's own text has to be read. Nothing is read in full just because a session starts.
function skillRows(skills){
 function common(values){var count={},best=null;values.forEach(function(v){if(v){count[v]=(count[v]||0)+1;if(best===null||count[v]>count[best])best=v;}});return best!==null&&count[best]>1?best:null;}
 var enabled=skills.filter(function(s){return s.status!=='disabled';}),shared={root:common(enabled.map(skillRoot)),check:common(enabled.map(function(s){return s.dependencyCheck;}))},head=[];
 if(shared.root)head.push('技能根 '+shared.root+'：各技能的全文在 <技能根>/<名称>/SKILL.md，名称后“@”是其版本前8位。');
 if(enabled.length)head.push('下列卡片的常规路径已给出完整动作：正常执行时不要主动读取技能SKILL.md全文；仅在执行到某技能的动作，并触发它“读全文”标注的异常或非常规条件时才读取。');
 if(shared.check)head.push('每个技能的依赖检查：'+shared.check+'。');
 return (head.length?[head.join('')]:[]).concat(skills.map(function(s){return skillText(s,shared);}));
}
function calibrationText(template,subject){
 var config=HO.calibration;if(!config||typeof config.enabled!=='boolean')return '';
 var source=rel('_run/presentation.json')+'#handoff.calibration.enabled';
 if(!config.enabled)return '流程校准：disabled；配置来源 '+source+'。普通Jev最终裁决保持启用。';
 var state=rel('_run/control-inputs/'+subject+'.'+template+'-state.json');
 return '将本轮原始输入、明确来源与待核项写入下面命令的--state文件，执行 '+runner('typesafe_ask.py')+' --enabled true --config-source "'+source+'" --log "'+rel('_run/judgments.jsonl')+'" --label '+subject+' run '+template+' --state "'+state+'"。缺依赖或无效响应返回blocked；校准不替代任务验收与正式结论。';
}
function validationActions(c){
 var caps=c.capabilities,steps=[];
 if(c.stage==='primitive')return ['验证本原语的公开输入/输出、失败分支、类型与直接测试；最终产品入口和整体证据由 '+c.definition.integrationTask+' 负责。'];
 if(caps.indexOf('backend')>=0)steps.push('运行真实服务，按本任务声明的method/path核请求、响应字段、权限、持久化与事件副作用。');
 if(caps.indexOf('cli')>=0)steps.push('运行本任务声明的CLI命令入口；记录参数、stdout/stderr和退出码，覆盖成功及错误输入。');
 if(caps.indexOf('frontend')>=0||caps.indexOf('desktop')>=0)steps.push('从本任务声明的菜单、通知深链或无URL入口操作真实界面，验证参数、显示条件、权限和状态；按“必须调用”取得真实GIF。');
 if(caps.indexOf('types')>=0)steps.push('执行实际类型检查与直接消费者编译，核导出和类型约束。');
 if(caps.indexOf('docs')>=0)steps.push('检查文档源关系、生成产物版本、导航链接和保护区块。');
 return steps;
}
// What is done after the judgment, or not at all, is not carried by the prompt: `next --task T --after review|fix` prints it.
var LATER={review:['gh-stack','dsh-pre-push-checks','dsh-merging-stacked-prs'],fix:['gh-stack','dsh-pre-push-checks','dsh-prose-standard','dsh-trim-cot-leakage']};
function laterSkills(c){if(c.role==='review'&&(c.mode==='首次代码审查'||c.mode==='返工复核'))return LATER.review;if(c.role==='bug'&&!isLanded(c.task.id))return LATER.fix;return [];}
function writeSteps(c){var t=c.task;return ['仅回填 '+rel('图谱/任务/'+t.id+'.md')+' 的 code、notes、verification区块并随代码提交；源契约变化走文档修订流程，记录修订ID、变化字段与新版本。','提交代码、授权回填与静态任务身份，再运行实际diff所需检查。执行 '+maintain()+' capture-head --task '+t.id+' --transaction "cap-'+t.id+'-$(git rev-parse --short=12 HEAD)"；执行同一维护入口 execution-check --task '+t.id+' --action submit 后推送。推送后以cap-pushed-'+t.id+'-加同样取得的12位HEAD为新事务ID再capture-head，确认远端head；PR状态为uncreated且分支不在官方栈时，推送后执行 '+maintain()+' bind-pr --task '+t.id+' --create（已有开放PR则只补绑），提交绑定文件并推送，再以cap-bound-'+t.id+'-加12位HEAD为事务ID capture-head；stack sync发布重写后立即检查受影响层。头与审查记录写入忽略的控制记录，禁止再写回被审commit形成自引用。'];}
function mergeSteps(c){var t=c.task,b=c.runtime.binding||{},archiveDocs=b.mainWorktree?(D.docsRelative==='.'?b.mainWorktree:b.mainWorktree+'/'+D.docsRelative):null;return ['检查通过且授权合并后，按实时查询的单PR或官方stack number及成员集合操作；栈的合并目标取execution-check --action merge输出里的stackVerification.mergeTarget（整栈用栈号；部分合并给execution-check加--through <PR号>，目标是那个PR号）。部分合并后GitHub会改写剩余层的分支：剩余层先gh stack sync、重跑检查、capture-head，再做合并检查。QUEUED记waiting_merge；MERGED后刷新运行状态。',archiveDocs?'清理前先执行 '+maintain()+' archive-control --task '+t.id+' --destination "'+archiveDocs+'" --transaction "archive-'+t.id+'-$(git rev-parse --short=12 HEAD)"，确认归档receipt；再切回已核验主检出、释放任务进程、确认MERGED和零开放依赖。任务工作树按任务寿命，窗口工作树按序列寿命清理；Windows禁止git worktree prune。':'清理动作blocked：缺少已核验mainWorktree；登记实际主检出后重新生成本轮审查指令。'];}
function laterText(t,kind){try{var b=runtimeTask(t.id).binding||{},work=b.worktree;if(!work||(kind==='fix'&&isLanded(t.id)))return '';
 var c=selectContext(t,kind==='review'?'review':'bug');c.mode=kind==='review'?'首次代码审查':'查bug';
 var docs=D.docsRelative==='.'?work:work+'/'+D.docsRelative,skills=requirements(c).filter(function(s){return LATER[kind].indexOf(s.name)>=0;});
 var steps=kind==='review'?mergeSteps(c):ruleRows(c).concat(writeSteps(c)).concat(['推送后回到审查；结论为pass且已授权合并时执行 '+nextCommand(t.id,'review')+'。']);
 return renderFive([['后段步骤',['项目：'+D.project+'；任务：'+t.id+' '+t.title+'；'+(kind==='review'?'审查通过并授权合并之后':'查出并修复缺陷之后')+'；契约：'+c.contract.hash,rootsLine(work,docs)]],['必须调用',skills.length?skillRows(skills):['本步没有满足触发条件的技能。']],['动作',steps]]);}catch(e){return '';}}
function hosted(){return typeof EXTRA!=='undefined'&&!!EXTRA&&!!EXTRA.hosted;}
function baselineRule(c){return '基线归责与doc-issue收口铁律：审查只对本任务有效路径及本任务diff新增的问题负责（git -C "'+c.executionRoot+'" diff --name-only '+diffBase(c)+'...HEAD 列出本任务改过的文件，git show '+diffBase(c)+':<文件> 看基线）。全局或全仓规则在基线里已有违规、且违规文件不在本任务允许修改的路径内（尤其未触及文件里的#[cfg(test)]测试辅助代码）时，严禁据此判doc-issue或rework阻断本任务合并：记为“基线遗留非阻断备注”（写进evidence，留待批次收口统一处理），本任务自身验收通过即判pass放行。只有本任务自身改动面内存在无法靠工作树契约同步（begin/sync/verify）解决的真实需求或红线矛盾，才允许判doc-issue。任务笔记（`图谱/任务/`）的措辞/文风瑕疵与非关键测试建议严禁判 `doc-issue`：业务代码与测试通过即 `pass` 记非阻断备注，确缺关键验证证据则判 `rework`。';}
function actions(c){var t=c.task,b=c.runtime.binding||{},m=c.mode,archiveDocs=b.mainWorktree?(D.docsRelative==='.'?b.mainWorktree:b.mainWorktree+'/'+D.docsRelative):null,lines=((c.refs||[]).length?[readStep([[t.id,c.contract.hash]])]:[]).concat(['核验任务 '+t.id+'、契约 '+c.contract.hash+' 与当前运行快照；执行准入失败时返回blocked。','技能与规则按“必须调用”和“必须满足”执行；缺字段、依赖、证据或引用失配时停止依赖动作，记录主体、错误码、来源和同一重试入口。']);
 if(c.role==='review')lines.push(calibrationText('review',t.id));
 if(c.role==='bug'&&isLanded(t.id)){lines.push('先只读定位已合并代码与已声明入口，保留原任务MERGED记录。需要写复现文件或修复代码时，先按规范登记一个新的未落地修复任务，明确来源任务、capabilities、路径、验收和rule-ids；取得该修复任务的独立绑定后，重新生成并执行它的实施指令。禁止用原已合并任务身份修改主检出、回填、提交或合并。');return lines;}
 if(m==='首次实施')lines.push('先核当前工作树 '+c.executionRoot+' 的仓库、分支、文档根及PR/官方栈归属；目标工作树必须已由prepare-task完成身份与文档根安装。绑定分支 '+hBranch(t.id)+'。目录存在时先核绑定，禁止复用其他任务目录。');
 if(m==='原任务续做'){lines.push('继续原工作树 '+b.worktree+'、原分支 '+b.branch+'；PR状态 '+c.runtime.githubState+(b.pr?'；PR '+b.pr:'')+'。先读取当前进度及未完成条目；修订续做核修订ID/变化字段，返工续做核对应条目。');lines=lines.concat(reworkRows(c,false));}
 if(m==='契约预审'){lines.push('仅核当前任务契约与声明覆盖，登记pending/pass/revise；revise撤销同契约旧pass。检查输入/产出、路由owner、依赖及粒度；粒度诊断为keep/split/insufficient_data。拆分先核逐项owner覆盖与六项成本记录。');return lines;}
 if(m==='已落地审计'||m==='已落地复验'){lines.push('只读核已合并commit与当前主干；'+(m==='已落地复验'?'仅复验本次修订条目及直接回归。':'核当前代码与证据。')+'发现缺陷时输出可复现证据和独立修复任务要求；本轮不提交、推送、合并或清理工作树。');return lines;}
 else if(m==='查bug')lines.push('以接缝为中心查：逐条核“必须满足”的接缝（上游是否按约供给、下游的需要是否被满足）和入口（接口、注册点、页面与路由）在生产路径上真实可达。再看近期改动：git -C "'+c.executionRoot+'" log --oneline -15 与 git -C "'+c.executionRoot+'" diff --stat '+diffBase(c)+'...HEAD，从改动最集中的接缝查起；发现缺陷先建立或恢复修复工作树，再写失败复现。');
 else if(m==='返工复核'){lines.push('只复核本轮返工条目、此前阻断及直接回归，记录明确pass/rework/doc-issue。','复审收敛护栏（防“移动球门”）：优先逐条核验上一轮返工项是否已闭环，并检查本次返工改动是否引入新的 P0/P1 阻断级缺陷（编译或测试失败、逻辑错误、契约违规、安全或数据风险）；严禁对未触及代码或非阻断性的 P2 风格/命名/措辞微调反复判 rework（此类建议记入备注或非阻断意见即可放行 pass）。',baselineRule(c));lines=lines.concat(reworkRows(c,true));}
 else if(m==='首次代码审查')lines.push('先独立列预期：只依据“必须满足”的验收、边界、接口、下游期望'+((c.refs||[]).length?'，以及第1步读到的区块与台账约束':'与台账约束')+'，逐条写出应当看到的行为和能证明它的证据；这一步不读实施方笔记。','再看改动：git -C "'+c.executionRoot+'" diff --stat '+diffBase(c)+'...HEAD 与逐文件diff；核每处改动都在允许路径内，每条预期都有对应的改动与测试。','核实时base/head；实际测试检出等于待审head。逐项验收后核接口两侧、并发、生命周期与绕过路径；给出pass/rework/doc-issue及证据。',baselineRule(c));
 else lines.push('对每个缺陷先建立失败复现，再完成本任务范围的实现。');
 lines=lines.concat(validationActions(c));
 if(c.role==='review')lines.push('关键词扫描只列待核位置；定位实际生产路径后，以可复现的功能缺失、替身冒充、权限绕过或验收失败决定阻断。');
 else if(c.role==='bug')lines.push('关键词扫描仅标出接缝疑点；以可复现的故障行为与根因定位为准，不以词面命中代替复现。');
 if(m==='首次代码审查'||m==='返工复核'){
  var vr=frontendVisualReviewRule(c);if(vr)lines.push(vr);
  if(m==='首次代码审查')lines.push('最后读实施方笔记（“必须满足”里的命令）并与自己的预期逐条对照：笔记声称而代码没有的、预期要求而笔记和代码都没有的，逐条写进结论。');
  lines.push('待审head以最近一次capture-head的记录为准（'+String(b.head||'').slice(0,12)+'）；它与PR的head不同时，先在本工作树执行 '+maintain()+' capture-head --task '+t.id+' --transaction "cap-'+t.id+'-$(git rev-parse --short=12 HEAD)" 再审。',
   hosted()?'本轮由桥接托管：审查员只负责核验并交付结论（review-verdict 围栏或 record-review）；严禁自行执行 gh pr merge、gh stack merge，也不要执行 '+nextCommand(t.id,'review')+' 里的合并、快进主检出、刷新与清理步骤，合并与主检出快进由桥接在核验审查记录后统一执行。'
    :'结论为pass且已授权合并时，执行 '+nextCommand(t.id,'review')+'，按打印的步骤做合并检查、合并、刷新、归档与清理；没到这一步不必执行。');
 }else if(m==='查bug')lines.push('查到并复现缺陷后修根因、核红→绿。回填、提交、采集head、推送的步骤和须遵守的规则正文，执行 '+nextCommand(t.id,'fix')+' 取得；没有查到缺陷则不需要。');
 else lines=lines.concat(writeSteps(c));
 if(c.role==='bug')lines.push('排查或修复遇到2–5个真实可选路径的有限岔路时，将忠实状态、来源与候选写入--state文件并执行 '+runner('typesafe_ask.py')+' --log "'+rel('_run/judgments.jsonl')+'" --label '+t.id+' run adjudicate --state "'+rel('_run/control-inputs/'+t.id+'.judgment-state.json')+'"（UI/UX用design模板）；有效take按裁决执行并记低置信风险，缺有效结果保持awaiting_judgment，needs_owner=yes/unsure保留red_line。');
 else lines.push('有限岔路口准备2–5个真实选项，将忠实状态、来源和候选写入下面命令的--state文件；执行 '+runner('typesafe_ask.py')+' --log "'+rel('_run/judgments.jsonl')+'" --label '+t.id+' run adjudicate --state "'+rel('_run/control-inputs/'+t.id+'.judgment-state.json')+'"；UI/UX问题选用design模板。有效take按裁决行动，低置信记录风险；缺有效结果保持awaiting_judgment；needs_owner=yes/unsure保留red_line。');return lines;}
function evidence(c){
 var t=c.task,base=maintain(),cited=(c.refs||[]).length>0,rows=['逐项记录验收、边界、注册点与实际入口证据；代码位置使用文件:行号。','CHECKS：实际命令、核验head、退出码及pass/fail/blocked；必需检查缺条件保持blocked。','SKILLS：只记本轮实际执行过动作的技能及其产物；没有用到的不写。'];
 if(c.mode==='契约预审'){
  rows.push('TASK_CONTRACT：pending/pass/revise；逐项指出依据与缺项。执行 '+base+' export-evidence --task '+t.id+' 取得版本化模板；该命令打印模板的实际路径（契约变化后文件名带版本后缀），填写这个文件后执行 '+base+' verify --task '+t.id+' --evidence "<打印出的模板路径>"。pending保留待审，revise阻断当前契约。');
  if(cited)rows.push(CONTEXT_ROW+'。');
 }else if(c.mode==='已落地审计'||(c.role==='bug'&&isLanded(t.id))){
  rows.push('AUDIT：pass/rework/doc-issue，已核验mergeCommit、任务与证据位置；发现问题输出修复任务，保留原落地记录。');
  if(cited)rows.push(CONTEXT_ROW+'。');
 }else if(c.role==='review'){
  var recordId=t.id+'-review-round-'+((c.runtime.reviewRound||0)+1),recordPath=rel('_run/control-inputs/'+recordId+'.json'),reviewHead=c.mode==='已落地复验'?c.runtime.reviewHead:c.runtime.binding.head;
  if(hosted()&&c.mode!=='已落地复验')rows.push('CODE_REVIEW：在回复末尾给一个 ```review-verdict 围栏，桥接核验后代记审查记录，例：{"verdict":"pass","head":"'+String(reviewHead||'').slice(0,12)+'","summary":"一句话","checks":[{"cmd":"cargo test","exit":0}],"evidence":["src/a.rs:10 要点"],"reworkItems":[]}。pass要求checks全部exit为0且reworkItems为空；rework至少一条reworkItems和一条文件:行号证据；doc-issue不用围栏。也可自己执行 '+base+' record-review --task '+t.id+' --verdict <pass|rework|doc-issue> --evidence "<文件:行号、命令与退出码>"（rework另加 --rework-item），已记录则桥接沿用。返工按REVIEW-ROUND及完整rework围栏交付。');
  else rows.push('CODE_REVIEW：执行 '+base+' record-review --task '+t.id+' --verdict <pass|rework|doc-issue> --evidence "<依据：文件:行号、命令与退出码或记录ID>"，--evidence可重复；rework时每个条目另加 --rework-item "<条目>"。recordId（本轮 '+recordId+'）、contractHash、head和round由工具按当前绑定填写。判准使用pass/rework/doc-issue；返工按REVIEW-ROUND及完整rework围栏交付。');
  if(cited)rows.push(CONTEXT_ROW+'；并核verification区块里实施方记录的CONTEXT与“必须满足”的引用清单逐条一致，缺失或版本不同时逐条对照相应区块复核实现并写入evidence，发现偏差列为rework条目。');
  if(c.mode==='已落地复验')rows.push('已落地记录的githubHead（'+c.runtime.githubHead+'）与mergeCommit（'+c.runtime.mergeCommit+'）由工具填写。REVALIDATION：当前契约与已合并head的pass记录成立后，执行 '+base+' confirm-revalidation --task '+t.id+' --record '+recordId+' --transaction '+recordId+'-confirm，保留追加历史。');
 }else{
  if(c.role==='bug'){rows.push('FINDINGS：每个缺陷记所在接缝或入口、复现命令与退出码、根因位置（文件:行号）；没有发现时列出查过的接缝与入口。');if(cited)rows.push(CONTEXT_ROW+'。');}
  else{rows.push('CODE / NOTES / VERIFICATION：授权回填位置、提交hash、实际PR状态（uncreated/PR_OPEN/waiting_merge/MERGED/CLOSED_UNMERGED）。提交并采集head后执行 '+base+' finish --task '+t.id+'：它打印head、diff统计、PR状态和CONTEXT清单，核对后写入verification区块，再补上实际检查与判断；这次回填也是一个提交，须推送，并以cap-final-'+t.id+'-加12位HEAD为事务ID对最终HEAD再capture-head，否则核验报HEAD_NOT_CAPTURED。');if(cited)rows.push(CONTEXT_ROW+'，原样写入verification区块。');}
 }
 rows.push('DECISION：发生过岔路口才写，每条记Jev的line/model/option、状态hash和动作。','NEXT：依据真实结果给下一状态和未完成条目。');return rows;
}

function nestedMarkdown(text){
 var fence=null;return String(text).split('\n').map(function(line){var mark=line.match(/^\s*(`{3,}|~{3,})/);if(mark){if(!fence)fence=mark[1];else if(mark[1][0]===fence[0]&&mark[1].length>=fence.length)fence=null;return line;}if(!fence)line=line.replace(/^(#{1,6})(?=\s)/,function(value){return '#'.repeat(Math.min(6,value.length+2));});return line;}).join('\n');
}
function renderSection(name,rows,verbatim){return '## '+name+'\n'+(verbatim?rows.join('\n'):rows.map(nestedMarkdown).join('\n'));}
function renderFive(parts){return parts.map(function(p){return renderSection(p[0],p[1],!!p[2]);}).join('\n\n');}
function hasDirectReworkPrompt(c){
 return !!(c&&c.role==='resume'&&!isLanded(c.task.id)&&c.runtime&&c.runtime.reviewVerdict!=='pass'&&typeof c.runtime.reworkPrompt==='string'&&c.runtime.reworkPrompt.trim().length>0);
}
function directReworkParts(c){
 var t=c.task,b=c.runtime.binding||{},rid=c.runtime.reviewRecordId||'',round=c.runtime.reviewRound||0,rawPrompt=String(c.runtime.reworkPrompt||'').replace(/\r\n/g,'\n').trim();
 var headRows=[
  '项目：'+D.project+'；任务：'+t.id+' '+t.title,
  '角色：resume；模式：'+c.mode+'；状态：'+stOf(t.id)+'；契约：'+c.contract.hash+(rid?'；来源审查：'+rid+(round?'（第'+round+'轮）':''):''),
  rootsLine(c.executionRoot,c.docsRoot)+(c.docsRoot===HDOCS?'':'；契约来源：'+HDOCS),
  '工作树与分支：继续原工作树 '+(b.worktree||c.executionRoot)+'、原分支 '+(b.branch||hBranch(t.id))+'；PR状态 '+c.runtime.githubState+(b.pr?'；PR '+b.pr:''),
  '允许路径（严禁越界修改无关文件）：'+pathsOf(t.id).join('、')
 ];
 var gateRows=[
  '直接以“审查返工指令”作为本次返工的核心执行指令，在原工作树与允许路径内逐项修复并完成验证，严禁越界修改无关文件。'
 ];
 var ctxHints=[];
 if(rid)ctxHints.push('如需查阅本轮完整审查上下文摘要（'+rel('_run/local/review-digests/'+rid+'.md')+'），可执行 '+runner('read_context.py')+' "$DOCS" --review-digest '+rid);
 if((c.refs||[]).length)ctxHints.push('如需核对当前契约引用区块原文，可执行 '+runner('read_context.py')+' "$DOCS" --task '+t.id+'@'+String(c.contract.hash||'').slice(0,12));
 if(ctxHints.length)gateRows.push(ctxHints.join('；')+'。');
 gateRows=gateRows.concat(writeSteps(c));
 return [
  ['本轮任务',headRows,false],
  ['审查返工指令',[rawPrompt],true],
  ['执行与提交硬门禁',gateRows,false]
 ];
}

function roleAdmission(t,role,mode){
 if(mode==='契约预审')return {allowed:true,reasons:[]};
 if(role==='impl')return admission(t.id);
 var reasons=[];
 if(RT.status!=='current')reasons.push(diagnostic(t.id,'RUNTIME_'+String(RT.status).toUpperCase(),'current snapshot','_run/runtime-state.json'));
 if(contractBlocked(t.id))reasons.push(diagnostic(t.id,'CONTRACT_BLOCKED',(HC.readiness||{})[t.id],'readiness'));
 var b=runtimeTask(t.id).binding;if(!b||!b.worktree||!b.branch)reasons.push(diagnostic(t.id,'BINDING_MISSING','worktree/branch','_run/task-bindings/'+t.id+'.json'));
 var live=runtimeTask(t.id),fact=live.diagnostic||{};if(live.githubState==='unknown')reasons.push(diagnostic(t.id,fact.code||'GITHUB_FACT_UNAVAILABLE',fact.missing,fact.source));
 return {allowed:reasons.length===0,reasons:reasons};
}
function compileTask(t,role,light){if(role==='impl'&&isLanded(t.id))role='review';else if(role==='impl'&&stOf(t.id)!=='todo')role='resume';var rt0=runtimeTask(t.id),rtSig=(rt0.reviewRecordId||'')+'|'+(rt0.reviewVerdict||'')+'|'+(rt0.reviewRound||0)+'|'+(rt0.hasPriorRework?1:0)+'|'+(rt0.reworkPrompt?String(rt0.reworkPrompt).length:0);var base=memo('task|'+t.id+'|'+role+'|'+stOf(t.id)+'|'+rtSig,function(){var c=selectContext(t,role),skills=requirements(c).filter(function(s){return laterSkills(c).indexOf(s.name)<0;}),facts=taskFacts(c),direct=hasDirectReworkPrompt(c),parts=direct?directReworkParts(c):[['本轮任务',['项目：'+D.project+'；任务：'+t.id+' '+t.title,'角色：'+role+'；模式：'+c.mode+'；状态：'+stOf(t.id)+'；契约：'+c.contract.hash,rootsLine(c.executionRoot,c.docsRoot)+(c.docsRoot===HDOCS?'':'；契约来源：'+HDOCS)]],['必须满足',facts],['必须调用',skills.length?skillRows(skills):['本轮没有满足触发条件的技能。']],['本轮动作',actions(c)],['完成证据',evidence(c)]];return {c:c,skills:skills,parts:parts,directRework:direct,issues:c.issues.slice(),text:null,sections:null};});
 var c=base.c,enter=roleAdmission(t,role,c.mode),issues=base.issues.concat(enter.reasons),status=issues.length?'blocked':'ready';
 if(light)return {status:status,mode:c.mode,diagnostics:issues,admission:enter};
 if(base.sections===null){base.sections=base.parts.map(function(p){return [p[0],renderSection(p[0],p[1],!!p[2])];});base.text=renderFive(base.parts);}
 return {status:status,mode:c.mode,text:status==='ready'?base.text:'',diagnostics:issues,sections:base.sections,skills:base.skills,factRows:base.directRework?[]:c.factRows,ruleIds:c.rules.map(function(r){return r.id;}),admission:enter};}
function outputTask(t,role){var x=compileTask(t,role);return x.status==='ready'?x.text:'';}
function buildImpl(t){return outputTask(t,'impl');}
function implSections(t){var x=compileTask(t,'impl');return x.status==='ready'?x.sections:[['blocked','blocked\n'+JSON.stringify(x.diagnostics)]];}
function buildReview(t){return outputTask(t,'review');}
function buildContractReview(t){return outputTask(t,'review');}
function buildResume(t){return outputTask(t,'resume');}
function bugPrompt(t){return outputTask(t,'bug');}
function buildBug(t){return bugPrompt(t);}
function skillsFor(t,role){var c=selectContext(t,role);return requirements(c);}
function promptSections(text){
  var sections = [], name = "头部", lines = [], fence = null;
  String(text).split("\n").forEach(function(line){
    var mark = line.match(/^\s*(`{3,}|~{3,})/), heading = !fence && line.match(/^## (.+)$/);
    if(heading){
      if(lines.length) sections.push([name, lines.join("\n")]);
      name = heading[1]; lines = [];
    }
    lines.push(line);
    if(mark){
      if(!fence) fence = mark[1];
      else if(mark[1][0] === fence[0] && mark[1].length >= fence.length) fence = null;
    }
  });
  if(lines.length) sections.push([name, lines.join("\n")]);
  return sections;
}
function sectionLengths(sections){return sections.map(function(s){return [s[0],Array.from(s[1]).length];});}
function promptMetrics(result){
 var lengths=sectionLengths(result.sections),l=function(i){return (lengths[i]&&lengths[i][1])||0;},project=(result.factRows||[]).filter(function(r){return r.category==='projectArchitectureVisual';}).reduce(function(sum,r){return sum+Array.from(nestedMarkdown(r.text)).length;},0);
 var cats=lengths.length===3?{task:l(0)+l(1),projectArchitectureVisual:0,skills:0,workflow:l(2),separators:4}:{task:l(0)+l(1)-project,projectArchitectureVisual:project,skills:l(2),workflow:l(3)+l(4),separators:Math.max(0,(lengths.length-1)*2)};
 return {characters:Array.from(result.text).length,sections:lengths,categories:cats,inputTokens:null,peakContext:null};
}

function batchDraft(k){var ts=batchLayers().by[k]||[],r=batchRecord(k),round=r?r.round+1:1,id='batch-'+(k+1)+'-round-'+round,facts=[],skills=[],issues=[],caps=[],sharedRules={},sharedArch={},sharedRefs={},readers=[],seenRows={};
 ts.forEach(function(t){var c=selectContext(t,'batch');caps=caps.concat(c.capabilities);facts.push(t.id+' '+t.title);var taskRules=c.rules,taskArch=c.architectureRules;c.rules=[];c.architectureRules=[];facts=facts.concat(taskFacts(c).map(function(row){var first=seenRows[row];if(row.length>=BATCH_REPEAT_MIN&&first)return t.id+' | （与 '+first+' 相同：'+row.slice(0,40).replace(/\n/g,' ')+'…）';if(row.length>=BATCH_REPEAT_MIN)seenRows[row]=t.id;return t.id+' | '+row;}));c.rules=taskRules;c.architectureRules=taskArch;if(c.refs.length)readers.push([t.id,c.contract.hash]);c.refs.forEach(function(r){var line=refLine(r);(sharedRefs[line]=sharedRefs[line]||[]).push(t.id);});taskRules.forEach(function(rule){var key=rule.id+'|'+rule.action,old=sharedRules[key];if(old&&(old.rule.text!==rule.text||JSON.stringify(old.rule.source)!==JSON.stringify(rule.source)))issues.push(diagnostic(t.id,'RULE_CONFLICT',rule.id,'ruleRegistry'));if(!old)old=sharedRules[key]={rule:rule,tasks:[]};old.tasks.push(t.id);});(taskArch||[]).forEach(function(a){var ak=a.scope+'|'+a.text;if(!sharedArch[ak])sharedArch[ak]={scope:a.scope,text:a.text,tasks:[]};sharedArch[ak].tasks.push(t.id);});facts.push('供给：'+JSON.stringify(c.definition.provides||[])+'；需求：'+JSON.stringify(c.definition.requires||[]));requirements(c).forEach(function(s){if(!skills.some(function(x){return skillIdentity(x,'batch')===skillIdentity(s,'batch');}))skills.push(s);});issues=issues.concat(c.issues);});
 Object.keys(sharedRules).forEach(function(key){var item=sharedRules[key],rule=item.rule;facts.push('共享规则 '+rule.id+'@'+shortVersion(rule.source.version)+'，适用任务 '+item.tasks.join('、')+'：'+rule.text);});
 if(Object.keys(sharedRules).length)facts.push(ruleSourceHint());
 Object.keys(sharedArch).forEach(function(ak){var item=sharedArch[ak];facts.push('共享架构约束（'+item.scope+'，适用任务 '+item.tasks.join('、')+'）：'+item.text);});
 if(readers.length){facts.push(REF_HEAD);Object.keys(sharedRefs).forEach(function(line){facts.push('引用 '+line+'（适用任务 '+sharedRefs[line].join('、')+'）');});}
 caps=Array.from(new Set(caps));var checks=[];if(caps.indexOf('cli')>=0)checks.push('CLI：运行已声明的真实命令入口及本批用例，记录完整命令、参数、stdout/stderr和退出码。');if(caps.indexOf('backend')>=0)checks.push('API：运行真实服务，通过声明method/path发请求，核状态码、字段、权限、数据库与事件副作用。');if(caps.indexOf('frontend')>=0||caps.indexOf('desktop')>=0)checks.push('界面：按声明菜单、深链或无URL入口操作真实服务，记录网络/状态、目标视口与GIF；桌面入口通过实际IPC或原生应用验证。');if(caps.indexOf('types')>=0)checks.push('类型：执行仓库现有类型检查和实际消费者编译。');if(caps.indexOf('docs')>=0)checks.push('文档：运行源关系、产物版本与导航链接检查。');if(caps.indexOf('productJudgment')>=0)checks.push('产品判断层：核真实模型响应model、问题/阈值注册与实际调用证据。');facts.push('本批能力：'+caps.join('、'));
 if(issues.length)return 'blocked\n'+JSON.stringify(issues,null,2);return renderFive([['本轮任务',['项目：'+D.project+'；模式：批次收口；记录：'+id+'；检查点：'+checkpointId(k),'任务集合：'+ts.map(function(t){return t.id;}).join('、')+'；轮次：'+round,rootsLine(HO.projectRoot,HDOCS)]],['必须满足',uniqueLines(facts)],['必须调用',skills.length?skillRows(skills):[]],['本轮动作',(readers.length?[readStep(readers)]:[]).concat([calibrationText('coverage',id),'执行前刷新状态，确认本批任务全部MERGED；当前记录身份绑定任务集合与轮次。',checks.join('\n')+'逐项核provides/requires、共享文件、共享状态转换、owner路由和跨任务接口。','每个接缝绑定参与任务、集成owner、验证动作和证据。发现缺陷先建立修复工作树，再写失败复现与修复。','将本轮结果写入 '+rel('_run/batches/'+id+'.md')+'；id='+id+'，round='+round+'，batch='+(k+1)+'，checkpoint='+checkpointId(k)+'；tasks填写上述完整任务集合，required_checks填写本轮必需检查项数组。旧记录保持原字节。','verdict仅open/clean/fixed；tests仅pass/fail/skipped。skipped仅在required_checks为空且skip_reason与配置/适用性来源完整时成立。必需检查缺条件返回blocked，禁止clean/fixed。','未修问题写稳定key的task围栏，逐项填写stable-key、title、module、source-tasks、depends-on、input、output、acceptance、edges、paths、estimate、severity、jev、capabilities、stage、rule-ids；primitive另填integration-task（须是已存在、尚未落地且承担最终入口验收的任务；修复自身可端到端验收就填stage: integration）；字段值取自本轮实际问题、契约和裁决记录；字段自检：前置只看depends-on，input里提到的任务ID只当上下文；output里出现的文件必须在paths内；wiring只用已登记类别，无则none；原任务和原收口记录保持不变。执行 '+runner('build_docs.py')+' "$DOCS" --batches 显式登记新记录并生成返工任务；返回REPAIR_CONTRACT_BLOCKED时按提示改本轮新记录再登记，此时没有导入任何记录。'])],['完成证据',['BATCH_SUMMARY / TESTS / BUGS / FIXED / NOT_FIXED / TASKS / SUSPECT / RECORD / NEXT','每项包含真实命令、代码/产物位置、结论；PR状态按事实输出。'].concat(readers.length?[CONTEXT_ROW+'。']:[])]]);}
function compileBatch(k){var text=batchDraft(k);if(text.indexOf('blocked\n')===0)return {status:'blocked',text:'',diagnostics:JSON.parse(text.slice(8))};return {status:'ready',text:text,diagnostics:[]};}
function batchPrompt(k){return compileBatch(k).text;}
function buildBugAll(){return renderFive([['本轮任务',['项目：'+D.project+'；模式：项目接缝审计']],['必须满足',['逐项核已声明任务、路由owner、供需、共享状态与当前契约。']],['必须调用',['逐任务取得当前bug角色技能要求并检查依赖。']],['本轮动作',['按任务派发查bug指令；发现缺陷先绑定修复工作树，再写复现。']],['完成证据',['汇总可复现缺陷、已验证接缝、未完成检查及各任务证据。']]]);}
function buildKickoff(){return renderFive([['本轮任务',['项目：'+D.project+'；工作根：'+HO.projectRoot]],['必须满足',['使用schemaVersion=2的当前契约、技能登记和GitHub运行快照。']],['必须调用',['按当前阶段和角色读取统一技能需求；启用技能缺失时阻断使用方。']],['本轮动作',['从交接台复制当前任务五段式提示词；任务、批次和窗口使用统一准入。窗口为预测计划，每项执行前重新核验。']],['完成证据',['任务代码、回填、检查与实际PR状态。']]]);}
function promptFor(kind,id){if(kind==='kick')return buildKickoff();if(kind==='bugall')return buildBugAll();if(kind==='batch')return batchComplete(Number(id))&&RT.status==='current'?batchPrompt(Number(id)):'';var t=taskById(id);if(!t)return '';if(kind==='impl'&&implLocked(id))return '';return {impl:buildImpl,review:buildReview,resume:buildResume,bug:buildBug}[kind]?.(t)||'';}
function roleButtonAttrs(role,id){
 var task=taskById(id);if(!task)return ' disabled title="TASK_MISSING"';
 var result=compileTask(task,role,true),title=result.status==='ready'?result.mode:result.diagnostics.map(function(d){return d.code+': '+JSON.stringify(d.missing);}).join('；');
 return (result.status==='ready'?'':' disabled')+' title="'+esc(title).replace(/"/g,'&quot;')+'"';
}
// ── Console lineage helpers (pure, memoized, zero selectContext fan-out) ──
function dirOfPath(p){var i=String(p||'').lastIndexOf('/');return i>=0?p.slice(0,i):'.';}
function isWiringPath(p){return /(?:^|\/)(?:router|routes|wiring|index|container|app)\.[A-Za-z0-9]+$/i.test(String(p||''));}
function criticalIds(){return memo('criticalIds',function(){var ts=(DT.tasks||[]).filter(function(t){return !t.repair;}),by={},lv,dp={},back={},bestId=null;ts.forEach(function(t){by[t.id]=t;});if(!ts.length)return {};var ids=ts.map(function(t){return t.id;});try{lv=layerOf(ids,function(id){return (by[id].deps||[]).filter(function(d){return !!by[d];});});}catch(e){return {};}ids.slice().sort(function(a,b){return lv[a]-lv[b];}).forEach(function(id){var est=Number(by[id].est)||0,best=0,prev=null;(by[id].deps||[]).forEach(function(d){if(dp[d]!=null&&dp[d]>best){best=dp[d];prev=d;}});dp[id]=best+est;back[id]=prev;if(bestId===null||dp[id]>dp[bestId])bestId=id;});var set={},cur=bestId;while(cur){set[cur]=true;cur=back[cur];}return set;});}
function unlockStats(id,landedMap){var stat=memo('unlockStatic|'+id,function(){var ts=DT.tasks||[],direct=[],trans=[],seen={},queue=[id];ts.forEach(function(t){if(effDeps(t).indexOf(id)>=0)direct.push(t.id);});while(queue.length){var cur=queue.shift();ts.forEach(function(t){if(effDeps(t).indexOf(cur)>=0&&!seen[t.id]&&t.id!==id){seen[t.id]=true;trans.push(t.id);queue.push(t.id);}});}return {direct:direct,trans:trans};});var check=function(x){return !(landedMap?landedMap[x]:isLanded(x));};var direct=stat.direct.filter(check),trans=stat.trans.filter(check);return {count:direct.length,totalCount:trans.length,direct:direct,transitive:trans};}
function conflictDetails(id,landedMap){var stat=memo('conflictsStatic|'+id,function(){var A=pathsOf(id),dirsA=Array.from(new Set(A.map(dirOfPath))),file=[],dir=[];(DT.tasks||[]).forEach(function(other){if(other.id===id||other.repair)return;var B=pathsOf(other.id),fHits=[];for(var i=0;i<A.length;i++)for(var j=0;j<B.length;j++)if(under(A[i],B[j])||under(B[j],A[i]))fHits.push(A[i]);if(fHits.length){var uniq=Array.from(new Set(fHits));file.push({taskId:other.id,paths:uniq,wiring:uniq.some(isWiringPath)});return;}var dirsB=Array.from(new Set(B.map(dirOfPath))),dHits=dirsA.filter(function(d){return dirsB.indexOf(d)>=0;});if(dHits.length)dir.push({taskId:other.id,dirs:dHits});});return {file:file,dir:dir};});var check=function(x){return !(landedMap?landedMap[x.taskId]:isLanded(x.taskId));};return {file:stat.file.filter(check),dir:stat.dir.filter(check)};}
function blockerReasons(id,adm){var a=adm||admission(id),out=[];(a.reasons||[]).forEach(function(r){if(r.code==='DEPENDENCY_UNLANDED')out.push({kind:'dep',label:'等 '+(Array.isArray(r.missing)?r.missing.join('、'):String(r.missing))+' 合并'});else if(r.code==='PATH_BUSY')out.push({kind:'clash',label:'与 '+r.missing.task+' 同改 '+r.missing.path});else if(r.code==='BATCH_OPEN')out.push({kind:'gate',label:'第 '+r.missing.batch+' 检查点有 S1 未落地'});else if(r.code==='CONTRACT_BLOCKED')out.push({kind:'contract',label:'契约未复核'});else if(r.code==='BINDING_BLOCKED')out.push({kind:'binding',label:'绑定待核验'});else if(r.code==='TASK_IN_PROGRESS')out.push({kind:'busy',label:'当前'+ST_TEXT[stOf(id)]});else out.push({kind:r.code,label:r.code});});return out;}
function estimateTokens(text){var s=String(text||''),cjk=0;for(var i=0;i<s.length;i++){var cc=s.charCodeAt(i);if((cc>=0x2e80&&cc<=0x9fff)||(cc>=0xf900&&cc<=0xfaff)||(cc>=0xff00&&cc<=0xffef)||(cc>=0x3000&&cc<=0x303f))cjk++;}return cjk+Math.ceil((s.length-cjk)/4);}
function estimateRoleTokens(role,id){return memo('estTok|'+id+'|'+role,function(){var t=taskById(id);if(!t)return 0;var c=(HC.contracts||{})[id]||{},cx=c.context||{},rules=(cx.rules||[]).filter(function(r){return (r.roles||[]).indexOf(role)>=0;}),baseText=[t.title,t.accept,role!=='bug'?t.output:'',role==='impl'?t.input:'',pathsOf(id).join(',')].concat(rules.map(function(r){return role==='bug'?r.id:r.text;})).join('\n');var overhead={impl:1700,review:1800,resume:1750,bug:1200}[role]||1600;return estimateTokens(baseText)+overhead;});}
function stateElapsed(id,nowMs){var st=stOf(id);if(st==='todo'||st==='done')return '';var ts=PG_TIME[id]||null,rt=runtimeTask(id);if(!ts&&rt.updatedAt){var p=Date.parse(rt.updatedAt);if(!isNaN(p))ts=p;}if(!ts)return '';var sec=Math.max(0,Math.floor(((nowMs||Date.now())-ts)/1000));if(sec<60)return '刚刚';if(sec<3600)return Math.floor(sec/60)+'分';if(sec<86400)return Math.floor(sec/3600)+'时';return Math.floor(sec/86400)+'天';}
function naturalIdCompare(a,b){
 var pad=function(s){return String(s||'').replace(/\d+/g,function(m){return ('00000000'+m).slice(-8);});};
 var pa=pad(a),pb=pad(b);return pa<pb?-1:pa>pb?1:0;
}
function clashPaths(a,b){return memo('clashPaths|'+a+'|'+b,function(){
 var A=pathsOf(a),B=pathsOf(b),hits=[],seen={};
 for(var i=0;i<A.length;i++)for(var j=0;j<B.length;j++){
  if(under(A[i],B[j])||under(B[j],A[i])){
   var pick=A[i].length>=B[j].length?A[i]:B[j];
   if(!seen[pick]){seen[pick]=1;hits.push(pick);}
  }
 }
 return hits;
});}
function detectStackCandidate(t){
 if(!t||isLanded(t.id))return null;
 var sSet=stackSetting();if(!sSet)return null;
 var existingSp=stackParent(t.id);
 if(existingSp){
  var rem0=stackReminder(t.id),ch0=stackChain(t.id).slice().reverse().concat([t.id]);
  return {parentTask:existingSp,parentPr:parentPr(t.id),depth:ch0.length,chain:ch0,remind:!!rem0,bound:true};
 }
 var wait=waitingOn(t);if(wait.length!==1)return null;
 var depId=wait[0],depRt=runtimeTask(depId),depPr=depRt.pr||((depRt.binding||{}).pr)||null,ghSt=depRt.githubState;
 if(!(Number.isInteger(depPr)&&depPr>0&&(ghSt==='PR_OPEN'||ghSt==='OPEN'||ghSt==='waiting_merge')))return null;
 var chain=[depId,t.id],cur=depId,seen={};seen[t.id]=1;seen[depId]=1;
 while(cur){
  var pt=taskById(cur),w2=pt?waitingOn(pt):[],p2=stackParent(cur)||(w2.length===1?w2[0]:null);
  if(!p2||seen[p2])break;
  var r2=runtimeTask(p2),pr2=r2.pr||((r2.binding||{}).pr);
  if(!(Number.isInteger(pr2)&&pr2>0))break;
  seen[p2]=1;chain.unshift(p2);cur=p2;
 }
 var depth=chain.length,remind=depth>=sSet.remindDepth&&sSet.waive.indexOf(t.id)<0;
 return {parentTask:depId,parentPr:depPr,depth:depth,chain:chain,remind:remind,bound:false};
}
function latestRunsFromBridge(overrideMap){
 if(overrideMap&&typeof overrideMap==='object')return overrideMap;
 if(typeof BRIDGE==='undefined'||!BRIDGE||!Array.isArray(BRIDGE.runs))return {};
 var out={},best={};
 BRIDGE.runs.forEach(function(r){
  if(!r||!r.taskId)return;
  var isAct=(['preparing','running','verifying'].indexOf(r.phase)>=0||r.finishedAt==null)?1:0;
  var fin=r.finishedAt==null?Infinity:(Number(r.finishedAt)||0);
  var sKey=[Number(r.startedAt)||0,isAct,fin,String(r.runId||'')];
  var prev=best[r.taskId];
  var win=!prev;
  if(prev){
   for(var ki=0;ki<sKey.length;ki++){
    if(sKey[ki]!==prev[ki]){win=sKey[ki]>prev[ki];break;}
   }
  }
  if(win){
   best[r.taskId]=sKey;
   out[r.taskId]={runId:r.runId,phase:r.phase,role:r.role,summaryLine:r.summaryLine||'',reviewVerdict:r.oracle&&r.oracle.reviewVerdict};
  }
 });
 return out;
}
function taskBatchIndex(t,BL){
 if(!t)return 0;
 if(BL&&BL.lv&&BL.lv[t.id]!=null)return BL.lv[t.id];
 return Math.max(0,(Number(t.sourceBatch)||1)-1);
}
function schedStaticGraph(){return memo('schedStaticGraph',function(){
 var ts=DT.tasks||[],by={},ids=ts.map(function(t){return t.id;}),BL=batchLayers(),cpIdx={},lv={},cycleIds={},missingDep={};
 ts.forEach(function(t){
  by[t.id]=t;
  if(t.repair){var sb=Number(t.sourceBatch);cpIdx[t.id]=Number.isFinite(sb)&&sb>0?sb-0.5:-0.5;}
  else cpIdx[t.id]=BL.lv[t.id]!=null?BL.lv[t.id]:0;
 });
 function visit(id,stack){
  if(lv[id]!=null)return lv[id];
  if(stack.indexOf(id)>=0){cycleIds[id]=true;return 0;}
  var t=by[id],mx=0;
  (t?effDeps(t):[]).forEach(function(d){
   if(!by[d]){missingDep[id]=d;return;}
   var v=visit(d,stack.concat([id]))+1;if(v>mx)mx=v;
  });
  lv[id]=mx;return mx;
 }
 ids.forEach(function(id){visit(id,[]);});
 var topo=ids.slice().sort(function(a,b){return (lv[a]-lv[b])||naturalIdCompare(a,b);});
 var children={};ids.forEach(function(id){children[id]=[];});
 ts.forEach(function(t){effDeps(t).forEach(function(d){if(by[d])children[d].push(t.id);});});
 var bLevel={};
 for(var i=topo.length-1;i>=0;i--){
  var id=topo[i],est=Number(by[id].est),w=Number.isFinite(est)&&est>0?est:0,bestC=0;
  children[id].forEach(function(c){if((bLevel[c]||0)>bestC)bestC=bLevel[c];});
  bLevel[id]=Math.round((w+bestC)*1000)/1000;
 }
 var clashAdj={};ids.forEach(function(id){clashAdj[id]=[];});
 for(var a=0;a<ids.length;a++){
  for(var b=a+1;b<ids.length;b++){
   if(clashOf(ids[a],ids[b])){clashAdj[ids[a]].push(ids[b]);clashAdj[ids[b]].push(ids[a]);}
  }
 }
 return {by:by,ids:ids,topo:topo,cpIdx:cpIdx,bLevel:bLevel,children:children,clashAdj:clashAdj,cycleIds:cycleIds,missingDep:missingDep};
});}
var HARD_GROUP_META={
 runtime:{label:'运行快照过期或不可用',order:1},
 run_suspended:{label:'执行挂起需人工处理',order:2},
 gate:{label:'批次收口门禁锁定',order:3},
 contract:{label:'任务契约或设计规格缺失',order:4},
 upstream:{label:'受上游硬阻塞牵连',order:5}
};
function hardGroupKind(code){
 if(code==='RUNTIME_STALE'||code==='GITHUB_FACT_UNAVAILABLE'||code==='RUNTIME_BLOCKED'||code==='BINDING_BLOCKED'||code==='HEAD_VERIFICATION_MISSING'||code==='EXECUTION_ROOT_MISSING')return 'runtime';
 if(String(code||'').indexOf('RUN_')===0)return 'run_suspended';
 if(code==='BATCH_OPEN')return 'gate';
 if(code==='UPSTREAM_BLOCKED')return 'upstream';
 return 'contract';
}
function computeSchedule(opts){
 opts=opts||{};
 var n=Number(opts.windowCount);if(!Number.isInteger(n)||n<1||n>6)n=laneCount();
 var mode=opts.mode==='rolling'?'rolling':(opts.mode==='checkpoint_first'?'checkpoint_first':schedMode());
 var latestRuns=latestRunsFromBridge(opts.latestRuns);
 var G=schedStaticGraph(),BL=batchLayers(),critMap=criticalIds(),ts=DT.tasks||[];
 var PREP_CODES={BINDING_BLOCKED:1,HEAD_VERIFICATION_MISSING:1,EXECUTION_ROOT_MISSING:1,TASK_NOTE_MISSING:1,RUNTIME_BLOCKED:1};
 var landedMap={},activeMap={},stkMap={},admMap={},ulMap={},cdMap={},clashDeg={};
 var mergedIds=[],activeTasks=[];
 ts.forEach(function(t){landedMap[t.id]=isLanded(t.id);});
 ts.forEach(function(t){
  var id=t.id,landed=!!landedMap[id],st=stOf(id),lr=latestRuns[id]||null;
  var runningBridge=!landed&&lr&&['preparing','running','verifying'].indexOf(lr.phase)>=0;
  if(landed){mergedIds.push(id);ulMap[id]={count:0,totalCount:0,direct:[],transitive:[]};cdMap[id]={file:[],dir:[]};clashDeg[id]=0;return;}
  ulMap[id]=unlockStats(id,landedMap);
  cdMap[id]=conflictDetails(id,landedMap);
  clashDeg[id]=G.clashAdj[id].filter(function(o){return !landedMap[o];}).length;
  stkMap[id]=detectStackCandidate(t);
  admMap[id]=admission(id);
  if(['doing','review','waiting_merge'].indexOf(st)>=0||runningBridge){
   var rt0=runtimeTask(id),pr0=rt0.pr||((rt0.binding||{}).pr)||null,est0=Number(t.est)||1;
   var remEst=st==='waiting_merge'?0.25:(st==='review'?Math.max(0.25,Math.round(est0*0.3*10)/10):Math.max(0.5,Math.round(est0*0.5*10)/10));
   activeMap[id]={status:runningBridge&&st==='todo'?'doing':st,pr:pr0,remEst:remEst};
   activeTasks.push(t);
  }
 });
 var activeBatch=null;
 ts.forEach(function(t){
  if(landedMap[t.id])return;
  var bi=taskBatchIndex(t,BL);
  if(activeBatch===null||bi<activeBatch)activeBatch=bi;
 });
 function cmpPriority(a,b,cpFirst){
  if(cpFirst&&G.cpIdx[a]!==G.cpIdx[b])return G.cpIdx[a]-G.cpIdx[b];
  if(G.bLevel[b]!==G.bLevel[a])return G.bLevel[b]-G.bLevel[a];
  if((clashDeg[b]||0)!==(clashDeg[a]||0))return (clashDeg[b]||0)-(clashDeg[a]||0);
  var utA=(ulMap[a]&&ulMap[a].totalCount)||0,utB=(ulMap[b]&&ulMap[b].totalCount)||0;
  if(utB!==utA)return utB-utA;
  var udA=(ulMap[a]&&ulMap[a].count)||0,udB=(ulMap[b]&&ulMap[b].count)||0;
  if(udB!==udA)return udB-udA;
  return naturalIdCompare(a,b);
 }
 var directHard={},dispatchHardMap={},unprepMap={},mergeReadyMap={};
 ts.forEach(function(t){
  var id=t.id;if(landedMap[id])return;
  var rt=runtimeTask(id),b=rt.binding||{},lr=latestRuns[id]||null;
  var unprep=!b.worktree&&rt.githubState!=='unknown';
  unprepMap[id]=unprep;
  var revPass=rt.reviewVerdict==='pass'||(rt.codeReview&&rt.codeReview.current&&rt.codeReview.verdict==='pass');
  var mr=!!(revPass||(lr&&lr.role==='review'&&lr.reviewVerdict==='pass'));
  mergeReadyMap[id]=mr;
  var adm=admMap[id]||{allowed:false,reasons:[]},stk=stkMap[id];
  var extra=[];
  if(G.cycleIds[id])extra.push({code:'DEPENDENCY_CYCLE',missing:id});
  if(G.missingDep[id])extra.push({code:'DEPENDENCY_MISSING',missing:G.missingDep[id]});
  var est=Number(t.est);if(!Number.isFinite(est)||est<=0)extra.push({code:'ESTIMATE_MISSING',missing:'est'});
  if(lr&&['needs_attention','failed','timed_out','stalled','interrupted'].indexOf(lr.phase)>=0){
   extra.push({code:'RUN_'+String(lr.phase).toUpperCase(),missing:lr.summaryLine||lr.phase});
  }
  var allR=(adm.reasons||[]).concat(extra);
  var dHard=allR.filter(function(r){
   if(unprep&&PREP_CODES[r.code])return false;
   if(stk&&r.code==='DEPENDENCY_UNLANDED')return false;
   if(stk&&r.code==='PATH_BUSY'&&r.missing&&stk.chain.indexOf(r.missing.task)>=0)return false;
   return true;
  });
  dispatchHardMap[id]=dHard;
  if(activeMap[id])return;
  var sHard=allR.filter(function(r){
   if(unprep&&PREP_CODES[r.code])return false;
   if(r.code==='DEPENDENCY_UNLANDED'||r.code==='PATH_BUSY'||r.code==='TASK_IN_PROGRESS')return false;
   return true;
  });
  if(sHard.length)directHard[id]=sHard;
 });
 var upstreamBlocked={};
 G.topo.forEach(function(id){
  if(landedMap[id]||activeMap[id]||directHard[id])return;
  var t=G.by[id],roots=[],seen={};
  (t?effDeps(t):[]).forEach(function(d){
   if(!G.by[d])return;
   if(directHard[d]){if(!seen[d]){seen[d]=1;roots.push(d);}}
   else if(upstreamBlocked[d]){upstreamBlocked[d].forEach(function(r){if(!seen[r]){seen[r]=1;roots.push(r);}});}
  });
  if(roots.length)upstreamBlocked[id]=roots;
 });
 var rawLanes=Array.from({length:n},function(){return [];}),placed=[],placedMap={},finish={};
 mergedIds.forEach(function(id){finish[id]=0;});
 var activeIds=Object.keys(activeMap).sort(function(a,b){return cmpPriority(a,b,true);});
 activeIds.forEach(function(id,idx){
  var info=activeMap[id],ln=idx%n,curEnd=rawLanes[ln].length?rawLanes[ln][rawLanes[ln].length-1].end:0;
  var e=Math.round((curEnd+info.remEst)*1000)/1000;
  var rec={
   id:id,task:G.by[id],lane:ln,start:curEnd,end:e,wait:'active',waitKind:'active',waitTarget:null,
   clashFiles:[],st:info.status,batchIndex:G.cpIdx[id],critical:!!critMap[id],stackParent:null,stackPr:info.pr
  };
  rawLanes[ln].push(rec);placed.push(rec);placedMap[id]=rec;finish[id]=e;
 });
 var rem=G.ids.filter(function(id){return !landedMap[id]&&!activeMap[id]&&!directHard[id]&&!upstreamBlocked[id];});
 var cpFirst=(mode==='checkpoint_first');
 while(rem.length){
  var ready=rem.filter(function(id){
   return effDeps(G.by[id]).every(function(d){return !G.by[d]||finish[d]!=null;});
  });
  if(!ready.length)break;
  ready.sort(function(a,b){return cmpPriority(a,b,cpFirst);});
  var tid=ready[0],tObj=G.by[tid],estVal=Number(tObj.est);
  var deps=effDeps(tObj).filter(function(d){return !!G.by[d];});
  var unlandedDeps=deps.filter(function(d){return !landedMap[d];});
  var stk=stkMap[tid],liveStack=(stk&&!stk.remind)?stk:null;
  var depReady=0,depFrom=null;
  if(liveStack){depReady=0;depFrom=liveStack.parentTask;}
  else{
   deps.forEach(function(d){if(finish[d]>depReady){depReady=finish[d];depFrom=d;}});
  }
  var preferLane=null;
  if(!liveStack&&unlandedDeps.length===1&&placedMap[unlandedDeps[0]]){
   preferLane=placedMap[unlandedDeps[0]].lane;
  }
  var best=null;
  for(var l=0;l<n;l++){
   var forb=[];
   rawLanes[l].forEach(function(r){forb.push({s:r.start,e:r.end,why:'lane',who:r.id});});
   placed.forEach(function(p){
    if(liveStack&&liveStack.chain.indexOf(p.id)>=0)return;
    if(clashOf(tid,p.id))forb.push({s:p.start,e:p.end,why:'clash',who:p.id});
   });
   forb.sort(function(a,b){return (a.s-b.s)||(a.e-b.e);});
   var s=depReady,wk=liveStack?'stack':(depReady>0?'dep':'ready'),wt=depFrom;
   for(var fi=0;fi<forb.length;fi++){
    var fb=forb[fi];
    if(fb.e<=s)continue;
    if(s+estVal<=fb.s)break;
    if(fb.e>s){
     s=fb.e;
     if(fb.why==='clash'){wk='clash';wt=fb.who;}
     else if(wk==='ready'){wk='lane';wt=fb.who;}
    }
   }
   var aff=(preferLane!==null&&l===preferLane)?0:1;
   if(!best||s<best.start||(s===best.start&&(aff<best.aff||(aff===best.aff&&(rawLanes[l].length<best.cnt||(rawLanes[l].length===best.cnt&&l<best.lane)))))){
    best={lane:l,start:s,aff:aff,cnt:rawLanes[l].length,wk:wk,wt:wt};
   }
  }
  var sRound=Math.round(best.start*1000)/1000,eRound=Math.round((best.start+estVal)*1000)/1000;
  var cFiles=(best.wk==='clash'&&best.wt)?clashPaths(tid,best.wt):[];
  var legacyWait=best.wk==='clash'?('clash:'+best.wt):(best.wk==='dep'?'dep':'');
  var pRec={
   id:tid,task:tObj,lane:best.lane,start:sRound,end:eRound,wait:legacyWait,depFrom:depFrom,
   waitKind:best.wk,waitTarget:best.wt,clashFiles:cFiles,st:'todo',
   batchIndex:G.cpIdx[tid],critical:!!critMap[tid],
   stackParent:liveStack?liveStack.parentTask:null,stackPr:liveStack?liveStack.parentPr:null
  };
  rawLanes[best.lane].push(pRec);
  rawLanes[best.lane].sort(function(a,b){return a.start-b.start;});
  placed.push(pRec);placedMap[tid]=pRec;finish[tid]=eRound;
  rem=rem.filter(function(x){return x!==tid;});
 }
 rem.forEach(function(id){
  if(!directHard[id]&&!upstreamBlocked[id])directHard[id]=[{code:'DEPENDENCY_CYCLE',missing:waitingOn(G.by[id])}];
 });
 var blocked=[],groupBuckets={};
 function addBlockedGroup(kind,code,id,detail){
  var key=kind+'|'+code;
  if(!groupBuckets[key])groupBuckets[key]={kind:kind,code:code,label:(HARD_GROUP_META[kind]||HARD_GROUP_META.contract).label,order:(HARD_GROUP_META[kind]||HARD_GROUP_META.contract).order,count:0,tasks:[]};
  groupBuckets[key].count++;
  groupBuckets[key].tasks.push({id:id,title:(G.by[id]&&G.by[id].title)||'',detail:detail,downstreamCount:(ulMap[id]&&ulMap[id].totalCount)||0});
 }
 G.topo.forEach(function(id){
  if(directHard[id]){
   var codes=Array.from(new Set(directHard[id].map(function(r){return r.code;})));
   var reasonStr=codes.join('；');
   blocked.push(Object.assign({},G.by[id],{start:null,kind:'direct',codes:codes,reason:reasonStr}));
   var mainCode=codes[0]||'CONTRACT_BLOCKED';
   addBlockedGroup(hardGroupKind(mainCode),mainCode,id,reasonStr);
  }else if(upstreamBlocked[id]){
   var roots=upstreamBlocked[id];
   var uReason='等待受阻前置：'+roots.join('、');
   blocked.push(Object.assign({},G.by[id],{start:null,kind:'upstream',codes:['UPSTREAM_BLOCKED'],rootBlockers:roots,reason:uReason}));
   addBlockedGroup('upstream','UPSTREAM_BLOCKED',id,uReason);
  }
 });
 var blockedGroups=Object.keys(groupBuckets).map(function(k){return groupBuckets[k];}).sort(function(a,b){return (a.order-b.order)||a.code.localeCompare(b.code);});
 var mergeBlockers=[];
 ts.forEach(function(t){
  var id=t.id;if(landedMap[id]||!mergeReadyMap[id])return;
  var unb=[],fSet={};
  ts.forEach(function(other){
   if(other.id===id||landedMap[other.id]||activeMap[other.id])return;
   var byDep=(other.deps||[]).indexOf(id)>=0;
   var cFiles=clashPaths(id,other.id);
   if(byDep||cFiles.length){
    unb.push(other.id);
    cFiles.forEach(function(f){fSet[f]=1;});
   }
  });
  mergeBlockers.push({id:id,batchIndex:taskBatchIndex(t,BL),unblockCount:unb.length,unblockTasks:unb,clashFiles:Object.keys(fSet)});
 });
 mergeBlockers.sort(function(a,b){return (b.unblockCount-a.unblockCount)||cmpPriority(a.id,b.id,true);});
 var taskWave={},taskWaveDefer={},checkpoints=[];
 Object.keys(BL.by).map(Number).sort(function(a,b){return a-b;}).forEach(function(k){
  var g=BL.by[k]||[],landedInCp=[],openInCp=[],openSet={};
  g.forEach(function(t){if(landedMap[t.id])landedInCp.push(t.id);else{openInCp.push(t.id);openSet[t.id]=1;}});
  landedInCp.sort(naturalIdCompare);
  var wRem=openInCp.slice(),wDone={},waves=[];
  while(wRem.length){
   var wReady=wRem.filter(function(m){
    return ((G.by[m].deps)||[]).every(function(d){return !openSet[d]||wDone[d];});
   });
   if(!wReady.length)wReady=wRem.slice();
   wReady.sort(function(a,b){return cmpPriority(a,b,false);});
   var wItems=[];
   wReady.forEach(function(m){
    var stkM=stkMap[m],liveStk=(stkM&&!stkM.remind)?stkM:null;
    var clasher=null;
    for(var i=0;i<wItems.length;i++){
     var o=wItems[i];
     if(liveStk&&liveStk.chain.indexOf(o)>=0)continue;
     var stkO=stkMap[o],liveStkO=(stkO&&!stkO.remind)?stkO:null;
     if(liveStkO&&liveStkO.chain.indexOf(m)>=0)continue;
     if(clashOf(m,o)){clasher=o;break;}
    }
    if(!clasher)wItems.push(m);
   });
   var wNum=waves.length+1;
   wItems.sort(function(a,b){
    var pa=placedMap[a],pb=placedMap[b];
    if(pa&&pb){
     if(pa.start!==pb.start)return pa.start-pb.start;
     if(pa.lane!==pb.lane)return pa.lane-pb.lane;
    }else if(pa&&!pb)return -1;
    else if(!pa&&pb)return 1;
    return cmpPriority(a,b,false);
   });
   wItems.forEach(function(m){
    taskWave[m]=wNum;
    if(wNum>1){
     var hit=null;
     for(var wi=0;wi<waves.length&&!hit;wi++){
      var prevIds=waves[wi].taskIds;
      for(var pi=0;pi<prevIds.length;pi++){
       if(clashOf(m,prevIds[pi])){hit=prevIds[pi];break;}
      }
     }
     if(hit)taskWaveDefer[m]={clashWith:hit,files:clashPaths(m,hit)};
     else{
      var inBatchDep=((G.by[m].deps)||[]).find(function(d){return !!openSet[d];});
      if(inBatchDep)taskWaveDefer[m]={depOn:inBatchDep,files:[]};
     }
    }
    wDone[m]=1;
   });
   waves.push({wave:wNum,taskIds:wItems});
   wRem=wRem.filter(function(m){return wItems.indexOf(m)<0;});
  }
  var cpMerges=mergeBlockers.filter(function(mb){return mb.batchIndex===k;});
  var orderedIds=[];waves.forEach(function(w){orderedIds=orderedIds.concat(w.taskIds);});orderedIds=orderedIds.concat(landedInCp);
  checkpoints.push({
   batchIndex:k,id:checkpointId(k),totalTasks:g.length,landedCount:landedInCp.length,
   waveCount:waves.length,waves:waves,landedIds:landedInCp,orderedTaskIds:orderedIds,mergeToUnblock:cpMerges
  });
 });
 var spanDays=0,serialDays=0,evts=[];
 placed.forEach(function(r){
  if(r.end>spanDays)spanDays=r.end;
  serialDays+=r.end-r.start;
  if(r.end>r.start){evts.push([r.start,1]);evts.push([r.end,-1]);}
 });
 spanDays=Math.round(spanDays*1000)/1000;
 serialDays=Math.round(serialDays*1000)/1000;
 evts.sort(function(a,b){return (a[0]-b[0])||(a[1]-b[1]);});
 var curC=0,peakC=0;
 evts.forEach(function(e){curC+=e[1];if(curC>peakC)peakC=curC;});
 var avgC=spanDays>0?Math.round((serialDays/spanDays)*100)/100:0;
 var lanesOut=rawLanes.map(function(rs,idx){
  var lSpan=rs.length?rs[rs.length-1].end:0;
  return {
   lane:idx+1,spanDays:lSpan,
   items:rs.map(function(r,oi){
    return {
     id:r.id,batchIndex:r.batchIndex,wave:taskWave[r.id]||1,lane:idx+1,orderInLane:oi+1,
     start:r.start,end:r.end,st:r.st,critical:r.critical,waitKind:r.waitKind,waitTarget:r.waitTarget,
     clashFiles:r.clashFiles,stackParent:r.stackParent,stackPr:r.stackPr
    };
   })
  };
 });
 var tasksById={},globalOrd={};
 placed.slice().sort(function(a,b){return (a.start-b.start)||(a.lane-b.lane)||cmpPriority(a.id,b.id,cpFirst);}).forEach(function(r,idx){globalOrd[r.id]=idx+1;});
 ts.forEach(function(t){
  var id=t.id,landed=!!landedMap[id],st=stOf(id),rt=runtimeTask(id),stk=stkMap[id],pl=placedMap[id];
  var adm=landed?{allowed:false,reasons:[]}:(admMap[id]||admission(id));
  var dHard=landed?[{code:'ALREADY_LANDED'}]:(dispatchHardMap[id]||[]);
  var bridgeAllowed=!landed&&!activeMap[id]&&st==='todo'&&dHard.length===0;
  tasksById[id]={
   id:id,title:t.title,status:st,repair:!!t.repair,
   batchIndex:taskBatchIndex(t,BL),
   wave:landed?0:(taskWave[id]||1),
   lane:pl?(pl.lane+1):null,
   globalOrder:globalOrd[id]||null,
   start:pl?pl.start:null,
   end:pl?pl.end:null,
   waitKind:pl?pl.waitKind:(landed?'landed':(directHard[id]?'hard_blocked':(upstreamBlocked[id]?'upstream_blocked':'waiting'))),
   waitTarget:pl?pl.waitTarget:null,
   clashFiles:pl?pl.clashFiles:[],
   waveDeferral:taskWaveDefer[id]||null,
   critical:!!critMap[id],
   bLevel:G.bLevel[id]||0,
   unlockDirect:(ulMap[id]&&ulMap[id].count)||0,
   unlockTotal:(ulMap[id]&&ulMap[id].totalCount)||0,
   clashes:(cdMap[id]&&cdMap[id].file||[]).map(function(x){return x.taskId;}),
   allowed:!!adm.allowed,
   bridgeAllowed:bridgeAllowed,
   prepNeeded:!!unprepMap[id],
   hardReasons:dHard.map(function(r){return r.code;}),
   schedState:landed?'landed':(activeMap[id]?'active':(directHard[id]?'hard_blocked':(upstreamBlocked[id]?'upstream_blocked':'planned'))),
   stackParentTask:stk?stk.parentTask:null,
   stackParentPr:stk?stk.parentPr:null,
   stackDepth:stk?stk.depth:1,
   stackChain:stk?stk.chain:[id],
   stackRemind:stk?!!stk.remind:false,
   codeReviewVerdict:rt.reviewVerdict||(rt.codeReview&&rt.codeReview.verdict)||null,
   codeReviewRound:rt.reviewRound||(rt.codeReview&&rt.codeReview.round)||0,
   mergeReady:!!mergeReadyMap[id]
  };
 });
 var candidates=ts.map(function(t){return tasksById[t.id];}).filter(function(x){return x&&x.bridgeAllowed&&!x.stackRemind;}).sort(function(a,b){return cmpPriority(a.id,b.id,cpFirst);});
 var readyParallelIds=[];
 candidates.forEach(function(c){
  var hit=readyParallelIds.some(function(oid){
   if(c.stackChain&&c.stackChain.indexOf(oid)>=0)return false;
   var oc=tasksById[oid];
   if(oc&&oc.stackChain&&oc.stackChain.indexOf(c.id)>=0)return false;
   return !!clashOf(c.id,oid);
  });
  if(!hit)readyParallelIds.push(c.id);
 });
 var totalInActive=activeBatch!==null?ts.filter(function(t){return taskBatchIndex(t,BL)===activeBatch;}).length:ts.length;
 return {
  version:1,mode:mode,windowCount:n,activeBatchIndex:activeBatch,totalTasksInBatch:totalInActive,
  metrics:{
   totalTasks:ts.length,landed:mergedIds.length,active:activeTasks.length,placed:placed.length,
   readyNowTotal:candidates.length,readyNowParallel:readyParallelIds.length,
   directHardBlocked:Object.keys(directHard).length,upstreamBlocked:Object.keys(upstreamBlocked).length,
   spanDays:spanDays,serialDays:serialDays,peakConcurrency:peakC,avgConcurrency:avgC
  },
  rawLanes:rawLanes,lanes:lanesOut,placed:placed,blocked:blocked,activeTasks:activeTasks,mergedIds:mergedIds,
  checkpoints:checkpoints,tasksById:tasksById,candidates:candidates,
  readyCandidateIds:candidates.map(function(c){return c.id;}),readyParallelIds:readyParallelIds,
  blockedGroups:blockedGroups,mergeBlockers:mergeBlockers
 };
}
function effectiveParallelWidth(plan){
 if(plan&&plan.schedule&&plan.schedule.metrics){
  var m=plan.schedule.metrics,pk=m.peakConcurrency||0;
  return {width:pk,avg:m.avgConcurrency||0,tight:plan.windowCount>1&&pk>0&&pk<plan.windowCount};
 }
 var activeLanes=(plan&&plan.lanes||[]).filter(function(rs){return rs&&rs.length>0;}).length;
 return {width:activeLanes,avg:activeLanes,tight:plan&&plan.windowCount>1&&activeLanes<plan.windowCount};
}
function flashBtn(btn,ok){if(!btn)return;btn.textContent=ok?'已复制':'复制失败';btn.classList.remove('done','err');btn.classList.add(ok?'done':'err');}
function copyText(text,btn,onSuccess){if(!navigator.clipboard||!navigator.clipboard.writeText){flashBtn(btn,false);if(btn)btn.title='CLIPBOARD_UNAVAILABLE';return;}navigator.clipboard.writeText(text).then(function(){flashBtn(btn,true);if(onSuccess)onSuccess();},function(){flashBtn(btn,false);});}
