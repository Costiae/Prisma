// Image review uses stable asset identities, independent of camera placement.
const assetKinds={pose:'立绘差分',background:'背景',cg:'事件 CG',layer:'原始图层',image:'其他图像'};
const inspection={
 kind:Object.keys(assetKinds).find(k=>catalog.items.some(x=>x.kind===k))||'pose',actor:'',filter:'',search:'',base:'',item:null,
 mode:'single',paper:'slate',zoom:'fit',page:0
};
const assetNotes=new Map(), assetKey=storeKey+'.images';
try{for(const [k,v] of JSON.parse(localStorage.getItem(assetKey)||'[]'))assetNotes.set(k,v)}catch{}
function persistAssets(){
 try{localStorage.setItem(assetKey,JSON.stringify([...assetNotes]));return true}catch{return false}
}
function assetLabel(item){return [item.name,item.title].filter(Boolean).join(' · ')}
function listAssets(){
 const s=inspection;
 return catalog.items.filter(x=>x.kind===s.kind&&(!s.actor||x.actor===s.actor)
  &&(!s.filter||(s.filter==='notes'?assetNotes.has(x.id):!x.uses.length))
  &&[assetLabel(x),x.actor,...x.layers.map(r=>r.file)].join(' ').toLowerCase().includes(s.search.trim().toLowerCase()));
}
function assetButton(parent,label,fn,cls=''){
 const b=el('button',parent,label);b.onclick=fn;b.className=cls;return b
}
function assetSelect(parent,label,options,value,fn){
 const s=el('select',parent);s.ariaLabel=label;
 for(const [id,name] of options)s.add(new Option(name,id));
 s.value=value;s.onchange=()=>fn(s.value);
 return s
}
function assetControls(bar){
 assetSelect(bar,'预览底色',[['slate','深灰底'],['light','浅色底'],['dark','黑色底'],['alpha','透明网格']],inspection.paper,v=>{
  inspection.paper=v;$('body').dataset.paper=v;
 });
}
function reviewAssets(bar){
 const file=el('input',bar);file.type='file';file.accept='.json';file.hidden=true;
 const status=el('small',bar);status.role='status';
 assetButton(bar,'导入批注',()=>file.click());
 assetButton(bar,'导出批注',()=>{
  const comments=catalog.items.filter(x=>assetNotes.has(x.id)).map(x=>({
   id:x.id,kind:x.kind,actor:x.actor,title:x.title,note:assetNotes.get(x.id),
   layers:x.layers,uses:x.uses
  }));
  download('asset-review.json',{version:1,project,type:'asset-review',comments});
 },'primary');
 file.onchange=async()=>{
  try{
   const d=JSON.parse(await file.files[0].text());
   if(d.type!=='asset-review'||d.version!==1||d.project!==project||!Array.isArray(d.comments)||
     !d.comments.every(c=>c&&typeof c.id==='string'&&typeof c.note==='string'))throw Error();
   const ids=new Set(catalog.items.map(x=>x.id));
   const valid=d.comments.filter(c=>ids.has(c.id)&&c.note.trim());
   if(valid.some(c=>assetNotes.has(c.id)&&assetNotes.get(c.id)!==c.note)&&!confirm('覆盖相同资产的本机批注？'))return;
   for(const c of valid)assetNotes.set(c.id,c.note);
   const saved=persistAssets();
   panel('assets');
   $('body').querySelector('[role=status]').textContent='导入 '+valid.length+' 条，跳过 '+(d.comments.length-valid.length)+' 条'+(saved?'':'，仅本次有效');
  }catch{status.textContent='文件格式或作品编号不匹配'}
  finally{file.value=''}
 };
}
// Draw in the declared sprite coordinate system. The stage uses a separate camera transform.
async function assetCanvas(item,thumbnail=false){
 const parts=await Promise.all(item.layers.map(async layer=>{
  const img=new Image();img.src=src(layer.file,catalog);
  try{await img.decode()}catch{throw Error('解码失败 · '+layer.file)}
  return {img,...layer}
 }));
 const canvas=document.createElement('canvas');
 const [w,h]=item.size||[parts[0].img.naturalWidth,parts[0].img.naturalHeight];
 if(!thumbnail&&w*h>33554432)throw Error('画布过大，请直接核对源图');
 const scale=thumbnail?Math.min(1,720/Math.max(w,h)):1;
 canvas.width=Math.round(w*scale)||1;canvas.height=Math.round(h*scale)||1;
 const ctx=canvas.getContext('2d');
 ctx.scale(canvas.width/w,canvas.height/h);
 const warnings=[];
 for(const {img,file,at:[x,y]} of parts){
  if(img.naturalWidth+x>w||img.naturalHeight+y>h)warnings.push('超出画布 · '+file);
  ctx.drawImage(img,x,y);
 }
 return {canvas,w,h,warnings}
}
function inspectAsset(item,pan=null){
 inspection.pan=pan;
 inspection.item=item;
 const series=comparisonSet(item);
 if(!series.some(x=>x.id===inspection.base))inspection.base=(series.find(x=>x!==item)||item).id;
 panel('assets');
}
function comparisonSet(item){
 return catalog.items.filter(x=>x.kind===item.kind&&x.actor===item.actor);
}
function inspector(body){
 const s=inspection;
 body.dataset.paper=s.paper;
 const shell=el('div',body);shell.className='inspector';
 if(s.item){assetDetail(shell,s.item);return}
 const heading=el('div',shell);heading.className='assetBar';
 el('h2',heading,'图像资产');
 el('small',heading,catalog.complete?'完整登记表 · 含未出场素材':'试读版 · 仅出场素材');
 reviewAssets(heading);
 const tabs=el('div',shell);tabs.className='assetBar assetTabs';
 for(const [key,label] of Object.entries(assetKinds)){
  const count=catalog.items.filter(x=>x.kind===key).length;
  if(count)assetButton(tabs,label+'　'+count,()=>{
   Object.assign(s,{kind:key,actor:'',search:'',filter:'',page:0});panel('assets')
  },s.kind===key?'active':'');
 }
 const bar=el('div',shell);bar.className='assetBar';
 if(s.kind==='pose'){
  const actors=new Map(catalog.items.filter(x=>x.actor).map(x=>[x.actor,x.name]));
  assetSelect(bar,'选择角色',[['','全部角色'],...actors],s.actor,v=>{s.actor=v;update()});
 }
 assetSelect(bar,'出场与批注',[['','全部状态'],['unused','未出场'],['notes','有批注']],s.filter,v=>{s.filter=v;update()});
 const input=el('input',bar);input.type='search';input.placeholder='搜索名称或路径';input.ariaLabel=input.placeholder;input.value=s.search;
 input.oninput=()=>{s.search=input.value;update()};
 assetControls(bar);
 const nav=el('div',bar);nav.className='assetBar assetPager';
 const grid=el('div',shell);grid.className='assetsGrid '+s.kind;
 function update(reset=true){
  if(reset)s.page=0;
  const items=listAssets(),pages=Math.max(1,Math.ceil(items.length/12));
  s.page=Math.min(pages-1,Math.max(s.page,0));
  nav.replaceChildren();grid.replaceChildren();
  el('small',nav,items.length+' 项　'+(s.page+1)+' / '+pages);
  assetButton(nav,'上一页',()=>{s.page--;update(false)}).disabled=!s.page;
  assetButton(nav,'下一页',()=>{s.page++;update(false)}).disabled=s.page>=pages-1;
  if(!items.length)el('p',grid,'没有匹配的素材，请调整筛选条件。');
  for(const item of items.slice(s.page*12,s.page*12+12)){
   const card=assetButton(grid,'',()=>inspectAsset(item),'assetCard');
   const img=el('div',card);img.className='assetPaper';
   const caption=el('div',card);caption.className='assetCaption';
   el('strong',caption,(assetNotes.has(item.id)?'●　':'')+assetLabel(item));
   const detail=el('small',caption,item.uses.length?item.uses.length+' 段出场':'未出场');
   assetCanvas(item,true).then(({canvas,w,h,warnings})=>{
    if(!card.isConnected)return;
    img.append(canvas);
    detail.textContent+='　·　'+w+' × '+h;
    if(warnings.length)el('small',caption,warnings.join(' / ')).className='alert';
   }).catch(e=>el('small',caption,e.message).className='alert');
  }
 }
 update(false);
}
// Resolve the exact line, including named expressions that share source pixels.
const lineNumbers=new Map(lines.map((l,i)=>[l.id,i]));
function shotAssets(parent,i){
 const choices=catalog.items.filter(x=>x.kind!=='layer'&&x.uses.some(u=>
  lineNumbers.get(u.first)<=i&&i<=lineNumbers.get(u.last)));
 if(!choices.length)return;
 const pick=assetSelect(parent,'检查本镜素材',[['','检查本镜素材…'],...choices.map(x=>[x.id,assetLabel(x)])],'',id=>{
  const item=choices.find(x=>x.id===id);
  if(!item)return;
  Object.assign(inspection,{kind:item.kind,actor:item.actor||'',filter:'',search:'',mode:'single',page:0});
  inspection.page=Math.floor(listAssets().indexOf(item)/12);
  inspectAsset(item)
 });
 pick.style.maxWidth='100%';
}
function stepAsset(dir){
 const list=listAssets(),item=inspection.item;
 const choices=item.kind==='pose'&&inspection.mode!=='single'?list.filter(x=>x.actor===item.actor):list;
 const i=choices.indexOf(item);
 if(i<0||!choices.length)return;
 const next=choices[(i+dir+choices.length)%choices.length];
 const view=$('body').querySelector('.assetView');
 const pan=next.actor===item.actor&&item.kind==='pose'?[view.scrollLeft,view.scrollTop]:null;
 inspection.page=Math.floor(list.indexOf(next)/12);inspectAsset(next,pan)
}
function inspectKey(e){
 if(!inspection.item||e.isComposing)return;
 if(e.key==='Escape'){e.preventDefault();inspection.item=null;panel('assets');return}
 if(e.target.closest('input,textarea,select'))return;
 if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();stepAsset(e.key==='ArrowLeft'?-1:1)}
}
$('panel').oncancel=e=>{
 if($('panel').dataset.tab==='assets'&&inspection.item){
  e.preventDefault();inspection.item=null;panel('assets')
 }
};
function assetDetail(shell,item){
 const s=inspection,series=comparisonSet(item);
 const top=el('div',shell);top.className='assetBar';
 assetButton(top,'‹ 全部资产',()=>{s.item=null;panel('assets')});
 el('h2',top,assetLabel(item));
 assetButton(top,'← 上一张',()=>stepAsset(-1));
 assetButton(top,'下一张 →',()=>stepAsset(1));
 reviewAssets(top);
 const wrap=el('div',shell);wrap.className='assetLayout';
 const left=el('div',wrap),aside=el('aside',wrap);
 const bar=el('div',left);bar.className='assetBar';
 if(series.length>1){
  el('small',bar,'基准');
  assetSelect(bar,'对比基准',series.map(x=>[x.id,x.title]),s.base,v=>{s.base=v;render()});
  const modeSelect=assetSelect(bar,'对比方式',[['single','单图'],['pair','并排'],['wipe','滑动对比'],['diff','变化区域']],s.mode,v=>{s.mode=v;render();modeSelect.blur()});
 }
 assetSelect(bar,'缩放',[['fit','适应窗口'],['1','原始大小'],['2','放大 2 倍']],s.zoom,v=>{s.zoom=v;render()});
 assetControls(bar);
 const view=el('div',left);view.className='assetView assetPaper';
 const info=el('div',left);info.className='assetInfo';
 const tools=el('div',aside);tools.className='assetBar';
 el('strong',tools,'资产批注');
 const note=el('textarea',aside);note.ariaLabel='资产批注';note.placeholder='标记这张素材的问题，所有使用位置共用。';note.value=assetNotes.get(item.id)||'';
 const status=el('small',aside,'按资产保存到本机');
 note.oninput=()=>{
  if(note.value.trim())assetNotes.set(item.id,note.value);else assetNotes.delete(item.id);
  status.textContent=persistAssets()?'已保存到本机':'未能保存，请导出批注'
 };
 el('h3',aside,'使用位置　'+item.uses.length);
 if(item.uses.length){
  const pick=assetSelect(aside,'跳转位置',item.uses.map(r=>[r.first,sceneName(lines[locationOf(r.first)])+'　'+r.first+(r.last===r.first?'':' → '+r.last)]),item.uses[0].first,()=>{});
  const context=el('p',aside);
  pick.onchange=()=>context.textContent=lines[locationOf(pick.value)].text;
  pick.onchange();
  assetButton(aside,'在正文中查看　↗',()=>{
   if(returnPage===null)returnPage=index;
   $('titlePage').textContent='‹ 结束预览';go(locationOf(pick.value))
  },'primary');
 }else el('small',aside,'未在实际画面中出场');
 el('h3',aside,'源图与偏移');
 for(const layer of item.layers){
  const b=assetButton(aside,layer.file+'　('+layer.at.join(', ')+')',()=>{
   const raw=catalog.items.find(x=>x.kind==='layer'&&x.layers[0].file===layer.file);
   if(raw&&raw!==item){
    Object.assign(s,{kind:'layer',actor:'',search:'',filter:'',mode:'single'});inspectAsset(raw)
   }
  },'assetPath');
  b.disabled=item.kind!=='pose';
 }
 let revision=0;
 async function render(){
  const version=++revision,pan=s.pan||[view.scrollLeft,view.scrollTop];s.pan=null;
  view.replaceChildren();info.replaceChildren();tools.querySelector('a')?.remove();
  const mode=series.length>1?s.mode:'single';
  const ref=series.find(x=>x.id===s.base);
  try{
   const current=await assetCanvas(item);
   if(version!==revision||!view.isConnected)return;
   const {canvas,w,h,warnings}=current;
   const link=el('a',tools,'保存 PNG');
   link.download=assetLabel(item).replace(/[\\/:*?"<>|]/g,'_')+'.png';
   link.href='#';link.onclick=()=>{link.href=canvas.toDataURL()};
   el('small',info,w+' × '+h+'　·　'+item.title);
   if(warnings.length)el('small',info,warnings.join(' / ')).className='alert';
   const group=el('div',view);group.className='assetGroup';
   const show=c=>{
    if(s.zoom==='fit')c.style.maxWidth=mode==='pair'?'50%':'100%';
    else{c.style.width=c.width*Number(s.zoom)+'px';c.style.maxHeight='none'}
    group.append(c);
   };
   if(mode==='single'){show(canvas);return}
   const a=await assetCanvas(ref);
   if(version!==revision||!view.isConnected)return;
   if(ref===item)el('small',info,'当前即基准，左右键切换差分。');
   if(a.w!==w||a.h!==h){
    el('small',info,'画布尺寸不同，基准为 '+a.w+' × '+a.h+'，不拉伸对齐。').className='alert';
    if(mode!=='pair'){show(canvas);return}
   }
   if(mode==='pair'){show(a.canvas);show(canvas);el('small',info,'左为基准，右为当前。');return}
   const out=document.createElement('canvas');out.width=w;out.height=h;
   const g=out.getContext('2d');show(out);
   if(mode==='wipe'){
    const slider=el('input',info);slider.type='range';slider.ariaLabel='左基准，右当前';slider.value=50;
    slider.oninput=()=>{
     const cut=Math.round(w*slider.value/100);g.clearRect(0,0,w,h);
     g.drawImage(a.canvas,0,0);g.clearRect(cut,0,w-cut,h);
     g.drawImage(canvas,cut,0,w-cut,h,cut,0,w-cut,h);
     g.fillStyle='#68f3dc';g.fillRect(cut,0,Math.max(1,w/600),h)
    };
    slider.oninput();return
   }
   const first=a.canvas.getContext('2d').getImageData(0,0,w,h).data;
   const result=canvas.getContext('2d').getImageData(0,0,w,h),pixels=result.data;
   let changed=0;
   for(let i=0;i<pixels.length;i+=4){
    let delta=Math.abs(first[i+3]-pixels[i+3]);
    for(let k=i;k<i+3;k++)delta=Math.max(delta,Math.abs(first[k]*first[i+3]-pixels[k]*pixels[i+3])/255);
    if(delta>=12){pixels[i]=255;pixels[i+1]=124;pixels[i+2]=80;pixels[i+3]=255;changed++}
    else pixels[i+3]*=.26;
   }
   g.putImageData(result,0,0);
   el('small',info,'橙色为预乘颜色或透明度变化 ≥ 12 / 255 的区域，共 '+changed.toLocaleString()+' 像素。');
  }catch(e){el('p',info,e.message).className='alert'}
  finally{if(version===revision&&view.isConnected)view.scrollTo(...pan)}
 }
 render();
}
