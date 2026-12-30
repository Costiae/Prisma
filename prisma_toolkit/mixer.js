// Named channels are independent of the source of the recordings.
const mediaURLs = new Map(), localTakes=new Map();
let preview=null, suspended=null;
function stopPreview(){
 if(preview){preview.pause();preview=null}
 if(suspended&&suspended===bgm&&enabled&&!document.hidden)bgm.play().catch(()=>{});
 suspended=null;
}
function audition(l,file,b){
 const again=preview?.button===b;
 if(preview)preview.button.textContent='试听';
 if(again){stopPreview();return}
 if(preview)preview.pause();
 if(bgm&&!bgm.paused){suspended=bgm;bgm.pause()}
 if(voice){stopSpeech();adjust()}
 const a=preview=new Audio(src(file,l));a.volume=gain.music;
 a.button=b;b.textContent='停止';
 const end=()=>{if(preview===a){b.textContent='试听';stopPreview()}};
 a.onended=end;
 a.play().catch(()=>{if(preview===a){end();notice('无法试听此曲')}});
}
function take(l){return localTakes.get(l.id)?.url||(l.voice?src(l.voice,l):null)}
let tour=null;
function voicedPages(){
 return lines.flatMap((l,i)=>l.voice||localTakes.has(l.id)?[i]:[]);
}
function refreshTour(){
 const count=voicedPages().length;
 $('voiceTour').hidden=!count;
 $('voiceTour').textContent='配音连听 · '+count+' 句';
 $('replay').hidden=!take(row());
}
function replayLine(){
 if(!take(row()))return;
 if(!enabled||!gain.voice){notice('请先开启声音和配音音量');return}
 stopPreview();speech();schedule();
}
function stepPage(dir){
 if(!tour){go(index+dir);return}
 const j=tour.indexOf(index)+dir;
 if(j<0){replayLine();return}
 if(j>=tour.length){showHome();return}
 go(tour[j]);
}
function importTakes(body){
 const input=el('input',body);input.type='file';input.accept='audio/*';input.multiple=true;input.hidden=true;
 button('导入本地配音',()=>input.click());
 el('small',body,'按台词编号命名，例如 '+(lines.find(l=>l.speaker)?.id||'line')+'.ogg。可多选，只在本次打开期间使用，刷新即清除。');
 input.onchange=()=>{
  let count=0;
  for(const f of input.files){
   const id=f.name.replace(/\.[^.]+$/,'');
   const line=lines[locationOf(id)];
   if(!line?.speaker||meta(line).thought||line.direction==='thought'||!/\.(ogg|opus|mp3|wav|flac|m4a)$/i.test(f.name))continue;
   if(localTakes.has(id))URL.revokeObjectURL(localTakes.get(id).url);
   localTakes.set(id,{url:URL.createObjectURL(f),name:f.name});count++;
  }
  refreshTour();panel('mix');
  const status=el('p', $('body'),'已匹配 '+count+' 条，跳过 '+(input.files.length-count)+' 条');
  $('body').prepend(status);
 };
 if(localTakes.size)button('移除本次导入的 '+localTakes.size+' 条配音',()=>{
  stopSpeech();adjust();
  for(const item of localTakes.values())URL.revokeObjectURL(item.url);
  localTakes.clear();tour=null;$('context').hidden=true;refreshTour();panel('mix');
 });
}
function src(name,l=row()){
 const key=l.files[name];
 if(media[key]?.startsWith('work/'))return media[key];
 if(!mediaURLs.has(key)){
  const [prefix,payload]=media[key].split(',');
  const bytes=Uint8Array.from(atob(payload),c=>c.charCodeAt(0));
  mediaURLs.set(key,URL.createObjectURL(new Blob([bytes],{type:prefix.slice(5,-7)})));
 }
 return mediaURLs.get(key);
}
let bgm=null, voice=null, enabled=false;
const effects=new Set(), fading=new Set();
const gain={music:.46,voice:.95,sound:.64,duck:.36};
try{
 const old=JSON.parse(localStorage.getItem(storeKey+'.mix'));
 for(const k in gain)if(typeof old?.[k]==='number'&&old[k]>=0&&old[k]<=1)gain[k]=old[k];
}catch{}
function ramp(a,to,ms,finish){
 if(!a)return;
 cancelAnimationFrame(a.animation);
 if(ms===0){a.volume=to;finish?.();return}
 const from=a.volume, start=performance.now();
 function step(t){
  const pct=Math.min(1,Math.max(0,(t-start)/ms));
  a.volume=Math.min(1,Math.max(0,from+(to-from)*pct));
  if(pct<1)a.animation=requestAnimationFrame(step);
  else finish?.();
 }
 a.animation=requestAnimationFrame(step);
}
function adjust(ms=180){
 if(voice)voice.volume=gain.voice;
 for(const a of effects)a.volume=gain.sound;
 ramp(bgm,gain.music*(voice&&gain.voice?gain.duck:1),ms);
}
function stopSpeech(){
 if(voice){voice.pause();voice=null}
}
function speech(update=true){
 stopSpeech();
 if(!enabled||!take(row())){if(update)adjust();return}
 const a=voice=new Audio(take(row()));
 const done=()=>{
  if(voice!==a)return;
  voice=null;adjust(420);
  if(tour&&auto&&!$('panel').open&&!$('ui').hidden){
   clearTimeout(tick);tick=setTimeout(advanceWhenQuiet,460)
  }
 };
 a.onended=done;
 if(update)adjust(105);else a.volume=gain.voice;
 a.play().catch(()=>{if(voice===a){notice('语音无法播放');done()}});
}
function listen(){
 for(const a of effects)a.pause();
 effects.clear();stopSpeech();
 const l=row(), key=typeof l.music==='string'?l.music:l.music?.file;
 const next=enabled&&key?src(key):null, loop=l.music?.loop??true;
 const ms=meta(l).fadeMs??550;
 const change=(bgm?.src??null)!==next||(bgm&&bgm.loop!==loop);
 if(change){
  const old=bgm;bgm=null;
  if(old){
   fading.add(old);
   const end=()=>{old.pause();fading.delete(old)};
   if(enabled&&ms)ramp(old,0,ms,end);else end();
  }
  if(next){
   const a=bgm=new Audio(next);a.loop=loop;a.volume=0;
   a.play().catch(()=>{if(bgm===a){bgm=null;notice('音乐无法播放')}});
  }
 }
 if(!enabled){
  for(const a of fading){cancelAnimationFrame(a.animation);a.pause()}
  fading.clear();
 }else for(const name of l.sounds){
  const a=new Audio(src(name));effects.add(a);a.volume=gain.sound;
  a.onended=()=>effects.delete(a);
  a.play().catch(()=>{effects.delete(a);notice('音效无法播放')});
 }
 speech(false);adjust(change?ms:150);
 $('track').textContent=key?'♫　'+(player.music?.[key]||key.split('/').pop()):'音乐与配音';
 $('track').title='音乐与配音';
 $('track').setAttribute('aria-label','音乐与配音');
 reportSound();
}
function advanceWhenQuiet(){
 if(!auto||$('panel').open||$('ui').hidden)return;
 if(voice&&!voice.ended&&gain.voice>0){tick=setTimeout(advanceWhenQuiet,200);return}
 const words=$('words');
 if(words.scrollTop+words.clientHeight<words.scrollHeight-1){
  words.scrollTop+=Math.max(1,words.clientHeight-30);schedule();return
 }
 stepPage(1);
}
function mixer(body){
 const l=row(),file=l.music?.file||l.music;
 const home=!$('home').hidden;
 el('h2',body,'音乐与配音');
 const bar=el('div',body);bar.className='shortcuts';
 const jump=(label,section)=>{
  el('button',bar,label).onclick=()=>{$('panel').scrollTop=section.offsetTop-76};
 };
 button(enabled?'关闭声音':'开启声音',()=>{enabled=!enabled;if(home)reportSound();else listen();panel('mix')});
 for(const [channel,label] of Object.entries({music:'音乐',voice:'配音',sound:'音效',duck:'配音时保留的音乐比例'})){
  const box=el('label',body,label), slider=el('input',box), value=el('output',box);
  slider.type='range';slider.min=0;slider.max=100;slider.value=Math.round(gain[channel]*100);
  value.textContent=slider.value+'%';
  slider.oninput=()=>{
   gain[channel]=Number(slider.value)/100;value.textContent=slider.value+'%';adjust(50);
   if(preview)preview.volume=gain.music;
   try{localStorage.setItem(storeKey+'.mix',JSON.stringify(gain))}catch{}
  };
 }
 if(!home){
  el('h2',body,'当前页　'+l.id);
  el('p',body,'音乐　'+(player.music?.[file]||file||'静音'));
  el('small',body,'音效　'+(l.sounds.join('、')||'无'));
  if(take(l))button('重播配音　'+(localTakes.get(l.id)?.name||l.voice),()=>{
   stopPreview();if(!enabled){enabled=true;listen()}else speech()
  });
 }
 const spoken=lines.filter(r=>r.speaker&&!meta(r).thought&&r.direction!=='thought');
 const voices=el('h2',body,'配音　'+spoken.filter(r=>r.voice||localTakes.has(r.id)).length+' / '+spoken.length+' 句');
 importTakes(body);
 button('导出配音台本',()=>download('voice-lines.json',{version:1,project,lines:spoken.map(l=>({
  id:l.id,speaker:l.speaker,text:l.text,alternate:meta(l).alternate,scene:sceneName(l),file:l.id+'.ogg'
 }))}));
 const songs=el('h2',body,'原声试听');
 jump('原声试听',songs);jump('导入配音',voices);
 const tracks=new Map();
 let last;
 lines.forEach((r,i)=>{
  const key=r.music?.file||r.music;
  if(key&&last!==key){
   if(!tracks.has(key))tracks.set(key,[]);
   tracks.get(key).push(i);
  }
  last=key;
 });
 for(const [key,starts] of tracks){
  const box=el('div',body);box.className='song';
  el('strong',box,player.music?.[key]||key);
  const play=el('button',box,'试听');
  play.onclick=()=>audition(lines[starts[0]],key,play);
  const sel=el('select',box);sel.ariaLabel='音乐切入点';
  for(const i of starts)sel.add(new Option(lines[i].id+'　'+sceneName(lines[i]),i));
  el('button',box,'跳转').onclick=()=>go(Number(sel.value));
 }
}
document.onvisibilitychange=()=>{
 if(document.hidden){
  auto=false;schedule();if(preview)preview.button.textContent='试听';stopPreview();bgm?.pause();voice?.pause();
  for(const a of [...effects,...fading])a.pause();
 }else for(const a of [bgm,voice])if(a&&!a.ended)a.play().catch(()=>{if(a===voice)stopSpeech();adjust()});
};
