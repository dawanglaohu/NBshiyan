// Browser and export use the same versioned compiler with no project code execution.
'use strict';
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const input=JSON.parse(fs.readFileSync(0,'utf8')),limits=input.limits||{};
const context={D:input.payload,DT:input.payload.data,PR:input.payload.pres,window:{MAINTENANCE:input.maintenance},localStorage:{getItem:()=>null},esc:String};
vm.createContext(context,{codeGeneration:{strings:false,wasm:false}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'prompt_engine.js'),'utf8'),context,{timeout:limits.loadMs||15000});
vm.runInContext(`result={tasks:{},batches:{}};
(DT.tasks||[]).forEach(function(t){
  var roles={implementation:'impl',review:'review',resume:'resume',bug:'bug'},out={contractHash:HC.contracts[t.id].hash,sections:{},metrics:{},diagnostics:{},modes:{},admission:admission(t.id)};
  Object.keys(roles).forEach(function(key){var x=compileTask(t,roles[key]);out[key]=x.text;out.diagnostics[key]=x.diagnostics;out.modes[key]=x.mode;out.sections[key]=sectionLengths(x.sections);out.metrics[key]=x.status==='ready'?promptMetrics(x):{status:'blocked',characters:null,inputTokens:null,peakContext:null};});
  out.later={review:laterText(t,'review'),fix:laterText(t,'fix')};
  out.enter={taskId:t.id,contractHash:out.contractHash,runtimeVersion:RT.sourceVersion,action:'重新核验当前绑定、前置、收口和契约后执行'};
  result.tasks[t.id]=out;
});
var layers=batchLayers();Object.keys(layers.by).forEach(function(k){var batch=compileBatch(Number(k));result.batches[k]={status:batch.status,diagnostics:batch.diagnostics,batchNo:Number(k)+1,tasks:layers.by[k].map(t=>t.id),wrapup:batch.text,enter:'本批全部MERGED且当前状态核验成功后执行'};});`,context,{timeout:limits.compileMs||45000});
process.stdout.write(JSON.stringify(context.result));
