const $=s=>document.querySelector(s);
const names=["韩漫厚涂","层叠剪纸","绘本 Q 版","三维卡通","手作软陶","街机像素"];
const desc=["柔和明暗与细腻眼神，适合都市短剧的情绪近景。","发束、衣摆与投影按纸层展开，适合民间故事。","圆润比例和手绘轮廓，适合治愈系故事。","皮肤、织物与鞋面分别塑形，适合连续角色镜头。","用带手工痕迹的泥条、色块和压痕重建五官。","用阶梯轮廓和有限色块设计复古游戏角色。"];
const sample=i=>"assets/"+String(i+1).padStart(2,"0")+".webp";
const api="http://127.0.0.1:8793";
let state=null,step=0,choice=0,pending="",photo="",busy=false,online=false,timer=null,err="",note="";
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fileUrl=n=>api+"/api/p/"+state.id+"/"+n;
const work=()=>$("#work").scrollIntoView({behavior:"smooth"});
function showDialog(html){$("#dialogbody").innerHTML=html;if(!$("#modal").open)$("#modal").showModal()}
$("#close").onclick=()=>$("#modal").close();
$("#modal").onclick=e=>{if(e.target===$("#modal"))$("#modal").close()};
async function connect(){
 try {const r=await fetch(api+"/api/health",{signal:AbortSignal.timeout(3500)});online=(await r.json()).product==="folioquillia"}catch{online=false}
 $("#connText").textContent=online?"本机工作台已连接":"连接本机 Codex";$("#dot").classList.toggle("online",online);
 return online;
}
function connection(){showDialog('<div class="dialog-head"><h3>连接本机 Codex</h3><a class="primary" href="workbench.zip" download>下载本机工作台 ↓</a></div><p>工作台通过你电脑上已登录的 Codex 生成角色，照片与成品保存在本机。需要 Python 3、Pillow 和支持内置出图的 Codex 套餐。</p><ol><li>下载并解压本机工作台。</li><li>运行「启动工作台.cmd」，或执行 <code>python studio.py</code>。</li><li>在自动打开的本机页面继续，或回到这里检测连接。</li></ol><div class="actions"><button class="secondary" id="probe">检测连接</button></div><p class="status" id="probeResult"></p>');$("#probe").onclick=async()=>{$("#probeResult").textContent=await connect()?"已连接，可以关闭窗口开始生成。":"尚未连接。若浏览器限制本机访问，请直接打开 http://127.0.0.1:8793 。"}}
$("#connection").onclick=connection;
const sheetTypes = [
  ["全身四视图", "01-turnaround.png", "example-turn.png"],
  ["面部三视图", "02-face.png", "example-face.webp"],
  ["六种表情", "03-expressions.png", "example-expressions.webp"],
  ["穿搭与部件拆分", "04-outfit.png", "example-outfit.webp"]
];
const scrollToSection = id => $(id).scrollIntoView({behavior:"smooth",block:"start"});
const pickImage = i => fileUrl(state.variants[i]);
const ready = () => state?.variants?.length === names.length;
const active = () => busy || !!state?.busy;
let reading=false;
let assetSubmitFailure=null;
function setDownload(id, url, label){
  const link=$(id);
  if(url)link.setAttribute("href",url);
  else link.removeAttribute("href");
  link.setAttribute("aria-disabled",String(!url));
  link.textContent=label+" ↓";
}
const stickerLabels=["挥手","点头","眨眼","鼓掌","摇头","比心"];
const bunny='<span class="drawing-bunny" aria-hidden="true"><i class="bunny-face"><i class="bunny-eyes"></i><i class="bunny-nose"></i></i><i class="bunny-pencil"></i></span>';
function mascot(label,working=false){
  return '<span class="sheet-loader '+(working?"working":"resting")+'">'+bunny+'<span>'+esc(label)+(working?'<span class="drawing-dots" aria-hidden="true">…</span>':'')+'</span></span>';
}
function slots(action){
  return state?.progress?.action===action&&state.progress.choice===choice?state.progress.items:{};
}
function elapsed(start){
  const secs=Math.max(0,Math.floor(Date.now()/1000-start));
  return Math.floor(secs/60)+" 分 "+String(secs%60).padStart(2,"0")+" 秒";
}
function clockLabel(start){
  return start?'<small class="elapsed" data-since="'+Number(start)+'">'+elapsed(start)+'</small>':"";
}
setInterval(()=>document.querySelectorAll("[data-since]").forEach(el=>el.textContent=elapsed(+el.dataset.since)),1000);
function displayProgress(){
  const box=$("#job-progress"),job=state?.progress;
  box.hidden=!state?.busy||!job;
  if(box.hidden){box.innerHTML="";return}
  const complete=Object.values(job.items).filter(s=>s.file).length;
  box.innerHTML=(job.total?'<progress aria-label="已通过检查的作品" value="'+complete+'" max="'+job.total+'"></progress><span>已完成 '+complete+' / '+job.total+'</span>':'<span>正在处理</span>')+'<span>已用 '+clockLabel(job.started)+'</span>';
}
function styleSource(i){
  if(ready())return pickImage(i);
  const item=slots("preview")["style-"+(i+1)];
  return item?.file?fileUrl(item.file):"";
}
function renderStickers(){
  const example=!state&&!photo&&!active()&&!reading;
  const selected=ready()&&step>=2;
  const pack=selected&&state.stickerPacks?.[state.variants[choice]];
  const generating=active()&&(pending||state?.action)==="stickers";
  const root=example?"assets/example-stickers":pack?fileUrl(pack.folder):"";
  $("#sticker-status").textContent=example?"虚构角色示例 · 秋橙":generating?"正在绘制动作帧…":!selected?"选定角色后即可生成":err&&state?.action==="stickers"?err:names[choice];
  $("#make-stickers").hidden=!!pack||example;
  $("#make-stickers").disabled=active()||!selected;
  $("#download-stickers").hidden=!root;
  setDownload("#download-stickers",root?root+"/stickers.zip":null,example?"下载 6 个示例 GIF":"下载 6 个 GIF");
  const gallery=$("#sticker-gallery");
  const partial=slots("stickers");
  const key=root||JSON.stringify([generating,partial]);
  if(gallery.dataset.source===key)return;
  gallery.dataset.source=key;
  if(!root&&!generating&&!Object.keys(partial).length){gallery.innerHTML="";return}
  const files=pack?pack.files.filter(f=>f.file.endsWith(".gif")):stickerLabels.map((label,i)=>({label,file:"motion-0"+(i+1)+".gif"}));
  gallery.innerHTML='<div class="sticker-row">'+files.map(f=>{
    const item=partial[f.file];
    const url=root?root+"/"+f.file:item?.file?fileUrl(item.file):"";
    const body=url?'<a href="'+esc(url)+'" download><img loading="lazy" src="'+esc(url)+'" alt="'+esc(f.label)+'"></a>':mascot(item?"绘制中":"排队中",generating);
    return '<figure>'+body+'<figcaption>'+esc(f.label)+' '+(!url&&generating?clockLabel(item?.started):"")+'</figcaption></figure>';
  }).join("")+'</div>';
}
$("#make-stickers").onclick=()=>{
  if(note.trim()){err="请先生成改稿，或清空调整要求后使用当前款。";render();work();return}
  submit("stickers");
};
function renderCollections(){
  const example=!state&&!photo&&!active()&&!reading;
  const action=pending||state?.action;
  const currentJob=active()||reading;
  const submissionError=assetSubmitFailure?.id===state?.id&&assetSubmitFailure?.choice===choice?assetSubmitFailure.message:"";
  const assetError=submissionError||state?.assetFailures?.[state?.variants?.[choice]]||(state?.action==="assets"&&state.choice===choice?state.error:"");
  const assetFailed=!currentJob&&!!assetError;
  $("#asset-failure").hidden=!assetFailed;
  $("#asset-reason").textContent=assetFailed?"第 "+(choice+1)+" 款 · "+assetError:"";
  const delivered=!example&&state?.delivery&&choice===(state.deliveryChoice??state.choice)&&
    !(currentJob&&action==="assets");
  $("#styles-title").textContent=example?"六种角色画风":"你的六款角色";
  $("#assets-title").textContent=example?"角色资产示例":"你的角色资产";
  $("#style-status").textContent=example?"虚构角色示例":ready()?"点击款式查看和调整":currentJob?"正在生成六款预览…":"预览待重试";
  $("#asset-status").textContent=example?"秋橙 · 绘本 Q 版":assetFailed?"资产生成待重试":delivered?names[choice]:currentJob&&action==="assets"?"正在生成并验收…":"等待角色定稿";
  const placeholders=mascot;
  const shelf=names.map((name,i)=>{
    const available=example||!!styleSource(i);
    const slot=slots("preview")["style-"+(i+1)];
    const selected=!example&&ready()&&choice===i;
    const inner=available?'<img src="'+(example?sample(i):styleSource(i))+'" alt="'+name+'全身角色">':placeholders(currentJob?(slot?"生成与验收中":"排队中"):"待生成",currentJob);
    return '<button type="button" class="style '+(selected?"chosen":"")+'" data-style="'+i+'" '+(available?"":"disabled")+(example?"":' aria-pressed="'+selected+'"')+'><span class="portrait">'+inner+(!available&&currentJob?clockLabel(slot?.started):"")+'<em>0'+(i+1)+'</em></span><strong>'+name+'</strong></button>';
  }).join("");
  const sheets=sheetTypes.map(([label,file,src],i)=>{
    const slot=slots("assets")[file];
    const image=example?"assets/"+src:delivered?fileUrl(state.delivery+"/"+file):slot?.file?fileUrl(slot.file):"";
    const making=currentJob&&action==="assets";
    const loader=mascot(slot?"制作与验收中":"排队中",true)+clockLabel(slot?.started);
    const preview=image?'<img loading="lazy" src="'+image+'" alt="'+label+'">':making?loader:placeholders(assetFailed?"待重试":ready()?"待定稿":"等待选款",false);
    return '<button class="sheet" data-sheet="'+i+'" '+(image?"":"disabled")+'><span class="sheet-frame">'+preview+'</span><strong>'+label+'</strong></button>';
  }).join("");
  // Preserve focus and image loading across identical polling responses.
  for(const [id,html] of [["#shelf",shelf],["#sheets",sheets]]){
    const el=$(id);
    if(el._markup!==html){el.innerHTML=html;el._markup=html}
  }
  const partSlots=delivered&&state.deliveryParts?state.deliveryParts:slots("assets");
  const parts=Object.entries(partSlots).filter(([key])=>key==="00-master.png"||key.startsWith("items/"));
  const strip=$("#asset-parts");
  const partsKey=JSON.stringify([state?.id,currentJob,parts]);
  if(strip.dataset.source!==partsKey){
    strip.dataset.source=partsKey;
    strip.innerHTML=parts.length?'<div class="parts-row">'+parts.map(([key,item])=>{
      const label=key==="00-master.png"?"定稿":item.label.replace(/^只画独立单品[：:]/,"").split("。")[0];
      if(!item.file)return '<div class="part-pending">'+mascot(currentJob?"制作中":"待重试",currentJob)+'<span>'+esc(label)+'</span>'+(currentJob?clockLabel(item.started):"")+'</div>';
      const src=esc(fileUrl(item.file));
      return '<a download href="'+src+'"><img src="'+src+'" alt="'+esc(label)+'"><span>'+esc(label)+'</span></a>';
    }).join("")+'</div>':"";
  }
  displayProgress();
  $("#shelf").setAttribute("aria-busy",String(currentJob&&!ready()));
  $("#sheets").setAttribute("aria-busy",String(currentJob&&!delivered));
  const stylesUrl=example?"assets/example-styles.zip":ready()&&!(currentJob&&action==="revise")?fileUrl("styles.zip"):null;
  const assetsUrl=example?"assets/example.zip":delivered?fileUrl(state.delivery+"/assets.zip"):null;
  setDownload("#download-styles",stylesUrl,example?"下载六款画风示例":"下载六款角色图");
  $("#asset-contents").textContent=example?"角色定稿、四张设定图和服装单品 PNG":"含独立服装单品、角色设定、复用提示词和验收记录";
  setDownload("#download-assets",assetsUrl,example?"下载角色资产示例":"下载角色资产包");
  renderStickers();
}
let viewerIndex=0;
const drafts=new Map();
function showStyle(index,focus){
  viewerIndex=(index+names.length)%names.length;
  if((photo||state)&&!ready()){
    const direction=focus==="-1"?-1:1;
    for(let n=0;n<names.length&&!styleSource(viewerIndex);n++)viewerIndex=(viewerIndex+direction+names.length)%names.length;
    if(!styleSource(viewerIndex))return;
  }
  const i=viewerIndex;
  const personal=ready()&&!active();
  const src=styleSource(i)||sample(i);
  const text=drafts.get(src)??(personal&&choice===i?note:"");
  showDialog('<div class="style-viewer"><div class="viewer-print"><img src="'+esc(src)+'" alt="'+names[i]+'全身大图"><div class="viewer-nav"><button aria-label="上一款" data-nav="-1">←</button><span>'+String(i+1).padStart(2,"0")+' / 06</span><button aria-label="下一款" data-nav="1">→</button></div></div><div class="viewer-info"><h3>'+names[i]+'</h3><p class="hint">'+desc[i]+'</p>'+(personal?'<label for="viewer-note">局部调整</label><textarea id="viewer-note" maxlength="1000" placeholder="例如，保留刘海，把外套换成墨绿。">'+esc(text)+'</textarea><div class="actions"><button class="primary" id="viewer-revise" '+(!text.trim()?'disabled':'')+'>生成这款改稿</button><button class="secondary" id="viewer-use">选用这款</button></div>':'')+'</div></div>');
  const area=$("#viewer-note");
  if(area){
    area.oninput=()=>{drafts.set(src,area.value);$("#viewer-revise").disabled=!area.value.trim()};
    const use=revise=>{
      choice=i;step=2;note=area.value;err="";$("#modal").close();render();work();
      if(revise){drafts.delete(src);submit("revise")}
    };
    $("#viewer-use").onclick=()=>use(false);$("#viewer-revise").onclick=()=>use(true);
  }
  document.querySelectorAll(".viewer-nav button").forEach(btn=>btn.onclick=()=>showStyle(i+Number(btn.dataset.nav),btn.dataset.nav));
  if(focus)document.querySelector('[data-nav="'+focus+'"]').focus();
}
$("#modal").onkeydown=e=>{
  if(!$(".style-viewer")||e.target.matches("textarea,input"))return;
  if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();showStyle(viewerIndex+(e.key==="ArrowRight"?1:-1),e.key==="ArrowRight"?"1":"-1")}
};
$("#shelf").onclick=e=>{
  const el=e.target.closest("button[data-style]");
  if(el&&!el.disabled)showStyle(Number(el.dataset.style));
};
$("#sheets").onclick=e=>{
  const el=e.target.closest("button[data-sheet]");
  if(!el||el.disabled)return;
  const img=el.querySelector("img");
  showDialog('<img class="sheet-large" src="'+esc(img.src)+'" alt="'+esc(img.alt)+'"><h3>'+esc(img.alt)+'</h3>');
};
function reset(){
  drafts.clear();
  assetSubmitFailure=null;
  clearTimeout(timer);timer=null;state=null;photo="";step=0;choice=0;note="";err="";busy=false;pending="";reading=false;
  sessionStorage.removeItem("folio-project");$("#file").value="";render();
  const url=new URL(location.href);
  if(url.searchParams.has("project")){url.searchParams.delete("project");history.replaceState(null,"",url)}
}
$("#new").onclick=()=>{reset();work()};
$("#start").onclick=()=>{work();if(!active()&&!state&&!photo&&!reading)$("#file").click()};
$("#demo").onclick=()=>scrollToSection("#assets");
$("#retry-assets").onclick=()=>{
  if(note.trim()){err="请先生成改稿，或清空调整要求后重试当前定稿。";render();work();return}
  submit("assets");
};
function renderReference(){
 const src=photo||(state?fileUrl("portrait.png"):"");
 const img=$("#reference-photo");
 $("#reference").hidden=!src;
 if(!src)img.removeAttribute("src");
 else if(img.getAttribute("src")!==src)img.src=src;
}
$("#reference").onclick=()=>{
 const image=$("#reference-photo");
 if(!image.hasAttribute("src"))return;
 showDialog('<h3>参考原图</h3><img class="sheet-large" alt="上传的原图">');
 $("#dialogbody img").src=image.src;
};
function render(){
 const p=$("#panel");
 renderReference();
 $("#new").hidden=(!state&&!photo)||active()||reading;
 $("#demo").hidden=!!state||!!photo||active()||reading;
 document.querySelectorAll("#steps>div").forEach((el,i)=>el.classList.toggle("current",i===step));
 let html="";
 if(active()||reading){
   const a=pending||state?.action||"preview";
   html='<div class="wait studio-wait"><span class="studio-mascot sheet-loader working">'+bunny+'</span><div><h3>'+({preview:"正在生成并验收六款角色",review:"正在复核六款角色",revise:"正在调整选中的款式",assets:"正在制作并验收资产",stickers:"正在制作角色表情包"}[a])+'</h3><p>完成后会在下方自动显示。</p></div></div>';
 }else if(step===0){
   html='<h3>上传一张脸部照片</h3><p class="hint">选择五官清晰的单人照，上传后自动生成六种画风。</p>';
   if(photo||state)html+='<div class="formrow"><button class="primary" data-act="generate">重试生成六款</button><button class="textbtn" data-act="replace">换照片</button></div>';
   else html+='<button class="drop" data-act="upload"><span class="plus">↑</span><span><strong>选择照片，或拖到这里</strong><small>JPG、PNG、WebP · 最大 10 MB</small></span></button>';
 }else if(step===1){
   html='<h3>六款角色已生成</h3><button class="secondary" data-act="browse">挑选下方的角色 ↓</button>';
 }else if(step===2){
   html='<h3>确认角色定稿</h3><div class="formrow"><img class="selected" src="'+pickImage(choice)+'" alt="选中角色"><div class="grow"><b>0'+(choice+1)+' · '+names[choice]+'</b><textarea id="note" maxlength="1000" aria-label="局部调整要求" placeholder="例如，把裤子换成孔雀绿，保留原来的裤型。">'+esc(note)+'</textarea><div class="actions"><button class="secondary" data-act="revise">生成改稿</button><button class="primary" data-act="confirm">确认这版并生成全套 →</button><button class="textbtn" data-act="browse">重选</button></div></div></div>';
 }else html='<h3>角色资产已完成</h3><button class="primary" data-act="assets">查看并下载资产 ↓</button>';
 p.innerHTML=html+(err?'<p role="alert" class="error">'+esc(err)+'</p>':"");
 if($("#note"))$("#note").oninput=e=>{note=e.target.value};
 renderCollections();
}
async function request(path,body){
 const opts=body?{method:"POST",headers:{"Content-Type":"application/json","X-Folio":"1"},body:JSON.stringify(body)}:{};
 const r=await fetch(api+path,opts);
 const data=await r.json();
 if(!r.ok)throw Error(data.error||"无法连接工作台，请重试。");
 return data;
}
function adopt(s){
 const finished=state?.busy&&!s.busy;
 state=s;choice=s.choice??0;err=s.error||"";
 step=ready()?(s.delivery&&choice===(s.deliveryChoice??s.choice)&&!err?3:["revise","assets","stickers"].includes(s.action)?2:1):0;
 if(s.busy){step=s.action==="assets"?3:s.action==="preview"?1:2;poll()}
 render();if(finished)loadHistory();
}
function poll(){
 clearTimeout(timer);const id=state.id;
 timer=setTimeout(async()=>{
   try{const s=await request("/api/p/"+id);if(state?.id===id)adopt(s)}
   catch{if(state?.id===id){err="连接中断，正在重新连接本机任务。";render();poll()}}
 },2500);
}
async function submit(action){
 if(active())return;
 assetSubmitFailure=null;
 busy=true;pending=action;err="";render();
 try{
   if(!await connect())throw Error("本机工作台未连接。连接后可继续使用这张照片重试。");
   if(!state){state=await request("/api/create",{photo:photo.split(",")[1]});sessionStorage.setItem("folio-project",state.id)}
   const result=await request("/api/p/"+state.id+"/"+action,{choice,note,confirmed:action==="assets"});
   note="";busy=false;pending="";adopt(result);loadHistory();
 }catch(e){busy=false;pending="";err=e.message;if(action==="assets"&&state)assetSubmitFailure={id:state.id,choice,message:err};render()}
}
$("#panel").onclick=e=>{
 const a=e.target.closest("[data-act]")?.dataset.act;
 if(a==="upload"||a==="replace")$("#file").click();
 if(a==="generate")submit("preview");
 if(a==="browse")scrollToSection("#styles");
 if(a==="assets")scrollToSection("#assets");
 if(a==="revise"){if(!note.trim()){err="请填写想调整的地方。";render()}else submit("revise")}
 if(a==="confirm"){if(note.trim()){err="请先生成改稿，或清空调整要求后确认当前版本。";render()}else submit("assets")}
};
function take(f){
 if(!f||active()||reading)return;
 if(!["image/jpeg","image/png","image/webp"].includes(f.type)||f.size>10*1024*1024){err="请选 10 MB 以内的 JPG、PNG 或 WebP 图片。";render();return}
 reset();reading=true;step=1;render();work();
 const reader=new FileReader();
 reader.onerror=()=>{reset();err="无法读取这张照片，请重新选择。";render()};
 reader.onload=()=>{photo=reader.result;reading=false;step=0;submit("preview")};
 reader.readAsDataURL(f);
}
$("#file").onchange=e=>take(e.target.files[0]);
$("#panel").ondragover=e=>{e.preventDefault();$("#panel .drop")?.classList.add("drag")};
$("#panel").ondragleave=()=>$("#panel .drop")?.classList.remove("drag");
$("#panel").ondrop=e=>{e.preventDefault();if(step===0)take(e.dataTransfer.files[0])};
let historyVersion=0;
async function loadHistory(){
  const seq=++historyVersion;
  const list=$("#history-list");
  try{
    const rows=await request("/api/history");
    if(seq!==historyVersion)return;
    list.innerHTML=rows.length?rows.map(h=>{
      const url=api+"/api/p/"+h.id;
      const open=new URL(location.href);open.searchParams.set("project",h.id);open.hash="work";
      const stamp=new Date(h.updated*1000).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
      const status=h.busy?"生成中":h.failed?"可继续处理":h.delivery?"已生成角色资产":h.count?"已生成六款":"已上传";
      return '<article class="history-row"><img loading="lazy" src="'+url+'/portrait.png" alt="项目参考照"><div><strong>'+esc(stamp)+'</strong><p>'+status+(h.stickers?" · 含表情包":"")+'</p></div><div class="history-actions"><a class="secondary" href="'+esc(open.href)+'">查看</a>'+(h.downloadable?'<a class="secondary" download href="'+url+'/bundle.zip">下载作品 ↓</a>':'')+'<button class="textbtn" data-delete="'+h.id+'" '+(h.busy?"disabled":"")+'>删除</button></div></article>';
    }).join(""):'<p class="hint">上传照片后，可以在这里找回作品。</p>';
  }catch(e){if(seq===historyVersion)list.textContent=e.message}
}
$("#refresh-history").onclick=loadHistory;
$("#history-list").onclick=async e=>{
  const button=e.target.closest("[data-delete]");
  if(!button)return;
  const id=button.dataset.delete;
  if(!window.confirm("删除这个本机项目及其中的原图、角色和生成记录？"))return;
  button.disabled=true;
  try{await request("/api/p/"+id+"/delete",{confirmed:true});if(state?.id===id)reset();await loadHistory()}
  catch(e){button.disabled=false;showDialog("<p>"+esc(e.message)+"</p>")}
};
(async()=>{
 const linkId=new URLSearchParams(location.search).get("project");
 if(/^[0-9a-f]{32}$/.test(linkId||""))sessionStorage.setItem("folio-project",linkId);
 const id=sessionStorage.getItem("folio-project");
 render();loadHistory();
 if(await connect()&&id&&!photo&&!active()&&!reading&&id===sessionStorage.getItem("folio-project")){
   try{const saved=await request("/api/p/"+id);if(id===sessionStorage.getItem("folio-project"))adopt(saved)}
   catch{if(id===sessionStorage.getItem("folio-project"))sessionStorage.removeItem("folio-project")}
 }
})();
