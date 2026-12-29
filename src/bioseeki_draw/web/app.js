// Inline MCP App. No application traffic outside the parent bridge.
const $ = id => document.getElementById(id);
const strings = {
  auto:['跟随系统','System'], history:['最近图稿','Recent'], start:['导入科研图，编辑后导出','Edit a scientific figure'],
  formats:['SVG、PNG、JPG 或 WebP · 单张最多 16 MiB','SVG, PNG, JPG or WebP · Up to 16 MiB each'],
  drop:['也可拖入多张图，排成论文组图','Drop several files to build a multi-panel figure'],
  local:['本机处理','On-device processing'], ocr:['识别图片文字','Recognize text'],
  open:['导入','Import'], new:['新建画布','New canvas'], try:['打开示例 →','Try example →'], example:['示例 · 粒子扩散示意图','Example · Particle diffusion'],
  pin:['引用图稿','Attach'], compose:['组图','Arrange'], undo:['撤销','Undo'],redo:['重做','Redo'],
  text:['添加文字','Add text'], circle:['添加圆形','Add circle'], rect:['添加矩形','Add rectangle'], arrow:['添加箭头','Add arrow'],
  smaller:['缩小','Zoom out'],fit:['适应画布','Fit to view'],larger:['放大','Zoom in'],
  original:['原图','Source'], replay:['回放','Replay'], stop:['停止','Stop'], color:['修改颜色','Change color'],
  content:['文字内容','Label text'],trash:['移除所选图形','Remove selection'], done:['完成','Done'],
  labels:['校对文字','Review text'],save:['存为新版','Save revision'],pptx:['导出 PPTX','Export PPTX'],
  warning:['请对照原图核对文字、单位和图形。存疑内容保留为轮廓。','Check labels, units and shapes against the original. Uncertain lettering stays outlined.'],
  connecting:['正在连接绘图面板…','Connecting to the panel…'],convert:['无法转换。请检查文件，或改用纯矢量 SVG。','Could not convert. Check the file or use a plain vector SVG.'],
  svg:['请使用仅含文字和基本图形的独立 SVG，展开滤镜、链接和嵌入图片后再导入。','Use a plain vector SVG. Expand effects and remove links and embedded images.'],
  format:['请选择支持的图片格式。','Choose a supported image format.'],size:['文件太大或为空。每张限 16 MiB、1600 万像素。','Empty or oversized file. Limit: 16 MiB and 16 megapixels.'],
  missing:['找不到图稿，请重新导入。','Figure not found. Please import it again.'],error:['无法连接绘图服务，请重新打开面板。','Could not connect. Reopen the panel.'],
  reading:['本机识别文字并提取图形…','Reading labels and tracing shapes locally…'],waiting:['正在处理…','Working…'],
  empty:['暂无图稿。导入或打开示例即可开始。','Import a figure or try the example to get started.'],
  review:['点击图中文字或形状即可编辑，拖动可调整位置。','Select a label or shape to edit it. Drag to move.'],
  noText:['未发现可编辑文字，可使用文字工具手动标注。','No editable text found. Add a label with the text tool.'],
  confirm:['保存修改后继续？取消会保留当前画布。','Save your edits and continue? Cancel to keep editing.'],
  close:['关闭','Close'],saved:['已保存到','Saved to'],version:['已存入最近图稿','Saved to Recent'],
  attached:['已引用到当前草稿，请发送前核对。','Attached to the current draft. Review before sending.'],
  attachFail:['客户端没有确认收到引用。可将此编号交给 Agent','The host did not confirm attachment. Reference ID'],
  layout:['按选择顺序排列 2–6 张图稿','Pick 2–6 figures in panel order'], cols:['列','columns'],
  create:['生成组图','Create figure'],label:['标签','Label'],replayFail:['该图暂时无法回放。','Could not replay this figure.'],
  ocrError:['本机识别未完成。请检查安装，或取消识别文字以保留轮廓。','OCR failed. Check the installation or turn off recognition to keep outlines.'],
  saveFail:['保存失败，请检查项目文件夹。','Could not save. Check the project folder.'],
  noHost:['请在已安装 BioSeeki Draw 的客户端里打开。','Open BioSeeki Draw in a connected client.'],
  imported:['新图已存入最近图稿。当前修改未被覆盖。','New figure in Recent. Your active edits were kept.']
};
const icons = {
  history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',globe:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',folder:'M2 19V5h8l2 3h9v3M2 20l3-9h17l-3 9Z',
  plus:'M5 12h14m-7-7v14', minus:'M5 12h14',grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  quote:'M4 6h6v6l-4 6M14 6h6v6l-4 6',undo:'M8 4 3 9l5 5M3 9h11a6 6 0 0 1 0 12',redo:'M16 4l5 5-5 5m5-5H10a6 6 0 1 0 0 12',
  text:'M4 7V4h16v3M12 4v16m-4 0h8',circle:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0',rect:'M3 5h18v14H3Z',
  arrow:'M4 20 20 4M9 4h11v11',compare:'M3 4h18v16H3zM12 2v20M3 16l5-5 4 4',play:'M6 4v16l14-8Z',
  trash:'M4 6h16M6 6l1 15h10l1-15M10 3h4M10 10v7m4-7v7',check:'M4 12l5 5L20 6',
  download:'M12 3v13m-5-5 5 5 5-5M4 20h16',shield:'M12 2 4 5v7q1 7 8 10 7-3 8-10V5ZM8 12l3 3 5-6',close:'M5 5l14 14M5 19 19 5'
};
for(const node of document.querySelectorAll('[data-icon]')){
  const icon=svgNode('svg',{viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.7,'stroke-linejoin':'round','stroke-linecap':'round',class:'icon','aria-hidden':'true'});
  icon.append(svgNode('path',{d:icons[node.dataset.icon]}));node.prepend(icon);
}
for(const n of document.querySelectorAll('button[data-i]'))n.append(document.createElement('span'));
const meta=document.querySelector('meta[name="bioseeki_draw-language"]'), panel=document.querySelector('meta[name="draw-host"]').content;
let zh=false, host={}, seq=0, current=null, state={items:[]}, activeEvent, zoom=1, drawing=null, selected=null;
let past=[],future=[],dirty=false, playing, waiting=false, originalUrl, dragging;
const pending=new Map(), t=key=>strings[key]?.[zh?0:1] || key;
function localize(settings){
  const preference=settings.preference||'system';
  zh=/^zh/i.test(preference==='system'?settings.system||host.hostContext?.locale||navigator.language:preference);
  $('lang').value=preference; document.documentElement.lang=zh?'zh-CN':'en';
  for(const n of document.querySelectorAll('[data-i],[data-title]')){
    const s=t(n.dataset.i||n.dataset.title);
    if(n.dataset.i)(n.tagName==='BUTTON'?n.querySelector('span'):n).textContent=s;
    if(n.tagName==='BUTTON'||n.dataset.title){n.title=s;n.setAttribute('aria-label',s)}
  }
  $('notice').hidden=true;
  if(drawing) refresh();
}
localize({preference:meta?.content,system:meta?.dataset.system});
let noticeTimer;
function notice(message,error=false){
  clearTimeout(noticeTimer);
  if(!error)noticeTimer=setTimeout(()=>{$('notice').hidden=true},8500);
  $('notice').hidden=false;$('notice').classList.toggle('error',error);
  $('notice').querySelector('span').textContent=message;
}
$('dismiss').onclick=()=>{$('notice').hidden=true};
function send(packet){window.parent.postMessage({jsonrpc:'2.0',...packet},'*')}
function rpc(method,params){
  return new Promise((resolve,reject)=>{
    const id=++seq;
    const timer=setTimeout(()=>{pending.delete(id);reject(Error('error'))},method==='ui/initialize'?12000:180000);
    pending.set(id,packet=>{clearTimeout(timer);packet.error?reject(Error('error')):resolve(packet.result)});
    send({id,method,params});
  });
}
window.addEventListener('message', e=>{
  if(e.source!==window.parent||e.data?.jsonrpc!=='2.0')return;
  const p=e.data;
  if(p.method==='ping')return send({id:p.id,result:{}});
  if(p.method==='ui/resource-teardown')return send({id:p.id,result:{}});
  if(p.method==='ui/notifications/tool-result'&&p.params?.structuredContent?.event&&host.hostInfo) poll();
  if(!pending.has(p.id)||p.method)return;
  pending.get(p.id)(p);pending.delete(p.id);
});
async function call(name,payload={}){
  const result=await rpc('tools/call',{name:'app_'+name,arguments:{payload}});
  const v=result.structuredContent;
  if(result.isError||!v?.ok)throw Error(v?.error||'error');
  return v;
}
async function run(fn,key='waiting'){
  if(waiting)return;
  waiting=true;$('notice').hidden=true;$('busy').hidden=false;$('busy').querySelector('span').textContent=t(key);
  try{await fn()}catch(e){
    const code={ocr:'ocrError',save:'saveFail'}[e.message]||e.message;
    notice(t(Object.hasOwn(strings,code)?code:'convert'),true);
  }finally{waiting=false;$('busy').hidden=true}
}
const bind=(name,fn)=>{$(name).onclick=()=>run(fn)};
$('lang').onchange=()=>run(async()=>localize(await call('language',{preference:$('lang').value})));
async function receive(item,kind='svg'){
  const buffers=[];
  let offset=0,size;
  do{
    const r=await call('read',{key:item.key,kind,offset});
    const bytes=Uint8Array.from(atob(r.data),v=>v.charCodeAt(0));
    size=r.size;
    if(!bytes.length||size>16777216)throw Error('size');
    buffers.push(bytes);offset+=bytes.length;
  }while(offset<size);
  return new Blob(buffers,{type:kind==='svg'?'image/svg+xml':''});
}
async function upload(file,name,mode='editable'){
  if(!file?.size||file.size>16777216)throw Error('size');
  let offset=0,upload_id=null;
  while(offset<file.size){
    const bytes=new Uint8Array(await file.slice(offset,offset+36864).arrayBuffer());
    const r=await call('upload',{upload_id,offset,data:btoa(String.fromCharCode(...bytes))});
    if(r.offset!==offset+bytes.length)throw Error('error');
    offset=r.offset;upload_id=r.upload_id;
  }
  return call('convert',{name,mode,size:file.size,upload_id});
}
const shadow=$('paper').attachShadow({mode:'open'});
const artStyle=document.createElement('style');
artStyle.textContent='svg{display:block;width:100%;height:100%;overflow:hidden;user-select:none;font-size:16px}svg :is(path,text,rect,circle,ellipse,polygon,polyline,line){cursor:move}svg [data-focus="on"]{outline:1.5px dashed #2865eb;outline-offset:3px}';
function parse(raw){
  const xml=new DOMParser().parseFromString(raw,'image/svg+xml');
  if(xml.documentElement.localName!=='svg'||xml.querySelector('parsererror'))throw Error('svg');
  return document.importNode(xml.documentElement,true);
}
function serialize(){
  const copy=drawing.cloneNode(true);
  for(const el of copy.querySelectorAll('[data-focus]'))el.removeAttribute('data-focus');
  return new XMLSerializer().serializeToString(copy);
}
const asBlob=()=>new Blob([serialize()],{type:'image/svg+xml'});
function resize(){
  if(!drawing)return;
  const box=drawing.viewBox.baseVal, stage=$('stage');
  const k=Math.min((stage.clientWidth-36)/box.width,(stage.clientHeight-32)/box.height)*zoom;
  $('paper').style.width=box.width*k+'px';$('paper').style.height=box.height*k+'px';
  $('zoom').textContent=Math.round(zoom*100)+'%';
}
new ResizeObserver(resize).observe($('stage'));
function showMarkup(raw){
  select(null);
  drawing=parse(raw);shadow.replaceChildren(artStyle,drawing);
  refresh();resize();
}
function refresh(){
  if(!drawing)return;
  $('modified').hidden=!dirty;$('undo').disabled=!past.length;$('redo').disabled=!future.length;
  $('save').disabled=!dirty;$('title').textContent=current.name;$('title').title=current.name;
  const txt=drawing.querySelectorAll('text').length, paths=drawing.querySelectorAll(shapes).length-txt;
  $('counts').textContent=zh?txt+' 个文本框 · '+paths+' 个图形':txt+' labels · '+paths+' shapes';
  $('warning').hidden=!current.raster;$('compare').hidden=!current.raster;
  $('pin').hidden=panel!=='deepseek'&&!host.hostCapabilities?.updateModelContext;
}
function stop(){
  playing?.abort();playing=null;
  $('source').hidden=$('player').hidden=true;$('paper').hidden=false;
  $('compare').classList.remove('active');$('replay').classList.remove('active');
  $('replay').querySelector('span').textContent=t('replay');
}
async function show(item){
  const raw=await (await receive(item)).text();
  stop();if(originalUrl)URL.revokeObjectURL(originalUrl);originalUrl=null;
  current=item;past=[];future=[];dirty=false;zoom=1;
  $('home').hidden=true;$('editor').hidden=false;
  showMarkup(raw);
}
async function save(){
  if(!dirty)return;
  const saved=await upload(asBlob(),current.name.replace(/\.[^.]+$/,'')+'.svg');
  await show(saved);
}
async function preserve(){
  if(!dirty)return true;
  // Sandboxed App frames cannot reliably open native confirm dialogs.
  dialog('confirm');
  const saveFirst=await new Promise(resolve=>{
    $('actions').append(button(t('save'),()=>{resolve(true);$('modal').close()},true));
    $('modal').addEventListener('close',()=>resolve(false),{once:true});
  });
  if(saveFirst)await save();
  return saveFirst;
}
function remember(raw=serialize()){
  past.push(raw);
  while(past.length>1&&(past.length>25||past.reduce((n,v)=>n+v.length,0)>12000000))past.shift();
  dirty=true;future=[];refresh();
}
function back(from,to){
  if(!from.length)return;stop();to.push(serialize());dirty=true;showMarkup(from.pop());
}
$('undo').onclick=()=>back(past,future);
$('redo').onclick=()=>back(future,past);
function select(el){
  selected?.removeAttribute('data-focus');selected=el;
  $('properties').hidden=!el;
  if(!el)return;
  el.dataset.focus='on';
  $('content').hidden=el.localName!=='text';
  $('content').value=el.textContent;
  const paint=el.getAttribute(el.getAttribute('fill')==='none'?'stroke':'fill')||'';
  $('color').value=/^#[0-9a-f]{6}$/i.test(paint)?paint:'#172f58';
}
shadow.addEventListener('pointerdown',e=>{
  if(e.button!==0)return;
  const el=e.target.closest(shapes);
  if(!el||el===drawing.firstElementChild&&el.localName==='rect'&&parseFloat(el.getAttribute('width'))>=drawing.viewBox.baseVal.width){select(null);return}
  e.preventDefault();
  if(document.activeElement===$('content'))$('content').blur();
  select(el);el.setPointerCapture(e.pointerId);
  dragging={el,x:e.clientX,y:e.clientY,original:el.getAttribute('transform')||'',inv:el.parentElement.getScreenCTM().inverse(),moved:false};
});
shadow.addEventListener('pointermove',e=>{
  if(!dragging)return;
  const d=dragging,dx=e.clientX-d.x,dy=e.clientY-d.y;
  if(!d.moved&&Math.hypot(dx,dy)<3)return;
  if(!d.moved){remember();d.moved=true}
  const x=d.inv.a*dx+d.inv.c*dy,y=d.inv.b*dx+d.inv.d*dy;
  d.el.setAttribute('transform','translate('+x.toFixed(2)+' '+y.toFixed(2)+') '+d.original);
});
window.addEventListener('pointerup',()=>{dragging=null});
window.addEventListener('pointercancel',()=>{dragging=null});
$('content').onchange=()=>{
  if(!selected||!$('content').value.trim())return;
  remember();selected.textContent=$('content').value;
};
$('color').onchange=()=>{
  if(!selected)return;
  remember();
  const prop=selected.getAttribute('fill')==='none'||selected.localName==='line'?'stroke':'fill';
  selected.style.removeProperty(prop);selected.setAttribute(prop,$('color').value);
};
$('trash').onclick=()=>{if(selected){remember();selected.remove();select(null);refresh()}};
$('done').onclick=()=>select(null);
for(const type of ['circle','rect','text','arrow'])$(type).onclick=()=>{
  stop();remember();
  const b=drawing.viewBox.baseVal,x=b.x+b.width/2,y=b.y+b.height/2,s=Math.min(b.width,b.height)*.075;
  const el=svgNode(type==='arrow'?'path':type,{
    circle:{cx:x,cy:y,r:s,fill:'#3b75d4'},
    rect:{x:x-s,y:y-s*.6,width:2*s,height:1.2*s,fill:'#e48050'},
    text:{x,y,'font-size':s*.75,'font-family':'Arial',fill:'#152a46'},
    arrow:{d:'M'+(x-s*1.5)+' '+y+'h'+(s*2.8)+'m'+(-s*.5)+' '+(-s*.5)+'l'+s*.5+' '+s*.5+' '+(-s*.5)+' '+s*.5,fill:'none',stroke:'#172f58','stroke-width':s*.12}
  }[type]);
  if(type==='text')el.textContent=t('label');
  drawing.append(el);select(el);refresh();
  if(type==='text'){$('content').focus();$('content').select()}
};
$('minus').onclick=()=>{zoom=Math.max(.5,zoom-.25);resize()};
$('plus').onclick=()=>{zoom=Math.min(4,zoom+.25);resize()};
$('zoom').onclick=()=>{zoom=1;resize()};
bind('save',async()=>{await save();notice(t('version'))});
bind('compare',async()=>{
  const was=!$('source').hidden;stop();if(was)return;
  if(!originalUrl)originalUrl=URL.createObjectURL(await receive(current,'original'));
  $('source').src=originalUrl;$('source').hidden=false;$('paper').hidden=true;
  $('compare').classList.add('active');
});
bind('replay',async()=>{
  const was=!!playing;stop();if(was)return;
  playing=new AbortController();$('paper').hidden=true;$('player').hidden=false;
  $('replay').classList.add('active');$('replay').querySelector('span').textContent=t('stop');
  try{
    const replay=await createDrawingReplay($('player'),asBlob(),playing.signal,()=>setTimeout(stop));
    replay.play();
  }catch(e){stop();throw Error('replayFail')}
});
async function raster(){
  const img=new Image(),url=URL.createObjectURL(asBlob());
  try{
    img.src=url;await img.decode();
    const c=document.createElement('canvas');
    const k=Math.min(2,4096/Math.max(img.naturalWidth,img.naturalHeight),Math.sqrt(16000000/(img.naturalWidth*img.naturalHeight)));
    c.width=Math.floor(img.naturalWidth*k);c.height=Math.floor(img.naturalHeight*k);
    const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);
    const png=await new Promise(resolve=>c.toBlob(resolve,'image/png'));
    return upload(png,current.name,'png');
  }finally{URL.revokeObjectURL(url)}
}
for(const kind of ['svg','pptx','png'])bind(kind,async()=>{
  await save();
  const result=kind==='png'?await raster():await call('export',{key:current.key,kind});
  notice(t('saved')+' '+result.path);
});
bind('pin',async()=>{
  await save();
  const pin=await call('pin',{key:current.key});
  const ref=pin.reference.referenceId;
  if(!/^ref-[a-f0-9]{32}$/.test(ref))throw Error('missing');
  let ok=pin.inDraft;
  if(panel!=='deepseek'){
    const title='BioSeeki Draw · '+current.texts+(zh?' 个文本框':' labels');
    const text=title+"\n"+"draw_reference(reference_id='"+ref+"')";
    const block={type:'text',text};
    if(panel==='codex'){
      block.annotations={audience:['user','assistant']};
      block._meta={'openai/title':title,'openai/description':t('pin')};
    }
    try{
      const r=await rpc('ui/update-model-context',{content:[block]});
      ok=panel!=='codex'||!!r?._meta?.['openai/modelContext']?.updateId;
    }catch{ok=false}
  }
  notice(ok?t('attached'):t('attachFail')+' · '+ref,!ok);
});
function dialog(key){
  $('modal').querySelector('h2').textContent=t(key);$('list').replaceChildren();$('actions').replaceChildren();$('modal').showModal();
}
$('close').onclick=()=>$('modal').close();
function button(title,fn,primary=false){
  const el=document.createElement('button');el.textContent=title;el.onclick=fn;
  if(primary)el.className='primary';return el;
}
$('labels').onclick=()=>{
  stop();dialog('labels');
  const nodes=drawing.querySelectorAll('text');
  if(!nodes.length)$('list').textContent=t('noText');
  for(const node of nodes)$('list').append(button(node.textContent,()=>{
    $('modal').close();select(node);$('content').focus();$('content').select();
  }));
};
async function arrange(items,cols){
  const W=640,H=440,rows=Math.ceil(items.length/cols);
  const svg=svgNode('svg',{viewBox:'0 0 '+(W*cols)+' '+(rows*H),'font-family':'Arial'});
  svg.append(svgNode('rect',{width:W*cols,height:H*rows,fill:'#ffffff'}));
  for(const [i,item] of items.entries()){
    const image=parse(await (await receive(item)).text()), b=image.viewBox.baseVal;
    const k=Math.min((W-52)/b.width,(H-72)/b.height);
    const x=i%cols*W,y=Math.floor(i/cols)*H;
    const tx=x+(W-b.width*k)/2,ty=y+42+(H-44-b.height*k)/2;
    const outer=svgNode('g',{transform:'translate('+tx+' '+ty+') scale('+k+') translate('+(-b.x)+' '+(-b.y)+')'});
    const inner=svgNode('g');
    for(const attr of image.attributes)if(!['viewBox','width','height','id','xmlns','version','preserveAspectRatio'].includes(attr.name))inner.setAttribute(attr.name,attr.value);
    inner.append(...Array.from(image.children));outer.append(inner);svg.append(outer);
    const label=svgNode('text',{x:x+16,y:y+36,'font-size':30,'font-weight':'bold',fill:'#172b46'});
    label.textContent=String.fromCharCode(65+i);svg.append(label);
  }
  const blob=new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
  await show(await upload(blob,'Panels.svg'));
}
async function library(compose=false,initial=[]){
  if(!await preserve())return;
  state=await call('state');dialog(compose?'layout':'history');
  const chosen=[...initial].slice(0,6);
  const columns=document.createElement('select');
  for(const n of [1,2,3])columns.add(new Option(n+' '+(!zh&&n===1?'column':t('cols')),n));
  columns.value=2;
  const create=button(t('create'),()=>{$('modal').close();run(()=>arrange(chosen,Number(columns.value)))},true);
  function check(){
    create.disabled=chosen.length<2;
    for(const row of $('list').querySelectorAll('label')){
      const i=chosen.findIndex(v=>v.key===row.dataset.key);
      row.querySelector('input').checked=i!==-1;
      row.querySelector('input').disabled=i===-1&&chosen.length>=6;
      row.querySelector('small').textContent=i===-1?'':String.fromCharCode(65+i);
    }
  }
  if(compose)$('actions').append(columns,create);
  if(!state.items.length)$('list').textContent=t('empty');
  for(const item of state.items){
    const time=document.createElement('small');
    time.textContent=new Date(item.time*1000).toLocaleTimeString(zh?'zh-CN':'en',{hour:'2-digit',minute:'2-digit'});
    if(!compose){
      const b=button(item.name,()=>{$('modal').close();run(()=>show(item))});
      b.append(time);$('list').append(b);
    }else{
      const row=document.createElement('label'),input=document.createElement('input');
      row.dataset.key=item.key;input.type='checkbox';
      input.onchange=()=>{if(input.checked)chosen.push(item);else chosen.splice(chosen.findIndex(v=>v.key===item.key),1);check()};
      row.append(input,document.createTextNode(item.name),time);$('list').append(row);
    }
  }
  check();
}
bind('recent',()=>library(false));
bind('compose',()=>library(true,[current]));
const demo=async()=>{await show(await call('demo'));notice(t('review'))};
bind('demo',demo);bind('preview',demo);
bind('new',async()=>{
  const raw='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800"><rect width="1200" height="800" fill="#ffffff"/></svg>';
  await show(await upload(new Blob([raw]),'Figure.svg'));
});
$('upload').onclick=$('add').onclick=()=>$('file').click();
function importFiles(files){
  run(async()=>{
    if(!files.length||!await preserve())return;
    const items=[];
    if(files.length>6)throw Error('layout');
    for(const file of files){
      if(!/\.(svg|png|jpeg|jpg|webp)$/i.test(file.name))throw Error('format');
      items.push(await upload(file,file.name,$('ocr').checked?'editable':'outlines'));
    }
    await show(items[0]);if(items.length>1)await library(true,items);
  },$('ocr').checked&&files.some(f=>!/\.svg$/i.test(f.name))?'reading':'waiting');
}
$('file').onchange=()=>{importFiles(Array.from($('file').files));$('file').value=''};
document.addEventListener('dragover',e=>{e.preventDefault();document.body.classList.add('dropping')});
document.addEventListener('dragleave',()=>document.body.classList.remove('dropping'));
document.addEventListener('drop',e=>{e.preventDefault();document.body.classList.remove('dropping');importFiles(Array.from(e.dataTransfer.files))});
async function poll(){
  if(waiting||document.hidden||$('modal').open)return;
  try{
    const event=(await call('poll')).event;
    if(!event?.id||event.id===activeEvent)return;
    activeEvent=event.id;
    if(!event.key||event.key===current?.key)return;
    if(dirty||dragging||document.activeElement===$('content'))return notice(t('imported'));
    await run(async()=>{
      const item=(await call('state')).items.find(i=>i.key===event.key);
      if(item)await show(item);
    });
  }catch{/* Keep the user's drawing visible while a desktop host reconnects. */}
}
async function boot(){
  if(window===window.parent)throw Error('noHost');
  host=await rpc('ui/initialize',{protocolVersion:'2026-01-26',appInfo:{name:'BioSeeki Draw',version:'0.1.0'},appCapabilities:{availableDisplayModes:['inline','fullscreen']}});
  send({method:'ui/notifications/initialized'});
  localize(await call('language'));
  state=await call('state');activeEvent=state.event?.id;
  const first=state.items[0];
  if(first)await show(first);
  if(panel==='deepseek')setInterval(poll,2200);
  document.body.dataset.ready='yes';
}
run(boot,'connecting');
