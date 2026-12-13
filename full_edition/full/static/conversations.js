/* Existing conversations remain readable and resumable independently of drafts. */
(() => {
  const root=document.getElementById('root');if(!root)return;
  const make=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  const button=(text,fn)=>{const n=make('button',text);n.type='button';n.className='outline-btn';n.onclick=fn;return n;};
  let opened=false,items=[],tab='recent',loading=false;
  const side=make('aside');side.id='sg-conversations';side.hidden=true;
  const search=make('input');search.placeholder='搜索对话标题';search.setAttribute('aria-label','搜索对话');
  const tabs=make('div'),list=make('div'),note=make('p');list.className='sg-conversation-list';note.setAttribute('role','status');
  const toggle=button('对话历史',()=>{opened=!opened;mount();if(opened)load();});toggle.id='sg-conversation-toggle';toggle.setAttribute('aria-expanded','false');
  async function request(body,id){const response=await fetch('/api/trial/sessions'+(id?'?id='+id:''),body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});const data=await response.json();if(!response.ok||data.ok===false)throw Error(data.error||'对话读取失败');return data;}
  async function load(){if(loading)return;loading=true;try{const data=await request();items=data.items;render();note.textContent='';}catch(error){note.textContent=error.message;}finally{loading=false;}}
  async function act(body){try{const data=await request(body);items=data.items;render();note.textContent='';if(['new','select'].includes(body.action))window.dispatchEvent(new CustomEvent('trial-chat-complete'));}catch(error){note.textContent=error.message;}}
  const edit=make('dialog');edit.className='sg-reports-dialog';
  function confirm(item,action){
    edit.replaceChildren(make('h3',action==='delete'?'移入回收站？':'重命名对话'));
    const input=make('input');input.value=item.title;input.maxLength=80;
    if(action==='rename')edit.append(input);else edit.append(make('p','对话会保留在回收站，可恢复。'));
    edit.append(button('取消',()=>edit.close()),button('确认',async()=>{await act({action,id:item.id,title:input.value});edit.close();}));edit.showModal();if(action==='rename')input.focus();
  }
  async function read(item){try{const data=await request(null,item.id);edit.replaceChildren(make('h3',item.title),button('关闭',()=>edit.close()));const messages=make('div');messages.className='sg-conversation-reader';for(const row of data.messages){const card=make('article');card.append(make('b',row.role==='user'?'我':'Stargazer'),make('p',row.content));messages.append(card);}edit.append(messages);edit.showModal();}catch(error){note.textContent=error.message;}}
  function render(){
    list.replaceChildren();const query=search.value.trim().toLowerCase();
    for(const item of items.filter(r=>(tab==='trash'?r.deleted:tab==='archive'?r.archived&&!r.deleted:!r.archived&&!r.deleted)&&r.title.toLowerCase().includes(query))){
      const row=make('article');row.dataset.sessionId=item.id;row.dataset.active=String(item.active);
      const title=button(item.title,()=>act({action:'select',id:item.id}));title.disabled=item.deleted||Boolean(item.error);
      row.append(title,make('small',new Date(item.updated_at*1000).toLocaleString()+' · '+item.messages_n+'条'),make('p',item.error||item.preview));
      const actions=make('div');actions.append(button('完整记录',()=>read(item)),button('改名',()=>confirm(item,'rename')));
      if(!item.active){actions.append(button(item.archived||item.deleted?'恢复':'归档',()=>act({action:item.archived||item.deleted?'restore':'archive',id:item.id})));if(!item.deleted)actions.append(button('删除',()=>confirm(item,'delete')));}
      row.append(actions);list.append(row);
    }
    if(!list.children.length)list.append(make('p','暂无对话'));for(const b of tabs.children)b.setAttribute('aria-pressed',String(b.dataset.tab===tab));
  }
  for(const [id,label] of [['recent','最近'],['archive','归档'],['trash','回收站']]){const b=button(label,()=>{tab=id;render();});b.dataset.tab=id;tabs.append(b);}
  search.oninput=render;side.append(button('＋ 新建对话',()=>act({action:'new'})),search,tabs,note,list);
  function mount(){
    const main=root.querySelector('main'),assistant=main?.querySelector('.sg-assistant');if(!assistant){side.remove();toggle.remove();return;}
    if(side.parentNode!==main){main.append(side);document.body.append(edit);}
    const actions=main.querySelector('.heading-actions');if(actions&&toggle.parentNode!==actions)actions.prepend(toggle);
    main.dataset.conversations=String(opened);side.hidden=!opened;toggle.setAttribute('aria-expanded',String(opened));
    if(opened&&main.dataset.agentSidebar==='true')document.querySelector('#agent-sidebar-toggle')?.click();
    const legacy=[...main.querySelectorAll('.heading-actions button')].find(b=>b.textContent.trim()==='新建会话');if(legacy){legacy.hidden=true;legacy.dataset.sessionLegacy='true';}
  }
  let queued=false;new MutationObserver(()=>{if(!queued){queued=true;queueMicrotask(()=>{queued=false;mount();});}}).observe(root,{childList:true,subtree:true});
  window.addEventListener('trial-chat-complete',()=>{if(opened)load();});mount();
  root.addEventListener('click',event=>{if(event.target.closest('#agent-sidebar-toggle')&&opened){opened=false;mount();}});
})();
