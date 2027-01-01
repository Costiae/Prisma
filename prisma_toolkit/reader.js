
'use strict';
const $ = id => document.getElementById(id);
const {title,project,lines,size,media,font,player,catalog} = JSON.parse($('payload').textContent);
const [width,height] = size;
document.title = title;
$('frame').style.cssText = 'aspect-ratio:'+width+'/'+height+';width:min(100vw,'+(100*width/height)+'dvh)';
const PALETTE_PRESETS={
 nocturne:{tone:'dark',font:'sans',primary:'#e2c799',secondary:'#4e6282',label:'影院夜幕'},
 sakura:{tone:'light',font:'sans',primary:'#c4536e',secondary:'#5b82a8',label:'明朗校园'},
 ivory:{tone:'light',font:'serif',primary:'#236658',secondary:'#a87b4f',label:'文库暖纸'},
 cyber:{tone:'dark',font:'sans',primary:'#5ce1e6',secondary:'#e05a98',label:'雨夜霓虹'},
 crimson:{tone:'dark',font:'serif',primary:'#dc5462',secondary:'#6d5f8d',label:'绯红悬疑'},
 vermilion:{tone:'light',font:'serif',primary:'#b93b32',secondary:'#4d6458',label:'和风朱墨'},
 forest:{tone:'dark',font:'serif',primary:'#9cd08c',secondary:'#478487',label:'秘境森绿'},
 ocean:{tone:'dark',font:'sans',primary:'#7ec8e3',secondary:'#3c6e91',label:'夏海晴岚'}
};
const activePalette=(()=>{
 const p=player.palette||{};
 const base=PALETTE_PRESETS[p.preset]||PALETTE_PRESETS.nocturne;
 return {
  preset:PALETTE_PRESETS[p.preset]?p.preset:'nocturne',
  tone:p.tone==='light'||p.tone==='dark'?p.tone:base.tone,
  font:p.font==='serif'||p.font==='sans'?p.font:base.font,
  primary:p.primary||player.accent||base.primary,
  secondary:p.secondary||base.secondary
 };
})();
let workFontLoaded=false;
function applyStoryFont(styleName){
 const base=styleName==='serif'?'var(--font-serif)':'var(--font-sans)';
 const root=document.documentElement.style;
 root.setProperty('--font-story',workFontLoaded?'"WorkFont",'+base:base);
 root.setProperty('--font-title',workFontLoaded?'"WorkFont",var(--font-serif)':'var(--font-serif)');
}
function applyLivePalette(spec){
 const toRgb=h=>[parseInt(h.slice(1,3),16),parseInt(h.slice(3,5),16),parseInt(h.slice(5,7),16)];
 const toHex=c=>'#'+c.map(v=>Math.max(0,Math.min(255,Math.round(v))).toString(16).padStart(2,'0')).join('');
 const mix=(a,b,w)=>a.map((v,i)=>v*(1-w)+b[i]*w);
 const rgba=(c,a)=>'rgba('+c.map(v=>Math.round(v)).join(',')+','+a+')';
 const lum=c=>{const f=v=>{const s=v/255;return s<=.03928?s/12.92:((s+.055)/1.055)**2.4};return .2126*f(c[0])+.7152*f(c[1])+.0722*f(c[2])};
 const pri=toRgb(spec.primary), sec=toRgb(spec.secondary), light=spec.tone==='light';
 const onAcc=lum(pri)>.34?'#14120e':'#ffffff';
 const root=document.documentElement.style;
 const set=(k,v)=>root.setProperty(k,v);
 let bg,glow,s2,s3,card,inp,ink,scrim;
 if(light){
  const paper=[246,244,239], deep=[26,30,38];
  bg=mix(paper,sec,.07); glow=mix([255,255,255],sec,.14); s2=mix(paper,sec,.04);
  s3=mix([233,230,223],sec,.10); card=mix([255,254,251],sec,.04); inp=mix([255,255,255],sec,.03);
  ink=mix(deep,sec,.12); scrim=mix(paper,sec,.06);
  set('--ink-2',rgba(ink,.76)); set('--ink-3',rgba(ink,.52)); set('--mind-ink',toHex(mix(ink,sec,.36)));
  set('--line',rgba(ink,.13)); set('--line-strong',rgba(ink,.24)); set('--hover-bg',rgba(ink,.06));
  set('--rail-top',rgba(s2,.88)); set('--rail-bot',rgba(bg,.78)); set('--hud-bg',rgba(s2,.78));
  set('--panel-bg',rgba(bg,.94)); set('--log-bg',rgba(bg,.86)); set('--nav-bg',rgba(s2,.96));
  set('--scrim-1',rgba(scrim,.28)); set('--scrim-2',rgba(scrim,.64)); set('--scrim-3',rgba(scrim,.84));
  set('--veil-a',rgba(bg,.24)); set('--veil-b',rgba(bg,.46)); set('--top-fade',rgba(bg,.22));
  set('--text-shadow','0 1px 4px rgba(255,255,255,.92),0 0 14px rgba(255,255,255,.72)'); set('--title-shadow','0 2px 16px rgba(255,255,255,.60)');
  set('--particle-core',spec.primary); set('--particle-glow',rgba(sec,.58));
  set('--warn','#c46b1a'); set('--danger','#c73e3a');
 }else{
  const obs=[9,11,16];
  bg=mix(obs,sec,.08); glow=mix([34,40,54],sec,.26); s2=mix([17,20,28],sec,.10);
  s3=mix([27,31,43],sec,.14); card=mix([20,24,34],sec,.11); inp=mix([10,12,18],sec,.07);
  ink=[243,241,235]; scrim=mix([8,10,15],sec,.11);
  set('--ink-2',rgba(ink,.74)); set('--ink-3',rgba(ink,.48)); set('--mind-ink',toHex(mix(ink,pri,.24)));
  set('--line','rgba(255,255,255,.11)'); set('--line-strong','rgba(255,255,255,.22)'); set('--hover-bg','rgba(255,255,255,.08)');
  set('--rail-top',rgba(s2,.86)); set('--rail-bot',rgba(bg,.72)); set('--hud-bg',rgba(bg,.62));
  set('--panel-bg',rgba(bg,.90)); set('--log-bg',rgba(bg,.80)); set('--nav-bg',rgba(s2,.95));
  set('--scrim-1',rgba(scrim,.22)); set('--scrim-2',rgba(scrim,.56)); set('--scrim-3',rgba(scrim,.78));
  set('--veil-a',rgba(bg,.42)); set('--veil-b',rgba(bg,.58)); set('--top-fade',rgba(bg,.30));
  set('--text-shadow','0 1px 3px rgba(0,0,0,.88),0 2px 14px rgba(0,0,0,.64)'); set('--title-shadow','0 4px 24px rgba(0,0,0,.42)');
  set('--particle-core','#fff8eb'); set('--particle-glow',rgba(pri,.72));
  set('--warn','#f0a45d'); set('--danger','#e37362');
 }
 set('--bg',toHex(bg)); set('--bg-glow',toHex(glow)); set('--surface-2',toHex(s2)); set('--surface-3',toHex(s3));
 set('--card-bg',rgba(card,.90)); set('--card-solid',toHex(card)); set('--input-bg',toHex(inp));
 set('--ink',toHex(ink)); set('--accent',spec.primary); set('--on-accent',onAcc);
 set('--accent-soft',rgba(pri,light?.13:.16)); set('--accent-border',rgba(pri,light?.48:.45));
 set('--secondary',spec.secondary); set('--secondary-soft',rgba(sec,light?.13:.16)); set('--secondary-border',rgba(sec,.42));
 applyStoryFont(spec.font);
}
if(font){
 const family = new FontFace('WorkFont','url('+media[font]+')');
 document.fonts.add(family);
 family.load().then(()=>{workFontLoaded=true;applyStoryFont(activePalette.font)}).catch(()=>{});
}
const storeKey = 'prisma.read.1.'+project;
const notes = new Map(), layers = [];
const meta=l=>player.lines?.[l.id]??{};
const sceneName=l=>player.scenes?.[l.scene]||l.scene;
let alternate=false;
const hasAlternate=lines.some(l=>meta(l).alternate);
$('alt').hidden=!hasAlternate;
let index=0, auto=false, skipping=false, tick, skipTick, toastTimer, bgmTimer, slot=null, dockOpen=false;
let saves={}, quickSaves=[], autoSaves=[], latestSaveKey='', slPage='1', extraTab='scenes';
let autoSpeed=1;
const row=()=>lines[index];
const locationOf=id=>lines.findIndex(l=>l.id===id);
function fmtTime(d=new Date()){
 const p=n=>String(n).padStart(2,'0');
 return d.getFullYear()+'/'+p(d.getMonth()+1)+'/'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
}
try{
 const saved=JSON.parse(localStorage.getItem(storeKey));
 if(saved){
  index=Math.max(0,locationOf(saved.at)); slot=saved.slot??null;
  for(const [id,text] of (saved.notes||[]))notes.set(id,text);
  if(saved.saves&&typeof saved.saves==='object')saves=saved.saves;
  if(Array.isArray(saved.quick))quickSaves=saved.quick.slice(0,6);
  if(Array.isArray(saved.autoSave))autoSaves=saved.autoSave.slice(0,6);
  if(typeof saved.latest==='string')latestSaveKey=saved.latest;
  if(typeof saved.autoSpeed==='number'&&saved.autoSpeed>=.5&&saved.autoSpeed<=2)autoSpeed=saved.autoSpeed;
 }
}catch{}
function save(){
 try{
  localStorage.setItem(storeKey,JSON.stringify({
   at:lines[returnPage??index].id,slot,notes:[...notes],
   saves,quick:quickSaves,autoSave:autoSaves,latest:latestSaveKey,autoSpeed
  }));
  return true;
 }catch{return false}
}
function notice(text){
 $('toast').textContent=text;$('toast').hidden=false;
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,2200);
}
function el(tag,parent,text){
 const node=document.createElement(tag);
 if(text!==undefined)node.textContent=text;
 parent.append(node);return node;
}
/*mixer.js*/
/*staging.js*/
/*home.js*/
/*inspector.js*/
function updateNoteIndicators(){
 const l=row();
 const has=!!l&&notes.has(l.id);
 $('noteDot').hidden=!has;
 $('noteTotal').hidden=!notes.size;
 $('noteTotal').textContent=String(notes.size);
 $('dockBadge').textContent=notes.size+' 条意见';
}
function restoreLayers(){
 for(const [,img] of layers)img.hidden=false;
}
function renderDock(){
 if(!dockOpen)return;
 const l=row(), body=$('dockBody');
 body.replaceChildren();
 updateNoteIndicators();

 const info=el('div',body);info.className='dockCard';
 el('div',info,l.id+' · 场景 '+l.scene+' · 脚本行 '+l.script_line).className='metaLine';
 el('div',info,'视点：'+(l.viewpoint||'未指定')).className='metaLine';
 el('p',info,l.text).className='quotePreview';
 if(meta(l).alternate)el('p',info,meta(l).alternate).className='metaLine';

 const noteHead=el('h3',body,'修改意见');noteHead.className='dockSectionTitle';
 const state=el('small',noteHead,'本机按台词 ID 自动保存');
 const note=el('textarea',body);
 note.ariaLabel='修改意见';
 note.placeholder='边对照左侧完整画面边写下需要调整的地方…';
 note.value=notes.get(l.id)||'';
 const rowBtns=el('div',body);rowBtns.className='dockRow';
 const exp=el('button',rowBtns,'导出全部意见');exp.className='btnPrimary';exp.onclick=exportNotes;
 const all=el('button',rowBtns,'查看全部 ('+notes.size+')');all.className='btnGhost';
 all.onclick=()=>{filters.mode='notes';filters.scene=filters.actor='';filters.page=0;panel('board')};
 note.oninput=()=>{
  if(note.value.trim())notes.set(l.id,note.value);else notes.delete(l.id);
  state.textContent=save()?'已保存到本机':'浏览器未允许保存，请导出';
  all.textContent='查看全部 ('+notes.size+')';
  updateNoteIndicators();
 };

 const layerHead=el('h3',body,'实时拆层（舞台无遮罩）');layerHead.className='dockSectionTitle';
 const list=el('div',body);list.className='layerList';
 if(!layers.length){
  el('small',list,'本页无图像图层');
 }else for(const [label,img] of layers){
  const box=el('label',list);box.className='layerRow';
  const input=el('input',box);input.type='checkbox';input.checked=!img.hidden;
  input.onchange=()=>{img.hidden=!input.checked};
  el('span',box,label);
 }

 const audioCard=el('div',body);audioCard.className='dockCard';
 el('div',audioCard,'配乐：'+(l.music?.file||l.music||'无')).className='metaLine';
 el('div',audioCard,'语音 / 音效：'+([localTakes.get(l.id)?.name||l.voice,...l.sounds].filter(Boolean).join('、')||'无')).className='metaLine';

 const palBox=el('details',body);palBox.className='paletteBox';
 el('summary',palBox,'配色试色 · Color Set');
 const pGrid=el('div',palBox);pGrid.className='paletteGrid';
 const presetLab=el('label',pGrid,'题材预设');
 const presetSel=el('select',presetLab);
 for(const [k,v] of Object.entries(PALETTE_PRESETS))presetSel.add(new Option(v.label+' ('+k+')',k));
 presetSel.value=activePalette.preset;
 const toneLab=el('label',pGrid,'基底极性');
 const toneSel=el('select',toneLab);
 toneSel.add(new Option('黑底 · dark','dark'));toneSel.add(new Option('白底 · light','light'));
 toneSel.value=activePalette.tone;
 const fontLab=el('label',pGrid,'正文字体');
 const fontSel=el('select',fontLab);
 fontSel.add(new Option('现代黑体 · sans','sans'));fontSel.add(new Option('文库宋体 · serif','serif'));
 fontSel.value=activePalette.font;
 const priLab=el('label',pGrid,'主色 Primary');
 const priIn=el('input',priLab);priIn.type='color';priIn.value=activePalette.primary;
 const secLab=el('label',pGrid,'次要色 Secondary');
 const secIn=el('input',secLab);secIn.type='color';secIn.value=activePalette.secondary;
 presetSel.onchange=()=>{
  const p=PALETTE_PRESETS[presetSel.value];
  Object.assign(activePalette,{preset:presetSel.value,tone:p.tone,font:p.font,primary:p.primary,secondary:p.secondary});
  toneSel.value=p.tone;fontSel.value=p.font;priIn.value=p.primary;secIn.value=p.secondary;
  applyLivePalette(activePalette);
 };
 const syncColor=()=>{
  activePalette.tone=toneSel.value;activePalette.font=fontSel.value;activePalette.primary=priIn.value;activePalette.secondary=secIn.value;
  applyLivePalette(activePalette);
 };
 toneSel.onchange=syncColor;fontSel.onchange=syncColor;priIn.oninput=syncColor;secIn.oninput=syncColor;
 const copyBtn=el('button',palBox,'复制 palette JSON');copyBtn.className='btnGhost';
 copyBtn.onclick=()=>{
  const out={palette:{tone:activePalette.tone,font:activePalette.font,primary:activePalette.primary,secondary:activePalette.secondary}};
  const snippet=JSON.stringify(out,null,2);
  navigator.clipboard?.writeText(snippet).then(()=>notice('已复制 palette JSON')).catch(()=>download('palette.json',out));
 };
}
function openDock(){
 if(!$('home').hidden)go(index);
 if($('panel').open)$('panel').close();
 stopSkip();
 dockOpen=true;
 $('dock').hidden=false;
 $('frame').classList.add('dock-open');
 auto=false;schedule();
 renderDock();
}
function closeDock(){
 if(!dockOpen)return;
 dockOpen=false;
 $('dock').hidden=true;
 $('frame').classList.remove('dock-open');
 restoreLayers();
 schedule();
}
function toggleDock(){if(dockOpen)closeDock();else openDock()}
function stopSkip(){
 clearTimeout(skipTick);
 if(skipping){skipping=false;$('skip').classList.remove('active')}
}
function toggleSkip(){
 if(skipping){stopSkip();return}
 auto=false;schedule();
 skipping=true;$('skip').classList.add('active');
 const startScene=row().scene;
 function tickSkip(){
  if(!skipping||$('panel').open||$('ui').hidden||dockOpen||!$('home').hidden){stopSkip();return}
  if(index+1>=lines.length){stopSkip();notice('已快进至末页');return}
  go(index+1);
  if(row().scene!==startScene){stopSkip();notice('已到达下一场景：'+sceneName(row()));return}
  skipTick=setTimeout(tickSkip,95);
 }
 skipTick=setTimeout(tickSkip,95);
}
function quickSave(){
 if(!$('home').hidden)return;
 const entry={id:row().id,time:fmtTime(),memo:''};
 quickSaves=[entry,...quickSaves.filter(x=>x.id!==entry.id)].slice(0,6);
 slot=entry.id;latestSaveKey='Q1';
 save();
 notice('已快速存档 · '+sceneName(row()));
}
function setPreviewMode(label){
 $('previewExit').hidden=!label;
 if(label)$('previewExit').textContent=label;
}
function returnToTitle(){
 if(returnPage!==null||tour){showHome();return}
 if(confirm('返回标题画面？进度已自动保存。'))showHome();
}
function quickLoad(){
 const target=quickSaves[0]?.id||slot;
 const i=locationOf(target);
 if(i<0){notice('尚无快速存档');return}
 returnPage=null;setPreviewMode('');
 go(i);
 notice('已读取快速存档');
}
function recordAutoSave(l){
 if(returnPage!==null)return;
 if(autoSaves[0]?.id===l.id)return;
 autoSaves=[{id:l.id,time:fmtTime(),memo:'自动进入 · '+sceneName(l)},...autoSaves.filter(x=>x.id!==l.id)].slice(0,6);
}
function schedule(){
 clearTimeout(tick);$('auto').classList.toggle('active',auto);
 if(auto&&!$('ui').hidden&&!$('panel').open&&!dockOpen&&!skipping){
  const delay=(1600+$('words').textContent.length*65)/autoSpeed;
  tick=setTimeout(advanceWhenQuiet,delay);
 }
}
function syncNameRow(){
 const empty=!$('who').textContent&&$('replay').hidden&&$('context').hidden;
 $('nameRow').classList.toggle('empty',empty);
}
let lastSceneId=null;
function go(i){
 if(tour&&($('panel').open||!tour.includes(i)))tour=null;
 if(i>=lines.length){auto=false;stopSkip();schedule();notice('已读到末页');return}
 const fromHome=!$('home').hidden;
 $('home').hidden=true;
 if(document.activeElement?.tagName==='BUTTON')document.activeElement.blur();
 stopPreview();
 const prev=fromHome||rendered===-1?{}:row(); index=Math.max(0,i);
 if($('panel').open)$('panel').close();
 $('ui').hidden=false;
 $('hiddenHint').hidden=true;
 const l=row();
 if(l.scene!==lastSceneId){recordAutoSave(l);lastSceneId=l.scene}
 $('chapter').textContent=l.chapter+' / '+sceneName(l);
 $('context').hidden=!tour;
 $('replay').hidden=!take(l);
 $('whoBtn').disabled=!take(l);
 $('progress').textContent=tour?'配音 '+(tour.indexOf(index)+1)+' / '+tour.length:(index+1)+' / '+lines.length;
 paintText();stage(prev);listen();updateNoteIndicators();if(dockOpen)renderDock();schedule();save();
}
function paintText(){
 const l=row(),v=meta(l);
 $('who').textContent=(alternate&&v.alternate?v.alternateSpeaker:l.speaker)||'';
 $('words').textContent=alternate&&v.alternate?v.alternate:l.text;
 $('words').scrollTop=0;
 $('pane').classList.toggle('center',!!v.center);
 $('pane').classList.toggle('mind',v.thought||l.direction==='thought');
 $('alt').textContent=alternate?'日本語':'中文';
 $('words').lang=alternate?'ja':'zh';
 syncNameRow();
}
function button(label,fn,cls='listBtn'){
 const b=el('button',$('body'),label);b.className=cls;b.onclick=fn;return b;
}
function renderSaveLoad(body,mode){
 const wrap=el('div',body);wrap.className='sysWrap';
 const head=el('div',wrap);head.className='slHeader';
 const pages=el('div',head);pages.className='slPages';
 const tabs=mode==='save'?[['1','Page 1'],['2','Page 2'],['3','Page 3']]:[['1','Page 1'],['2','Page 2'],['3','Page 3'],['Q','Q 快速'],['A','A 自动']];
 if(mode==='save'&&(slPage==='Q'||slPage==='A'))slPage='1';
 for(const [key,label] of tabs){
  const b=el('button',pages,label);b.className='slPageBtn'+(slPage===key?' active':'');
  b.onclick=()=>{slPage=key;panel(mode)};
 }
 const io=el('div',head);io.className='slPages';
 if(returnPage!==null){
  const cont=el('button',io,'从当前试听续读正篇');cont.className='slPageBtn';
  cont.onclick=()=>{returnPage=null;setPreviewMode('');go(index)};
 }
 const exp=el('button',io,'导出进度文件');exp.className='slPageBtn';
 exp.onclick=()=>download('progress.json',{
  version:1,project,at:row().id,slot,notes:[...notes],saves,quick:quickSaves,autoSave:autoSaves
 });
 const file=el('input',io);file.type='file';file.accept='.json';file.hidden=true;
 const imp=el('button',io,'载入进度文件');imp.className='slPageBtn';
 imp.onclick=()=>file.click();
 file.onchange=async()=>{
  try{
   const d=JSON.parse(await file.files[0].text());
   if(d.version!==1||d.project!==project||locationOf(d.at)<0||!Array.isArray(d.notes)
     ||!d.notes.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>typeof v==='string')))throw Error();
   if(!confirm('载入进度、存档与意见？相同台词的意见以导入文件为准。'))return;
   for(const [id,note] of d.notes)notes.set(id,note);
   if(d.saves&&typeof d.saves==='object')saves={...saves,...d.saves};
   if(Array.isArray(d.quick)&&d.quick.length)quickSaves=d.quick.slice(0,6);
   slot=locationOf(d.slot)>=0?d.slot:null;
   returnPage=null;setPreviewMode('');go(locationOf(d.at));
  }catch{notice('文件、作品或台词 ID 不匹配')}
  finally{file.value=''}
 };

 const grid=el('div',wrap);grid.className='slGrid';
 const isQuick=slPage==='Q', isAuto=slPage==='A';
 const base=isQuick||isAuto?0:(Number(slPage)-1)*6;
 for(let k=1;k<=6;k++){
  const slotKey=isQuick?'Q'+k:isAuto?'A'+k:String(base+k);
  const entry=isQuick?quickSaves[k-1]:isAuto?autoSaves[k-1]:saves[slotKey];
  const lineIdx=entry?locationOf(entry.id):-1;
  const targetLine=lineIdx>=0?lines[lineIdx]:null;

  const card=el('div',grid);card.className='slCard'+(latestSaveKey===slotKey?' latest':'');
  const thumb=el('div',card);thumb.className='slThumb';
  el('span',thumb,isQuick||isAuto?slotKey:slotKey.padStart(2,'0')).className='slNo';
  if(latestSaveKey===slotKey&&targetLine)el('span',thumb,'NEW').className='slNew';
  if(targetLine){
   const stageBox=el('div',thumb);stageBox.className='stage';
   compose(stageBox,targetLine);
  }else{
   el('span',thumb,'NO DATA').className='noData';
  }

  const info=el('div',card);info.className='slInfo';
  const activate=()=>{
   if(mode==='save'){
    if(targetLine&&!confirm('覆盖槽位 '+slotKey.padStart(2,'0')+' 的存档？'))return;
    saves[slotKey]={id:row().id,time:fmtTime(),memo:entry?.memo||''};
    slot=row().id;latestSaveKey=slotKey;save();
    notice('已保存至槽位 '+slotKey.padStart(2,'0'));
    panel('save');
   }else{
    if(!targetLine)return;
    returnPage=null;setPreviewMode('');
    go(lineIdx);
   }
  };
  thumb.onclick=activate;
  info.onclick=e=>{if(!e.target.closest('button'))activate()};

  if(targetLine){
   const top=el('div',info);top.className='slTopRow';
   el('span',top,sceneName(targetLine)).className='slScene';
   el('span',top,entry.time||'').className='slTime';
   el('div',info,(targetLine.speaker?targetLine.speaker+'：':'')+targetLine.text).className='slQuote';
   if(entry.memo)el('div',info,'✎ '+entry.memo).className='slMemo';
   if(!isQuick&&!isAuto){
    const acts=el('div',info);acts.className='slCardActions';
    const memoBtn=el('button',acts,'备注');memoBtn.className='slMini';
    memoBtn.onclick=e=>{
     e.stopPropagation();
     const text=prompt('存档备注：',entry.memo||'');
     if(text===null)return;
     entry.memo=text.trim();save();panel(mode);
    };
    const delBtn=el('button',acts,'删除');delBtn.className='slMini danger';
    delBtn.onclick=e=>{
     e.stopPropagation();
     if(!confirm('删除槽位 '+slotKey.padStart(2,'0')+'？'))return;
     delete saves[slotKey];if(latestSaveKey===slotKey)latestSaveKey='';save();panel(mode);
    };
   }
  }else{
   el('div',info,mode==='save'?'点击此处保存当前进度':'空存档槽位').className='slTime';
  }
 }
}
function renderBacklog(body){
 const wrap=el('div',body);wrap.className='logWrap';
 const start=Math.max(0,index-149);
 for(let j=start;j<=index;j++){
  const l=lines[j], v=meta(l);
  const entry=el('div',wrap);entry.className='logEntry'+(j===index?' current':'');
  const whoCol=el('div',entry);whoCol.className='logWhoCol';
  const sp=el('div',whoCol,l.speaker||'旁白');
  sp.className='logSpeaker'+(l.speaker?'':' narr');
  const voiceUrl=take(l);
  if(voiceUrl){
   const vb=el('button',whoCol,'▶ 播放配音');vb.className='logVoiceBtn';
   vb.onclick=e=>{e.stopPropagation();playLogVoice(voiceUrl,vb)};
  }
  const textCol=el('div',entry);textCol.className='logTextCol';
  el('div',textCol,alternate&&v.alternate?v.alternate:l.text).className='logText';
  if(v.alternate)el('div',textCol,alternate?l.text:v.alternate).className='logAlt';
  if(notes.has(l.id)){
   const n=el('button',textCol,'● '+notes.get(l.id));n.className='logNote';
   n.onclick=()=>{go(j);openDock()};
  }
  const acts=el('div',entry);acts.className='logActs';
  const jump=el('button',acts,'跳回此处');jump.className='logJumpBtn';
  jump.onclick=()=>go(j);
 }
 requestAnimationFrame(()=>{$('body').scrollTop=$('body').scrollHeight});
}
function renderExtra(body){
 const wrap=el('div',body);wrap.className='sysWrap';
 const tabs=el('div',wrap);tabs.className='extraTabs';
 for(const [key,label] of [['scenes','场景回放 SCENES'],['cg','CG 与背景 GALLERY'],['music','音乐鉴赏 MUSIC']]){
  const b=el('button',tabs,label);b.className='slPageBtn'+(extraTab===key?' active':'');
  b.onclick=()=>{extraTab=key;panel('extra')};
 }
 if(extraTab==='scenes'){
  let currentChapter;
  let grid;
  lines.forEach((l,i)=>{
   if(i&&l.scene===lines[i-1].scene)return;
   if(currentChapter!==l.chapter){
    currentChapter=l.chapter;
    el('h3',wrap,currentChapter);
    grid=el('div',wrap);grid.className='sceneGrid';
   }
   const card=el('button',grid);card.className='sceneCard';
   const thumb=el('div',card);thumb.className='sceneThumb';
   const stageBox=el('div',thumb);stageBox.className='stage';
   compose(stageBox,l);
   const metaBox=el('div',card);metaBox.className='sceneMeta';
   el('strong',metaBox,sceneName(l));
   el('small',metaBox,l.text.slice(0,32));
   card.onclick=()=>{returnPage=null;setPreviewMode('');go(i)};
  });
 }else if(extraTab==='cg'){
  const seen=new Map();
  for(const l of lines){
   if(!l.background)continue;
   const isEvent=!!meta(l).event;
   const key=(isEvent?'cg:':'bg:')+l.background;
   if(!seen.has(key))seen.set(key,{l,isEvent,file:l.background,label:player.backgrounds?.[l.background]||l.background});
  }
  const items=[...seen.values()].sort((a,b)=>Number(b.isEvent)-Number(a.isEvent));
  if(!items.length){el('p',wrap,'当前作品未登记背景或 CG 图像。');return}
  const grid=el('div',wrap);grid.className='cgGrid';
  for(const item of items){
   const card=el('button',grid);card.className='cgCard';
   const thumb=el('div',card);thumb.className='cgThumb';
   const stageBox=el('div',thumb);stageBox.className='stage';
   compose(stageBox,{...item.l,actors:{}});
   const metaBox=el('div',card);metaBox.className='cgMeta';
   el('strong',metaBox,(item.isEvent?'[CG] ':'')+item.label);
   el('small',metaBox,sceneName(item.l));
   card.onclick=()=>{
    const box=el('div',document.body);box.className='cgLightbox';
    const big=el('div',box);big.className='stage';
    compose(big,{...item.l,actors:{}});
    el('small',box,item.label+'　·　点击任意位置关闭');
    box.onclick=()=>box.remove();
   };
  }
 }else{
  const tracks=new Map();
  let last;
  lines.forEach((r,i)=>{
   const key=r.music?.file||r.music;
   if(key&&last!==key){if(!tracks.has(key))tracks.set(key,[]);tracks.get(key).push(i)}
   last=key;
  });
  if(!tracks.size){el('p',wrap,'当前作品未登记 BGM 曲目。');return}
  for(const [key,starts] of tracks){
   const box=el('div',wrap);box.className='song';
   el('strong',box,player.music?.[key]||key);
   const play=el('button',box,'试听');
   play.onclick=()=>audition(lines[starts[0]],key,play);
   const sel=el('select',box);sel.ariaLabel='曲目出场场景';
   for(const i of starts)sel.add(new Option(sceneName(lines[i])+' · '+lines[i].id,i));
   el('button',box,'跳至场景').onclick=()=>{returnPage=null;setPreviewMode('');go(Number(sel.value))};
  }
 }
}
const headings={save:'SAVE · 存档',load:'LOAD · 加载',log:'BACKLOG · 回看',extra:'EXTRA · 鉴赏',menu:'EXTRA · 鉴赏',
 mix:'CONFIG · 设置',board:'BOARD · 演出审查',assets:'ASSETS · 图像资产'};
