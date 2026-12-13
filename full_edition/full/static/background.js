/* Requests belong to background jobs; changing a page does not own their lifetime. */
(() => {
  const nativeFetch=window.fetch.bind(window);
  const rules=location.pathname.startsWith('/trial-module/');
  const operations=new Set(['/api/run','/api/research/library','/api/research/mine','/api/research/evaluate','/api/data/import']);
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  let chatId='',finishedId='',runningId='',completionUntil=0,failedId='',failureUntil=0,updating=false;
  const status=document.createElement('div');status.id='trial-background-status';status.setAttribute('role','status');
  document.addEventListener('DOMContentLoaded',()=>document.body.prepend(status));
  window.fetch=async (input,options={})=>{
    const path=new URL(typeof input==='string'?input:input.url,location.href).pathname;
    const tracked=(options.method||'GET').toUpperCase()==='POST'&&(path==='/api/chat'||operations.has(path));
    if(!tracked)return nativeFetch(input,options);
    const {signal,...persistent}=options;
    const response=await nativeFetch(input,persistent);
    if(response.status!==202)return response;
    const start=await response.json();
    if(path==='/api/chat')chatId=start.id;
    const endpoint=path==='/api/chat'?'/api/trial/tasks/chat':'/api/trial/tasks/operation?path='+encodeURIComponent(path);
    for(;;){
      const state=await (await nativeFetch(endpoint,{cache:'no-store'})).json();
      if(state.id!==start.id)throw Error('任务记录已变化，请查看后台任务状态');
      if(state.status!=='RUNNING'){
        if(path==='/api/chat')setTimeout(()=>window.dispatchEvent(new CustomEvent('trial-chat-complete')),0);
        return new Response(JSON.stringify(state.result||{ok:false,error:state.error}),{status:state.http_status||500,headers:{'Content-Type':'application/json'}});
      }
      await pause(1000);
    }
  };
  async function update(){
    if(updating)return;updating=true;
    try{
    status.textContent='';
    if(!rules)try{
      const chat=await (await nativeFetch('/api/trial/tasks/chat',{cache:'no-store'})).json();
      window.dispatchEvent(new CustomEvent('trial-chat-progress',{detail:chat}));
      if(chat.status==='RUNNING')runningId=chat.id;
      if(['FAILED','INTERRUPTED'].includes(chat.status)&&chat.id!==failedId){failedId=chat.id;failureUntil=Date.now()+8000;}
      if(chat.status==='SUCCEEDED'&&chat.id&&finishedId!==chat.id&&(runningId===chat.id||chatId===chat.id))completionUntil=Date.now()+5000;
      status.textContent=chat.status==='RUNNING'?'助手正在后台处理，可切换页面；完成后会保留回复。':
        ['FAILED','INTERRUPTED'].includes(chat.status)&&Date.now()<failureUntil&&chat.current_session!==false?chat.error||'助手任务未完成，请查看状态报告和对话结果':
        chat.status==='SUCCEEDED'&&Date.now()<completionUntil?'助手任务已完成，回复已保存。':'';
      if(chat.id&&chat.status!=='RUNNING'&&finishedId!==chat.id){
        finishedId=chat.id;
        if(chat.id!==chatId)window.dispatchEvent(new CustomEvent('trial-chat-complete'));
      }
    }catch(error){/* The rules workspace has only operation jobs. */}
    try{
      const state=await (await nativeFetch('/api/trial/tasks/operation',{cache:'no-store'})).json();
      const running=(state.tasks||[]).filter(t=>t.status==='RUNNING');
      const labels={'/api/run':'历史回放','/api/research/library':'因子研究','/api/research/mine':'因子挖掘','/api/research/evaluate':'因子评估','/api/data/import':'数据导入'};
      const message=running.length?running.map(t=>labels[t.path]).join('、')+'正在后台运行，切换页面不会停止。':'';
      if(message)status.textContent=[status.textContent,message].filter(Boolean).join(' · ');
    }catch(error){/* The classic workspace has only assistant jobs. */}
    }finally{updating=false;}
  }
  setInterval(update,2000);update();
})();
