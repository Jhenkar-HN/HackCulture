'use strict';
const $ = s=>document.querySelector(s);
const icons={
 logo:'M5 19V3l3 2 4-2 4 2 3-2v18l-3-2-4 2-4-2-3 2z M8.5 11.5l2.5 2.6 5-5',
 close:'M6 6l12 12M18 6 6 18',folder:'M3 6h7l2 2h9v12H3z',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0zm-2 5 6 6',
 sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0zM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
 moon:'M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10z',
 more:'M12 5v.4M12 12v.4M12 19v.4',
 bill:'M5 21V3l3 2 4-2 4 2 3-2v18l-4-2-3 2-3-2zM9 9h6m-6 4h4',
 doc:'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h5',
 chart:'M4 3v18h17M9 16v-5m5 5V5m5 11V9',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0zM12 7v5l3 2',
 clip:'M20 11 11 20a6 6 0 0 1-8-8l10-10a4 4 0 0 1 6 6L9 18a2 2 0 0 1-3-3l9-9',
 smile:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0zM8 14q4 5 8 0M9 9v.5m6-.5v.5',
 send:'M3 3l19 9-19 9 3-9zM6 12h15',play:'M8 5v14l11-7z',pause:'M8 6v12M16 6v12',
 ticks:'M1 13l4 4 10-11M8 13l4 4L22 6',right:'M9 6l6 6-6 6',
 shield:'M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 11l3 3 5-5'};