function panel(tab){
 if(tab==='layers'){openDock();return}
 if(tab==='menu'){extraTab='scenes';tab='extra'}
 stopSkip();stopPreview();
 const body=$('body');body.replaceChildren();auto=false;schedule();
 $('panel').dataset.tab=tab;
 $('panelHeading').textContent=headings[tab]||'SYSTEM';
 const onHome=!$('home').hidden;
 for(const b of $('panel').querySelectorAll('[data-page=layers],[data-page=log],[data-page=save]'))b.hidden=onHome;
 $('panelTitleBtn').hidden=onHome;
 if(!$('panel').open)$('panel').showModal();
 $('body').scrollTop=0;
 for(const n of document.querySelectorAll('dialog [data-page]'))n.classList.toggle('active',n.dataset.page===tab);
 restoreLayers();
 if(tab==='board'){board(body)}
 else if(tab==='assets'){inspector(body)}
 else if(tab==='mix'){mixer(body)}
 else if(tab==='save'||tab==='load'){renderSaveLoad(body,tab)}
 else if(tab==='log'){renderBacklog(body)}
 else if(tab==='extra'){renderExtra(body)}
}
function exportNotes(){
 const comments=Array.from(notes,([id,note])=>({id,note,line:lines[locationOf(id)]??null}));
 download('review.json',{version:1,project,comments});
}
function download(name,value){
 const a=document.createElement('a');a.download=name;
 a.href=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
for(const b of document.querySelectorAll('[data-page]'))b.onclick=()=>panel(b.dataset.page);
$('close').onclick=()=>$('panel').close();
$('panel').onclose=()=>{if($('panel').open)return;stopPreview();if(!dockOpen)restoreLayers()};
$('dockToggle').onclick=toggleDock;
$('dockClose').onclick=closeDock;
$('dockPrevShot').onclick=()=>stepShot(-1);
$('dockNextShot').onclick=()=>stepShot(1);
$('qsave').onclick=quickSave;
$('qload').onclick=quickLoad;
$('prev').onclick=()=>{stopSkip();stepPage(-1)};
$('next').onclick=()=>{stopSkip();stepPage(1)};
$('whoBtn').onclick=replayLine;
$('replay').onclick=replayLine;
$('panelTitleBtn').onclick=()=>{$('panel').close();returnToTitle()};
$('previewExit').onclick=showHome;
$('context').onclick=()=>{tour=null;auto=false;setPreviewMode('结束试听');go(index)};
$('sound').onclick=()=>{enabled=!enabled;listen()};
$('alt').onclick=()=>{alternate=!alternate;paintText();schedule()};
$('auto').onclick=()=>{stopSkip();auto=!auto;schedule()};
$('skip').onclick=toggleSkip;
function toggle(){
 stopSkip();
 $('ui').hidden=!$('ui').hidden;
 $('hiddenHint').hidden=!$('ui').hidden||!$('home').hidden;
 schedule();
}
$('hide').onclick=toggle;
$('viewport').onclick=e=>{
 if(!$('home').hidden)return;
 if(skipping){stopSkip();return}
 if(!e.target.closest('button')&&!(e.target===$('words')&&$('words').scrollHeight>$('words').clientHeight+1)){
  if($('ui').hidden)toggle();else stepPage(1);
 }
};
$('viewport').oncontextmenu=e=>{
 if(!$('home').hidden||$('panel').open)return;
 e.preventDefault();toggle();
};
function toggleFullscreen(){
 if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
 else document.documentElement.requestFullscreen?.().catch(()=>{});
}
$('viewport').addEventListener('wheel',e=>{
 if(!$('home').hidden||$('panel').open)return;
 if(e.target===$('words')&&$('words').scrollHeight>$('words').clientHeight+1)return;
 if(e.deltaY<-24){e.preventDefault();panel('log')}
 else if(e.deltaY>24&&!$('ui').hidden){e.preventDefault();stepPage(1)}
},{passive:false});
$('panel').oncontextmenu=e=>{
 if(e.target.closest('input,textarea,select'))return;
 e.preventDefault();
 if($('panel').dataset.tab==='assets'&&inspection.item){inspection.item=null;panel('assets')}
 else $('panel').close();
};
document.onkeydown=e=>{
 const key=e.key, low=key.toLowerCase();
 if((key==='F11')||(e.altKey&&key==='Enter')){e.preventDefault();toggleFullscreen();return}
 if(key==='Control'&&!e.repeat&&$('home').hidden&&!$('panel').open&&!dockOpen&&!e.target.closest('input,textarea,select')){
  if(!skipping)toggleSkip();
  return;
 }
 if(e.ctrlKey||e.altKey||e.metaKey)return;
 const lightbox=document.querySelector('.cgLightbox');
 if(lightbox){if(key==='Escape'||key===' '||key==='Enter'){e.preventDefault();lightbox.remove()}return}
 if($('panel').open){
  if($('panel').dataset.tab==='assets')inspectKey(e);
  return
 }
 if(e.target.closest('input,textarea,select')){
  if(key==='Escape'&&dockOpen){e.preventDefault();closeDock()}
  return
 }
 if(key==='F1'||key==='?'){e.preventDefault();panel('mix');return}
 if(low==='i'&&catalog.items.length){panel('assets');return}
 if(!$('home').hidden){
  if(low==='r'){panel('board');return}
  if(low==='l'){panel('load');return}
  if(low==='g'){panel('extra');return}
  if(low==='c'){panel('mix');return}
  if(low==='m'){$('audioStart').click();return}
  if(key==='ArrowDown'||key==='ArrowUp'){
   e.preventDefault();
   const items=[...$('homeMenu').querySelectorAll('.menuItem:not(:disabled)')];
   const cur=items.indexOf(document.activeElement);
   const next=cur<0?(key==='ArrowDown'?0:items.length-1):(cur+(key==='ArrowDown'?1:-1)+items.length)%items.length;
   items[next]?.focus();
   return;
  }
  if(['Enter',' '].includes(key)&&!e.target.closest('button')){e.preventDefault();go(index)}
  return
 }
 if(key==='Escape'){if(skipping)stopSkip();else if(dockOpen)closeDock();else panel('extra');return}
 if(e.shiftKey&&low==='d'){e.preventDefault();toggleDock();return}
 if(e.shiftKey&&low==='q'){e.preventDefault();quickLoad();return}
 if(key==='F5'){e.preventDefault();quickSave();return}
 if(key==='F9'){e.preventDefault();quickLoad();return}
 if(key==='F2'){e.preventDefault();panel('save');return}
 if(key==='F3'){e.preventDefault();panel('load');return}
 if(low==='v'){replayLine();return}
 if(['Enter',' '].includes(key)&&e.target.closest('button')&&e.target.matches(':focus-visible'))return;
 if(low==='q'){quickSave();return}
 if(low==='s'){panel('save');return}
 if(low==='l'){panel('load');return}
 if(low==='b'||key==='PageUp'||key==='ArrowUp'){e.preventDefault();panel('log');return}
 if(low==='g'){panel('extra');return}
 if(low==='c'){panel('mix');return}
 if(low==='m'){$('sound').click();return}
 if(low==='t'){returnToTitle();return}
 if(key==='Tab'||low==='f'){e.preventDefault();toggleSkip();return}
 if(low==='r'){panel('board');return}
 if(low==='n'){toggleDock();return}
 if(key==='['||key===']'){stepShot(key===']'?1:-1);return}
 if(low==='h'){toggle();return}
 if(low==='a'&&!e.repeat){$('auto').click();return}
 if(key==='Backspace'||key==='ArrowLeft'){e.preventDefault();stopSkip();if($('ui').hidden)toggle();else stepPage(-1);return}
 if([' ','Enter','ArrowRight','ArrowDown','PageDown'].includes(key)){
  e.preventDefault();
  if(skipping){stopSkip();return}
  if($('ui').hidden)toggle();else stepPage(1);
 }
};
document.onkeyup=e=>{if(e.key==='Control'&&skipping)stopSkip()};
for(const b of document.querySelectorAll('[data-page=assets]'))b.hidden=!catalog.items.length;
initHome();
updateNoteIndicators();
if(catalog.items.length&&(catalog.complete||location.hash==='#assets'))panel('assets');
