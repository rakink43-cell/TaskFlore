(() => {
  // Temporary public demo mode: mock API only; no real account or server data is accessed.

  const banner = document.createElement('div');
  banner.id = 'taskflore-preview-banner';
  banner.textContent = 'PUBLIC DEMO MODE · Sample workspace · Login paused · No real AI jobs, files, meetings, or deployments are executed';
  Object.assign(banner.style, {
    position:'fixed', top:'0', left:'0', right:'0', zIndex:'99999',
    padding:'9px 14px', background:'#18264d', color:'#eaf2ff',
    textAlign:'center', font:'600 12px/1.4 system-ui,sans-serif',
    letterSpacing:'.02em', boxShadow:'0 3px 14px #080c1c33'
  });
  document.body.appendChild(banner);
  document.body.style.paddingTop = '34px';

  const now = () => new Date().toISOString();
  const ago = minutes => new Date(Date.now() - minutes * 60000).toISOString();
  const employeeRows = [
    {id:'pm',name:'Project Manager',specialty:'Planning, review & coordination',initials:'PM',color:'#7357e8',description:'Creates bounded plans, delegates work and reviews outcomes.',responsibility:'Plan and review; no external side effects',tools:['Task queue','Planning and review'],availability:'available',assigned_count:2,completed_count:3,failed_count:0,assigned_tasks:[]},
    {id:'research',name:'Research Analyst',specialty:'Public research & analysis',initials:'RA',color:'#279783',description:'Finds public sources and prepares evidence-based summaries.',responsibility:'Source discovery, synthesis, citations',tools:['Public sources'],availability:'working',assigned_count:2,completed_count:5,failed_count:0,assigned_tasks:[]},
    {id:'developer',name:'Software Developer',specialty:'Repository development',initials:'SD',color:'#3678d4',description:'Reviews repositories and proposes changes for approval.',responsibility:'Code review and implementation proposals',tools:['Repository review','Patch proposals'],availability:'assigned',assigned_count:1,completed_count:2,failed_count:0,assigned_tasks:[]},
    {id:'designer',name:'Design Specialist',specialty:'Product & visual design',initials:'DS',color:'#d5743a',description:'Creates user flows, interface specifications and design reviews.',responsibility:'UX, accessibility and visual direction',tools:['UX specifications'],availability:'available',assigned_count:1,completed_count:4,failed_count:0,assigned_tasks:[]},
    {id:'marketing',name:'Growth Specialist',specialty:'Marketing & SEO',initials:'GS',color:'#bd4e85',description:'Builds positioning, content and discoverability recommendations.',responsibility:'Marketing strategy and SEO',tools:['Content strategy','SEO'],availability:'available',assigned_count:1,completed_count:3,failed_count:0,assigned_tasks:[]}
  ];
  const demoTasks = [
    {id:'demo-001',title:'Research the AI workforce market',prompt:'Prepare a concise market overview for an AI workforce platform.',employee:'research',status:'completed',created_at:ago(170),updated_at:ago(145),result:'Sample result: map the main product categories, compare positioning, and list the questions that need fresh source verification.',error:'',requires_approval:false,task_type:'research',repo_url:'',logs:[]},
    {id:'demo-002',title:'Review the onboarding experience',prompt:'Review the new user onboarding flow and identify friction points.',employee:'designer',status:'completed',created_at:ago(110),updated_at:ago(90),result:'Sample result: simplify the first task flow, clarify approval checkpoints, and show model availability before users submit work.',error:'',requires_approval:false,task_type:'general',repo_url:'',logs:[]},
    {id:'demo-003',title:'Prepare a repository improvement proposal',prompt:'Review the current app structure and propose a small accessibility improvement.',employee:'developer',status:'awaiting_review',created_at:ago(38),updated_at:ago(25),result:'Sample proposal only. In a real workspace, inspect each changed file and approve before any write.',error:'',requires_approval:false,task_type:'development',repo_url:'',proposal:{summary:'Example review checkpoint',files:[{path:'static/example.css',content:'/* Sample only — no file has been changed. */'}]},logs:[]},
    {id:'demo-004',title:'Draft a launch content plan',prompt:'Create a short launch content plan for TaskFlore.',employee:'marketing',status:'running',created_at:ago(12),updated_at:ago(2),result:'',error:'',requires_approval:false,task_type:'general',repo_url:'',logs:[]}
  ];
  let tasks;
  try { tasks = JSON.parse(localStorage.getItem('taskflore-preview-tasks') || 'null'); } catch {}
  if (!Array.isArray(tasks)) tasks = demoTasks;
  const save = () => localStorage.setItem('taskflore-preview-tasks', JSON.stringify(tasks));
  const json = (data, status=200) => new Response(JSON.stringify(data), {status,headers:{'Content-Type':'application/json'}});
  const readBody = init => { try { return JSON.parse(init?.body || '{}'); } catch { return {}; } };
  const status = {
    worker:'idle',
    ai:{id:'preview',label:'Preview model',model:'sample-model',models:['sample-model'],model_available:false,reachable:false,endpoint:'Preview only',api_key_configured:false,timeout_seconds:240,retries:2},
    execution_health:{thread_alive:false,current_task_id:'',heartbeat_at:now(),last_error:'Preview mode does not connect an execution worker.'}
  };

  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (input, init={}) => {
    const raw = typeof input === 'string' ? input : input.url;
    const url = new URL(raw, location.href);
    if (!url.pathname.startsWith('/api/')) return nativeFetch(input, init);
    const method = (init.method || 'GET').toUpperCase();
    const path = url.pathname;
    if (path === '/api/auth/status') return json({setup_required:false,authenticated:true,user:{username:'preview',role:'admin'}});
    if (path === '/api/auth/logout') return json({ok:true});
    if (path === '/api/tasks' && method === 'GET') return json(tasks);
    if (path === '/api/employees') return json(url.searchParams.has('limit') ? {items:employeeRows,total:employeeRows.length,offset:Number(url.searchParams.get('offset')||0),limit:Number(url.searchParams.get('limit')||100)} : employeeRows);
    if (path === '/api/projects' || path === '/api/automations' || path === '/api/workflows') return json([]);
    if (path === '/api/memory') return json({items:[],total:0});
    if (path === '/api/system/monitor') return json({preview:true,database:'unavailable',worker:'unavailable',scheduler:'unavailable',ai:{status:'unavailable'},task_counts:{},recent_failures:[]});
    if (path === '/api/meetings/media') return json({preview:true,provider:'none',status:'unconfigured',audio_video_available:false});
    if (path === '/api/status') return json(status);
    if (path === '/api/meetings' && method === 'GET') return json([]);
    if (path === '/api/meetings' && method === 'POST') return json({error:'Meeting creation is unavailable in browser-only preview mode.'},501);
    if (path === '/api/tasks' && method === 'POST') {
      const body = readBody(init);
      const task = {id:'preview-'+Date.now(),title:(body.prompt||'New sample task').slice(0,72),prompt:body.prompt||'',employee:'pm',status:'queued',created_at:now(),updated_at:now(),result:'Preview only: this request is saved in this browser demo. No AI model or background worker is connected.',error:'',requires_approval:false,task_type:body.task_type||'general',repo_url:body.repo_url||'',logs:[]};
      tasks.unshift(task); save(); return json(task);
    }
    if (path.startsWith('/api/tasks/') && method === 'PATCH') {
      const id = path.split('/').pop(), body = readBody(init), task = tasks.find(t=>t.id===id);
      if (task) {
        if (body.action === 'cancel') task.status='cancelled';
        else if (body.action === 'retry') task.status='queued';
        else if (body.action === 'approve') task.status='queued';
        else if (body.action === 'apply') { task.status='completed'; task.result='Preview only: no files were written or tests executed.'; }
        task.updated_at=now(); save();
      }
      return json(task || {ok:true});
    }
    if (path === '/api/health') return json({ok:true,preview:true});
    if (path.startsWith('/api/meetings/')) return json({error:'Joining or managing meetings is unavailable in browser-only preview mode.'},501);
    return json({error:'This feature is unavailable in browser-only preview mode; no server data was changed.'},501);
  };

  window.addEventListener('beforeunload', save);
})();