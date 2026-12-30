const $ = id => document.getElementById(id);
const cfg = JSON.parse($('config').textContent);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const names = {booked:'Reserved', invalid_key:'Wrong key', no_answer:'No answer', clarify:'Clarify', slot_full:'Slot full',
  urgent:'Urgent',handoff:'Human review',opt_out:'Do not call',confirmed:'Confirmed',promoted:'From waitlist',
  rescheduled:'Moved',cancelled:'Cancelled',collecting:'Collecting',answered:'FAQ answered'};
const ready = s => ['confirmed','promoted','rescheduled'].includes(s);
const tone = s => ready(s)?'green':['urgent','handoff'].includes(s)?'red':['slot_full','clarify'].includes(s)?'gold':s==='booked'?'blue':'';
const badge = s => `<span class="pill ${tone(s)}">${esc(names[s]||s)}</span>`;
let state, busy=false, screen='day', selected='C01', key='', filter='all', view='sql', retry;
const path = () => '/api/days/'+state.day.id;
function note(message='', error=false){
  $('notice').hidden=!message; $('notice').className=error?'error':''; $('notice').textContent=message;
}
async function api(url,body){
  const response = await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const data=await response.json();
  if(!response.ok)throw new Error(data.error||'Request failed');
  return data;
}
async function perform(message,fn){
  if(busy)return;
  busy=true; document.querySelectorAll('main button,select,textarea').forEach(b=>b.disabled=true);
  note(message);
  try{await fn();note()}catch(e){note(e.message,true)}
  finally{busy=false;document.querySelectorAll('main button,select,textarea').forEach(b=>b.disabled=false); if(state)render()}
}
function visit(id){return state.visits.find(v=>v.customer===id)}
function active(attr,val){document.querySelectorAll('['+attr+']').forEach(el=>el.classList.toggle('on',el.getAttribute(attr)===val))}
function jump(target,customer){
  if(busy)return;
  if(customer){selected=customer;key='';$('message').value=''}
  screen=target;note();render();
}
function render(){
  const labels={day:'Repair schedule',call:'Call simulator',logs:'Agent decisions',data:'Data inspector'};
  $('heading').textContent=labels[screen]; active('data-screen',screen);
  Object.keys(labels).forEach(id=>$(id).hidden=id!==screen);
  $('date').textContent='SERVICE DAY   /   '+new Date(state.day.visit_date+'T00:00:00').toLocaleDateString('en-IN',{weekday:'long',day:'numeric',month:'short',year:'numeric'}).toUpperCase();
  $('engine').textContent=(state.sql==='sqlite'?'SQLite · local sandbox':'PostgreSQL')+'   /   '+(state.mongo==='off'?'MongoDB off':'MongoDB '+state.mongo)+'   /   '+state.day.id.slice(0,8);
  $('batch').disabled=state.day.revision>=10||state.documents.some(d=>!d.event.event_id.startsWith('demo-'));
  if(screen==='day')schedule();
  if(screen==='call')simulate();
  if(screen==='logs')log();
  if(screen==='data')inspect().catch(e=>note(e.message,true));
}
function schedule(){
  const review=state.visits.filter(v=>state.documents.find(d=>d.customer===v.customer)?.decision.human);
  const stats=[['Reserved slots',state.schedule.length+'/12'],['Ready to dispatch',state.schedule.filter(v=>ready(v.status)).length],
    ['Calls handled',state.visits.filter(v=>v.version).length+'/10'],['Human review',review.length]];
  $('stats').innerHTML=stats.map(([k,v])=>`<div class="card stat"><span>${k}</span><strong>${v}</strong></div>`).join('');
  $('calendar').innerHTML='<thead><tr><th>Time</th>'+cfg.techs.map(n=>`<th>${esc(n)}</th>`).join('')+'</tr></thead><tbody>'+
    cfg.slots.map(slot=>`<tr><td>${slot}</td>`+cfg.techs.map(name=>{
      const v=state.schedule.find(x=>x.slot===slot&&x.technician===name);
      if(!v)return '<td><div class="free">Available</div></td>';
      return `<td><button class="booking" ${v.status==='promoted'?'disabled':'data-customer="'+v.customer+'"'}>${esc(v.name)}${badge(v.status)}</button></td>`;
    }).join('')+'</tr>').join('')+'</tbody>';
  $('waitnum').textContent=state.waiting.length;$('reviewnum').textContent=review.length;
  $('waiting').innerHTML=state.waiting.map((v,i)=>`<div class="person"><span class="avatar">0${i+1}</span>${esc(v.name)}<small>${v.customer}</small></div>`).join('')||'<p class="empty">Queue cleared</p>';
  $('review').innerHTML=review.map(v=>`<button data-customer="${v.customer}" class="person row">${esc(v.name)} ${badge(v.status)}</button>`).join('')||'<p class="empty">No cases need attention.</p>';
}
function simulate(){
  $('customer').innerHTML=state.visits.filter(v=>v.customer<='C10').map(v=>`<option value="${v.customer}">${v.customer} · ${esc(v.name)}</option>`).join('');
  $('customer').value=selected;
  const v=visit(selected), d=state.documents.find(x=>x.customer===selected);
  const items=d?.transcript||[{agent:cfg.menu}];
  $('conversation').innerHTML=items.map(line=>`<div class="bubble ${line.customer?'you':''}">${esc(line.customer||line.agent)}</div>`).join('');
  $('conversation').scrollTop=$('conversation').scrollHeight;
  $('outcome').innerHTML=badge(v.status);
  $('detail').innerHTML=`<p>${esc(v.reason)}</p>`+(d?`<div class="steps">${d.steps.map(s=>'<span>'+esc(s.replaceAll('_',' '))+'</span>').join('')}</div><p class="muted">Event ${d.revision} · ${esc(d.engine)} ${d.faq?' · '+esc(d.faq.source):''}</p>`:'<p class="muted">Choose a key and enter a reply, or send the key on its own.</p>');
  $('fields').textContent=JSON.stringify(d?.details||{},null,2);
  active('data-key',key);
  const blocked=['cancelled','opt_out','handoff','urgent'].includes(v.status);
  document.querySelectorAll('#call button, #message, #lang').forEach(b=>b.disabled=blocked);
  $('send').textContent=blocked?'Call closed':key?'Send · '+key.replace('_',' '):'Send reply →';
}
function log(){
  active('data-filter',filter);
  const docs=state.documents.filter(d=>filter==='all'||d.decision.human);
  $('events').innerHTML='<thead><tr><th>Customer</th><th>Key</th><th>Outcome</th><th>Reason</th><th></th></tr></thead><tbody>'+
    docs.map(d=>`<tr><td>${d.customer} · ${esc(visit(d.customer).name)}</td><td>${esc(d.event.key||'–')}</td><td>${badge(d.decision.status)}</td><td>${esc(d.decision.reason)}</td><td><button class="link" data-customer="${d.customer}">Open</button></td></tr>`).join('')+
    (docs.length?'':'<tr><td colspan="5" class="empty">No events yet.</td></tr>')+'</tbody>';
}
const pre=text=>'<pre>'+esc(text)+'</pre>';
async function inspect(){
  active('data-view',view);
  $('source').textContent=state.sql==='sqlite'?'SQL · SQLite sandbox':'PostgreSQL';
  if(view==='schema'){$('inspect').innerHTML=pre(cfg.schema);return}
  if(view==='sql'){
    $('inspect').innerHTML=pre(cfg.query)+'<div class="tablebox"><table><tr><th>Technician</th><th>Slot</th><th>Customer</th><th>Outcome</th></tr>'+
      state.schedule.map(v=>`<tr><td>${esc(v.technician)}</td><td>${v.slot}</td><td>${esc(v.name)}</td><td>${badge(v.status)}</td></tr>`).join('')+'</table></div>';return;
  }
  const old=view; $('inspect').textContent='Loading…';
  const info=await api(path()+'/evidence');
  if(view!==old)return;
  $('source').textContent=info.source;
  $('inspect').innerHTML=view==='mongo'?pre(JSON.stringify(info.sample,null,2)):
    pre(`db.calls.find({ campaign: "${state.day.id}", "decision.human": true },\n              { customer: 1, "decision.reason": 1 })`)+
    '<div class="pad"><h2>Matching call events · '+info.matches.length+'</h2>'+
    info.matches.map(c=>`<div class="person">${esc(c)} · ${esc(visit(c).name)}</div>`).join('')+'</div>';
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b||busy||!state)return;
  const a=b.dataset;
  if(a.screen)jump(a.screen);
  if(a.customer)jump('call',a.customer);
  if(a.key){key=key===a.key?'':a.key;if(key==='no_answer')$('message').value='';simulate()}
  if(a.example){if(!key&&!visit(selected).version)key='1';$('message').value=a.example;simulate()}
  if(a.filter){filter=a.filter;log()}
  if(a.view){view=a.view;render()}
});
$('customer').onchange=e=>jump('call',e.target.value);
$('send').onclick=()=>perform('Processing reply…',async()=>{
  const payload={customer:selected,key,text:$('message').value.trim()};
  const id=JSON.stringify(payload);
  if(!retry||retry.id!==id)retry={id,event_id:crypto.randomUUID()};
  state=(await api(path()+'/turn',{...payload,event_id:retry.event_id})).state;
  retry=null;key='';$('message').value='';
});
$('batch').onclick=()=>perform('Running ten simulated calls. This can take a moment with a local model…',async()=>{
  state=await api(path()+'/batch',{});screen='day';key='';
});
$('listen').onclick=()=>{
  if(!window.speechSynthesis)return note('Speech playback unavailable.',true);
  speechSynthesis.cancel();
  const msg=new SpeechSynthesisUtterance($('conversation').lastElementChild.textContent);
  msg.lang=/[\u0900-\u097f]/.test(msg.text)?'hi-IN':'en-IN';speechSynthesis.speak(msg);
};
$('dictate').onclick=()=>{
  const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!Speech)return note('This browser does not support dictation. Type a mock reply.',true);
  if(!confirm('Your browser may send audio to its speech service. Use only mock details. Start the microphone?'))return;
  const rec=new Speech();rec.lang=$('lang').value;rec.onresult=e=>$('message').value=e.results[0][0].transcript;
  rec.onerror=()=>note('Dictation unavailable. Type a reply instead.',true);rec.onend=()=>$('speechState').textContent='';
  rec.start();$('speechState').textContent='Listening…';
};
async function newDay(){
  state=await api('/api/days',{});sessionStorage.day=state.day.id;selected='C01';screen='day';key='';retry=null;$('message').value='';filter='all';
}
$('fresh').onclick=()=>perform('Preparing a fresh day…',newDay);
perform('Loading schedule…',async()=>{
  if(sessionStorage.day){try{state=await api('/api/days/'+sessionStorage.day);return}catch(e){if(!e.message.includes('Unknown campaign'))throw e}}
  await newDay();
});
