// Only the work chooses its key art and scene shortcuts.
let returnPage=null;
function initHome(){
 const cover=lines[locationOf(player.cover)]||lines[0];
 const actors=Object.entries(cover.actors);
 const portrait=actors.length===1&&typeof actors[0][1]==='object';
 compose($('cover'),portrait?{...cover,actors:{[actors[0][0]]:{...actors[0][1],pos:[.68,.02],height:1.28}}}:cover);
 $('bookTitle').textContent=title;
 if(player.titleBreak&&Array.from(title).length>player.titleBreak){
  const chars=Array.from(title);
  $('bookTitle').replaceChildren();
  el('span',$('bookTitle'),chars.slice(0,player.titleBreak).join(''));
  $('bookTitle').append(chars.slice(player.titleBreak).join(''));
 }
 const picks=$('picks');
 refreshTour();
 $('voiceTour').onclick=()=>{
  const pages=voicedPages();
  if(!pages.length)return;
  if(!enabled||!gain.voice){notice('请先开启声音和配音音量');panel('mix');return}
  returnPage=index;tour=pages;auto=true;
  setPreviewMode('结束连听');
  go(pages[0]);
 };
 for(const [id,label] of Object.entries(player.highlights||{})){
  const i=locationOf(id),l=lines[i];
  const b=el('button',picks),thumb=el('span',b);thumb.className='stage';
  compose(thumb,l);
  const cue=lines.slice(i,i+12).findIndex(l=>l.music);
  el('small',b,cue>0?'再翻 '+cue+' 页入乐':'场景试听');
  el('strong',b,label);
  b.onclick=()=>{
   returnPage=index;
   setPreviewMode('结束试听');
   go(i);
  };
 }
 $('home').onclick=e=>e.stopPropagation();
 $('titlePage').onclick=returnToTitle;
 $('startBtn').onclick=()=>{returnPage=null;setPreviewMode('');go(0)};
 $('resume').onclick=()=>{returnPage=null;setPreviewMode('');go(index)};
 $('quitBtn').onclick=quitGame;
 $('exitReturn').onclick=()=>{$('exitVeil').hidden=true;showHome()};
 $('audioStart').onclick=()=>{enabled=!enabled;reportSound()};
 enabled=true;
 try{enabled=localStorage.getItem(storeKey+'.enabled')!=='off'}catch{}
 showHome();
}
function quitGame(){
 if(!confirm('确认退出？当前阅读进度与审稿意见已自动保存。'))return;
 save();
 stopPreview();
 auto=false;stopSkip();
 const keep=enabled;enabled=false;if(bgm||voice||effects.size||fading.size)listen();enabled=keep;
 try{window.close()}catch{}
 $('exitTitle').textContent=title;
 $('exitVeil').hidden=false;
}
function reportSound(){
 $('audioStartText').textContent=enabled?'声音开启':'声音关闭';
 $('audioStart').setAttribute('aria-pressed',String(enabled));
 $('sound').classList.toggle('muted',!enabled);
 $('soundText').textContent=enabled?'SOUND':'MUTED';
 try{localStorage.setItem(storeKey+'.enabled',enabled?'on':'off')}catch{}
}
function showHome(){
 closeDock();
 stopSkip();
 tour=null;
 lastBgmKey=null;
 showBgmBanner('');
 auto=false;clearTimeout(tick);stopPreview();
 const keep=enabled;
 enabled=false;
 if(bgm||voice||effects.size||fading.size)listen();
 enabled=keep;reportSound();
 if(returnPage!==null){index=returnPage;returnPage=null}
 setPreviewMode('');
 $('ui').hidden=true;
 $('hiddenHint').hidden=true;
 $('exitVeil').hidden=true;
 $('home').hidden=false;
 const hasProgress=index>0||quickSaves.length>0||Object.keys(saves).length>0;
 $('resume').disabled=!hasProgress;
 $('resumeMeta').hidden=!index;
 if(index)$('resumeMeta').textContent='上次读至：'+sceneName(row())+'  ('+(index+1)+' / '+lines.length+')';
}
