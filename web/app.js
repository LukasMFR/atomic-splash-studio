/* Atomic Splash Studio — browser controller (ES modules, no remote dependencies). */
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => [...root.querySelectorAll(s)];
const state = {
  chats:[], chat:null, messages:[], models:[], settings:null, presets:[],
  archived:false, search:'', generating:false, generatingChat:null,
  inspector:'run', mobile:false, activeStreaming:null, hasMore:false,
  lastRun:null, connected:false, model:'', pendingAttachments:[], uploading:false,
};
const num = (x, max=0) => x == null || !Number.isFinite(Number(x)) ? '—' : new Intl.NumberFormat('fr-FR',{maximumFractionDigits:max}).format(Number(x));
const sec = x => x == null || !Number.isFinite(Number(x)) ? '—' : `${num(x,2)} s`;
const when = t => {if(!t)return '';const date = new Date(t);return Number.isNaN(date.getTime())?'':new Intl.DateTimeFormat('fr-FR',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}).format(date)};
function icon(id){const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');const use=document.createElementNS('http://www.w3.org/2000/svg','use');use.setAttribute('href',`#ic-${id}`);svg.appendChild(use);svg.setAttribute('aria-hidden','true');return svg}
function escapeAttr(s){return String(s??'').replace(/[&"'<>]/g,c=>({'&':'&amp;','"':'&quot;',"'":'&#39;','<':'&lt;','>':'&gt;'}[c]))}
function toast(msg,isError=false){
  const el=document.createElement('div');
  el.className=`toast${isError?' error':''}`;
  const message=document.createElement('span');
  message.textContent=msg;
  const close=document.createElement('button');
  close.type='button';
  close.className='icon-btn toast-close';
  close.setAttribute('aria-label','Fermer la notification');
  close.append(icon('x'));
  const dismiss=()=>el.remove();
  close.addEventListener('click',()=>{
    clearTimeout(timeout);
    dismiss();
  });
  el.append(message,close);
  $('#toastRegion').append(el);
  const timeout=setTimeout(()=>{
    if(document.activeElement===close)close.addEventListener('blur',dismiss,{once:true});
    else dismiss();
  },6000);
}
async function api(url, opts={}){
  const res=await fetch(url,{headers:{'Accept':'application/json',...(opts.body?{'Content-Type':'application/json'}:{}),...opts.headers},cache:'no-store',...opts});
  if(!res.ok){let msg=`HTTP ${res.status}`;try{const obj=await res.json();msg=obj.detail||obj.message||msg}catch{};throw Error(typeof msg==='string'?msg:JSON.stringify(msg))}
  const type=res.headers.get('content-type')||'';
  if(type.includes('application/json'))return res.json();return res;
}
function setBusy(on){state.generating=on;$('#stopButton').classList.toggle('hidden',!on);$('#sendButton').disabled=on||!!state.chat?.archived;$('#attachFile').disabled=on||!!state.chat?.archived;$('#sendButton').classList.toggle('hidden',on);$('#streamStatus').querySelector('.status-dot').className=`status-dot${on?' busy':state.connected?' online':' offline'}`;$('#streamStatus').lastElementChild.textContent=on?'Génération…':state.connected?'Prêt':'Hors ligne';$('#composerInfo').textContent=on?'Le modèle génère une réponse…':'Entrée pour envoyer · Maj + Entrée pour une ligne'}
function setTheme(theme){
  // The system choice follows THIS browser, not the server's shared config.
  if(!['system','dark','light'].includes(theme))theme='system';
  document.documentElement.dataset.theme=theme;
  if(state.settings)state.settings.theme=theme;
  $('#themeSelect').value=theme;
  const activeDark=theme==='dark'||(theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches);
  $('meta[name="theme-color"]').content=activeDark?'#0c1219':'#f4f7f9';
  $('#themeSidebar').replaceChildren(icon(activeDark?'sun':'moon'));
}
function changeTheme(theme){
  setTheme(theme);
  // A deliberate per-client choice; old versions wrote `dark` on every launch.
  try{localStorage.setItem('splash-studio-theme-choice-v2',theme)}catch{}
}
// macOS / browser theme can change while the web app remains open.
matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change',()=>{
  if(document.documentElement.dataset.theme==='system')setTheme('system');
});
const narrow=matchMedia('(max-width:740px)');
const compact=matchMedia('(max-width:1070px)');
function syncPanels(){
  const shell=$('#shell');
  const sidebar=narrow.matches&&shell.classList.contains('sidebar-open');
  const inspector=compact.matches&&shell.classList.contains('inspector-open');
  $('.workspace').inert=sidebar||inspector;
  $('#sidebar').inert=narrow.matches?!sidebar:inspector;
  $('#inspector').inert=compact.matches&&!inspector;
  $('#openSidebar').setAttribute('aria-expanded',String(!narrow.matches||sidebar));
  $('#openInspector').setAttribute('aria-expanded',String(!compact.matches||inspector));
}
function mobileClose(){
  const shell=$('#shell');
  const trigger=shell.classList.contains('sidebar-open')?'#openSidebar':
    shell.classList.contains('inspector-open')?'#openInspector':null;
  shell.classList.remove('sidebar-open','inspector-open');
  syncPanels();
  if(trigger)$(trigger).focus();
}
function openSidebar(){
  mobileClose();
  if(narrow.matches)$('#shell').classList.add('sidebar-open');
  syncPanels();
  $('#searchChats').focus();
}
function openInspector(tab=state.inspector){
  mobileClose();
  if(compact.matches)$('#shell').classList.add('inspector-open');
  syncPanels();
  switchPanel(tab);
  $('.inspector-tab.active').focus();
}
function switchPanel(which){
  state.inspector=which;
  for(const tab of $$('.inspector-tab')){
    const selected=tab.dataset.panel===which;
    tab.classList.toggle('active',selected);
    tab.setAttribute('aria-selected',String(selected));
    tab.tabIndex=selected?0:-1;
    document.getElementById(tab.getAttribute('aria-controls')).classList.toggle('hidden',!selected);
  }
  $('.inspector-scroll').scrollTop=0;
}
function setOnline(ok,message=''){
  state.connected=ok;$('#sidebarDot').className=`status-dot ${ok?'online':'offline'}`;
  $('#sidebarEngineStatus').textContent=message|| (ok?'Connecté au serveur':'Serveur hors ligne');
  $('#connBadge').textContent=ok?'Connecté':'Déconnecté';
  if(!state.generating){$('#streamStatus .status-dot').className=`status-dot ${ok?'online':'offline'}`;$('#streamStatus').lastElementChild.textContent=ok?'Prêt':'Hors ligne'}
}
function setModelOptions(){
  const sel=$('#topModel');const remembered=state.chat?.model||state.model||state.settings?.default_model||sel.value;
  sel.replaceChildren();let entry=document.createElement('option');entry.value='';entry.textContent='Choisir un modèle';sel.append(entry);
  const vals=new Set();for(const m of state.models){if(vals.has(m.id))continue;vals.add(m.id);const opt=document.createElement('option');opt.value=m.id;opt.textContent=m.id.replace(/^.*\//,'').replace(/^atomic-splash-/, 'Splash · ').replace(/-text$/,'');opt.title=m.id;sel.append(opt)}
  if(remembered&&!vals.has(remembered)){const opt=document.createElement('option');opt.value=remembered;opt.textContent=remembered;sel.append(opt)}
  sel.value=remembered||'';state.model=sel.value;
}
async function refreshModels(){
  const data=await api('/api/models');state.models=data.models||[];setOnline(data.connected,data.error||(data.connected?`${data.models.length} modèle(s) disponible(s)`:'Connexion impossible'));
  setModelOptions();return data;
}
function groupLabel(stamp){const d=new Date(stamp);const a=new Date();const diff=(a-d)/86400000;if(diff<1&&a.toDateString()===d.toDateString())return 'Aujourd’hui';if(diff<2)return 'Hier';if(diff<7)return '7 derniers jours';return 'Plus ancien'}
function sidebarRow(ch){
  const root=document.createElement('div');root.className='chat-row'+(state.chat?.id===ch.id?' selected':'');root.dataset.id=ch.id;
  const open=document.createElement('button');open.className='chat-title-btn';open.type='button';open.append(icon('file'));open.firstChild.classList.add('chat-glyph');
  const title=document.createElement('span');title.className='chat-label';title.textContent=ch.title;title.title=ch.title;open.append(title);
  if(ch.pinned){const pin=icon('pin');pin.classList.add('row-pin');open.append(pin)}
  open.addEventListener('click',()=>selectChat(ch.id).catch(e=>toast(e.message,true)));root.append(open);
  const more=document.createElement('button');more.className='row-menu';more.title='Actions de la conversation';more.setAttribute('aria-label',`Actions : ${ch.title}`);more.append(icon('more'));more.addEventListener('click',e=>showChatMenu(e,ch));root.append(more);
  return root;
}
let menu=null;
function closeMenu(){menu?.remove();menu=null;document.removeEventListener('pointerdown',clickAway,true)}
function clickAway(e){if(menu&&!menu.contains(e.target)&&!e.target.closest('.row-menu'))closeMenu()}
function showChatMenu(e,ch){closeMenu();const m=document.createElement('div');m.className='context-menu';m.setAttribute('role','menu');const entries=[
  ["Ouvrir",'chevron',()=>selectChat(ch.id)],
  ["Renommer",'file',async()=>{await selectChat(ch.id);await renameCurrent()}],
  [ch.pinned?'Désépingler':'Épingler','pin',()=>patchChat(ch.id,{pinned:!ch.pinned})],
  [ch.archived?'Désarchiver':'Archiver','archive',()=>patchChat(ch.id,{archived:!ch.archived})],
  ["Supprimer",'trash',()=>deleteCurrent(ch.id)],
];for(const [label,sym,cb] of entries){const b=document.createElement('button');b.type='button';b.setAttribute('role','menuitem');b.append(icon(sym),document.createTextNode(label));if(label==='Supprimer')b.classList.add('danger-text');b.addEventListener('click',async()=>{closeMenu();try{await cb()}catch(e){toast(e.message,true)}});m.append(b)}
  m.style.left=`${Math.max(8,Math.min(innerWidth-198,e.clientX-172))}px`;
  m.style.top=`${Math.min(innerHeight-190,e.clientY+7)}px`;
  document.body.append(m);menu=m;setTimeout(()=>document.addEventListener('pointerdown',clickAway,true),0)
}
function renderSidebar(){
  const list=$('#chatList');list.replaceChildren();$('#chatCount').textContent=num(state.chats.length);
  if(!state.chats.length){const p=document.createElement('div');p.className='list-empty';p.textContent=state.search?'Aucune conversation correspondante.':state.archived?'Les archives sont vides.':'Aucune conversation pour le moment.';list.append(p);return}
  let last='';for(const ch of state.chats){const g=ch.pinned?'Épinglées':groupLabel(ch.updated_at);if(g!==last){const group=document.createElement('div');group.className='list-group-label';group.textContent=g;list.append(group);last=g}list.append(sidebarRow(ch))}
}
let listVersion=0, navigation=0, creating=false;
const drafts=new Map();
async function listChats(){
  const version=++listVersion;
  const chats=await api(`/api/chats?archived=${state.archived}&search=${encodeURIComponent(state.search)}`);
  if(version!==listVersion)return;
  state.chats=chats;
  renderSidebar();
}
function displayChat({chat=null,messages=[],has_more=false,pending_attachments=[]}={}){
  const prompt=$('#prompt');
  const previous=state.chat?.id;
  if(previous!==chat?.id){
    if(prompt.value)drafts.set(previous,prompt.value);
    else drafts.delete(previous);
    prompt.value=drafts.get(chat?.id)||'';
    resizePrompt();
  }
  state.chat=chat;
  state.messages=messages;
  state.hasMore=has_more;
  state.pendingAttachments=pending_attachments;
  state.lastRun=[...messages].reverse().find(m=>m.role==='assistant')||null;
  renderAttachmentTray();
  showChat();
  renderSidebar();
  mobileClose();
}
async function createChat(keepPrompt=false){
  if(creating||state.uploading&&!keepPrompt)return;
  if(state.generating){toast('Une génération est en cours. Arrête-la avant de créer une autre conversation.',true);return}
  creating=true;
  const version=++navigation;
  try{
    const chat=await api('/api/chats',{method:'POST',body:JSON.stringify({title:'Nouvelle conversation',model:state.model})});
    if(version!==navigation)return;
    if(keepPrompt){
      drafts.set(chat.id,$('#prompt').value);
      $('#prompt').value='';
    }
    displayChat({chat});
    history.pushState({chat:chat.id},'',`?chat=${encodeURIComponent(chat.id)}`);
    listChats().catch(e=>toast(e.message,true));
    $('#prompt').focus();
    return chat;
  }finally{creating=false}
}
async function selectChat(id,route=true,force=false){
  const version=++navigation;
  if(state.chat?.id===id&&!force){mobileClose();return}
  const data=await api(`/api/chats/${encodeURIComponent(id)}`);
  if(version!==navigation)return;
  displayChat(data);
  if(route)history.pushState({chat:id},'',`?chat=${encodeURIComponent(id)}`);
}
function showChat(){
  $('#threadName').textContent=state.chat?.title||'Nouvelle conversation';
  $('#welcome').classList.toggle('hidden',state.messages.length>0);
  const wrap=$('#messages');for(const el of $$('.message, .load-older',wrap))el.remove();
  if(state.hasMore){const b=document.createElement('button');b.className='button outline load-older';b.textContent='Afficher les messages précédents';b.addEventListener('click',loadOlder);wrap.insertBefore(b,$('#welcome'))}
  for(const msg of state.messages)wrap.append(renderMessage(msg));
  updateInspector();updateToolsInspector();setModelOptions();
  $('#archiveChat').lastChild.textContent=state.chat?.archived?' Désarchiver':' Archiver';
  $('#pinChat').lastChild.textContent=state.chat?.pinned?' Désépingler':' Épingler';
  $('#prompt').disabled=!!state.chat?.archived;
  $('#attachFile').disabled=state.uploading||state.generating||!!state.chat?.archived;
  $('#sendButton').disabled=state.generating||!!state.chat?.archived;
  $('#prompt').placeholder=state.chat?.archived?'Conversation archivée':'Écris un message ou colle un prompt complexe…';
  requestAnimationFrame(()=>{$('#transcript').scrollTop=state.messages.length?$('#transcript').scrollHeight:0;decorateAll(wrap)})
}
async function loadOlder(){if(!state.hasMore||!state.messages.length)return;
  const first=state.messages[0].id;const scroller=$('#transcript');const oldHeight=scroller.scrollHeight;const oldTop=scroller.scrollTop;
  const data=await api(`/api/chats/${state.chat.id}?before=${encodeURIComponent(first)}&limit=100`);
  if(first!==state.messages[0]?.id)return;
  state.messages=[...data.messages,...state.messages];state.hasMore=data.has_more;
  showChat();requestAnimationFrame(()=>{scroller.scrollTop=oldTop+scroller.scrollHeight-oldHeight;});
}
async function patchChat(id,changes){const data=await api(`/api/chats/${id}`,{method:'PATCH',body:JSON.stringify(changes)});if(state.chat?.id===id){state.chat=data;showChat()};await listChats();toast('Conversation mise à jour.');return data}
async function confirmAction(title,text,label='Confirmer'){
  const dlg=$('#dialog');$('#dialogTitle').textContent=title;$('#dialogMessage').textContent=text;$('#dialogConfirm').textContent=label;
  return new Promise(resolve=>{const onclose=()=>{dlg.removeEventListener('close',onclose);resolve(dlg.returnValue==='confirm')};dlg.addEventListener('close',onclose);dlg.showModal()})
}
async function renameCurrent(){if(!state.chat)return;const name=await promptDialog('Renommer la conversation',state.chat.title);if(name!==null&&name.trim())await patchChat(state.chat.id,{title:name.trim()})}
async function promptDialog(title,initial){const dlg=$('#dialog'), form=$('form',dlg);$('#dialogTitle').textContent=title;$('#dialogMessage').textContent='Modifie le titre de la conversation.';$('#dialogConfirm').textContent='Enregistrer';const field=document.createElement('input');field.type='text';field.maxLength=110;field.value=initial;field.className='rename-input';field.setAttribute('aria-label','Nouveau titre de la conversation');form.insertBefore(field,$('.dialog-actions',form));
  return new Promise(resolve=>{const onclose=()=>{dlg.removeEventListener('close',onclose);field.remove();resolve(dlg.returnValue==='confirm'?field.value:null)};dlg.addEventListener('close',onclose);dlg.showModal();setTimeout(()=>{field.focus();field.select()},0)})
}
async function deleteCurrent(id=state.chat?.id){if(!id)return;const okay=await confirmAction('Supprimer la conversation','Cette opération effacera tous ses messages, y compris le raisonnement et les métriques. Elle ne peut pas être annulée.','Supprimer');if(!okay)return;
  await api(`/api/chats/${id}`,{method:'DELETE'});if(state.chat?.id===id){++navigation;displayChat();history.replaceState(null,'','/')};drafts.delete(id);await listChats();toast('Conversation supprimée.')
}
function localDate(iso){return when(iso)}
function renderMessageStatus(status, msg){
  const {tokens_per_second:speed, completion_tokens, approx_total_tokens:estimate, elapsed_seconds:elapsed} = msg.metrics || {};
  const tokens = completion_tokens ?? msg.usage?.completion_tokens;
  const label = msg.status === 'streaming' ? 'Génération en cours'
    : msg.status === 'error' ? 'Erreur'
    : msg.status === 'interrupted' ? 'Interrompue' : 'Terminé';
  const parts = [label];
  if(msg.finish_reason)parts.push(msg.finish_reason);
  if(speed != null)parts.push(`${num(speed,1)}\u00a0tok/s`);
  if(tokens != null)parts.push(`${num(tokens)}\u00a0tokens`);
  else if(msg.status !== 'streaming' && estimate != null)parts.push(`≈\u00a0${num(estimate)}\u00a0tokens`);
  if(elapsed != null && msg.status !== 'streaming')parts.push(`${sec(elapsed).replace(' ', '\u00a0')} au total`);
  status.textContent = parts.join(' · ');
  if(msg.error){
    const error = document.createElement('span');
    error.className = 'error-word';
    error.textContent = msg.error;
    status.append(error);
  }
  if(!msg.content && msg.reasoning && msg.status !== 'streaming'){
    const note = document.createElement('span');
    note.className = 'empty-warning';
    note.textContent = 'Réflexion sans réponse finale';
    status.append(note);
  }
}
function renderMessage(msg){
  const el=document.createElement('article');el.className=`message ${msg.role}`;el.dataset.mid=msg.id;
  const avatar=document.createElement('div');avatar.className='message-avatar';avatar.textContent=msg.role==='user'?'VO':'AI';avatar.title=msg.role==='user'?'Vous':'Assistant';el.append(avatar);
  const main=document.createElement('div');main.className='message-main';el.append(main);
  const head=document.createElement('div');head.className='message-heading';const author=document.createElement('strong');author.className='message-author';author.textContent=msg.role==='user'?'Vous':msg.model||'Assistant';head.append(author);const date=document.createElement('time');date.className='message-date';date.textContent=localDate(msg.created_at);head.append(date);
  const ops=document.createElement('div');ops.className='message-ops';const copy=document.createElement('button');copy.title='Copier le texte';copy.setAttribute('aria-label','Copier le message');copy.append(icon('copy'));copy.addEventListener('click',()=>copyText(msg.content,'Message copié.'));ops.append(copy);
  if(msg.role==='user'){const reuse=document.createElement('button');reuse.title='Réutiliser ce prompt';reuse.setAttribute('aria-label','Réutiliser ce prompt');reuse.append(icon('refresh'));reuse.addEventListener('click',()=>{$('#prompt').value=msg.content;resizePrompt();$('#prompt').focus()});ops.append(reuse)}head.append(ops);main.append(head);
  if(msg.role==='assistant'){
    const details=document.createElement('details');details.className='reasoning'+(!msg.reasoning?' no-thinking':'');if(msg.status==='streaming')details.open=true;
    const summary=document.createElement('summary');summary.className='reasoning-toggle';summary.append(icon('brain'));const t=document.createElement('span');t.textContent='Réflexion';summary.append(t);const prev=document.createElement('span');prev.className='reasoning-preview';prev.textContent=msg.reasoning?`${num(msg.reasoning.length)} caractères`:'';summary.append(prev);summary.append(icon('chevron'));summary.lastChild.classList.add('chevron');
    details.append(summary);const reason=document.createElement('div');reason.className='reasoning-text';reason.textContent=msg.reasoning;details.append(reason);main.append(details);
  }
  const content=document.createElement('div');content.className='message-content';if(msg.role==='assistant'){
    if(msg.status==='streaming'){content.className+=' raw-stream';content.textContent=msg.content||''}
    else if(msg.html){content.innerHTML=msg.html}
    else if(msg.content){content.textContent=msg.content}else{content.textContent='Aucune réponse finale renvoyée par le modèle.';content.classList.add('dim-empty')}
  }else{content.textContent=msg.content}main.append(content);
  if(msg.attachments?.length)main.append(renderMessageAttachments(msg.attachments));
  if(msg.role==='assistant'&&msg.tool_events?.length){const tools=document.createElement('div');tools.className='message-tools';for(const tool of msg.tool_events)tools.append(renderToolEntry(tool));main.append(tools)}
  if(msg.role==='assistant'){
    const status = document.createElement('div');
    status.className = 'msg-state';
    renderMessageStatus(status, msg);
    main.append(status);
  }
  return el;
}
let mathLoaded=false,mathLoading=false;
function decorateAll(root=document){
  for(const pre of $$('pre',root)){
    if(pre.dataset.enhanced)continue;pre.dataset.enhanced='1';
    const code=$('code',pre);if(!code)continue;
    const language=([...(code.classList||[])].find(x=>x.startsWith('language-'))||'language-text').slice(9);
    const bar=document.createElement('div');bar.className='code-head';const left=document.createElement('span');left.textContent=language||'texte';bar.append(left);
    const copy=document.createElement('button');copy.type='button';copy.append(icon('copy'),document.createTextNode('Copier'));copy.addEventListener('click',()=>copyText(code.textContent,'Code copié.'));bar.append(copy);pre.prepend(bar);
    if(window.Prism){try{window.Prism.highlightElement(code)}catch(e){console.debug('Prism:',e)}}
  }
  for(const a of $$('.message-content a',root)){a.target='_blank';a.rel='noopener noreferrer'}
  for(const table of $$('.message-content table',root)){if(table.parentElement?.classList.contains('table-scroll'))continue;const scroll=document.createElement('div');scroll.className='table-scroll';table.replaceWith(scroll);scroll.append(table)}
  if(!mathLoaded&&!mathLoading&&$$('.math',root).length){
    mathLoading=true;window.MathJax={tex:{inlineMath:[['\\(','\\)']],displayMath:[['\\[','\\]']]},svg:{fontCache:'local'}};
    const tag=document.createElement('script');tag.src='/assets/mathjax/tex-svg.js';tag.async=true;tag.onload=()=>{mathLoaded=true;mathLoading=false;window.MathJax?.typesetPromise?.().catch(()=>{})};tag.onerror=()=>{mathLoading=false};document.head.append(tag)
  }else if(mathLoaded&&$$('.math',root).length){window.MathJax?.typesetPromise?.([root]).catch(()=>{})}
}
async function copyText(content,success='Copié.'){try{await navigator.clipboard.writeText(content);toast(success)}catch{toast('Copie indisponible dans ce navigateur.',true)}}
function scrollIfNearBottom(){const el=$('#transcript');const near=el.scrollHeight-el.scrollTop-el.clientHeight<130;if(near)requestAnimationFrame(()=>el.scrollTop=el.scrollHeight)}
function updateInspector(msg=state.lastRun){
  $('#lastRunState').textContent=msg?.status==='streaming'?'En cours':msg?.status==='done'?'Terminée':msg?.status==='error'?'Erreur':msg?.status==='interrupted'?'Interrompue':'Aucune';
  const m=msg?.metrics||{},usage=msg?.usage||{};
  const speed=m.tokens_per_second??(state.generating?m.estimated_tokens_per_second:null);
  $('.speed-label').textContent=m.tokens_per_second!=null?'Vitesse de sortie mesurée':state.generating?'Débit approximatif (texte reçu)':'Vitesse indisponible (API sans usage)';
  $('#metricSpeed').textContent=speed!=null?num(speed,1):'—';$('#speedBar').style.width=`${Math.max(0,Math.min(100,(speed||0)/80*100))}%`;
  $('#metricTokens').textContent=m.completion_tokens!=null?num(m.completion_tokens):m.approx_total_tokens!=null?'≈ '+num(m.approx_total_tokens):'—';
  $('#metricThinking').textContent=m.reasoning_tokens!=null?num(m.reasoning_tokens):'—';
  $('#metricTtft').textContent=sec(m.ttft_seconds);$('#metricDuration').textContent=sec(m.elapsed_seconds);
  $('#metricModel').textContent=msg?.model||state.model||'—';$('#metricFinish').textContent=msg?.finish_reason||'—';
  $('#metricAnswer').textContent=msg?.content?`${num(msg.content.length)} caractères`:'—';
}
function resizePrompt(){const t=$('#prompt');t.style.height='auto';t.style.height=Math.min(240,Math.max(60,t.scrollHeight))+'px';$('#characterCount').textContent=num(t.value.length)}
function submitUser(e){e?.preventDefault();if(creating||state.generating||state.uploading||state.chat?.archived)return;const text=$('#prompt').value.trim();if(!text)return;
  if(!state.chat){createChat(true).then(chat=>{if(chat&&state.chat===chat)doSend(text)}).catch(e=>toast(e.message,true))}else doSend(text)
}
function formSettings(){const form=$('#settingsForm');const data={};for(const [k,v] of new FormData(form).entries()){if(k==='effort')data[k]=v;else data[k]=Number(v)}return data}
function populateSettings(){const form=$('#settingsForm');if(!state.settings)return;for(const [key,value] of Object.entries(state.settings)){const el=form.elements.namedItem(key);if(el){el.value=String(value)}}$('#tempOutput').textContent=num(Number(form.elements.namedItem('temperature').value),2);
  $('#themeSelect').value=state.settings.theme;$('#connectionForm').elements.namedItem('api_url').value=state.settings.api_url;
}
async function doSend(text){
  const chatId=state.chat.id;
  const model=$('#topModel').value||state.model||state.settings?.default_model||'';
  if(!model){toast('Sélectionne un modèle dans la barre supérieure.',true);openInspector('system');return}
  const attachments=[...state.pendingAttachments];const stamp=new Date().toISOString();const user={id:'pending-u-'+Date.now(),role:'user',content:text,created_at:stamp,status:'done',attachments};
  const assistant={id:'pending-a-'+Date.now(),role:'assistant',content:'',reasoning:'',created_at:stamp,status:'streaming',model,params:formSettings(),metrics:{},tool_events:[]};
  state.messages.push(user,assistant);state.lastRun=assistant;$('#welcome').classList.add('hidden');$('#messages').append(renderMessage(user),renderMessage(assistant));$('#prompt').value='';resizePrompt();scrollIfNearBottom();setBusy(true);updateToolsInspector();state.generatingChat=chatId;state.activeStreaming=assistant;
  let accepted=false,ended=false,buf='',pendingReason='',pendingAnswer='',raf=0;let start=performance.now(),first=0;
  const node=$(`[data-mid="${CSS.escape(assistant.id)}"]`);
  const reasoningText=$('.reasoning-text',node),reasoningDetails=$('.reasoning',node),preview=$('.reasoning-preview',node),content=$('.message-content',node),status=$('.msg-state',node);
  const flush=()=>{raf=0;if(pendingReason){reasoningText.append(document.createTextNode(pendingReason));assistant.reasoning+=pendingReason;preview.textContent=`${num(assistant.reasoning.length)} caractères`;reasoningDetails.classList.remove('no-thinking');pendingReason=''}if(pendingAnswer){content.append(document.createTextNode(pendingAnswer));assistant.content+=pendingAnswer;pendingAnswer=''}
    if(state.chat?.id===chatId){const elapsed=(performance.now()-start)/1000;let len=assistant.content.length+assistant.reasoning.length;assistant.metrics={elapsed_seconds:elapsed,estimated_tokens_per_second:len/3.8/Math.max(elapsed,.1),approx_total_tokens:Math.round(len/3.8)};updateInspector(assistant);scrollIfNearBottom()}
  };
  const push=(kind,part)=>{if(!part)return;if(!first)first=performance.now();if(kind==='reasoning')pendingReason+=part;else pendingAnswer+=part;if(!raf)raf=requestAnimationFrame(flush)};
  try{
    const res=await fetch(`/api/chats/${chatId}/generate`,{method:'POST',headers:{'Content-Type':'application/json','Accept':'application/x-ndjson'},body:JSON.stringify({content:text,model,params:formSettings(),attachment_ids:attachments.map(a=>a.id),web_enabled:$('#webEnabled').checked,tools_enabled:$('#toolsEnabled').checked,send_images:$('#visionEnabled').checked})});
    if(!res.ok){let err;try{err=(await res.json()).detail}catch{err=`HTTP ${res.status}`};throw Error(err)}
    const reader=res.body.getReader(),decoder=new TextDecoder();
    while(true){const {value,done}=await reader.read();if(done)break;buf+=decoder.decode(value,{stream:true});const lines=buf.split('\n');buf=lines.pop()||'';
      for(const line of lines){if(!line.trim())continue;let ev;try{ev=JSON.parse(line)}catch{continue}
        if(ev.type==='delta')push(ev.data.kind,ev.data.text);
        if(ev.type==='tool_start'){assistant.tool_events.push(ev.data);syncMessageTools(node,assistant);updateToolsInspector()}
        if(ev.type==='tool_result'){const pos=assistant.tool_events.findIndex(t=>t.id===ev.data.id);if(pos!==-1)assistant.tool_events[pos]=ev.data;else assistant.tool_events.push(ev.data);syncMessageTools(node,assistant);updateToolsInspector()}
        if(ev.type==='start'){accepted=true;if(state.chat?.id===chatId){state.pendingAttachments=[];renderAttachmentTray()}user.id=ev.data.user_id;assistant.id=ev.data.assistant_id;node.dataset.mid=assistant.id}
        if(ev.type==='error'){toast(ev.data.message||'La génération a échoué.',true);status.textContent=`Erreur · ${ev.data.message||''}`;assistant.status='error'}
        if(ev.type==='done'){if(raf){cancelAnimationFrame(raf);flush()}
          assistant.status=ev.data.status;assistant.metrics=ev.data.metrics||{};assistant.usage=ev.data.usage||{};assistant.finish_reason=ev.data.finish_reason;assistant.error=ev.data.error;assistant.tool_events=ev.data.tool_events||assistant.tool_events;syncMessageTools(node,assistant);updateToolsInspector();
          if(ev.data.html){content.classList.remove('raw-stream');content.innerHTML=ev.data.html;decorateAll(content)}
          else if(!assistant.content){content.classList.remove('raw-stream');content.textContent=assistant.reasoning?'Réflexion terminée, mais aucune réponse finale n’a été générée.':'Aucune réponse produite.'}
          if(!assistant.reasoning)reasoningDetails.classList.add('no-thinking');else if(assistant.reasoning.length>9000)reasoningDetails.open=false;
          renderMessageStatus(status, assistant);
          if(state.chat?.id===chatId)updateInspector(assistant);ended=true;
        }
      }
    }
    if(!ended)throw Error('Flux interrompu avant la fin de la réponse.');
  }catch(e){
    toast(`Erreur de génération : ${e.message}`,true);
    if(!accepted){
      if(state.chat?.id===chatId){
        if(!$('#prompt').value){$('#prompt').value=text;resizePrompt()}
      }else if(!drafts.get(chatId))drafts.set(chatId,text);
    }
    assistant.status='error';
    status.textContent=`Erreur · ${e.message}`;
  }finally{
    if(raf){cancelAnimationFrame(raf);flush()}
    setBusy(false);
    state.generatingChat=null;
    state.activeStreaming=null;
    updateToolsInspector();
    if(state.chat?.id===chatId){
      if(!ended||!node.isConnected)await selectChat(chatId,false,true).catch(e=>toast(e.message,true));
      else updateInspector(assistant);
    }
    await listChats().catch(()=>{});
    const current=state.chats.find(chat=>chat.id===chatId);
    if(current&&state.chat?.id===chatId){
      state.chat=current;
      $('#threadName').textContent=current.title;
    }
  }
}

function fileSize(bytes){return bytes<1024?num(bytes)+' o':num(bytes/1024,1)+' Kio'}
function renderMessageAttachments(items){
  const root=document.createElement('div');root.className='message-attachments';
  for(const item of items){const a=document.createElement('a');a.className='attachment-chip';a.href=`/api/chats/${encodeURIComponent(item.chat_id||state.chat?.id||'')}/attachments/${encodeURIComponent(item.id)}/download`;a.title=`Télécharger ${item.name}`;a.append(icon('file'));const name=document.createElement('span');name.textContent=item.name;a.append(name);const small=document.createElement('span');small.className='chip-size';small.textContent=fileSize(item.size);a.append(small);root.append(a)}
  return root;
}
function renderToolEntry(tool){
  const div=document.createElement('div');div.className='tool-entry'+(tool.status==='error'?' error':'');
  const header=document.createElement('div');header.className='tool-title';header.append(icon('bolt'));
  const name=document.createElement('span');name.textContent=tool.name==='web_search'?'Recherche web':tool.name==='read_webpage'?'Lecture web':tool.name==='calculator'?'Calculatrice':tool.name==='current_datetime'?'Date et heure':tool.name==='read_attachment'?'Pièce jointe':tool.name;header.append(name);
  const status=document.createElement('span');status.className='tool-status';status.textContent=tool.status==='running'?'En cours…':tool.status==='error'?'Échec':'Terminé';header.append(status);div.append(header);
  const warning=tool.result?.error||tool.result?.data?.warning;
  if(warning){
    const note=document.createElement('p');
    note.className='tool-warning';
    note.textContent=warning;
    div.append(note);
  }
  const data=tool.result?.data;
  const sources=data?.results||(data?.url?[{url:data.url,title:data.name||data.url}]:[]);if(Array.isArray(sources)&&sources.length){const links=document.createElement('div');links.className='tool-sources';for(const source of sources){try{const u=new URL(source.url);if(!['http:','https:'].includes(u.protocol))continue;const a=document.createElement('a');a.href=u.href;a.target='_blank';a.rel='noopener noreferrer';a.textContent=source.title||u.hostname;links.append(a);if(source.snippet){const d=document.createElement('small');d.textContent=source.snippet;links.append(d)}}catch{}}div.append(links)}
  const details=document.createElement('details');const sum=document.createElement('summary');sum.textContent='Entrées / résultat';details.append(sum);const pre=document.createElement('pre');pre.textContent=JSON.stringify({arguments:tool.arguments,result:tool.result},null,2).slice(0,12000);details.append(pre);div.append(details);return div;
}
function syncMessageTools(node,msg){if(!node)return;const main=$('.message-main',node);let root=$('.message-tools',main);if(!root){root=document.createElement('div');root.className='message-tools';main.append(root)}root.replaceChildren();for(const e of msg.tool_events||[])root.append(renderToolEntry(e));}
function updateToolsInspector(){const msg=state.generatingChat===state.chat?.id?state.activeStreaming:state.lastRun;const list=$('#toolTimeline');const entries=msg?.tool_events||[];$('#toolCount').textContent=entries.length+' appel'+(entries.length>1?'s':'');list.replaceChildren();if(!entries.length){const empty=document.createElement('p');empty.className='tool-empty';empty.textContent='Aucun appel d’outil pour cette génération.';list.append(empty)}else for(const item of entries)list.append(renderToolEntry(item))}
function renderAttachmentTray(){const tray=$('#attachmentTray');tray.replaceChildren();tray.classList.toggle('hidden',!state.pendingAttachments.length);for(const item of state.pendingAttachments){const chip=document.createElement('div');chip.className='attachment-chip';chip.append(icon('file'));const label=document.createElement('span');label.textContent=item.name;chip.append(label);const size=document.createElement('span');size.className='chip-size';size.textContent=fileSize(item.size);chip.append(size);const button=document.createElement('button');button.type='button';button.title='Retirer la pièce jointe';button.setAttribute('aria-label','Retirer '+item.name);button.append(icon('x'));button.addEventListener('click',async()=>{try{await api(`/api/chats/${state.chat.id}/attachments/${item.id}`,{method:'DELETE'});state.pendingAttachments=state.pendingAttachments.filter(x=>x.id!==item.id);renderAttachmentTray()}catch(e){toast(e.message,true)}});chip.append(button);tray.append(chip)}}
async function addAttachments(files){if(!files.length||creating||state.generating||state.uploading||state.chat?.archived)return;state.uploading=true;$('#attachFile').disabled=true;try{
  const chat=state.chat||await createChat(true);if(!chat)return;
  const max=6-state.pendingAttachments.length;if(files.length>max){toast('6 pièces jointes maximum par message.',true);files=files.slice(0,max)}
  for(const file of files){if(state.chat?.id!==chat.id)break;if(file.size>8*1024*1024){toast(`${file.name}: 8 Mio maximum.`,true);continue}
    const data=new FormData();data.append('file',file,file.name);
    try{const response=await fetch(`/api/chats/${chat.id}/attachments`,{method:'POST',body:data});if(!response.ok){const err=await response.json();throw Error(err.detail||`HTTP ${response.status}`)}const item=await response.json();if(state.chat?.id!==chat.id)break;if(!state.pendingAttachments.some(x=>x.id===item.id))state.pendingAttachments.push(item);renderAttachmentTray();if(item.is_image&&!$('#visionEnabled').checked)toast('Image jointe : active Vision uniquement avec un modèle multimodal.')}
    catch(e){toast(`${file.name} : ${e.message}`,true)}
  }
}finally{state.uploading=false;$('#attachFile').disabled=!!state.chat?.archived;$('#prompt').focus()}}
function restoreModes(){for(const key of ['webEnabled','toolsEnabled','visionEnabled']){const initial=key==='toolsEnabled';try{const val=localStorage.getItem('splash-studio-'+key);$('#'+key).checked=val===null?initial:val==='true'}catch{$('#'+key).checked=initial}}}
function saveModes(){for(const key of ['webEnabled','toolsEnabled','visionEnabled']){try{localStorage.setItem('splash-studio-'+key,String($('#'+key).checked))}catch{}}}
async function loadCapabilities(){const data=await api('/api/capabilities');if(data.extensions?.length)$('#fileInput').accept=data.extensions.join(',');$('#webAvailability').textContent=data.web_available?'Recherche disponible (DDGS). Les résultats dépendent du fournisseur et de la connexion Internet.':'Recherche indisponible : installe les dépendances du projet (ddgs).';}
function templateText(key){return {
  python:'Write a complete, self-contained Python 3.12 program implementing a thread-safe LRU cache with TTL expiration, an injectable monotonic clock, and comprehensive unittest tests. Explain complexity and subtle concurrency pitfalls. Include runnable code first.',
  security:'Build a local-only Python 3.12 cryptographic lab: implement a toy Feistel block cipher, CBC mode, PKCS#7 validation and a boolean padding oracle. Demonstrate plaintext recovery without the key, include tests and an encrypt-then-MAC defense. Use only the standard library, do not claim unexecuted tests passed, and begin with working code.',
  benchmark:'Explain how transformer inference on Apple Silicon works: unified memory, bandwidth, Metal, MoE expert routing, SSD offloading and speculative decoding (DFlash2). Include accurate equations, practical benchmarks, caveats, and optimization strategies for an M3 Pro with 36 GB RAM. Be thorough but avoid repetition.',
}[key]||''}
async function loadPresets(){state.presets=await api('/api/presets');const sel=$('#presetSelect');sel.replaceChildren();const opt=document.createElement('option');opt.value='';opt.textContent='Réglages actuels';sel.append(opt);for(const p of state.presets){const el=document.createElement('option');el.value=p.id;el.textContent=p.name;sel.append(el)}}
function showKeyStatus(data){
  const messages={
    environment:'La clé définie dans l’environnement du serveur est prioritaire.',
    keychain:'Clé disponible dans le trousseau du système.',
    session:'Clé conservée en mémoire pour cette session uniquement.',
    none:'Aucune clé configurée. Laisse ce champ vide si le moteur fonctionne sans clé.'
  };
  $('#keyStatus').textContent=messages[data.key_store]||messages.none;
}
async function bootstrap(){
  try{const data=await api('/api/settings');state.settings=data.settings;let clientTheme=null;try{clientTheme=localStorage.getItem('splash-studio-theme-choice-v2')}catch{};setTheme(clientTheme||'system');populateSettings();showKeyStatus(data);$('#dataPath').textContent=data.data_dir;
    restoreModes();Promise.allSettled([refreshModels(),loadPresets(),loadCapabilities(),listChats()]);
    const fromURL=new URLSearchParams(location.search).get('chat');if(fromURL){try{await selectChat(fromURL,false)}catch{history.replaceState(null,'','/')}}else if(!state.chat)showChat();
  }catch(e){toast('Impossible d’initialiser Studio : '+e.message,true)}
}
function bind(){
  $('#newChat').addEventListener('click',()=>createChat().catch(e=>toast(e.message,true)));
  $('#searchChats').addEventListener('input',e=>{state.search=e.target.value;clearTimeout(bind._st);bind._st=setTimeout(()=>listChats().catch(e=>toast(e.message,true)),180)});
  $('#viewRecent').addEventListener('click',()=>{state.archived=false;$('#viewRecent').classList.add('active');$('#viewArchived').classList.remove('active');listChats().catch(console.error)});
  $('#viewArchived').addEventListener('click',()=>{state.archived=true;$('#viewRecent').classList.remove('active');$('#viewArchived').classList.add('active');listChats().catch(console.error)});
  $('#openSidebar').addEventListener('click',openSidebar);
  $('#closeSidebar').addEventListener('click',mobileClose);
  $('#openInspector').addEventListener('click',()=>openInspector('params'));
  $('#closeInspector').addEventListener('click',mobileClose);
  $('#backdrop').addEventListener('click',mobileClose);
  syncPanels();
  narrow.addEventListener('change',mobileClose);
  compact.addEventListener('change',mobileClose);
  switchPanel(state.inspector);
  $('.inspector-tabs').addEventListener('keydown',e=>{
    const tabs=$$('.inspector-tab');
    const index=tabs.indexOf(e.target);
    const target={Home:0,End:tabs.length-1,ArrowRight:(index+1)%tabs.length,ArrowLeft:(index+tabs.length-1)%tabs.length}[e.key];
    if(target===undefined)return;
    e.preventDefault();
    switchPanel(tabs[target].dataset.panel);
    tabs[target].focus();
  });
  $$('.inspector-tab').forEach(tab=>tab.addEventListener('click',()=>switchPanel(tab.dataset.panel)));
  $('#renameChat').addEventListener('click',()=>renameCurrent().catch(e=>toast(e.message,true)));
  $('#topModel').addEventListener('change',async e=>{state.model=e.target.value;if(state.chat){try{await patchChat(state.chat.id,{model:e.target.value})}catch(err){toast(err.message,true)}}});
  $('#exportChat').addEventListener('click',()=>downloadChat('md'));
  $('#exportJson').addEventListener('click',()=>downloadChat('json'));
  $('#archiveChat').addEventListener('click',()=>{if(state.chat)patchChat(state.chat.id,{archived:!state.chat.archived}).catch(e=>toast(e.message,true))});
  $('#pinChat').addEventListener('click',()=>{if(state.chat)patchChat(state.chat.id,{pinned:!state.chat.pinned}).catch(e=>toast(e.message,true))});
  $('#deleteChat').addEventListener('click',()=>deleteCurrent().catch(e=>toast(e.message,true)));
  $('#themeSidebar').addEventListener('click',()=>{const t=document.documentElement.dataset.theme;changeTheme(t==='dark'?'light':t==='light'?'system':'dark')});
  $('#themeSelect').addEventListener('change',e=>changeTheme(e.target.value));
  $('#checkConnection').addEventListener('click',()=>refreshModels().then(()=>toast(state.connected?'Connexion vérifiée.':'API indisponible.',!state.connected)).catch(e=>toast(e.message,true)));
  $('#recheckModels').addEventListener('click',()=>refreshModels().then(()=>toast(state.connected?'API locale connectée.':'API indisponible.',!state.connected)).catch(e=>toast(e.message,true)));
  $('#composeForm').addEventListener('submit',submitUser);
  $('#prompt').addEventListener('input',resizePrompt);
  $('#prompt').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!e.ctrlKey&&!e.metaKey){e.preventDefault();submitUser(e)}});
  $('#stopButton').addEventListener('click',async()=>{if(!state.generatingChat)return;try{const result=await api(`/api/chats/${state.generatingChat}/stop`,{method:'POST'});if(result.requested)toast('Arrêt demandé au moteur.')}catch(e){toast(e.message,true)}});
  $('#attachFile').addEventListener('click',()=>$('#fileInput').click());
  for(const id of ['webEnabled','toolsEnabled','visionEnabled'])$('#'+id).addEventListener('change',saveModes);
  const box=$('#composeForm');box.addEventListener('dragover',e=>{if(e.dataTransfer?.types?.includes('Files'))e.preventDefault()});box.addEventListener('drop',async e=>{if(e.dataTransfer?.files?.length){e.preventDefault();await addAttachments([...e.dataTransfer.files])}});
  $('#fileInput').addEventListener('change',async e=>{await addAttachments([...e.target.files]);e.target.value=''})
  $$('.welcome-prompts button').forEach(b=>b.addEventListener('click',()=>{$('#prompt').value=templateText(b.dataset.template);resizePrompt();$('#prompt').focus()}));
  $('#settingsForm').addEventListener('submit',async e=>{e.preventDefault();try{const settings=formSettings();const res=await api('/api/settings',{method:'PUT',body:JSON.stringify({settings})});state.settings=res.settings;toast('Réglages enregistrés.')}catch(e){toast(e.message,true)}});
  $('#settingsForm [name=temperature]').addEventListener('input',e=>{$('#tempOutput').textContent=num(e.target.value,2)});
  $('#resetParams').addEventListener('click',()=>{const presets={temperature:.3,top_p:.8,top_k:20,min_p:.05,repeat_penalty:1.05,frequency_penalty:0,presence_penalty:0,effort:'high',thinking_budget:4096,max_tokens:16000};state.settings={...state.settings,...presets};populateSettings();toast('Réglages réinitialisés. Enregistre pour les conserver.')});
  $('#connectionForm').addEventListener('submit',async e=>{e.preventDefault();try{const u=$('#connectionForm [name=api_url]').value;const key=$('#apiKey').value;const body={settings:{api_url:u}};if(key)body.api_key=key;const result=await api('/api/settings',{method:'PUT',body:JSON.stringify(body)});state.settings=result.settings;$('#apiKey').value='';showKeyStatus(result);await refreshModels();toast(state.connected?'Connexion enregistrée et vérifiée.':'Connexion enregistrée. Le moteur ne répond pas encore.',!state.connected)}catch(e){toast(e.message,true)}});
  $('#importCLI').addEventListener('click',async()=>{try{const r=await api('/api/import-cli',{method:'POST'});await listChats();toast(`${r.imported} test(s) CLI importé(s).`)}catch(e){toast(e.message,true)}});
  $('#backupData').addEventListener('click',()=>{location.href='/api/backup-full'});
  $('#savePreset').addEventListener('click',async()=>{const name=$('#presetName').value.trim();if(!name){toast('Donne un nom à ton profil.',true);return};try{await api('/api/presets',{method:'POST',body:JSON.stringify({name,settings:formSettings()})});$('#presetName').value='';await loadPresets();toast('Profil enregistré.')}catch(e){toast(e.message,true)}});
  $('#loadPreset').addEventListener('click',()=>{const preset=state.presets.find(x=>x.id===$('#presetSelect').value);if(!preset)return toast('Sélectionne un profil.');state.settings={...state.settings,...preset.settings};populateSettings();toast('Profil chargé. Enregistre les réglages pour le conserver.')});
  $('#deletePreset').addEventListener('click',async()=>{const id=$('#presetSelect').value;if(!id)return;const ok=await confirmAction('Supprimer ce profil ?', 'La configuration enregistrée sera supprimée.', 'Supprimer');if(ok){await api(`/api/presets/${id}`,{method:'DELETE'});await loadPresets();toast('Profil supprimé.')}});
  document.addEventListener('keydown',e=>{const cmd=e.metaKey||e.ctrlKey;if(cmd&&e.key.toLowerCase()==='n'){e.preventDefault();createChat().catch(err=>toast(err.message,true))}if(cmd&&e.key.toLowerCase()==='k'){e.preventDefault();openSidebar();$('#searchChats').select()}if(e.key==='Escape'&&!$('#dialog').open){if(menu)closeMenu();else mobileClose()}});
  window.addEventListener('popstate',()=>{const id=new URLSearchParams(location.search).get('chat');if(id)selectChat(id,false).catch(()=>{});else{++navigation;displayChat()}});
}
function downloadChat(format){if(!state.chat){toast('Aucune conversation à exporter.',true);return}const link=document.createElement('a');link.href=`/api/chats/${state.chat.id}/export?format=${format}`;link.download='';document.body.append(link);link.click();link.remove()}

bind();bootstrap();
