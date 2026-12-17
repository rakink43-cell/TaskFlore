const $=s=>document.querySelector(s), $$=s=>document.querySelectorAll(s);
const state={page:'home',tasks:[],employees:[],status:null,auth:null,draft:'',taskType:'auto',repoUrl:'',chatDraft:'',meetingDraft:''};
const labels={home:'Home',office:'My Office',reports:'Reports',meeting:'Meeting Room',tasks:'Tasks',employees:'AI employees',projects:'Projects',memory:'Memory',automations:'Automations',settings:'Settings'};
const icons={queued:'◷',running:'↻',completed:'✓',waiting_model:'!',awaiting_approval:'⌑',awaiting_review:'▤',cancelled:'–',failed:'×'};
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const employee=id=>state.employees.find(e=>e.id===id)||{name:'Project Manager',initials:'PM',color:'#7357e8',specialty:'Planning'};
function timeAgo(date){const d=Math.max(0,Date.now()-new Date(date).getTime())/1000;if(d<60)return 'just now';if(d<3600)return `${Math.floor(d/60)}m ago`;if(d<86400)return `${Math.floor(d/3600)}h ago`;return new Date(date).toLocaleDateString()}
function markdown(text){let x=esc(text);x=x.replace(/\[([^\]]+)\]\((https:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1 ↗</a>').replace(/^### (.*)$/gm,'<h4>$1</h4>').replace(/^## (.*)$/gm,'<h3>$1</h3>').replace(/^# (.*)$/gm,'<h3>$1</h3>').replace(/\*\*(.*?)\*\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>').replace(/^[-*] (.*)$/gm,'<li>$1</li>').replace(/(?:<li>.*<\/li>\n?)+/g,m=>`<ul>${m}</ul>`).replace(/\n/g,'<br>');return x}
function taskRow(t){
 const e=employee(t.employee);
 const proposal=t.proposal?.files?.length?`<details class="proposal"><summary>Review ${t.proposal.files.length} proposed file change${t.proposal.files.length===1?'':'s'}</summary><p class="proposal-summary">${esc(t.proposal.summary)}</p>${t.proposal.files.map(f=>`<div class="proposal-file"><strong>${esc(f.path)}</strong><pre>${esc(f.content)}</pre></div>`).join('')}<p class="execution-warning">Writes and tests occur only in the approved workspace. Test/build commands fail closed unless the Linux namespace isolation is available.</p><button class="button button-primary button-small" data-action="apply" data-id="${esc(t.id)}">Apply changes &amp; validate</button></details>`:'';
 const logs=t.logs?.length?`<details class="execution-log"><summary>Execution log · ${t.logs.length} event${t.logs.length===1?'':'s'}</summary><ol>${t.logs.slice(-25).map(l=>`<li class="log-${esc(l.level)}"><time>${esc(new Date(l.created_at).toLocaleTimeString())}</time><span>${esc(l.message)}</span></li>`).join('')}</ol></details>`:'';
 const workflow=t.task_type==='workflow'?`<div class="workflow-progress"><strong>Project progress: ${t.progress?.completed||0}/${t.progress?.total||0} complete${t.progress?.failed?` · ${t.progress.failed} failed`:''}</strong>${t.children?.length?`<ol>${t.children.map(c=>`<li><span>${esc(c.employee)}</span> ${esc(c.title)} <b class="status-label ${esc(c.status)}">${esc(c.status.replaceAll('_',' '))}</b>${c.depends_on?.length?`<small>Depends on ${c.depends_on.map(id=>t.children.find(x=>x.id===id)?.sequence+1||'?').join(', ')}</small>`:''}</li>`).join('')}</ol>`:''}</div>`:'';
 const parent=t.parent_id?` · <span class="parent-task">Project: ${esc(t.parent_title||'')}</span>${t.depends_on?.length?` · depends on ${t.depends_on.length} task(s)`:''}`:'';
 const approvalText=t.task_type==='development'?'Approve repository review':'Approve & queue';
 return `<article class="task-row"><div class="task-symbol ${esc(t.status)}">${icons[t.status]||'◷'}</div><div class="task-main"><div class="task-title">${esc(t.title)}</div><div class="task-meta"><span class="mini-avatar" style="--avatar:${e.color}">${esc(e.initials)}</span>${esc(e.name)} <span class="meta-sep">·</span> ${timeAgo(t.created_at)}${parent}${t.task_type==='development'&&t.repo_url?` · <a href="${esc(t.repo_url)}" target="_blank" rel="noreferrer">GitHub repo ↗</a>`:''}</div>${workflow}${t.error?`<div class="task-error">${esc(t.error)}</div>`:''}${t.result?`<div class="task-result">${markdown(t.result)}</div>`:''}${t.requires_approval?'<div class="approval-note">Review and approve before the worker proceeds.</div>':''}${t.status==='awaiting_review'?'<div class="approval-note">Inspect the complete patch and explicitly approve before files are written.</div>':''}${proposal}${logs}<div class="task-actions">${t.status==='awaiting_approval'?`<button class="button button-primary button-small" data-action="approve" data-id="${esc(t.id)}">${approvalText}</button>`:''}${['waiting_model','failed','completed','cancelled'].includes(t.status)?`<button class="button button-secondary button-small" data-action="retry" data-id="${esc(t.id)}">Run again</button>`:''}${['queued','blocked','running','awaiting_approval','awaiting_review','waiting_model'].includes(t.status)?`<button class="button button-quiet button-small" data-action="cancel" data-id="${esc(t.id)}">Cancel</button>`:''}</div></div><div class="status-label ${esc(t.status)}"><span>${icons[t.status]||'◷'}</span> ${esc(t.status.replaceAll('_',' '))}</div></article>`
}
function employeeCard(e){const assigned=e.assigned_count||0;const tasks=e.assigned_tasks||[];return `<article class="employee-card"><div class="employee-top"><div class="employee-avatar" style="--avatar:${e.color}">${esc(e.initials)}</div><span class="employee-status ${esc(e.availability||'available')}"><i></i> ${esc(e.availability||'available')}</span></div><h3>${esc(e.name)}</h3><div class="employee-specialty">${esc(e.specialty)}</div><p>${esc(e.description)}</p><div class="employee-capability"><strong>Responsibility</strong><span>${esc(e.responsibility||e.specialty)}</span><strong>Tools</strong><span>${esc((e.tools||[]).join(' · '))}</span></div>${tasks.length?`<div class="employee-assigned"><strong>Current assignments</strong>${tasks.map(t=>`<div>${esc(t.title)} <small>${esc(t.status)}</small></div>`).join('')}</div>`:''}<div class="employee-footer"><span>⌁ ${assigned} assigned</span><span>${e.completed_count||0} done · ${e.failed_count||0} failed</span></div></article>`}
function shell(title,kicker,body){return `<div class="page-heading"><div><div class="eyebrow">${kicker}</div><h1>${title}</h1></div><div class="date-label">${new Date().toLocaleDateString(undefined,{weekday:'long',month:'short',day:'numeric'})}</div></div>${body}`}
function managerIllustration(){return `<svg viewBox="0 0 420 500" role="img" aria-labelledby="manager-art-title manager-art-desc" xmlns="http://www.w3.org/2000/svg">
 <title id="manager-art-title">Illustration of the TaskFlore AI Manager</title><desc id="manager-art-desc">A friendly, professional holographic team manager in a luminous blue blazer.</desc>
 <defs>
  <linearGradient id="tf-jacket" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#71eaff"/><stop offset=".48" stop-color="#427dff"/><stop offset="1" stop-color="#7248e8"/></linearGradient>
  <linearGradient id="tf-jacket-shadow" x1="0" y1="0" x2="0.9" y2="1"><stop stop-color="#17275f"/><stop offset="1" stop-color="#11133e"/></linearGradient>
  <linearGradient id="tf-face" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#ffe0d4"/><stop offset="1" stop-color="#d99bb3"/></linearGradient>
  <linearGradient id="tf-hair" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#171b50"/><stop offset=".5" stop-color="#3e4db4"/><stop offset="1" stop-color="#15163d"/></linearGradient>
  <linearGradient id="tf-shirt" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#f4eaff"/><stop offset="1" stop-color="#b9aaff"/></linearGradient>
  <filter id="tf-soft-glow" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="12"/></filter>
 </defs>
 <ellipse cx="213" cy="447" rx="135" ry="24" fill="#21bfff" opacity=".25" filter="url(#tf-soft-glow)"/>
 <path d="M69 466c6-91 31-138 93-158h104c64 20 86 67 92 158H69Z" fill="url(#tf-jacket-shadow)" stroke="#628eff" stroke-opacity=".75" stroke-width="3"/>
 <path d="m162 308 48 35 48-35 37 17-45 141H159l-43-141 46-17Z" fill="url(#tf-jacket)"/>
 <path d="m173 316 37 27-28 48-26-65 17-10Zm75 0-38 27 28 48 27-65-17-10Z" fill="url(#tf-shirt)"/>
 <path d="m123 352 38 14 26 100h-28l-36-114Zm180 0-38 14-26 100h28l36-114Z" fill="#152052" opacity=".8"/>
 <path d="M182 274h62v54c-15 21-47 20-62 0v-54Z" fill="url(#tf-face)"/>
 <path d="M146 182c-8-61 19-104 67-105 48-1 76 32 68 103l-8 47c-7 42-35 71-64 71-31 0-59-31-65-72l2-44Z" fill="url(#tf-face)" stroke="#ffdbed" stroke-opacity=".5" stroke-width="2"/>
 <path d="M143 188c-8-56 3-101 45-119 39-17 85-3 101 37 8 20 9 43 4 64-16-10-27-25-32-43-25 27-66 41-112 42l-6 19Z" fill="url(#tf-hair)" stroke="#8189ff" stroke-width="3"/>
 <path d="M146 142c10-68 42-99 87-93 34 5 54 28 59 62-22-25-44-34-66-34-25 28-51 43-80 48Z" fill="#29347e"/>
 <path d="M151 157c-9 42-5 91 15 119-32-13-47-44-45-87 1-24 12-43 30-54Zm133-4c11 32 12 78-7 112 30-13 43-42 41-78-1-24-10-43-25-56l-9 22Z" fill="#242963" stroke="#626cff" stroke-width="2"/>
 <path d="M174 183c8-7 18-8 27-3m31 0c9-5 19-4 27 3" fill="none" stroke="#493c72" stroke-width="4" stroke-linecap="round"/>
 <ellipse class="tf-blink-eye" cx="189" cy="197" rx="5" ry="7" fill="#26345c"/><ellipse class="tf-blink-eye" cx="244" cy="197" rx="5" ry="7" fill="#26345c"/>
 <circle cx="191" cy="195" r="1.7" fill="white"/><circle cx="246" cy="195" r="1.7" fill="white"/>
 <path d="M213 198c-2 11-7 22-4 25 3 3 8 3 12 1" fill="none" stroke="#bf8291" stroke-width="2" stroke-linecap="round"/>
 <path class="tf-mouth" d="M194 239c11 12 26 12 38 0" fill="none" stroke="#a34f76" stroke-width="3" stroke-linecap="round"/>
 <path d="M203 242c7 3 14 3 21 0" fill="none" stroke="#fff0f4" stroke-width="2" stroke-linecap="round"/>
 <circle cx="170" cy="218" r="9" fill="#f28da7" opacity=".19"/><circle cx="257" cy="218" r="9" fill="#f28da7" opacity=".19"/>
 <path d="m210 343 12 17-11 25-12-25 11-17Z" fill="#fff" opacity=".94"/><path d="m210 347 8 12-8 18-8-18 8-12Z" fill="#8c73ff"/>
 <path d="M168 354 139 373m112-19 29 19" stroke="#82eaff" stroke-width="2" opacity=".9"/>
 <path d="M89 450h243" stroke="#63dcff" stroke-width="2" opacity=".7"/>
</svg>`}
function homePage(){
 const active=state.tasks.filter(t=>['queued','running','blocked','awaiting_approval','awaiting_review','waiting_model'].includes(t.status));
 const completed=state.tasks.filter(t=>t.status==='completed');
 const approvals=state.tasks.filter(t=>['awaiting_approval','awaiting_review'].includes(t.status));
 const ai=state.status?.ai||{};
 const manager=state.employees.find(e=>e.id==='pm')||{name:'Project Manager',initials:'PM'};
 const workerReady=Boolean(state.status?.execution_health?.thread_alive);
 const providerState=ai.model_available?'Ready':ai.reachable?'Needs model':'Offline';
 return `<div class="tf-home">
  <section class="tf-hero" aria-labelledby="home-title">
   <div class="tf-hero-copy">
    <div class="tf-eyebrow"><span class="tf-spark">✦</span> YOUR PRIVATE AI OFFICE</div>
    <h1 id="home-title">Your Autonomous<br><span>AI Workforce</span></h1>
    <p class="tf-hero-lede">Bring your digital work together. TaskFlore turns clear goals into coordinated work across your AI team—with progress you can follow and control.</p>
    <div class="tf-hero-actions">
     <a class="tf-button tf-button-primary" href="#office-command"><span class="tf-button-icon">↗</span> Enter Your Office <span aria-hidden="true">→</span></a>
     <button class="tf-button tf-button-ghost" type="button" data-page="office"><span class="tf-play-icon" aria-hidden="true">▶</span> Meet Your AI Team</button>
    </div>
    <div class="tf-trust-row"><span><i class="tf-check">✓</i> Approval-first work</span><span><i class="tf-check">✓</i> Private, local-first queue</span></div>
   </div>
   <div class="tf-manager-stage" aria-label="TaskFlore AI Manager preview">
    <div class="tf-orbit tf-orbit-one"></div><div class="tf-orbit tf-orbit-two"></div>
    <div class="tf-stage-grid"></div><div class="tf-stage-glow"></div>
    <div class="tf-stage-chip"><span class="tf-chip-flower">✿</span><span><b>TaskFlore</b><small>AI workforce</small></span></div>
    <div class="tf-manager-bubble"><span class="tf-bubble-spark">✧</span><p>Hi, I’m your Project Manager. I can shape a clear goal into a bounded plan and keep every handoff visible.</p><span class="tf-bubble-caption">MEET YOUR AI MANAGER</span></div>
    <div class="tf-manager-art">
${managerIllustration()}
    </div>
    <div class="tf-manager-caption"><span class="tf-caption-avatar">${esc(manager.initials||'PM')}</span><span><b>${esc(manager.name)}</b><small>Planning · coordination · review</small></span><span class="tf-caption-live" aria-hidden="true"></span></div>
    <div class="tf-stage-status"><span class="tf-live-dot"></span><span><b>${workerReady?'Worker active':'Local office'}</b><small>${workerReady?'Queue worker is running':'Task history stays on this server'}</small></span></div>
   </div>
  </section>
  <section class="tf-overview" aria-label="Live office overview">
   <div class="tf-overview-head"><div><span class="tf-section-kicker">YOUR WORKSPACE</span><h2>Today at a glance</h2></div><span class="tf-date">${new Date().toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'})}</span></div>
   <div class="tf-metric-grid">
    <article class="tf-metric"><span class="tf-metric-icon tf-icon-blue">◷</span><div><strong>${active.length}</strong><span>Active tasks</span></div><small>In your queue</small></article>
    <article class="tf-metric"><span class="tf-metric-icon tf-icon-green">✓</span><div><strong>${completed.length}</strong><span>Completed</span></div><small>Recorded work</small></article>
    <article class="tf-metric"><span class="tf-metric-icon tf-icon-violet">♧</span><div><strong>${state.employees.length}</strong><span>AI employees</span></div><small>Specialist profiles</small></article>
    <article class="tf-metric"><span class="tf-metric-icon tf-icon-amber">⌑</span><div><strong>${approvals.length}</strong><span>Needs review</span></div><small>Approval checkpoints</small></article>
    <article class="tf-metric"><span class="tf-metric-icon tf-icon-cyan">✧</span><div><strong class="tf-provider-state">${esc(providerState)}</strong><span>AI provider</span></div><small>${esc(ai.model||'Selected model')}</small></article>
   </div>
  </section>
  <section class="tf-command-section" id="office-command" aria-labelledby="command-title">
   <div class="tf-command-intro"><span class="tf-section-kicker">START SOMETHING</span><h2 id="command-title">What can your team work on?</h2><p>Send a focused request, choose a specialist workflow, and follow each step in Tasks.</p></div>
   <form class="tf-command-box" id="task-form">
    <div class="task-config"><label class="config-field">Task type<select id="task-type" aria-label="Task type"><option value="auto" ${state.taskType==='auto'?'selected':''}>Automatic</option><option value="general" ${state.taskType==='general'?'selected':''}>General task</option><option value="research" ${state.taskType==='research'?'selected':''}>Public research</option><option value="development" ${state.taskType==='development'?'selected':''}>GitHub development</option><option value="workflow" ${state.taskType==='workflow'?'selected':''}>Coordinated workforce project</option></select></label><label class="config-field repo-field" id="repo-field" style="${['development','workflow'].includes(state.taskType)?'':'display:none'}">Optional public GitHub repository<input id="repo-input" type="url" maxlength="300" placeholder="https://github.com/owner/repo" value="${esc(state.repoUrl)}" autocomplete="url"></label></div>
    <label class="tf-prompt-label" for="task-input">Your task</label><textarea id="task-input" rows="3" maxlength="8000" placeholder="Describe the outcome you want—your team will take it from there…" aria-label="Describe a task">${esc(state.draft)}</textarea>
    <div class="command-tools"><div class="command-hint"><span class="shortcut">↵</span> Create task <span class="hint-divider">·</span> Development changes require your review</div><button class="button button-send" type="submit"><span>Send to your team</span><span aria-hidden="true">↑</span></button></div>
   </form>
  </section>
  <section class="tf-recent-section" aria-labelledby="recent-title"><div class="tf-overview-head"><div><span class="tf-section-kicker">WORK HISTORY</span><h2 id="recent-title">Recent tasks</h2></div><button class="tf-link-button" type="button" data-page="tasks">View all tasks <span aria-hidden="true">→</span></button></div><div class="task-list">${state.tasks.length?state.tasks.slice(0,4).map(taskRow).join(''):'<div class="empty-state"><div class="empty-icon">✳</div><strong>Your office is ready</strong><p>Create your first task to start coordinating work with your AI team.</p></div>'}</div></section>
 </div>`
}
function managerIsSpeaking(){
 const id=state.status?.execution_health?.current_task_id;
 return Boolean(id&&state.status?.worker==='working'&&state.tasks.some(task=>task.id===id&&task.task_type==='manager_chat'&&task.status==='running'));
}
function managerChatEntry(task){
 const status=task.status.replaceAll('_',' ');
 const response=task.status==='completed'?`<div class="tf-chat-reply"><div class="tf-reply-heading"><span class="tf-reply-icon">✿</span><b>Project Manager</b><time>${esc(new Date(task.updated_at).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}))}</time></div><div class="tf-reply-body">${markdown(task.result||'')}</div></div>`:task.status==='failed'?`<div class="tf-chat-system is-error"><b>Request failed.</b> ${esc(task.error||'Check its execution log and retry when ready.')}</div>`:task.status==='cancelled'?`<div class="tf-chat-system">This manager request was cancelled.</div>`:task.status==='waiting_model'?`<div class="tf-chat-system is-waiting"><b>Waiting for a usable AI model.</b> ${esc(task.error||'Check Settings, then retry this request.')}</div>`:task.status==='awaiting_approval'?`<div class="tf-chat-system is-waiting"><b>Approval required.</b> Review and approve the request before it continues.</div>`:task.status==='awaiting_review'?`<div class="tf-chat-system is-waiting"><b>Review checkpoint.</b> Inspect the recorded output before proceeding.</div>`:`<div class="tf-chat-system"><span class="tf-pending-pulse"></span>${task.status==='running'?'The Project Manager is working on this queued request…':'Request is saved in the TaskFlore queue.'}</div>`;
 const actions=task.status==='awaiting_approval'?`<button class="button button-primary button-small" data-action="approve" data-id="${esc(task.id)}">Approve request</button>`:['waiting_model','failed','completed','cancelled'].includes(task.status)?`<button class="button button-secondary button-small" data-action="retry" data-id="${esc(task.id)}">Try again</button>`:'';
 const logs=task.logs?.length?`<details class="tf-chat-log"><summary>Execution log · ${task.logs.length} events</summary><ol>${task.logs.slice(-15).map(log=>`<li><time>${esc(new Date(log.created_at).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}))}</time><span>${esc(log.message)}</span></li>`).join('')}</ol></details>`:'';
 return `<article class="tf-chat-turn"><div class="tf-user-message"><span class="tf-user-label">YOU · ${esc(new Date(task.created_at).toLocaleTimeString([], {hour:'numeric',minute:'2-digit'}))}</span><p>${esc(task.prompt)}</p><span class="tf-message-status">${esc(status)}</span></div>${response}${actions?`<div class="tf-chat-actions">${actions}</div>`:''}${logs}</article>`;
}
function myOfficePage(){
 const ai=state.status?.ai||{};
 const worker=state.status?.execution_health||{};
 const online=Boolean(state.status);
 const workerOnline=Boolean(worker.thread_alive);
 const available=Boolean(ai.model_available&&workerOnline);
 const speaking=managerIsSpeaking();
 const manager=state.employees.find(e=>e.id==='pm')||{name:'Project Manager',initials:'PM'};
 const working=state.employees.filter(e=>e.availability==='working');
 const assigned=state.employees.filter(e=>e.availability==='assigned');
 const current=state.tasks.find(task=>task.id===worker.current_task_id);
 const chats=state.tasks.filter(task=>task.task_type==='manager_chat').slice(0,12).reverse();
 const availabilityNote=!online?'Office status is unavailable because the server status could not be loaded.':!workerOnline?'The queue worker is offline. Requests can be recorded, but the manager cannot process them until the worker is running.':!ai.model_available?'No available model is configured. Connect a provider and select an available model in Settings before expecting a reply.':'Requests use TaskFlore’s persistent queue; replies appear only after a real model response and review.';
 return `<div class="tf-office-page">
  <header class="tf-office-heading"><div><span class="tf-section-kicker">TASKFLORE · MY OFFICE</span><h1>Welcome to your office</h1><p>Your Project Manager and specialist team, connected to the existing task queue.</p></div><span class="tf-office-badge ${online?'is-online':''}"><i></i>Office ${online?'online':'offline'}</span></header>
  <section class="tf-office-room" aria-label="AI Manager office">
   <div class="tf-room-windows"><div class="tf-room-skyline"></div><div class="tf-room-window-grid"></div></div><div class="tf-room-lights"></div>
   <div class="tf-room-brand"><span class="tf-room-flower">✿</span><b>TaskFlore</b><small>Your Autonomous AI Workforce</small></div>
   <div class="tf-office-manager ${speaking?'is-speaking':''}" aria-label="${esc(manager.name)} illustration">
    <div class="tf-manager-halo"></div>${managerIllustration()}
   </div>
   <div class="tf-office-speech"><span class="tf-speech-spark">✧</span><span class="tf-speech-title">${speaking?'Working on your request':'OFFICE GUIDE'}</span><p>${speaking?'The Project Manager is processing a queued chat request.':available?'Welcome in. Send a request below; the real model reply will appear in the recorded chat.':'Welcome to My Office. Connect an AI model in Settings to enable manager replies.'}</p>${!speaking?'<small class="tf-office-speech-note">STATIC GUIDANCE · NOT A GENERATED REPLY</small>':''}</div>
   <div class="tf-office-desk"><span class="tf-desk-edge"></span><span class="tf-desk-glow"></span></div>
   <div class="tf-office-manager-label"><span class="tf-caption-avatar">${esc(manager.initials||'PM')}</span><span><b>${esc(manager.name)}</b><small>${available?'Model and queue worker ready':ai.model_available?'Queue worker unavailable':'Waiting for configured AI model'}</small></span><span class="tf-caption-live ${available?'':'is-offline'}"></span></div>
  </section>
  <div class="tf-office-presence" aria-label="Office status summary">
   <div class="tf-presence-item"><span class="tf-presence-icon ${online?'is-green':'is-amber'}">●</span><span><small>TaskFlore server</small><b>${online?'Online':'Offline'}</b></span></div>
   <div class="tf-presence-item"><span class="tf-presence-icon ${available?'is-green':'is-amber'}">✿</span><span><small>AI Manager</small><b>${available?'Available':ai.model_available?'Worker offline':'Not available'}</b></span></div>
   <div class="tf-presence-item"><span class="tf-presence-icon is-blue">♧</span><span><small>Employees working</small><b>${working.length} working${assigned.length?` · ${assigned.length} assigned`:''}</b></span></div>
  </div>
  <section class="tf-conversation" aria-labelledby="office-chat-title">
   <header class="tf-conversation-head"><div class="tf-chat-avatar">✿</div><div><h2 id="office-chat-title">Chat with your AI Manager</h2><p>${esc(manager.name)} · replies are produced by your configured model</p></div><div class="tf-voice-placeholder"><button type="button" disabled aria-disabled="true" title="Voice service is not connected for this TaskFlore instance.">♬ <span>Voice unavailable</span></button></div></header>
   <div class="tf-office-notice ${available?'is-ready':'is-unavailable'}" role="status"><span>${available?'●':'ⓘ'}</span>${esc(availabilityNote)}</div>
   <div class="tf-chat-history" aria-live="polite" aria-relevant="additions text">${chats.length?chats.map(managerChatEntry).join(''):`<div class="tf-chat-welcome"><span class="tf-welcome-flower">✿</span><div><b>Welcome to My Office</b><p>Send a request to the Project Manager. It will be saved in the persistent TaskFlore queue; the manager’s reply appears here only after the configured model responds and the result is reviewed.</p><small>This welcome is interface guidance, not a generated AI reply.</small></div></div>`}</div>
   <form class="tf-chat-composer" id="manager-chat-form"><label class="visually-hidden" for="manager-chat-input">Message the Project Manager</label><textarea id="manager-chat-input" name="prompt" maxlength="8000" rows="2" placeholder="Ask your Project Manager…" required>${esc(state.chatDraft)}</textarea><button class="tf-chat-send" type="submit" aria-label="Send request to the Project Manager">➤</button></form>
   <p class="tf-chat-footnote">Each message is an independent, recorded request. No continuous conversation memory or voice service is connected.</p>
  </section>
  <section class="tf-office-work"><div class="tf-office-section-head"><div><span class="tf-section-kicker">LIVE WORK</span><h2>Task queue</h2><p>Existing task records, approvals and execution logs.</p></div><button type="button" class="tf-link-button" data-page="tasks">Open full queue <span aria-hidden="true">→</span></button></div><div class="task-list">${state.tasks.length?state.tasks.slice(0,5).map(taskRow).join(''):'<div class="empty-state"><strong>No tasks recorded yet</strong><p>Send a manager request above or create work from Home.</p></div>'}</div>
   <details class="tf-team-details"><summary>Meet the five employee profiles <span>${state.employees.length} profiles</span></summary><div class="employee-grid">${state.employees.map(employeeCard).join('')}</div></details>
  </section>
 </div>`
}
function dateKey(value){const date=new Date(value);if(Number.isNaN(date.getTime()))return '';return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`}
function reportsPage(){
 const today=dateKey(Date.now());
 const todays=state.tasks.filter(task=>dateKey(task.created_at)===today);
 const completed=todays.filter(task=>task.status==='completed');
 const failed=todays.filter(task=>task.status==='failed');
 const pending=todays.filter(task=>['queued','running','blocked','awaiting_approval','awaiting_review','waiting_model'].includes(task.status));
 const cancelled=todays.filter(task=>task.status==='cancelled');
 const tracked=completed.length+failed.length+pending.length;
 const progress=tracked?Math.round(completed.length/tracked*100):0;
 const summary=!todays.length?'No tasks have been recorded today. Start a request to begin tracking office progress.':!tracked?`${cancelled.length} task${cancelled.length===1?' is':'s are'} cancelled; no task is included in today’s progress ratio.`:failed.length?`${completed.length} task${completed.length===1?' is':'s are'} complete, ${pending.length} ${pending.length===1?'is':'are'} still pending, and ${failed.length} ${failed.length===1?'needs':'need'} attention.`:pending.length?`${completed.length} task${completed.length===1?' is':'s are'} complete; ${pending.length} ${pending.length===1?'remains':'remain'} in progress or awaiting review.`:'All tracked tasks created today are complete.';
 return `<div class="tf-report-page"><header class="tf-office-heading"><div><span class="tf-section-kicker">TASKFLORE · DAILY REPORT</span><h1>Reports</h1><p>Task activity created today in your browser’s local timezone, from the 200 newest records returned by TaskFlore.</p></div><span class="tf-date">${new Date().toLocaleDateString(undefined,{weekday:'long',month:'short',day:'numeric'})}</span></header>
  <section class="tf-report-summary"><div class="tf-progress-ring" style="--progress:${progress}%"><div><strong>${tracked?`${progress}%`:'—'}</strong><small>daily progress</small></div></div><div class="tf-summary-copy"><span class="tf-section-kicker">OFFICE MANAGER SUMMARY</span><h2>${esc(summary)}</h2><p>Computed from saved TaskFlore task records; this summary is not a generated model response. Cancelled tasks are excluded from the progress ratio.</p></div></section>
  <section class="tf-report-metrics" aria-label="Daily task totals"><article><span class="tf-report-icon is-green">✓</span><div><strong>${completed.length}</strong><small>Completed</small></div></article><article><span class="tf-report-icon is-blue">◷</span><div><strong>${pending.length}</strong><small>Pending</small></div></article><article><span class="tf-report-icon is-red">!</span><div><strong>${failed.length}</strong><small>Failed</small></div></article><article><span class="tf-report-icon is-violet">▣</span><div><strong>${tracked}</strong><small>Tracked today</small></div></article></section>
  <section class="tf-report-list"><div class="tf-office-section-head"><div><span class="tf-section-kicker">TODAY’S RECORDS</span><h2>Work activity</h2><p>Tasks created today · cancelled tasks are shown in the queue but not counted in daily progress.</p></div><button type="button" class="tf-link-button" data-page="tasks">Open task queue <span aria-hidden="true">→</span></button></div><div class="task-list">${todays.length?todays.map(taskRow).join(''):'<div class="empty-state"><strong>No task activity today</strong><p>When work is recorded in TaskFlore, its actual status will appear here.</p></div>'}</div></section>
 </div>`
}
function meetingPage(){
 const ai=state.status?.ai||{};
 const pmReady=Boolean(ai.model_available&&state.status?.execution_health?.thread_alive);
 const meetingTasks=state.tasks.filter(task=>task.task_type==='workflow').slice(0,5);
 return `<div class="tf-meeting-page"><header class="tf-office-heading"><div><span class="tf-section-kicker">TASKFLORE · TEAM PLANNING</span><h1>Meeting Room</h1><p>Turn a planning brief into a real, tracked Project Manager workflow.</p></div><span class="tf-meeting-status ${pmReady?'is-ready':''}"><i></i>${pmReady?'Manager available':'Manager unavailable'}</span></header>
  <section class="tf-meeting-card"><div class="tf-meeting-visual"><div class="tf-meeting-orbit"></div><div class="tf-meeting-portrait">${managerIllustration()}</div><span class="tf-meeting-caption">PROJECT MANAGER · PLANNING SESSION</span></div><div class="tf-meeting-copy"><span class="tf-section-kicker">BOUNDED TEAM WORKFLOW</span><h2>Bring a clear agenda.<br>Get a plan your team can follow.</h2><p>Submitting an agenda creates a normal TaskFlore coordinated-workflow task. The Project Manager plans, delegates to existing specialists, tracks dependencies and reviews recorded outcomes.</p><div class="tf-meeting-limit"><b>No live audio/video is connected.</b><span>Voice features are unavailable for this instance; no meeting transcript or AI response is simulated.</span></div><form id="meeting-brief-form"><label for="meeting-brief">Planning brief</label><textarea id="meeting-brief" name="prompt" maxlength="8000" rows="4" placeholder="What should the team plan together? Include the goal and what a useful outcome looks like…" required>${esc(state.meetingDraft)}</textarea><button class="tf-button tf-button-primary" type="submit" ${pmReady?'':'title="The manager needs an available model and active worker to process this workflow."'}><span>Send agenda to Project Manager</span><span aria-hidden="true">→</span></button>${!pmReady?'<small class="tf-meeting-warn">You can save an agenda now. It will remain queued until an AI model and worker are available; configure AI in Settings to process it.</small>':''}</form></div></section>
  <section class="tf-meeting-history"><div class="tf-office-section-head"><div><span class="tf-section-kicker">PERSISTENT WORKFLOWS</span><h2>Planning sessions</h2><p>Actual coordinated-workflow task records and their status.</p></div><button class="tf-link-button" type="button" data-page="tasks">Open task queue <span aria-hidden="true">→</span></button></div><div class="task-list">${meetingTasks.length?meetingTasks.map(taskRow).join(''):'<div class="empty-state"><strong>No planning sessions yet</strong><p>Agendas you submit will be recorded here as TaskFlore workflow tasks.</p></div>'}</div></section>
 </div>`
}
function tasksPage(){return shell('Tasks','WORK QUEUE',`<div class="page-intro">Persistent task records include handoff status, output, and the execution log.</div><div class="filter-row"><span>${state.tasks.length} ${state.tasks.length===1?'task':'tasks'}</span><button class="button button-secondary button-small" data-page="home">＋ New task</button></div><div class="task-list full-task-list">${state.tasks.length?state.tasks.map(taskRow).join(''):'<div class="empty-state"><div class="empty-icon">◷</div><strong>Your queue is clear</strong><p>Send your first task from the command center.</p><button class="button button-primary" data-page="home">Create a task</button></div>'}</div>`)}
function employeesPage(){return shell('Your AI employees','THE TEAM',`<div class="page-intro">A small, focused team. Repository tasks and research are routed to dedicated adapters; other requests use the shared text model.</div><div class="employee-grid">${state.employees.map(employeeCard).join('')}</div><div class="info-strip"><span class="info-icon">ⓘ</span><div><strong>One local engine, different specialties</strong><p>These roles are instruction profiles, not independent model instances.</p></div></div>`)}
function settingsPage(){
 const ai=state.status?.ai||{}, options=ai.provider_options||[];
 const compatibleConfigured=options.find(p=>p.id==='openai-compatible')?.configured;
 const names=[...new Set([...(ai.models||[]),ai.model||''])].filter(Boolean);
 return shell('Settings','PREFERENCES',`<div class="settings-grid"><section class="settings-card"><div class="settings-card-heading"><div class="setting-icon">⌘</div><div><h2>AI provider</h2><p>Local inference or a compatible remote chat API.</p></div><span class="connection-badge ${ai.model_available?'connected':''}"><i></i>${ai.model_available?'Ready':ai.reachable?'Model unavailable':'Offline'}</span></div><label class="config-field"><strong>Provider</strong><select id="provider-select"><option value="ollama" ${ai.id==='ollama'?'selected':''}>Ollama (local)</option><option value="openai-compatible" ${ai.id==='openai-compatible'?'selected':''} ${compatibleConfigured?'':'disabled'}>OpenAI-compatible API</option></select></label><div class="setting-row"><div><strong>Endpoint</strong><small>${ai.id==='ollama'?'OLLAMA_URL':'TASKFLORE_OPENAI_BASE_URL'}</small></div><code>${esc(ai.endpoint||'not configured')}</code></div>${ai.id==='openai-compatible'?`<div class="setting-row"><div><strong>Server API key</strong><small>Environment variable only; never returned or stored in SQLite</small></div><span>${ai.api_key_configured?'Configured':'Not configured'}</span></div>`:''}<label class="config-field model-picker"><strong>Selected model</strong><select id="model-select" ${ai.reachable&&ai.models?.length?'':'disabled'}>${names.map(name=>`<option value="${esc(name)}" ${name===ai.model?'selected':''}>${esc(name)}${(ai.models||[]).includes(name)?'':' (not currently listed)'}</option>`).join('')}</select><small>${ai.id==='ollama'?'Only installed local models can be selected.':'Models are discovered through the configured provider /models endpoint.'}</small></label><div class="setting-row"><div><strong>Request timeout</strong><small>TaskFlore environment settings</small></div><span>${ai.timeout_seconds||240}s · ${ai.retries??2} retries</span></div>${ai.id==='ollama'?`<div class="setup-note"><strong>Local model</strong><p>Start Ollama and install the selected model with <code>ollama pull ${esc(ai.model||'qwen2.5:3b')}</code>.</p></div>`:`<div class="setup-note"><strong>Configure a free-compatible endpoint</strong><p>Set the HTTPS endpoint and model on the server, then provide its API key through <code>GEMINI_API_KEY</code>, <code>GROQ_API_KEY</code>, or <code>TASKFLORE_OPENAI_API_KEY</code>. Restart TaskFlore; secrets are not entered in this page.</p></div>`}</section><section class="settings-card"><div class="settings-card-heading"><div class="setting-icon violet">◈</div><div><h2>Execution safety</h2><p>Local workspace and explicit approvals.</p></div></div><div class="setting-row"><div><strong>Persistent worker</strong><small>Heartbeat · ${esc(state.status?.execution_health?.heartbeat_at||'not started')}</small></div><span>${state.status?.execution_health?.thread_alive?'Running':'Offline'}${state.status?.execution_health?.current_task_id?' · working':''}</span></div>${state.status?.execution_health?.last_error?`<div class="setup-note"><strong>Worker error</strong><p>${esc(state.status.execution_health.last_error)}</p></div>`:''}<div class="setting-row"><div><strong>Repository workspaces</strong><small>TASKFLORE_WORKSPACES</small></div><span>Local disk</span></div><div class="setup-note"><p>Public GitHub clones only. Model changes are staged for review. Approved tests and build scripts run in a Linux namespace/chroot with no network, read-only source, and a disposable overlay. Unsupported platforms or sandbox setup failures block execution; no host-execution fallback is used.</p></div><div class="setup-note"><p>Authentication protects task APIs with hashed passwords and same-origin mutation checks. The server defaults to loopback; use TLS or a loopback-only HTTPS proxy for remote access. Remote provider requests send prompts and assigned context to that provider; do not include sensitive repository or personal data unless its terms are acceptable.</p></div></section></div><div class="info-strip"><span class="info-icon">ⓘ</span><div><strong>Remote jobs require a persistent host</strong><p>Run the app, SQLite storage and worker on a machine that stays on. Free hosted runtimes often sleep or have time/usage limits; TaskFlore does not promise always-on free execution.</p></div></div>`)
}
function unavailablePage(page){const content={projects:['Projects','Project spaces and external project syncing are not configured yet.'],memory:['Memory','Persistent memory beyond task history is not enabled yet. Task history lives in the local SQLite database.'],automations:['Automations','Scheduled workflows and browser automation are not enabled yet.']};const [title,desc]=content[page];return shell(title,'COMING LATER',`<div class="coming-card"><div class="coming-icon">${page==='projects'?'▧':page==='memory'?'▤':'⟳'}</div><h2>${title} are not connected</h2><p>${desc}</p><span class="coming-note">This build focuses on local repository work and sourced research.</span></div>`)}
function authPage(){const setup=state.auth?.setup_required;return `<section class="auth-card"><div class="brand-mark">✿</div><div class="eyebrow">TASKFLORE LOCAL AUTH</div><h1>${setup?'Create the administrator account':'Welcome back'}</h1><p>${setup?'This one-time setup creates the local administrator. Choose a unique passphrase; use the app only on a trusted machine during initial setup.':'Sign in to access your local task history and workforce.'}</p><form id="auth-form" data-mode="${setup?'setup':'login'}"><label>Administrator password<input type="password" name="password" minlength="12" maxlength="1024" autocomplete="${setup?'new-password':'current-password'}" required></label>${setup?'<label>Confirm password<input type="password" name="confirm" minlength="12" maxlength="1024" autocomplete="new-password" required></label>':''}<button class="button button-primary" type="submit">${setup?'Create account':'Sign in'}</button><div class="auth-error" id="auth-error" role="alert"></div></form><small>Passwords are stored using PBKDF2-HMAC-SHA256. Sessions are HttpOnly, SameSite=Strict, and expire after 12 hours. API mutations require same-origin requests.</small></section>`}
function render(){
 const content=$('#content'),gate=$('#auth-gate'),appShell=$('#app-shell');
 if(!content)return;
 if(!state.auth?.authenticated){appShell.classList.remove('home-mode');gate.innerHTML=authPage();gate.hidden=false;appShell.style.display='none';$('#logout-button').hidden=true;return}
 const focused=document.activeElement;
 const focusId=focused&&content.contains(focused)?focused.id:'';
 const selection=focusId&&typeof focused.selectionStart==='number'?[focused.selectionStart,focused.selectionEnd]:null;
 gate.hidden=true;appShell.style.display='';
 appShell.classList.toggle('home-mode',['home','office','reports','meeting'].includes(state.page));
 $('#logout-button').hidden=false;$('#crumb-page').textContent=labels[state.page]||'Home';
 $$('.nav-item[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===state.page));
 content.innerHTML=state.page==='home'?homePage():state.page==='office'?myOfficePage():state.page==='reports'?reportsPage():state.page==='meeting'?meetingPage():state.page==='tasks'?tasksPage():state.page==='employees'?employeesPage():state.page==='settings'?settingsPage():unavailablePage(state.page);
 const refreshedFocus=focusId?document.getElementById(focusId):null;
 if(refreshedFocus){refreshedFocus.focus({preventScroll:true});if(selection&&typeof refreshedFocus.setSelectionRange==='function'){try{refreshedFocus.setSelectionRange(...selection)}catch{}}}
}
function updateStatus(){const s=state.status?.ai;const pill=$('#system-pill');if(!pill)return;const ready=s?.model_available;const msg=ready?`${s.label} ready · ${s.model}`:s?.id==='openai-compatible'&&!s?.api_key_configured?'No provider API key configured':s?.reachable?'Provider online · model missing':`${s?.label||'AI provider'} offline`;pill.classList.toggle('offline',!ready);pill.innerHTML=`<span class="system-dot"></span><span>${esc(msg)}</span>`;}
async function api(url,options={}){const r=await fetch(url,{...options,credentials:'same-origin',headers:{'Content-Type':'application/json',...(options.headers||{})}});const data=await r.json().catch(()=>({}));if(!r.ok){const error=new Error(data.error||`Request failed (${r.status})`);error.status=r.status;throw error}return data}
async function refresh(){try{state.auth=await api('/api/auth/status');if(!state.auth.authenticated){render();return}const [tasks,employees,status]=await Promise.all([api('/api/tasks'),api('/api/employees'),api('/api/status')]);state.tasks=tasks;state.employees=employees;state.status=status;render();updateStatus()}catch(e){console.error(e);if(e.status===401){try{state.auth=await api('/api/auth/status');render();return}catch{}}toast(e.status===401?'Your session expired. Sign in again.':'Could not reach the TaskFlore server.');}}
function toast(message){const el=$('#toast');el.textContent=message;el.classList.add('show');setTimeout(()=>el.classList.remove('show'),3400)}
document.addEventListener('input',e=>{if(e.target.id==='task-input')state.draft=e.target.value;if(e.target.id==='repo-input')state.repoUrl=e.target.value;if(e.target.id==='manager-chat-input')state.chatDraft=e.target.value;if(e.target.id==='meeting-brief')state.meetingDraft=e.target.value});
document.addEventListener('change',async e=>{if(e.target.id==='model-select'){const select=e.target;select.disabled=true;try{await api('/api/settings/model',{method:'POST',body:JSON.stringify({model:select.value})});await refresh();toast('AI provider model selection saved.')}catch(err){toast(err.message);select.disabled=false}}if(e.target.id==='provider-select'){const select=e.target;select.disabled=true;try{await api('/api/settings/provider',{method:'POST',body:JSON.stringify({provider:select.value})});await refresh();toast('AI provider selected.')}catch(err){toast(err.message);select.disabled=false}}if(e.target.id==='task-type'){state.taskType=e.target.value;const field=$('#repo-field');if(field)field.style.display=['development','workflow'].includes(state.taskType)?'grid':'none'}});
document.addEventListener('click',async e=>{if(e.target.closest('#logout-button')){try{await api('/api/auth/logout',{method:'POST',body:'{}'});state.auth={authenticated:false,setup_required:false};await refresh()}catch(err){toast(err.message)}return}const nav=e.target.closest('[data-page]');if(nav){state.page=nav.dataset.page;render();$('#sidebar').classList.remove('open');window.scrollTo({top:0,behavior:'smooth'});return}const act=e.target.closest('[data-action]');if(act){act.disabled=true;try{await api(`/api/tasks/${act.dataset.id}`,{method:'PATCH',body:JSON.stringify({action:act.dataset.action})});await refresh();toast(act.dataset.action==='apply'?'Changes applied. Check the task log for actual test results.':act.dataset.action==='approve'?'Approved and added to the queue.':'Task updated.')}catch(err){toast(err.message);act.disabled=false}}});
document.addEventListener('submit',async e=>{
 if(e.target.id==='auth-form'){
  e.preventDefault();const form=e.target,mode=form.dataset.mode,password=form.elements.password.value;
  if(mode==='setup'&&password!==form.elements.confirm.value){$('#auth-error').textContent='Passwords do not match.';return}
  const submit=form.querySelector('button');submit.disabled=true;
  try{state.auth=await api(`/api/auth/${mode}`,{method:'POST',body:JSON.stringify({username:'admin',password})});await refresh();toast(mode==='setup'?'Administrator account created.':'Signed in.')}
  catch(err){const area=$('#auth-error');if(area)area.textContent=err.message}
  finally{submit.disabled=false}return
 }
 if(e.target.id==='manager-chat-form'){
  e.preventDefault();const form=e.target,input=form.querySelector('[name="prompt"]'),prompt=input.value.trim();if(!prompt)return;
  const button=form.querySelector('button[type="submit"]');button.disabled=true;
  try{const task=await api('/api/tasks',{method:'POST',body:JSON.stringify({prompt,task_type:'manager_chat'})});state.chatDraft='';state.page='office';await refresh();toast(task.requires_approval?'Manager request saved; approve it in the chat to continue.':'Manager request saved to the persistent queue.')}
  catch(err){toast(err.message)}finally{if(button.isConnected)button.disabled=false}return
 }
 if(e.target.id==='meeting-brief-form'){
  e.preventDefault();const form=e.target,input=form.querySelector('[name="prompt"]'),brief=input.value.trim();if(!brief)return;
  const button=form.querySelector('button[type="submit"]');button.disabled=true;
  const prompt=`Team planning request: ${brief}`;
  try{const task=await api('/api/tasks',{method:'POST',body:JSON.stringify({prompt,task_type:'workflow'})});state.meetingDraft='';state.page='meeting';await refresh();toast(task.requires_approval?'Planning workflow saved and awaiting approval.':'Planning agenda saved as a TaskFlore workflow.')}
  catch(err){toast(err.message)}finally{if(button.isConnected)button.disabled=false}return
 }
 if(e.target.id!=='task-form')return;
 e.preventDefault();const input=$('#task-input'),prompt=input.value.trim();if(!prompt)return;
 const button=e.target.querySelector('button[type=submit]');button.disabled=true;button.innerHTML='<span>Adding…</span><span>…</span>';
 try{const task=await api('/api/tasks',{method:'POST',body:JSON.stringify({prompt,task_type:state.taskType,repo_url:state.repoUrl})});state.draft='';state.repoUrl='';state.page='office';await refresh();toast(task.requires_approval?'Review and approve this task to continue.':'Task added to the workforce queue.')}
 catch(err){toast(err.message)}finally{if(button.isConnected){button.disabled=false;button.innerHTML='<span>Send task</span><span>↑</span>'}}
});
$('#menu-toggle').addEventListener('click',()=>$('#sidebar').classList.toggle('open'));
const savedTheme=localStorage.getItem('taskflore-theme');if(savedTheme==='dark')document.documentElement.dataset.theme='dark';$('#theme-toggle').addEventListener('click',()=>{const dark=document.documentElement.dataset.theme!=='dark';document.documentElement.dataset.theme=dark?'dark':'light';localStorage.setItem('taskflore-theme',dark?'dark':'light')});
if('serviceWorker'in navigator)window.addEventListener('load',()=>navigator.serviceWorker.register('/sw.js').catch(()=>{}));
refresh();setInterval(()=>{if(state.auth?.authenticated)refresh()},5000);
