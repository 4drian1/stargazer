/* Dismissible diagnostics with a persistent report inbox. */
(() => {
  const nativeFetch=window.fetch.bind(window), seen=new Set(), local=[];
  const element=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  const clean=s=>String(s||'').replace(/https?:\/\/[^\s<>"']+/g,'[地址已隐藏]').replace(/\b(?:sk-|SEC)[A-Za-z0-9_-]{8,}/g,'[凭证已隐藏]').replace(/(?:token|api[_ -]?key|secret|signature|authorization)\s*[:=]\s*[^\s,;]+/gi,'[凭证已隐藏]').slice(0,2000);
  let entries=[],ready=false,polling=false,button,toasts,dialog,list;
  const noticeKey=report=>report.reopened_at_count ? report.id+':'+report.reopened_at_count : report.id;
  const buttonFor=(text,fn)=>{const n=element('button',text);n.type='button';n.onclick=fn;return n;};
  function notify(report){
    const key=noticeKey(report);
    if(!ready||report.dismissed||seen.has(key))return;
    seen.add(key);
    const toast=element('section');toast.className='sg-report-toast '+(report.severity||'error');toast.setAttribute('role','alert');
    toast.append(element('strong',report.title),element('p',report.detail),buttonFor('查看详情',()=>open(report.id)),buttonFor('关闭',()=>dismiss(report.id)));
    toast.dataset.reportId=report.id;toasts.append(toast);
    while(toasts.children.length>3)toasts.firstChild.remove();
    setTimeout(()=>toast.remove(),10000);
  }
  async function dismiss(id){
    const report=entries.find(r=>r.id===id);if(report)report.dismissed=true;
    document.querySelectorAll('[data-report-id]').forEach(n=>{if(n.dataset.reportId===id)n.remove();});
    if(!id.startsWith('local-'))try{await nativeFetch('/api/trial/status-reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});}catch(error){/* The report remains readable while offline. */}
    paint();
  }
  function paint(selected){
    if(!ready)return;
    button.textContent='状态报告'+(entries.filter(r=>!r.dismissed).length?' · '+entries.filter(r=>!r.dismissed).length:'');
    list.replaceChildren();
    for(const r of entries){
      const card=element('article');card.className='sg-report-card';
      card.append(element('strong',r.title),element('small',(r.last_at||'')+' · '+r.source+(r.count>1?' · '+r.count+'次':'')),element('p',r.detail));
      if(r.missing?.length){card.append(element('b','缺失或异常项目'));const ul=element('ul');for(const item of r.missing)ul.append(element('li',item));card.append(ul);}
      card.append(element('p','建议处理　'+r.action),element('small','报告编号　'+r.id));
      card.append(buttonFor('复制报告',async()=>{try{await navigator.clipboard.writeText(JSON.stringify(r,null,2));}catch(error){card.append(element('p','复制失败，请选中报告文字复制'));}}));
      if(!r.dismissed)card.append(buttonFor('标为已读',()=>dismiss(r.id)));
      if(r.id===selected)card.dataset.selected='true';list.append(card);
    }
    if(!entries.length)list.append(element('p','暂无异常报告。'));
    if(selected)list.querySelector('[data-selected]')?.scrollIntoView({block:'nearest'});
  }
  function open(id){paint(id);if(!dialog.open)dialog.showModal();}
  function clientIssue(title,detail,source){
    if(window!==window.top){window.parent.postMessage({type:'stargazer-status',title,detail:clean(detail),source},'*');return;}
    const report={id:'local-'+Date.now(),title,detail:clean(detail),source,severity:'error',missing:[],action:'检查服务是否运行，必要时重试；可复制报告提供给开发者。',last_at:new Date().toLocaleString()};
    if(local.some(r=>r.detail===report.detail&&r.source===source))return;
    local.unshift(report);entries=[...local,...entries.filter(r=>!r.id.startsWith('local-'))];paint();notify(report);
    nativeFetch('/api/trial/status-reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client:{title,detail:report.detail,source}})}).then(async response=>{if(!response.ok)return;const data=await response.json();const old=report.id;report.id=data.id;seen.add(report.id);document.querySelectorAll('[data-report-id]').forEach(n=>{if(n.dataset.reportId===old)n.dataset.reportId=report.id;});if(report.dismissed)await nativeFetch('/api/trial/status-reports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:report.id})});}).catch(()=>{});
  }
  async function poll(){
    if(polling||!ready)return;polling=true;
    try{const response=await nativeFetch('/api/trial/status-reports',{cache:'no-store'});if(!response.ok)return;const data=await response.json();const remote=data.items||[];for(let i=local.length-1;i>=0;i--)if(remote.some(r=>r.detail===local[i].detail&&r.source===local[i].source)){if(seen.has(local[i].id))for(const r of remote)if(r.detail===local[i].detail&&r.source===local[i].source)seen.add(r.id);local.splice(i,1);}entries=[...local,...remote];if(!dialog.open)paint();for(const r of entries)notify(r);}
    catch(error){clientIssue('服务连接中断',error.message,'状态服务');}finally{polling=false;}
  }
  window.fetch=async(input,options)=>{
    const path=new URL(typeof input==='string'?input:input.url,location.href).pathname;
    try{
      const response=await nativeFetch(input,options);
      if(path.startsWith('/api/')&&!path.includes('status-reports')){
        if(response.headers.get('X-Stargazer-Report'))poll();
        else if(!response.ok&&response.status!==202)clientIssue('请求未完成','HTTP '+response.status+'，请查看对应页面的错误详情',path);
      }
      return response;
    }catch(error){if(path.startsWith('/api/')&&error.name!=='AbortError')clientIssue('请求连接失败',error.message,path);throw error;}
  };
  window.addEventListener('error',event=>clientIssue('界面运行异常',event.message,'界面'));
  window.addEventListener('unhandledrejection',event=>clientIssue('操作异常',event.reason?.message||event.reason,'界面'));
  window.addEventListener('message',event=>{if(event.data?.type!=='stargazer-status'||![...document.querySelectorAll('iframe')].some(frame=>frame.contentWindow===event.source&&new URL(frame.src).origin===event.origin))return;clientIssue(event.data.title,event.data.detail,event.data.source);});
  function mount(){
    // Embedded workspaces report through the same persisted inbox as the shell.
    if(window!==window.top)return;
    button=buttonFor('状态报告',()=>open());button.id='sg-status-reports';
    toasts=element('div');toasts.id='sg-report-toasts';toasts.setAttribute('aria-live','polite');
    dialog=element('dialog');dialog.className='sg-reports-dialog';
    const head=element('header');head.append(element('strong','状态报告'),buttonFor('关闭',()=>dialog.close()));
    list=element('div');list.className='sg-reports-list';dialog.append(head,list);document.body.append(button,toasts,dialog);ready=true;poll();setInterval(poll,5000);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mount);else mount();
})();
