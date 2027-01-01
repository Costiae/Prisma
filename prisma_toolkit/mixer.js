// Named channels are independent of the source of the recordings.
const mediaURLs = new Map(), localTakes=new Map();
let preview=null, suspended=null, lastBgmKey=null;
function stopPreview(){
 if(preview){
  if(preview.button)preview.button.textContent=preview.resetLabel||'试听';
  preview.pause();preview=null;
 }
 if(suspended&&suspended===bgm&&enabled&&!document.hidden)bgm.play().catch(()=>{});
 suspended=null;
}
function playLogVoice(url,b){
 const again=preview?.button===b;
 stopPreview();
 if(again)return;
 if(bgm&&!bgm.paused){suspended=bgm;bgm.pause()}
 if(voice){stopSpeech();adjust()}
 const a=preview=new Audio(url);a.volume=gain.voice;
 a.button=b;a.resetLabel='▶ 播放配音';b.textContent='■ 停止';
 a.onended=()=>{if(preview===a)stopPreview()};
 a.play().catch(()=>{if(preview===a){stopPreview();notice('无法播放此句配音')}});
}
function audition(l,file,b){
 const again=preview?.button===b;
 stopPreview();
 if(again)return;
 if(bgm&&!bgm.paused){suspended=bgm;bgm.pause()}
 if(voice){stopSpeech();adjust()}
 const a=preview=new Audio(src(file,l));a.volume=gain.music;
 a.button=b;a.resetLabel='试听';b.textContent='停止';
 const end=()=>{if(preview===a)stopPreview()};
 a.onended=end;
 a.play().catch(()=>{if(preview===a){end();notice('无法试听此曲')}});
}
function showBgmBanner(label){
 const elBanner=$('bgmBanner');
 if(!label){elBanner.classList.remove('show');elBanner.hidden=true;return}
 $('bgmBannerTitle').textContent=label;
 elBanner.hidden=false;
 requestAnimationFrame(()=>elBanner.classList.add('show'));
 clearTimeout(bgmTimer);
 bgmTimer=setTimeout(()=>elBanner.classList.remove('show'),3400);
}
function take(l){return localTakes.get(l.id)?.url||(l.voice?src(l.voice,l):null)}
let tour=null;
function voicedPages(){
 return lines.flatMap((l,i)=>l.voice||localTakes.has(l.id)?[i]:[]);
}
function refreshTour(){
 const count=voicedPages().length;
 $('voiceTour').hidden=!count;
 const label=$('voiceTour').querySelector('span');
 if(label)label.textContent='配音连听 · '+count;
 $('replay').hidden=!take(row());
 $('whoBtn').disabled=!take(row());
 syncNameRow();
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
 const actions=el('div',body);actions.className='actionRow';
 const imp=el('button',actions,'导入本地配音');imp.onclick=()=>input.click();
 if(localTakes.size){
  const rem=el('button',actions,'移除已导入 ('+localTakes.size+')');
  rem.onclick=()=>{
   stopSpeech();adjust();
   for(const item of localTakes.values())URL.revokeObjectURL(item.url);
   localTakes.clear();tour=null;$('context').hidden=true;refreshTour();panel('mix');
  };
 }
 el('small',body,'按台词编号命名，例如 '+(lines.find(l=>l.speaker)?.id||'line')+'.ogg。可多选，仅本次会话有效。');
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
  const status=el('p',$('body'),'已匹配 '+count+' 条，跳过 '+(input.files.length-count)+' 条');
  $('body').prepend(status);
 };
 return actions;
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
  if(tour&&auto&&!$('panel').open&&!$('ui').hidden&&!dockOpen){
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
 const trackLabel=key?(player.music?.[key]||key.split('/').pop()):'';
 if($('home').hidden&&key&&key!==lastBgmKey)showBgmBanner(trackLabel);
 if(!key)showBgmBanner('');
 lastBgmKey=key||null;
 reportSound();
}
function advanceWhenQuiet(){
 if(!auto||$('panel').open||$('ui').hidden||dockOpen||skipping)return;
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
 const wrap=el('div',body);wrap.className='sysWrap';
 const grid=el('div',wrap);grid.className='configGrid';
 const left=el('div',grid), right=el('div',grid);

 el('h2',left,'声音与阅读设置');
 const bar=el('div',left);bar.className='actionRow';
 const toggleSound=el('button',bar,enabled?'静音全部声音':'开启全部声音');toggleSound.className='primary';
 toggleSound.onclick=()=>{enabled=!enabled;if(home)reportSound();else listen();panel('mix')};
 for(const [channel,label] of Object.entries({music:'音乐 BGM',voice:'配音 VOICE',sound:'音效 SE',duck:'配音时保留音乐比例'})){
  const box=el('label',left);box.className='sliderRow';
  const head=el('div',box);head.className='sliderHead';
  el('span',head,label);
  const value=el('output',head);
  const slider=el('input',box);
  slider.type='range';slider.min=0;slider.max=100;slider.value=Math.round(gain[channel]*100);
  value.textContent=slider.value+'%';
  slider.oninput=()=>{
   gain[channel]=Number(slider.value)/100;value.textContent=slider.value+'%';adjust(50);
   if(preview)preview.volume=gain.music;
   try{localStorage.setItem(storeKey+'.mix',JSON.stringify(gain))}catch{}
  };
 }
 const spdBox=el('label',left);spdBox.className='sliderRow';
 const spdHead=el('div',spdBox);spdHead.className='sliderHead';
 el('span',spdHead,'自动阅读速度');
 const spdOut=el('output',spdHead,autoSpeed.toFixed(1)+'×');
 const spdIn=el('input',spdBox);
 spdIn.type='range';spdIn.min=5;spdIn.max=20;spdIn.value=Math.round(autoSpeed*10);
 spdIn.oninput=()=>{autoSpeed=Number(spdIn.value)/10;spdOut.textContent=autoSpeed.toFixed(1)+'×';save()};
 if(hasAlternate){
  el('h3',left,'字幕语言 LANGUAGE');
  const langRow=el('div',left);langRow.className='actionRow';
  const zhBtn=el('button',langRow,'中文');if(!alternate)zhBtn.className='primary';
  zhBtn.onclick=()=>{alternate=false;paintText();panel('mix')};
  const altBtn=el('button',langRow,'日本語');if(alternate)altBtn.className='primary';
  altBtn.onclick=()=>{alternate=true;paintText();panel('mix')};
 }

 if(!home){
  el('h3',left,'当前句音频状态 · '+l.id);
  el('p',left,'当前配乐：'+(player.music?.[file]||file||'静音')+'　·　音效：'+(l.sounds.join('、')||'无'));
  if(take(l)){
   const rep=el('button',left,'重播本句配音 · '+(localTakes.get(l.id)?.name||l.voice));rep.className='listBtn';
   rep.onclick=()=>{stopPreview();if(!enabled){enabled=true;listen()}else speech()};
  }
 }
 el('h3',left,'常用快捷键');
 const keys=el('div',left);keys.className='shortcutGrid';
 for(const [label,combo] of [
  ['推进 / 下一句','Space / → / 滚轮下'],['上一句','← / Backspace'],
  ['对话回看','B / PgUp / 滚轮上'],['隐藏对话框','H / 右键'],
  ['自动阅读','A'],['快进阅读','长按 Ctrl / Tab'],
  ['快速存档 / 读档','F5 (Q) / F9'],['存档 / 加载','S (F2) / L (F3)'],
  ['重播配音 / 静音','V / M'],['全屏切换','F11 / Alt+Enter'],
  ['鉴赏 / 设置','G / C'],['拆层与意见','N / Shift+D'],
  ['演出表 / 图像资产','R / I'],['切换镜头','[ / ]']
 ]){
  const rowItem=el('div',keys);rowItem.className='shortcutItem';
  el('span',rowItem,label);el('kbd',rowItem,combo);
 }

 el('h2',right,'原声曲目试听');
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
 if(!tracks.size)el('p',right,'当前版本未绑定 BGM 曲目。');
 for(const [key,starts] of tracks){
  const box=el('div',right);box.className='song';
  el('strong',box,player.music?.[key]||key);
  const play=el('button',box,'试听');
  play.onclick=()=>audition(lines[starts[0]],key,play);
  const sel=el('select',box);sel.ariaLabel='音乐切入点';
  for(const i of starts)sel.add(new Option(lines[i].id+'　'+sceneName(lines[i]),i));
  el('button',box,'跳转').onclick=()=>go(Number(sel.value));
 }

 const spoken=lines.filter(r=>r.speaker&&!meta(r).thought&&r.direction!=='thought');
 el('h3',right,'制作配音管理 · '+spoken.filter(r=>r.voice||localTakes.has(r.id)).length+' / '+spoken.length+' 句');
 const voiceActions=importTakes(right);
 el('button',voiceActions,'导出配音台本').onclick=()=>download('voice-lines.json',{version:1,project,lines:spoken.map(l=>({
  id:l.id,speaker:l.speaker,text:l.text,alternate:meta(l).alternate,scene:sceneName(l),file:l.id+'.ogg'
 }))});
}
document.onvisibilitychange=()=>{
 if(document.hidden){
  auto=false;stopSkip();schedule();stopPreview();bgm?.pause();voice?.pause();
  for(const a of [...effects,...fading])a.pause();
 }else for(const a of [bgm,voice])if(a&&!a.ended)a.play().catch(()=>{if(a===voice)stopSpeech();adjust()});
};
