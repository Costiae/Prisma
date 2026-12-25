// Only the work chooses its key art and scene shortcuts.
let returnPage=null;
function initHome(){
 const cover=lines[locationOf(player.cover)]||lines[0];
 const actors=Object.entries(cover.actors);
 const portrait=actors.length===1&&typeof actors[0][1]==='object';
 compose($('cover'),portrait?{...cover,actors:{[actors[0][0]]:{...actors[0][1],pos:[.736,.015],height:1.34}}}:cover);
 $('bookTitle').textContent=title;
 if(player.titleBreak&&Array.from(title).length>player.titleBreak){
  const chars=Array.from(title);
  $('bookTitle').replaceChildren();
  el('span',$('bookTitle'),chars.slice(0,player.titleBreak).join(''));
  $('bookTitle').append(chars.slice(player.titleBreak).join(''));
 }
 $('editionLabel').textContent='◆　'+new Set(lines.map(l=>l.chapter)).size+' 章　 /　'+new Set(lines.map(l=>l.scene)).size+' 个场景';
 const picks=$('picks');
 refreshTour();
 $('voiceTour').onclick=()=>{
  const pages=voicedPages();
  if(!pages.length)return;
  if(!enabled||!gain.voice){notice('请先开启声音和配音音量');panel('mix');return}
  returnPage=index;tour=pages;auto=true;
  $('titlePage').textContent='‹ 结束连听';
  go(pages[0]);
 };
 for(const [id,label] of Object.entries(player.highlights||{})){
  const i=locationOf(id),l=lines[i];
  const b=el('button',picks),thumb=el('span',b);thumb.className='stage';
  compose(thumb,l);
  const cue=lines.slice(i,i+12).findIndex(l=>l.music);
  el('small',b, cue>0?'再翻 '+cue+' 页入乐':'场景试听');
  el('strong',b,label+'　▷');
  b.onclick=()=>{
   returnPage=index;
   $('titlePage').textContent='‹ 结束试听';
   go(i);
  };
 }
 $('home').onclick=e=>e.stopPropagation();
 $('titlePage').onclick=showHome;
 $('resume').onclick=()=>go(index);
 $('audioStart').onclick=()=>{enabled=!enabled;reportSound()};
 enabled=true;
 try{enabled=localStorage.getItem(storeKey+'.enabled')!=='off'}catch{}
 showHome();
}
function reportSound(){
 $('audioStart').textContent=enabled?'♪　声音开启':'声音关闭';
 $('audioStart').setAttribute('aria-pressed',String(enabled));
 $('sound').textContent=enabled?'♪ 开':'声音关';
 try{localStorage.setItem(storeKey+'.enabled',enabled?'on':'off')}catch{}
}
function showHome(){
 tour=null;
 auto=false;clearTimeout(tick);stopPreview();
 const keep=enabled;
 enabled=false;
 if(bgm||voice||effects.size||fading.size)listen();
 enabled=keep;reportSound();
 if(returnPage!==null){index=returnPage;returnPage=null}
 $('titlePage').textContent='‹ 首页';
 $('ui').hidden=true;
 $('home').hidden=false;
 $('resume').textContent=index?'继续阅读　 ▸':'开始阅读　 ▸';
 if(index)el('small',$('resume'),sceneName(row())+'　'+(index+1)+' / '+lines.length);
}
