const fs=require('fs'), vm=require('vm'), assert=require('assert');
const ts=require('../client/node_modules/typescript');
const file=require('path').resolve(__dirname,'../client/src/services/player/PlayerController.ts');
const source=fs.readFileSync(file,'utf8'), tree=ts.createSourceFile(file,source,ts.ScriptTarget.Latest,true);
const callbacks={};
function visit(n){if(ts.isCallExpression(n)&&ts.isPropertyAccessExpression(n.expression)&&n.expression.name.text==='on'&&ts.isStringLiteral(n.arguments[0])){const name=n.arguments[0].text;if(['quality_start','PlayerRestartRequired'].includes(name))callbacks[name]=n.arguments[1].getText(tree);}ts.forEachChild(n,visit);}visit(tree);
function js(s){return ts.transpileModule(s,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.None}}).outputText;}
function setup({ua='iPhone',mobile=true,mac=true,mode='Live',holdRestart=false}={}){
 const tasks=[],events=[],inits=[],notices=[],waits=[],pending=[];let oldInit=0;
 const qualities=[{name:'1080p'},{name:'1080p60fps'},{name:'720p'}];
 function player(index=0){return {qualityIndex:index,options:{video:{quality:qualities}},video:{playbackRate:1,currentTime:0},notice(...a){notices.push(a)}};}
 const c={player:player(),playback_mode:mode,destroying:false,destroyed:false,playback_generation:0,
 async destroy(){this.playback_generation++;if(this.destroying||this.destroyed)return;this.destroying=true;await Promise.resolve();this.player=null;this.destroying=false;this.destroyed=true;},
 async init(o){inits.push(o);this.player=player(qualities.findIndex(q=>q.name===o.default_quality));this.destroyed=false;}};
 const context=vm.createContext({navigator:{userAgent:ua},Utils:{isMacOS:()=>mac,isMobileDevice:()=>mobile,sleep:async(seconds)=>{if(holdRestart&&seconds===0.5)await new Promise(resolve=>waits.push(resolve));}},mpegts:{isSupported:()=>true},assert,console:{warn(){}},queueMicrotask:f=>tasks.push(f),on_init_or_quality_change:()=>oldInit++,player_store:{event_emitter:{emit(name,event){events.push(event);pending.push(restart(event));}}}});
 const restart=vm.runInContext(js(`(function(){let is_player_restarting=false;return ${callbacks.PlayerRestartRequired};})`),context).call(c);
 const quality=vm.runInContext(js(`(function(){return ${callbacks.quality_start};})`),context).call(c);
 async function flush(){while(tasks.length)tasks.shift()();await Promise.all(pending);}
 return {c,quality,flush,events,inits,notices,waits,oldInit:()=>oldInit};
}
(async()=>{
 const cases=[];
 for(const ua of ['iPhone','iPad','Macintosh']){
  const s=setup({ua});s.quality();s.c.player.qualityIndex=1;assert.equal(s.events.length,0);await s.flush();
  assert.equal(s.events.length,1);assert.equal(s.inits[0].default_quality,'1080p60fps');assert.equal(s.events[0].should_resume_quality,true);assert.equal(s.events[0].is_error_message,false);assert.equal(s.notices[0][3],undefined);cases.push(ua+': deferred restart retains selected quality');
 }
 for(const opts of [{ua:'Macintosh',mobile:false},{ua:'Android',mac:false},{ua:'Windows',mac:false,mobile:false},{mode:'Video'}]){
  const s=setup(opts);s.quality();await s.flush();assert.equal(s.events.length,0);assert.equal(s.oldInit(),1);cases.push(JSON.stringify(opts)+': original path');
 }
 for(const state of ['destroying','destroyed','replaced','closed']){
  const s=setup();s.quality();if(state==='replaced')s.c.player={};else if(state==='closed')s.c.player=null;else s.c[state]=true;await s.flush();assert.equal(s.events.length,0);cases.push(state+': stale task cancelled');
 }
 {const s=setup();s.quality();s.quality();s.c.player.qualityIndex=2;await s.flush();assert.equal(s.inits.length,1);assert.equal(s.inits[0].default_quality,'720p');cases.push('rapid changes: one restart, latest quality');}
 for(const timing of ['during-destroy','during-delay']){
  const s=setup({holdRestart:true});s.quality();const done=s.flush();
  if(timing==='during-destroy')await s.c.destroy();
  for(let i=0;i<10&&s.waits.length===0;i++)await Promise.resolve();
  assert.equal(s.waits.length,1);
  if(timing==='during-delay')await s.c.destroy();
  s.waits[0]();await done;assert.equal(s.inits.length,0);cases.push(timing+': pending restart cancelled on close');
 }
console.log(JSON.stringify({passed:cases.length,cases}));
})().catch(e=>{console.error(e);process.exit(1)});