function icon(name){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
 svg.innerHTML='<path fill="'+(name==='play'?'currentColor':'none')+'" stroke="currentColor" stroke-width="'+(['more','pause'].includes(name)?3.6:1.75)+'" stroke-linejoin="round" stroke-linecap="round" d="'+icons[name]+'"/>';
 return svg;
}
document.querySelectorAll('[data-icon]').forEach(el=>el.append(icon(el.dataset.icon)));
const log=$('#log'), box=$('#text'),choices=$('#choices'),lib=$('#library'),options=$('#options');
let info, historyItems=[],busy=false,activeAudio,period='2026-10';
function el(tag,cls='',txt=''){const x=document.createElement(tag);x.className=cls;x.textContent=txt;return x}
function btn(txt,fn,cls=''){const b=el('button',cls,txt);b.onclick=fn;return b}
function bottom(){log.scrollTop=log.scrollHeight}
function theme(light){
 document.documentElement.classList.toggle('light',light);
 $('#theme').replaceChildren(icon(light?'moon':'sun'));
 localStorage.setItem('saathiTheme',light?'light':'dark');
}
theme(localStorage.getItem('saathiTheme')==='light');
$('#theme').onclick=()=>theme(!document.documentElement.classList.contains('light'));
function voice(d,url){
 const a=new Audio(url),row=el('div','voice'),stamp=el('small','','0:00'),seek=el('input');
 const fmt=n=>Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0');
 const play=btn('',async()=>{
   if(!a.paused)return a.pause();
   activeAudio?.pause();activeAudio=a;
   try{await a.play()}catch{stamp.textContent='Unavailable'}
 });
 function sync(){play.replaceChildren(icon(a.paused?'play':'pause'));play.setAttribute('aria-label',a.paused?'Play voice note':'Pause voice note')}
 sync();a.onplay=a.onpause=sync;
 seek.type='range';seek.min=0;seek.max=100;seek.value=0;seek.setAttribute('aria-label','Seek voice note');
 seek.oninput=()=>{if(a.duration)a.currentTime=a.duration*seek.value/100};
 a.onloadedmetadata=a.ontimeupdate=()=>{if(Number.isFinite(a.duration)){
  stamp.textContent=fmt(a.currentTime||a.duration);seek.value=100*a.currentTime/a.duration;
  seek.style.backgroundColor='transparent';
 }};
 a.onended=()=>{a.currentTime=0;sync()};
 row.append(play,seek,stamp);d.append(row,el('span','caption','ಕನ್ನಡ · Kannada voice note'));
}
function linked(node,text){
 for(const s of text.split(/(https:\/\/wa\.me\/\S+)/)){
  if(!s.startsWith('https://wa.me/')){node.append(s);continue}
  const a=el('a','','Open supplier chat ↗');a.href=s;a.target='_blank';a.rel='noopener noreferrer';node.append(a);
 }
}
function render(r){
 const d=el('div','msg'+(r.me?' me':'')),time=el('time','',r.at);
 log.append(d);
 if(r.me)time.append(icon('ticks'));
 if(r.welcome){
  d.classList.add('welcome');
  const img=el('img');img.src='/ui/store.svg';img.alt='GST Saathi shop';img.width=720;img.style.aspectRatio='720/248';
  const copy=el('div','copy');copy.append(el('h2','','Namaskara! 👋'),"I’m GST Saathi, your GST assistant. Send a purchase bill and I’ll help you check it against GSTR-2B.",time);
  const start=btn('Try a sample bill',()=>sample(info.samples[1]),'action');start.prepend(icon('bill'));
  d.append(img,copy,start);return;
 }
 if(r.audio)voice(d,r.audio==='welcome'?'/ui/welcome.ogg':'data:audio/ogg;base64,'+r.audio);
 else if(r.file){
  if(r.src){const img=el('img');img.src=r.src;img.alt=r.file;img.onload=bottom;d.append(img)}
  d.append(r.file);
 }else linked(d,r.label||r.text?.body||r.interactive?.body.text||'No response');
 d.append(time);
 if(r.interactive)for(const {reply} of r.interactive.action.buttons){
  d.append(btn(reply.title,()=>send({me:true,label:reply.title},'/button',{id:reply.id}),'action'));
 }
 const match=r.text?.body?.match(/^Loaded GSTR-2B for (\d{4}-\d{2})/);
 if(match)period=match[1];
}
function append(r){
 r.at=new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
 historyItems.push(r);render(r);bottom();
 try{sessionStorage.setItem('saathiChat',JSON.stringify({id:info.session,items:historyItems}))}
 catch{sessionStorage.removeItem('saathiChat')}
}
function closeAll(){options.hidden=choices.hidden=true;lib.classList.remove('open')}
async function send(mine,path,body){
 if(busy)return;
 busy=true;closeAll();append(mine);
 const typing=el('div','msg');typing.innerHTML='<span class="dots"><i></i><i></i><i></i></span>';
 log.append(typing);bottom();$('#status').textContent='typing…';
 try{
  const settings=body instanceof Blob?{body}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
  const [res]=await Promise.all([fetch(path,{method:'POST',...settings}),new Promise(done=>setTimeout(done,520))]);
  if(!res.ok)throw Error();
  const {replies}=await res.json();typing.remove();
  if(!replies.length)throw Error();
  replies.forEach(append);
 }catch{typing.remove();append({label:'Could not process that message. Check the local server and try again.'})}
 finally{busy=false;$('#status').textContent='Online';box.focus()}
}
function say(value){if(!busy&&value)send({me:true,label:value},'/text',{body:value})}
$('footer form').onsubmit=e=>{e.preventDefault();if(!busy){say(box.value.trim());box.value=''}};
function upload(name,blob,src){
 if(!blob.size||blob.size>8000000)return append({label:'Choose a non-empty file under 8 MB.'});
 return send({me:true,file:name,src},'/upload?name='+encodeURIComponent(name),blob);
}
async function sample(item){
 if(busy)return;
 const url='/sample/'+item.path;
 try{
  const res=await fetch(url);if(!res.ok)throw Error();
  await upload(item.path.split('/').pop(),await res.blob(),item.number?url:null);
 }catch{append({label:'Sample unavailable. Check the local server.'})}
}
$('#attach').onclick=()=>$('#file').click();
$('#file').onchange=e=>{
 const f=e.target.files[0];if(!f)return;e.target.value='';
 if(/^image\/(png|jpeg|webp)$/.test(f.type)&&f.size<=8000000){
  const reader=new FileReader();reader.onload=()=>upload(f.name,f,reader.result);reader.readAsDataURL(f);
 }else upload(f.name,f);
};
function list(filter){
 $('#files').replaceChildren();
 document.querySelectorAll('#filters button').forEach(b=>b.setAttribute('aria-pressed',b.textContent===filter));
 info.samples.forEach((s,i)=>{
  if(filter!=='All'&&(filter==='Bills')!==!!s.number)return;
  const b=btn('',()=>sample(s),'item'),tile=el('span','tile '+(s.number?['','gold','lilac'][i%3]:'blue')),label=el('span');
  tile.append(icon(s.number?'bill':'doc'));
  label.append(el('b','',s.number?s.label:'GSTR-2B · '+s.label.slice(3)),
   el('small','',s.number?s.number+'  ·  ₹'+s.total.toLocaleString('en-IN')+(i===6?'  ·  Duplicate':''):'JSON statement'));
  b.append(tile,label,icon('right'));$('#files').append(b);
 });
 $('#files').scrollTop=0;
}
document.querySelectorAll('#filters button').forEach(b=>b.onclick=()=>list(b.textContent));
$('#drawer').onclick=()=>lib.classList.add('open');$('#close').onclick=closeAll;
function choose(key,items){
 const visible=choices.dataset.key===key&&!choices.hidden;
 closeAll();choices.replaceChildren(...items);choices.dataset.key=key;choices.hidden=visible;
}
$('#bill').onclick=()=>$('#file').click();
$('#statement').onclick=()=>choose('2b',info.samples.filter(s=>!s.number).map(s=>btn('Send GSTR-'+s.label,()=>sample(s))).concat(btn('Attach JSON…',()=>{closeAll();$('#file').click()})));
$('#report').onclick=()=>say('report '+period);
$('#activity').onclick=()=>say('activity');
$('#emoji').onclick=()=>choose('emoji',['👋','🙏','👍','😊','✅','📄'].map(s=>btn(s,()=>{box.setRangeText(s,box.selectionStart,box.selectionEnd,'end');closeAll();box.focus()})));
$('#more').onclick=()=>options.hidden=!options.hidden;
const find=$('#find'),search=find.querySelector('input');
function searchChat(){
 const q=search.value.trim().toLowerCase();let count=0,hit;
 document.querySelectorAll('.msg').forEach(d=>{
  const match=!!q&&d.textContent.toLowerCase().includes(q);d.classList.toggle('match',match);
  if(match){count++;hit=d}
 });
 find.querySelector('span').textContent=q?count+' found':'';hit?.scrollIntoView({block:'center'});
}
search.oninput=searchChat;
$('#search').onclick=find.querySelector('button').onclick=()=>{find.hidden=!find.hidden;search.value='';searchChat();if(!find.hidden)search.focus()};
document.addEventListener('click',e=>{if(!e.target.closest('.popup,#shortcuts,#emoji,#more,#drawer,aside'))closeAll()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){closeAll();if(!find.hidden)$('#search').click()}});
const dialog=$('dialog');
$('#reset').onclick=()=>{if(!busy){closeAll();dialog.returnValue='';dialog.showModal()}};
dialog.onclose=async()=>{
 if(dialog.returnValue!=='reset')return;
 activeAudio?.pause();
 const r=await fetch('/reset',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
 if(r.ok)location.reload();else append({label:'Reset failed. Try again.'});
};
async function init(){
 info=await (await fetch('/info')).json();
 $('#mode').append(icon('shield'),info.sample_mode?'Sample mode · No AI charges':'Gemini enabled · API usage may cost money');
 list('All');log.append(el('div','', 'Today'));log.firstChild.id='day';
 const saved=JSON.parse(sessionStorage.getItem('saathiChat')||'null');
 if(saved?.id===info.session){historyItems=saved.items;historyItems.forEach(render)}
 else{append({welcome:true});append({audio:'welcome'})}
 bottom();
}
init().catch(()=>log.append(el('div','msg','Unable to load the simulator. Restart demo.py and reload.')));
