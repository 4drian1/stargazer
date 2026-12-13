/* Compact workspaces with explicit evidence and human-reviewed research proposals. */
(() => {
  const root=document.getElementById('root');if(!root)return;
  const make=(tag,text,cls)=>{const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;};
  const action=(text,fn)=>{const b=make('button',text,'outline-btn');b.type='button';b.onclick=fn;return b;};
  async function request(path,body){const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});const d=await r.json();if(!r.ok||d.ok===false)throw Error(d.error||'读取失败');return d;}
  function nav(label){[...root.querySelectorAll('.main-nav button')].find(b=>b.textContent.replace(/\s/g,'')===label)?.click();}
  function openEvidence(f){
    window.openStargazerChart(f.code,true,'助手研究',{period:f.period,cutoff:f.cutoff,layers:f.layers,count:f.count});
  }
  const side=make('section',null,'workbench-sidebar-extra');
  const watch=make('div'),quick=make('div');quick.append(make('h3','助手'),action('检查当前计划 →',()=>{nav('Stargazer助手');openSidebar('context');}),action('研究规则调整 →',()=>{nav('Stargazer助手');openSidebar('research');}));side.append(watch,quick);
  async function loadWatch(){try{const {context:c}=await request('/api/trial/workbench');watch.replaceChildren(make('h3','关注'));
    const rows=[...(c.recorded_positions.positions||[]).map(x=>({...x,kind:'持仓'})),...(c.watch||[]).map(x=>({...x,kind:'观察'})),...(c.draft?.in_plan||[]).map(code=>({code,kind:'草案'}))];
    const seen=new Set();for(const row of rows){if(seen.has(row.code))continue;seen.add(row.code);const line=action(row.code+' '+(row.name||'')+' · '+row.kind,()=>window.openStargazerChart(row.code,true,'总览关注'));watch.append(line);if(seen.size>=5)break;}if(!rows.length)watch.append(make('p','暂无登记关注','muted'));
  }catch(error){watch.textContent=error.message;}}
  const panel=make('aside',null,'agent-workbench');panel.id='agent-workbench';
  const taskCard=make('details',null,'agent-task-card');taskCard.hidden=true;
  const taskTitle=make('summary'),taskSteps=make('div');taskCard.append(taskTitle,taskSteps);
  window.addEventListener('trial-chat-progress',event=>{
    const job=event.detail;taskCard.hidden=!job.current_session;
    if(!job.current_session)return;
    const labels={strategy_rules:'读取当前规则',check_portfolio:'核对持仓',stock_check:'核对单股',strategy_stock:'战法核对',workbench_context:'读取工作对象',strategy_knowledge:'检索战法资料',research_evidence:'读取研究证据',structure_chart:'生成结构图',cohort_research:'区间模型复盘',strategy_batch:'批量核对',research_proposal:'保存研究建议',prepare_golden_plan:'准备计划草案'};
    taskTitle.textContent=job.status==='RUNNING'?'正在处理 · '+(job.tools?.length||0)+' 项工具调用':job.status==='SUCCEEDED'?'本轮已完成'+(job.tools?' · '+job.tools.length+' 项工具调用':' · 历史任务未记录步骤'):'本轮未完成 · 展开查看';
    taskSteps.replaceChildren();for(const step of job.tools||[])taskSteps.append(make('p',(labels[step.tool]||step.tool)+' · '+({RUNNING:'进行中',RETURNED:'已返回',TOOL_ERROR:'未完成',FAILED:'失败'}[step.status]||step.status)+(step.seconds!=null?' · '+step.seconds+'秒':'')));
    if(job.error)taskSteps.append(make('p',job.error));
  });
  panel.hidden=true;let sidebarOpen=false,activePane='context';
  const sidebarButton=action('研究工具',()=>sidebarOpen?setSidebar(false):openSidebar(activePane));sidebarButton.id='agent-sidebar-toggle';sidebarButton.setAttribute('aria-expanded','false');sidebarButton.setAttribute('aria-controls',panel.id);
  const panelHead=make('div',null,'agent-sidebar-head');panelHead.append(make('h3','研究工具'),action('收起',()=>setSidebar(false)));
  const tabs=make('div',null,'agent-sidebar-tabs');tabs.setAttribute('role','tablist');
  const contextBox=make('section'),contextBody=make('div');contextBox.append(make('h4','当前工作对象'),contextBody);
  async function loadContext(){contextBody.textContent='正在读取…';try{const {context:c}=await request('/api/trial/workbench');contextBody.replaceChildren();
    contextBody.append(make('p',c.draft?`选股日 ${c.draft.p_day} → 观察日 ${c.draft.day}`:'暂无当前草案'),make('p','已选 '+(c.draft?.in_plan.length||0)+'只 · 人工 '+(c.draft?.manual_codes?.length||0)+'只'),make('p','登记持仓 '+(c.recorded_positions.positions?.length||0)+'只'),make('p','后台任务 '+c.tasks.filter(t=>t.status==='RUNNING').length+'项'));
    for(const t of c.tasks)if(t.status==='RUNNING'||t.status==='FAILED')contextBody.append(make('p',(t.path||'助手')+' · '+t.status+(t.error?' · '+t.error:'')));
    contextBody.append(make('p','券商资金与可卖数量未接入','muted'));
  }catch(error){contextBody.textContent=error.message;}}
  const factBox=make('section'),facts=make('div'),code=make('input');code.placeholder='六位股票代码';code.maxLength=6;code.setAttribute('aria-label','战法核对股票代码');
  factBox.append(make('h4','单股战法核对'),code,action('读取事实',async()=>{
    facts.textContent='正在核对同截止事实…';try{const {facts:f}=await request('/api/trial/strategy-stock?code='+encodeURIComponent(code.value.trim()));facts.replaceChildren();
      for(const text of Object.values(f.facts))facts.append(make('p',text));
      const daily=f.daily_qualification||{};facts.append(make('p','日线资格：'+(daily.qualification?.kind||'待确认')),make('p',`确认线段 ${f.structure.segments_count} · 确认中枢 ${f.structure.centers.length}`));
      for(const event of f.events.slice(-5))facts.append(make('p',`${event.at} · ${event.kind} · ${event.note||''} · ${event.delivery||'未送达记录'}`));
      facts.append(action('查看证据图表 →',()=>openEvidence(f)),
        action('查看最近核对记录',async()=>{try{const d=await request('/api/trial/dossier?code='+f.code),history=make('section');history.append(make('h4','最近核对记录'));for(const record of d.records){const row=make('section');row.append(make('p',String(record.cutoff)+' · '+record.facts.price),make('pre',Object.values(record.facts).join('\n')));history.append(row);}facts.append(history);}catch(error){facts.append(make('p',error.message));}}));
      const raw=make('section'),pre=make('pre',JSON.stringify(f,null,2));pre.hidden=true;raw.append(action('完整事实与指纹',()=>{pre.hidden=!pre.hidden;}),pre);facts.append(raw);
    }catch(error){facts.textContent=error.message;}
  }),facts);
  let selectedEvidence='';
  const research=make('section'),researchBody=make('div');research.append(make('h4','规则研究员'),researchBody);
  const cohort=make('section'),startDay=make('input'),endDay=make('input'),cohortStatus=make('div');
  startDay.type=endDay.type='date';startDay.setAttribute('aria-label','研究开始日期');endDay.setAttribute('aria-label','研究结束日期');
  function range(months){const end=new Date(),start=new Date(),day=start.getDate();start.setDate(1);start.setMonth(start.getMonth()-months);start.setDate(Math.min(day,new Date(start.getFullYear(),start.getMonth()+1,0).getDate()));const date=d=>d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');startDay.value=date(start);endDay.value=date(end);}
  range(1);
  async function operation(path,body){let result=await request(path,body);while(result.running){await new Promise(r=>setTimeout(r,1000));const task=await request('/api/trial/tasks/agent-operation?path='+encodeURIComponent(path));if(task.status==='RUNNING')continue;if(task.status!=='SUCCEEDED')throw Error(task.result?.error||task.error||'任务中断');return task.result;}return result;}
  const runCohort=action('复盘模型选股',async()=>{runCohort.disabled=true;cohortStatus.textContent='正在按归档逐日复盘，切换页面后仍会继续…';try{
    const d=await operation('/api/trial/research-cohort',{start_day:Number(startDay.value.replaceAll('-','')),end_day:Number(endDay.value.replaceAll('-','')),model_only:true});
    cohortStatus.replaceChildren(make('p',`归档 ${d.research.coverage.archived_days} 日 · 缺归档 ${d.research.coverage.missing_archive_days.length} 日`),make('pre',JSON.stringify(d.research.comparison,null,2)),make('p',d.research.limitations.join('\n')));
    const link=make('a','查看完整研究报告');link.href=d.research.report_url;link.target='_blank';cohortStatus.append(link);await loadResearch();
  }catch(error){cohortStatus.textContent=error.message;}finally{runCohort.disabled=false;}});
  cohort.append(make('h4','区间模型复盘'),startDay,endDay,action('最近1个月',()=>range(1)),action('最近3个月',()=>range(3)),runCohort,cohortStatus);research.prepend(cohort);
  async function loadResearch(){
    researchBody.textContent='正在读取研究证据…';
    try{
      const d=await request('/api/trial/research-proposals'),{context:c}=await request('/api/trial/workbench');researchBody.replaceChildren();
      researchBody.append(make('p','因子和复盘形成假设 → 对照验证 → 实验草稿 → 人工发布。','muted'));
      const base=make('input');base.value=c.draft?.rule_ref||'';base.placeholder='基线规则 id@version';base.setAttribute('aria-label','研究基线规则');
      const hypothesis=make('textarea');hypothesis.placeholder='要验证的假设、原因及预期影响';hypothesis.maxLength=2000;hypothesis.setAttribute('aria-label','战法研究假设');
      const changes=make('textarea');changes.placeholder='字段改动 JSON，例如 {"trigger.children.0.value":1}；仅记录假设可填 {}';changes.value='{}';changes.setAttribute('aria-label','拟改规则字段');
      const choices=make('div');choices.className='research-evidence-list';
      for(const e of d.evidence){const row=make('label'),check=make('input');check.type='checkbox';check.value=e.id;check.checked=e.id===selectedEvidence;const data=e.data||{},label=data.facts?'复盘 · 观察日 '+(data.facts.observe_date||data.day||'待核对'):data.folds?'因子挖掘 · '+(data.rule_ref||'历史规则'):data.expr?'因子研究 · '+(data.p_day||'')+' · '+data.expr:'历史回放 · '+(data.day||data.rule_ref||'已完成');row.title=e.path;row.append(check,document.createTextNode(label));choices.append(row);}
      if(!d.evidence.length)choices.append(make('p','暂无已完成证据，请先在复盘研究运行因子研究、挖掘或历史回放。'));
      const note=make('p');note.setAttribute('role','status');
      const save=action('保存研究建议',async()=>{save.disabled=true;try{await request('/api/trial/research-proposals',{hypothesis:hypothesis.value,baseline_ref:base.value,evidence_ids:[...choices.querySelectorAll(':checked')].map(x=>x.value),changes:JSON.parse(changes.value)});await loadResearch();}catch(error){note.textContent=error.message;}finally{save.disabled=false;}});
      researchBody.append(base,hypothesis,changes,choices,save,note);
      for(const p of d.proposals){const item=make('section');item.append(make('h4',p.hypothesis),make('p',p.baseline_ref+' · '+(p.status==='EXPERIMENT_DRAFT'?'已转实验草稿':'待验证假设')),make('pre',JSON.stringify({changes:p.changes,validation:p.validation,evidence:p.evidence.map(e=>({id:e.id,path:e.path}))},null,2)));
        if(Object.keys(p.changes).length){const table=make('table');table.className='agent-rule-diff';const head=make('tr');for(const text of ['字段','当前条件','建议条件'])head.append(make('th',text));table.append(head);let baseline;try{baseline=await request('/api/trial/current-rules');}catch(error){baseline=null;}
          for(const [path,value] of Object.entries(p.changes)){const row=make('tr');const before=baseline?.rules.rule_ref===p.baseline_ref?path.split('.').reduce((v,k)=>v?.[k],baseline.rules.rule):undefined;for(const text of [path,before===undefined?'基线待核对':JSON.stringify(before),JSON.stringify(value)])row.append(make('td',text));table.append(row);}item.append(table);}
        if(p.status!=='EXPERIMENT_DRAFT'&&Object.keys(p.changes).length)item.append(action('确认转为独立实验草稿',async()=>{try{await request('/api/trial/research-proposals',{action:'stage',id:p.id,confirmed:true});await loadResearch();}catch(error){note.textContent=error.message;}}));
        if(p.experimental_draft)item.append(make('p',p.experimental_draft+' · 请在策略规则页核对、发布和载入，未自动启用。'));
        researchBody.append(item);
      }
    }catch(error){researchBody.textContent=error.message;}
  }
  const panes={context:contextBox,facts:factBox,research};
  for(const [key,label] of [['context','工作对象'],['facts','战法核对'],['research','规则研究']]){
    const b=action(label,()=>openSidebar(key));b.dataset.agentTab=key;b.setAttribute('role','tab');b.setAttribute('aria-controls','agent-pane-'+key);tabs.append(b);
    panes[key].id='agent-pane-'+key;panes[key].setAttribute('role','tabpanel');
  }
  panel.append(panelHead,tabs,contextBox,factBox,research);
  function setSidebar(open){
    sidebarOpen=open;panel.hidden=!open;sidebarButton.setAttribute('aria-expanded',String(open));
    const main=root.querySelector('main');if(main)main.dataset.agentSidebar=String(open);
  }
  function openSidebar(key){
    activePane=key;setSidebar(true);
    for(const [id,pane] of Object.entries(panes))pane.hidden=id!==key;
    for(const b of tabs.children)b.setAttribute('aria-selected',String(b.dataset.agentTab===key));
    if(key==='context')loadContext();if(key==='research')loadResearch();
  }
  let queued=false;
  function mountArtifacts(){
    const chat=root.querySelector('.sg-chat');if(!chat)return;
    const walker=document.createTreeWalker(chat,NodeFilter.SHOW_TEXT),nodes=[];let n;while(n=walker.nextNode())if(/STARGAZER_ARTIFACT_[a-f0-9]{64}/.test(n.textContent))nodes.push(n);
    for(const node of nodes){if(node.parentElement.closest('textarea,input,button,pre'))continue;
      for(const match of node.textContent.matchAll(/STARGAZER_ARTIFACT_([a-f0-9]{64})/g)){
        const id=match[1],host=node.parentElement;if(host.querySelector('[data-agent-artifact="'+id+'"]'))continue;
        const figure=make('figure'),image=make('img'),actions=make('div'),note=make('p');figure.dataset.agentArtifact=id;
        image.src='/api/trial/artifacts/'+id+'.svg';image.alt='同截止缠论结构图';image.style.cssText='width:100%;max-width:1000px;max-height:300px;object-fit:contain;cursor:zoom-in';figure.style.margin='12px 0';actions.style.cssText='display:flex;flex-wrap:wrap;align-items:center;gap:8px';
        const view=make('a','放大查看');view.href=image.src;view.target='_blank';
        image.onclick=()=>view.click();
        const svg=make('a','下载SVG');svg.href=image.src;svg.download='Stargazer-'+id.slice(0,12)+'.svg';
        const png=action('下载PNG',async()=>{try{await image.decode();const canvas=document.createElement('canvas');canvas.width=1200;canvas.height=700;canvas.getContext('2d').drawImage(image,0,0);const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw Error('图片导出失败');const url=URL.createObjectURL(blob),a=make('a');a.href=url;a.download='Stargazer-'+id.slice(0,12)+'.png';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}catch(error){note.textContent=error.message;}});
        actions.append(view,document.createTextNode('　'),svg,png,action('打开详细结构',async()=>{try{const meta=await request('/api/trial/artifacts/'+id+'.json');openEvidence(meta);}catch(error){note.textContent=error.message;}}));
        figure.append(image,actions,note);host.append(figure);node.textContent=node.textContent.replace(match[0],'图表附件');
      }
    }
  }
  function mount(){
    queued=false;const main=root.querySelector('main'),title=main?.querySelector('.page-heading h1')?.textContent.trim();if(!main)return;
    const overview=title==='总览',assistant=Boolean(main.querySelector('.sg-assistant'));
    const flag=overview?'overview':assistant?'assistant':'';if(main.dataset.workbench!==flag)main.dataset.workbench=flag;
    const card=overview&&main.querySelector('[data-structure]');if(card&&side.parentNode!==card){card.append(side);loadWatch();}
    if(assistant&&panel.parentNode!==main){main.append(panel);main.dataset.agentSidebar=String(sidebarOpen);panel.hidden=!sidebarOpen;for(const [id,pane] of Object.entries(panes))pane.hidden=id!==activePane;}
    const chat=assistant&&main.querySelector('.sg-chat');if(chat&&taskCard.parentNode!==chat)chat.prepend(taskCard);
    const actions=assistant&&main.querySelector('.heading-actions');if(actions&&sidebarButton.parentNode!==actions)actions.prepend(sidebarButton);
    if(!assistant&&panel.isConnected){panel.remove();sidebarButton.remove();}
    const news=overview&&main.querySelector('.news-list')?.closest('section.panel');if(news&&!news.classList.contains('workbench-news'))news.classList.add('workbench-news');
    const footer=root.querySelector('.statusbar');if(footer&&!footer.dataset.compact){footer.dataset.compact='true';for(const child of [...footer.children].slice(0,3))child.hidden=true;}
    mountArtifacts();
  }
  new MutationObserver(()=>{if(!queued){queued=true;queueMicrotask(mount);}}).observe(root,{childList:true,subtree:true});mount();
  window.addEventListener('message',event=>{if(![...document.querySelectorAll('iframe')].some(frame=>frame.contentWindow===event.source&&new URL(frame.src).origin===event.origin))return;if(event.data?.type==='stargazer-research-agent'){selectedEvidence=event.data.id||'';nav('Stargazer助手');openSidebar('research');}});
})();
