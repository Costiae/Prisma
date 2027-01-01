// The reader and contact sheet share exactly the same layer placement.
function compose(parent,l,register=()=>{}){
 function picture(box,file,label){
  const img=el('img',box);img.alt=label;
  img.onerror=()=>{img.className='missing';img.alt='丢失 · '+file};
  register(label+' · '+file,img);
  return img;
 }
 if(l.background)picture(parent,l.background,'背景').src=src(l.background,l);
 for(const [actor,pose] of Object.entries(l.actors)){
  const label=player.actors?.[actor]||actor;
  if(typeof pose==='string'){
   const img=picture(parent,pose,label);img.className='single';img.src=src(pose,l);continue
  }
  const box=el('div',parent), [w,h]=pose.size, [x,y]=pose.pos??[.5,0], scale=pose.height??1;
  box.className='actor';
  box.style.cssText='--anchor:'+x*100+'%;left:'+x*100+'%;top:'+y*100+'%;height:'+scale*100+'%;aspect-ratio:'+w+'/'+h;
  for(const layer of pose.layers){
   const img=picture(box,layer.file,label);
   img.style.left=100*layer.at[0]/w+'%';img.style.top=100*layer.at[1]/h+'%';
   img.style.visibility='hidden';
   img.onload=()=>{
    img.style.width=100*img.naturalWidth/w+'%';img.style.visibility='';
    if(layer.at[0]+img.naturalWidth>w||layer.at[1]+img.naturalHeight>h){
     parent.classList.add('cropped');parent.title=layer.file+' 超出角色画布';
    }
   };
   img.onerror=()=>{img.style.visibility='';parent.classList.add('cropped');parent.title='无法解码 '+layer.file};
   img.src=src(layer.file,l);
  }
 }
 parent.classList.toggle('pair',Object.keys(l.actors).length===2);
 parent.classList.toggle('event',!!meta(l).event);
}
const shots=[], which=[];
function shotKey(l){return JSON.stringify([l.scene,l.background,l.actors,meta(l).particles||0,!!meta(l).center,!!meta(l).event])}
let previousKey;
lines.forEach((l,i)=>{
 const key=shotKey(l);
 if(previousKey!==key){shots.push({i,l});previousKey=key}
 which.push(shots.length-1);
});
let rendered=-1;
function stage(prev){
 const l=row(),stage=$('stage'),v=meta(l);
 if(rendered!==which[index]){
  layers.length=0;stage.replaceChildren();
  compose(stage,l,(label,img)=>layers.push([label,img]));
  rendered=which[index];
 }
 const fx=$('particles'),n=v.particles||0;
 if(fx.childElementCount!==n*26){
  fx.replaceChildren();
  for(let i=0;i<n*26;i++){
   const mote=el('i',fx);
   mote.style.cssText='left:'+(i*37%99)+'%;top:'+(i*73%113)+'%;animation-duration:'+(6+i%6)+'s;animation-delay:-'+(i*.81)+'s';
  }
 }
 if(v.event&&l.background!==prev.background&&!matchMedia('(prefers-reduced-motion:reduce)').matches){
  $('pane').animate([{opacity:0},{opacity:0,offset:.64},{opacity:1}],{duration:1250});
 }else for(const a of $('pane').getAnimations())a.cancel();
}
function stepShot(delta){
 const s=shots[which[index]+delta];
 if(s)go(s.i);
}
const filters={actor:'',scene:'',mode:'',page:0};
function board(body){
 const intro=el('div',body);intro.className='intro';
 el('h2',intro,'演出审查');
 el('small',intro,'每次画面变化取一帧。点图回到正文，按 [ 或 ] 前后切换镜头。');
 const toolbar=el('div',body);toolbar.className='toolbar';
 function select(field,label,list){
  const s=el('select',toolbar);s.ariaLabel=label;
  s.add(new Option(label,''));
  for(const [key,text] of list)s.add(new Option(text,key));
  s.value=filters[field];s.onchange=()=>{filters[field]=s.value;filters.page=0;render()};
 }
 select('scene','全部场景',new Map(shots.map(({l})=>[l.scene,l.scene+'　'+sceneName(l)])));
 const ids=new Set(shots.flatMap(({l})=>Object.keys(l.actors)));
 select('actor','全部角色',Array.from(ids,id=>[id,player.actors?.[id]||id]));
 select('mode','全部画面',[['poses','角色差分'],['sets','背景原图'],['event','事件 CG'],['empty','无立绘'],['cast','有立绘'],['notes','有意见']]);
 const nav=el('div',body);nav.className='pager';
 const grid=el('div',body);grid.className='grid';
 function mini(parent,label,fn,cls=''){const b=el('button',parent,label);if(cls)b.className=cls;b.onclick=fn;return b}
 const upload=el('input',toolbar);upload.type='file';upload.accept='.json';upload.hidden=true;
 mini(toolbar,'导入意见',()=>upload.click());
 mini(toolbar,'导出意见',exportNotes);
 const message=el('small',toolbar);message.role='status';
 upload.onchange=async()=>{
  try{
   const d=JSON.parse(await upload.files[0].text());
   if(d.version!==1||d.project!==project||!Array.isArray(d.comments)||
      !d.comments.every(c=>c&&typeof c.id==='string'&&typeof c.note==='string'))throw Error();
   const valid=d.comments.filter(c=>locationOf(c.id)>=0&&c.note.trim());
   if(!valid.length){message.textContent='没有可匹配的台词';return}
   if(valid.some(c=>notes.has(c.id)&&notes.get(c.id)!==c.note)&&!confirm('用导入意见覆盖同一台词上的本机意见？'))return;
   for(const c of valid)notes.set(c.id,c.note);
   const stored=save();
   updateNoteIndicators();
   Object.assign(filters,{scene:'',actor:'',mode:'notes',page:0});
   for(const [i,key] of ['scene','actor','mode'].entries())toolbar.querySelectorAll('select')[i].value=filters[key];
   render();
   message.textContent='已匹配 '+valid.length+' 条，跳过 '+(d.comments.length-valid.length)+' 条'+(stored?'':'，仅本次有效');
  }catch{message.textContent='无法导入，请检查意见文件与作品编号'}
  finally{upload.value=''}
 };
 function render(){
  let list=shots.filter(({l,i},s)=>{
   if(filters.actor&&!Object.hasOwn(l.actors,filters.actor)||filters.scene&&l.scene!==filters.scene)return false;
   const has=Object.keys(l.actors).length>0;
   if(filters.mode==='notes')return lines.slice(i,shots[s+1]?.i).some(line=>notes.has(line.id));
   if(filters.mode==='poses')return has;
   if(filters.mode==='sets')return !!l.background;
   return !filters.mode || (filters.mode==='event'?meta(l).event:filters.mode==='cast'?has:!has);
  });
  const gallery=['poses','sets'].includes(filters.mode);
  if(gallery){
   const assets=new Map();
   function collect(key,entry){
    if(!assets.has(key))assets.set(key,{...entry,uses:[]});
    assets.get(key).uses.push(entry.i);
   }
   for(const {l,i} of list){
    if(filters.mode==='sets'){
     collect(l.background,{l,i,title:player.backgrounds?.[l.background]||l.background,file:l.background,
       preview:{...l,actors:{}}});
    }else for(const [id,pose] of Object.entries(l.actors)){
     if(filters.actor&&filters.actor!==id)continue;
     const single=typeof pose==='string';
     const file=single?pose:pose.layers.at(-1)?.file;
     const key=JSON.stringify([id,single?pose:pose.layers,single?null:pose.size]);
     const front=single?pose:{...pose,pos:[.5,.02],height:1.48};
     collect(key,{l,i,title:player.actors?.[id]||id,file,preview:{...l,background:null,actors:{[id]:front}}});
    }
   }
   list=[...assets.values()].sort((a,b)=>a.title.localeCompare(b.title));
  }
  const pages=Math.max(1,Math.ceil(list.length/12));
  filters.page=Math.max(0,Math.min(filters.page,pages-1));
  nav.replaceChildren();grid.replaceChildren();
  el('small',nav,list.length+(gallery?' 项素材':' / '+shots.length+' 镜头')+'　·　第 '+(filters.page+1)+' / '+pages+' 页');
  mini(nav,'上一组',()=>{filters.page--;render()}).disabled=!filters.page;
  mini(nav,'下一组',()=>{filters.page++;render()}).disabled=filters.page>=pages-1;
  $('body').scrollTop=0;
  if(!list.length)el('p',grid,filters.mode==='notes'?'没有匹配的意见。阅读中按 N 或点「审查」写意见，或在这里导入 review.json。':'没有匹配的画面，请调整筛选条件。');
  for(const {l,i,preview,title,file,uses} of list.slice(filters.page*12,filters.page*12+12)){
   const card=el('article',grid);
   const view=mini(card,'',()=>go(i),'stage still');view.style.aspectRatio=width+'/'+height;
   view.title='跳到 '+l.id;compose(view,preview||l);
   const details=el('div',card);
   if(preview){
    el('strong',details,title+'　·　'+uses.length+' 个镜头');
    el('small',details,file);
    const pick=el('select',details);pick.ariaLabel='使用位置';
    for(const j of uses)pick.add(new Option(lines[j].id+'　'+sceneName(lines[j]),j));
    pick.style.maxWidth='100%';
    pick.onchange=()=>{view.title='跳到 '+lines[pick.value].id};
    view.onclick=()=>go(Number(pick.value));
    mini(details,'拆层 / 标记',()=>{go(Number(pick.value));openDock()},'cardAction');
    continue;
   }
   const end=shots[which[i]+1]?.i??lines.length;
   const feedback=lines.slice(i,end).filter(r=>notes.has(r.id));
   el('strong',details,sceneName(l)+'　'+(meta(l).event?'CG':Object.keys(l.actors).map(a=>player.actors?.[a]||a).join(' / ')));
   el('small',details,l.id+'　·　'+(end-i)+' 页　'+(player.backgrounds?.[l.background]||l.background||'空景'));
   el('p',details,(l.speaker?l.speaker+'　':'')+l.text);
   mini(details,'拆层 / 标记',()=>{go(i);openDock()},'cardAction');
   shotAssets(details,i);
   for(const item of feedback)mini(details,'● '+item.id+'　'+notes.get(item.id),()=>{go(locationOf(item.id));openDock()},'noteChip');
  }
 }
 render();
}
