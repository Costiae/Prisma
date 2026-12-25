
'use strict';
const $ = id => document.getElementById(id);
const {title,project,lines,size,media,font,player,catalog} = JSON.parse($('payload').textContent);
const [width,height] = size;
document.title = title;
$('frame').style.cssText = 'aspect-ratio:'+width+'/'+height+';width:min(100vw,'+(100*width/height)+'dvh)';
if(font){
 const family = new FontFace('WorkFont','url('+media[font]+')');
 document.fonts.add(family);
 family.load().then(()=> $('ui').style.fontFamily='WorkFont,system-ui').catch(()=>{});
}
const storeKey = 'prisma.read.1.'+project;
const notes = new Map(), layers = [];
const meta=l=>player.lines?.[l.id]??{};
const sceneName=l=>player.scenes?.[l.scene]||l.scene;
let alternate=false;
$('alt').hidden=!lines.some(l=>meta(l).alternate);
let index=0,  auto=false, tick, toastTimer, slot=null;
const row=()=>lines[index];
const locationOf=id=>lines.findIndex(l=>l.id===id);
try{
 const saved=JSON.parse(localStorage.getItem(storeKey));
 if(saved){
  index=Math.max(0,locationOf(saved.at)); slot=saved.slot;
  for(const [id,text] of saved.notes)notes.set(id,text);
 }
}catch{}
function save(){
 try{localStorage.setItem(storeKey,JSON.stringify({at:lines[returnPage??index].id,slot,notes:[...notes]}));return true}
 catch{return false}
}
function notice(text){
 $('toast').textContent=text;$('toast').hidden=false;
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,2000);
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
function schedule(){
 clearTimeout(tick);$('auto').classList.toggle('active',auto);
 if(auto&&!$('ui').hidden&&!$('panel').open)tick=setTimeout(advanceWhenQuiet,1700+$('words').textContent.length*70);
}
function go(i){
 if(tour&&($('panel').open||!tour.includes(i)))tour=null;
 if(i>=lines.length){auto=false;schedule();notice('已读到末页');return}
 const fromHome=!$('home').hidden;
 $('home').hidden=true;
 if(document.activeElement.tagName==='BUTTON')document.activeElement.blur();
 stopPreview();
 const prev=fromHome||rendered===-1?{}:row(); index=Math.max(0,i);
 if($('panel').open)$('panel').close();
 $('ui').hidden=false;
 const l=row();
 $('chapter').textContent=l.chapter+'　/　'+sceneName(l);
 $('context').hidden=!tour;
 $('replay').hidden=!take(l);
 $('progress').textContent=tour?'配音 '+(tour.indexOf(index)+1)+' / '+tour.length:(index+1)+' / '+lines.length;
 paintText();stage(prev);listen();schedule();save();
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

}
function button(label,fn){
 const b=el('button',$('body'),label);b.onclick=fn;return b;
}
function panel(tab){
 stopPreview();
 const body=$('body');body.replaceChildren();auto=false;schedule();
 $('panel').dataset.tab=tab;
 for(const b of $('panel').querySelectorAll('[data-page=layers],[data-page=log]'))b.hidden=!$('home').hidden;
 if(!$('panel').open)$('panel').showModal();
 $('panel').scrollTop=0;
 for(const n of document.querySelectorAll('dialog [data-page]'))n.classList.toggle('active',n.dataset.page===tab);
 for(const [,img] of layers)img.hidden=false;
 $('panel').classList.toggle('wide',tab==='board'||tab==='assets');
 if(tab==='board'){board(body)}
 else if(tab==='assets'){inspector(body)}
 else if(tab==='mix'){mixer(body)}
 else if(tab==='menu'){
  el('h2',body,'章节选择');
  button('从头开始',()=>{returnPage=null;$('titlePage').textContent='‹ 首页';go(0)});
  let currentChapter;
  lines.forEach((l,i)=>{
   if(i&&l.scene===lines[i-1].scene)return;
   if(currentChapter!==l.chapter){currentChapter=l.chapter;el('h3',body,currentChapter)}
   const b=button(sceneName(l),()=>go(i));
   el('small',b,l.text.slice(0,24));
   b.classList.toggle('active',row().scene===l.scene);
  });
 }else if(tab==='log'){
  for(let j=index;j>=Math.max(0,index-99);j--){
   const l=lines[j];
   button((l.speaker?l.speaker+'　':'')+l.text,()=>go(j)).className='line';
  }
 }else if(tab==='layers'){
  const l=row();
  el('h2',body,l.id);
  el('p',body,l.text);
  el('h2',body,'修改意见');
  const note=el('textarea',body);note.placeholder='哪一处需要调整？';note.value=notes.get(l.id)||'';
  const state=el('small',body,'按台词编号保存在本机，可导出发给制作方。');
  button('导出全部意见',exportNotes);
  const all=button('查看所有意见（'+notes.size+'）',()=>{filters.mode='notes';filters.scene=filters.actor='';filters.page=0;panel('board')});
  note.oninput=()=>{
   if(note.value.trim())notes.set(l.id,note.value);else notes.delete(l.id);
   state.textContent=save()?'已保存到本机':'浏览器未允许保存，请及时导出';
   all.textContent='查看所有意见（'+notes.size+'）';
  };
  el('h2',body,'画面与声音');
  el('small',body,'视点 '+(l.viewpoint||'未指定')+'　·　场景 '+l.scene+'　·　脚本行 '+l.script_line);
  if(meta(l).alternate)el('p',body,meta(l).alternate);
  for(const [label,img] of layers){
   const box=el('label',body),input=el('input',box);
   input.type='checkbox';input.checked=true;input.onchange=()=>img.hidden=!input.checked;
   box.append(' '+label);
  }

  el('p',body,'配乐　'+(l.music?.file||l.music||'无'));
  el('small',body,'语音 / 音效　'+([localTakes.get(l.id)?.name||l.voice,...l.sounds].filter(Boolean).join('、')||'无'));
  button('返回演出表',()=>panel('board'));
 }else{

  el('h2',body,'阅读进度');
  el('p',body,'本机按台词 ID 自动续读。导出文件可带走书签和意见。');
  if(returnPage!==null){
   el('small',body,'场景试听不会覆盖阅读进度。');
   button('从这里继续正篇',()=>{returnPage=null;$('titlePage').textContent='‹ 首页';go(index)});
  }
  button('在当前页设置书签',()=>{slot=row().id;save();panel('save')});
  if(locationOf(slot)>=0)button('返回书签　'+slot,()=>go(locationOf(slot)));
  button('导出进度',()=>download('progress.json',{version:1,project,at:row().id,slot,notes:[...notes]}));
  const file=el('input',body);file.type='file';file.accept='.json';file.hidden=true;
  button('载入进度',()=>file.click());
  file.onchange=async()=>{
   try{
    const d=JSON.parse(await file.files[0].text());
    if(d.version!==1||d.project!==project||locationOf(d.at)<0||!Array.isArray(d.notes)
      ||!d.notes.every(p=>Array.isArray(p)&&p.length===2&&p.every(v=>typeof v==='string')))throw Error();
    if(!confirm('载入阅读位置与书签，合并意见？同一页以文件中的意见为准。'))return;
    for(const [id,note] of d.notes)notes.set(id,note);
    slot=locationOf(d.slot)>=0?d.slot:null;
    returnPage=null;$('titlePage').textContent='‹ 首页';go(locationOf(d.at));
   }catch{el('p',body,'文件、作品或台词 ID 不匹配。')}
  };
 }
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
$('panel').onclose=()=>{if($('panel').open)return;stopPreview();for(const [,img] of layers)img.hidden=false};
$('prev').onclick=()=>stepPage(-1);$('next').onclick=()=>stepPage(1);
$('replay').onclick=replayLine;
$('context').onclick=()=>{tour=null;auto=false;$('titlePage').textContent='‹ 结束试听';go(index)};
$('sound').onclick=()=>{enabled=!enabled;listen()};
$('alt').onclick=()=>{alternate=!alternate;paintText();schedule()};
$('auto').onclick=()=>{auto=!auto;schedule()};
function toggle(){$('ui').hidden=!$('ui').hidden;schedule()}
$('hide').onclick=toggle;
$('frame').onclick=e=>{if(!e.target.closest('button')&&!(e.target===$('words')&&$('words').scrollHeight>$('words').clientHeight+1)){if($('ui').hidden)toggle();else stepPage(1)}};
document.onkeydown=e=>{
 if(e.ctrlKey||e.altKey||e.metaKey)return;
 if($('panel').open){
  if($('panel').dataset.tab==='assets')inspectKey(e);
  return
 }
 if(e.key.toLowerCase()==='i'&&catalog.items.length){panel('assets');return}
 if(!$('home').hidden){
  if(e.key.toLowerCase()==='r')panel('board');
  if(['Enter',' '].includes(e.key)&&!e.target.closest('button')){e.preventDefault();go(index)}
  return
 }
 if(e.key==='Escape')panel('menu');
 if(e.key.toLowerCase()==='v')replayLine();
 if(['Enter',' '].includes(e.key)&&e.target.closest('button')&&e.target.matches(':focus-visible'))return;

 if(e.key.toLowerCase()==='r')panel('board');
 if(e.key.toLowerCase()==='n')panel('layers');
 if(e.key==='['||e.key===']')stepShot(e.key===']'?1:-1);
 if(e.key.toLowerCase()==='h')toggle();
 if(e.key.toLowerCase()==='a'&&!e.repeat)$('auto').click();
 if([' ','Enter','ArrowLeft','ArrowRight'].includes(e.key)){
  e.preventDefault();if($('ui').hidden)toggle();else stepPage(e.key==='ArrowLeft'?-1:1);
 }
};
for(const b of document.querySelectorAll('[data-page=assets]'))b.hidden=!catalog.items.length;
initHome();
if(catalog.items.length&&(catalog.complete||location.hash==='#assets'))panel('assets');
