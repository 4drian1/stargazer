/* Personal drawings use time/price anchors and never change automatic structure. */
(() => {
  const states=new Map(),labels={select:'选择/移动',line:'趋势线',horizontal:'水平线',ray:'射线',rectangle:'矩形',fib:'黄金分割',text:'文字',measure:'测量',arrow:'箭头',channel:'平行通道'};
  const node=(tag,text)=>{const e=document.createElement(tag);if(text)e.textContent=text;return e;};
  const svgNode=(tag,attrs)=>{const n=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n;};
  const clone=v=>JSON.parse(JSON.stringify(v)),bar=node('section'),tools=node('div'),items=node('div'),note=node('span');
  bar.className='personal-drawing-tools';tools.className='personal-drawing-actions';items.className='personal-drawing-list';
  bar.append(node('strong','手动绘图'),tools,items,note);
  let current=null,context=null,tool='select',selected='',draft=[],hover=null,gesture=null;
  const color=node('input');color.type='color';color.value='#e7a16a';color.title='标注颜色';
  const text=node('input');text.placeholder='文字标注';text.maxLength=160;text.setAttribute('aria-label','文字标注内容');
  const width=node('select');width.setAttribute('aria-label','标注线宽');for(const v of [1,2,3,4])width.add(new Option(v+'px',v));width.value='2';
  const dash=node('select');dash.setAttribute('aria-label','标注线型');for(const [v,t] of [['solid','实线'],['dashed','虚线']])dash.add(new Option(t,v));
  function button(label,action){const b=node('button',label);b.type='button';b.className='mini-outline';b.onclick=action;return b;}
  function mutable(){return current&&!current.loading&&!current.failed&&!current.saving;}
  function reset(){draft=[];hover=null;gesture=null;}
  function changed(before){current.undo.push(before);current.redo=[];current.dirty=true;current.message='';}
  function edit(action){if(!mutable())return;changed(clone(current.drawings));action();refresh();}
  function restore(from,to){if(!mutable()||!current[from].length)return;current[to].push(clone(current.drawings));current.drawings=current[from].pop();current.dirty=true;current.message='';reset();refresh();}
  const choices=[];
  for(const [key,label] of Object.entries(labels)){const b=button(label,()=>{tool=key;reset();if(current)current.message='';refresh();});b.dataset.drawingTool=key;choices.push(b);tools.append(b);}
  tools.append(color,width,dash,text,button('撤销',()=>restore('undo','redo')),button('重做',()=>restore('redo','undo')),
    button('取消绘制',()=>{reset();tool='select';refresh();}),button('删除所选',()=>edit(()=>{current.drawings=current.drawings.filter(d=>d.id!==selected);selected='';})),
    button('保存标注',async()=>{
      const state=current;if(!mutable())return;reset();state.saving=true;refresh();
      try{const r=await fetch('/api/trial/annotations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:state.key,revision:state.revision,drawings:state.drawings})});const d=await r.json();if(!r.ok||!d.ok)throw Error(d.error);state.revision=d.revision;state.dirty=false;state.message='已保存';}
      catch(error){state.message=error.message;}finally{state.saving=false;refresh();}
    }));
  function changeStyle(){if(selected)edit(()=>{const d=current.drawings.find(d=>d.id===selected);if(d)Object.assign(d,{color:color.value,width:Number(width.value),dash:dash.value,text:text.value});});}
  color.onchange=width.onchange=dash.onchange=text.onchange=changeStyle;
  function select(d){selected=d.id;color.value=d.color;width.value=String(d.width||2);dash.value=d.dash||'solid';text.value=d.text||'';}
  function instruction(){
    if(tool==='select')return '点击选择；拖动标注移动，拖动圆点调整端点。Delete删除，Esc取消。';
    if(draft.length)return tool==='channel'&&draft.length===2?'选择第三点确定通道宽度；Esc取消。':'已选起点，拖动或点击终点完成；Esc取消。';
    return ['horizontal','text'].includes(tool)?'在图上点击放置；个人标注不参与规则触发。':'在图上拖拽绘制，也可依次点击起点和终点；个人标注不参与规则触发。';
  }
  function refresh(){
    if(!current||!context)return;
    for(const b of choices)b.setAttribute('aria-pressed',String(tool===b.dataset.drawingTool));
    note.textContent=current.loading?'正在读取标注…':current.failed?'标注读取失败，请关闭图表后重试':current.saving?'保存中…':(current.dirty?'有未保存标注 · ':'')+(current.message||instruction());
    items.replaceChildren();
    for(const d of current.drawings){const row=node('div'),check=node('input');check.type='checkbox';check.checked=d.visible!==false;check.onchange=()=>edit(()=>d.visible=check.checked);row.append(check,button((d.text||labels[d.kind])+(d.id===selected?' · 已选':''),()=>{select(d);tool='select';reset();refresh();}),button('删除',()=>edit(()=>{current.drawings=current.drawings.filter(x=>x.id!==d.id);})));items.append(row);}
    paint();
  }
  function paint(){
    const {svg,bars,x,y,left,right,top,priceBottom,unY}=context,plotWidth=context.width;
    const canonical=ts=>context.period==='1d'?Math.floor(ts/1000000)*1000000+150000:ts;
    const index=new Map(bars.map((b,i)=>[canonical(b.ts),i])),maxX=plotWidth-right;
    const atIndex=p=>index.get(canonical(p.ts));
    const position=p=>{const i=atIndex(p);return i===undefined?null:{x:x(i),y:y(p.price)};};
    function pointer(e){const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;const at=p.matrixTransform(svg.getScreenCTM().inverse());const px=Math.max(left,Math.min(maxX,at.x)),py=Math.max(top,Math.min(priceBottom,at.y)),i=Math.max(0,Math.min(bars.length-1,Math.round((px-left)/(maxX-left)*bars.length-.5)));return {x:at.x,y:at.y,i,anchor:{ts:canonical(bars[i].ts),price:unY(py)}};}
    svg.querySelector('[data-personal-layer]')?.remove();
    const layer=svgNode('g',{'data-personal-layer':'','clip-path':'url(#structure-price-clip)'});svg.append(layer);
    const pending=draft.length&&hover?{id:'preview',kind:tool,points:[...draft,hover],color:color.value,width:Number(width.value),dash:dash.value,text:text.value}:null;
    for(const d of [...current.drawings,...(pending?[pending]:[])]){
      if(d.visible===false)continue;
      const a=position(d.points[0]),b=d.points[1]?position(d.points[1]):null,c=d.points[2]?position(d.points[2]):null;
      if(!a||d.points.length>=2&&!b)continue;
      const preview=d.id==='preview',shape=svgNode('g',{[preview?'data-drawing-preview':'data-personal-id']:d.id,stroke:d.color,'stroke-width':d.width||2,'stroke-dasharray':preview||d.dash==='dashed'?'6 4':'',fill:'none',opacity:preview?.65:1});
      function line(x1,y1,x2,y2){
        shape.append(svgNode('line',{x1,y1,x2,y2,stroke:'transparent','stroke-width':12,'pointer-events':'stroke'}));
        shape.append(svgNode('line',{x1,y1,x2,y2,'pointer-events':'none'}));
      }
      const label=(value,xx,yy)=>{const t=svgNode('text',{x:xx,y:yy,fill:d.color,stroke:'none','font-size':12});t.textContent=value;shape.append(t);};
      if(d.kind==='horizontal'){line(left,a.y,maxX,a.y);label(d.points[0].price.toFixed(3),left+4,a.y-5);}
      else if(d.kind==='text')label(d.text||'标注',a.x,a.y);
      else if(d.kind==='rectangle')shape.append(svgNode('rect',{x:Math.min(a.x,b.x),y:Math.min(a.y,b.y),width:Math.max(2,Math.abs(b.x-a.x)),height:Math.max(2,Math.abs(b.y-a.y)),fill:d.color,'fill-opacity':.08}));
      else if(d.kind==='fib')for(const r of [0,.236,.382,.5,.618,.786,1]){const yy=a.y+(b.y-a.y)*r;line(Math.min(a.x,b.x),yy,Math.max(a.x,b.x),yy);label(r+' · '+(d.points[0].price+(d.points[1].price-d.points[0].price)*r).toFixed(3),Math.min(a.x,b.x)+4,yy-3);}
      else if(d.kind==='ray'&&a.x!==b.x){const end=b.x>a.x?maxX:left;line(a.x,a.y,end,a.y+(b.y-a.y)*(end-a.x)/(b.x-a.x));}
      else if(d.kind==='channel'){line(a.x,a.y,b.x,b.y);if(c){const delta=c.y-(a.y+(b.y-a.y)*(c.x-a.x)/(b.x-a.x||1));line(a.x,a.y+delta,b.x,b.y+delta);line(a.x,a.y+delta/2,b.x,b.y+delta/2);}}
      else if(b){line(a.x,a.y,b.x,b.y);if(d.kind==='measure')label(((d.points[1].price/d.points[0].price-1)*100).toFixed(2)+'% · '+Math.abs(atIndex(d.points[1])-atIndex(d.points[0]))+'根K',b.x,b.y-7);if(d.kind==='arrow'){const angle=Math.atan2(b.y-a.y,b.x-a.x);line(b.x,b.y,b.x-12*Math.cos(angle-.45),b.y-12*Math.sin(angle-.45));line(b.x,b.y,b.x-12*Math.cos(angle+.45),b.y-12*Math.sin(angle+.45));}}
      if(!preview&&d.id===selected)for(let i=0;i<d.points.length;i++){const p=position(d.points[i]);if(p)shape.append(svgNode('circle',{'data-handle':i,cx:p.x,cy:p.y,r:5,fill:'#101315',stroke:d.color,'stroke-width':2,'pointer-events':'all'}));}
      if(preview){shape.style.pointerEvents='none';}else{shape.style.cursor=tool==='select'?'move':'crosshair';}
      layer.append(shape);
    }
    if(draft.length){const p=position(draft[0]);if(p)layer.append(svgNode('circle',{'data-drawing-start':'',cx:p.x,cy:p.y,r:4,fill:color.value,'pointer-events':'none'}));}
    svg.style.cursor=tool==='select'?'default':'crosshair';svg.style.touchAction=tool==='select'?'pan-y':'none';
    function commit(points){edit(()=>{const id=crypto.randomUUID();current.drawings.push({id,kind:tool,points:clone(points),color:color.value,width:Number(width.value),dash:dash.value,text:text.value,visible:true});selected=id;reset();});}
    svg.onpointerdown=e=>{
      if(!mutable()||e.button>0)return;const p=pointer(e);if(p.x<left||p.x>maxX||p.y<top||p.y>priceBottom)return;e.preventDefault();
      if(tool==='select'){
        const id=e.target.closest('[data-personal-id]')?.dataset.personalId,d=current.drawings.find(d=>d.id===id);
        if(!d){selected='';reset();refresh();return;}select(d);draft=[];hover=null;gesture={mode:'edit',before:clone(current.drawings),original:clone(d),origin:p,handle:e.target.hasAttribute('data-handle')?Number(e.target.dataset.handle):null};svg.setPointerCapture?.(e.pointerId);refresh();return;
      }
      if(['horizontal','text'].includes(tool)){commit([p.anchor]);return;}
      if(draft.length){const next=[...draft,p.anchor];if(tool!=='channel'||next.length===3){commit(next);return;}draft=next;hover=p.anchor;refresh();return;}
      draft=[p.anchor];hover=p.anchor;gesture={mode:'draw',origin:p};svg.setPointerCapture?.(e.pointerId);refresh();
    };
    svg.onpointermove=e=>{
      if(!mutable())return;const p=pointer(e);
      if(gesture?.mode==='edit'){
        const d=current.drawings.find(d=>d.id===selected);if(!d)return;
        if(gesture.handle!==null)d.points[gesture.handle]=p.anchor;
        else{
          const shift=p.i-gesture.origin.i,dy=p.anchor.price-gesture.origin.anchor.price;
          const indices=gesture.original.points.map(atIndex);
          const bounded=Math.max(-Math.min(...indices),Math.min(bars.length-1-Math.max(...indices),shift));
          d.points=gesture.original.points.map((q,i)=>({ts:canonical(bars[indices[i]+bounded].ts),price:Math.max(.0001,q.price+dy)}));
        }
        paint();return;
      }
      if(draft.length){hover=p.anchor;paint();}
    };
    svg.onpointerup=e=>{
      if(!gesture)return;const p=pointer(e),g=gesture;gesture=null;
      if(g.mode==='edit'){if(JSON.stringify(g.before)!==JSON.stringify(current.drawings))changed(g.before);refresh();return;}
      if(Math.hypot(p.x-g.origin.x,p.y-g.origin.y)<4)return;
      if(tool==='channel'){draft=[draft[0],p.anchor];hover=p.anchor;refresh();}else commit([draft[0],p.anchor]);
    };
    svg.onpointercancel=()=>{if(gesture?.mode==='edit')current.drawings=gesture.before;reset();refresh();};
  }
  document.addEventListener('keydown',e=>{
    if(!context||!context.svg.isConnected||e.target.closest('input,textarea,select'))return;
    if(e.key==='Escape'&&(draft.length||gesture)){e.preventDefault();e.stopPropagation();if(gesture?.mode==='edit')current.drawings=gesture.before;reset();refresh();}
    if((e.key==='Delete'||e.key==='Backspace')&&selected&&mutable()){e.preventDefault();edit(()=>{current.drawings=current.drawings.filter(d=>d.id!==selected);selected='';});}
  },true);
  window.StargazerDrawings={busy:()=>Boolean(gesture||draft.length),mount(svg,options){
    if(options.inline){bar.remove();context=null;reset();return;}
    const key={workspace:options.workspace,code:options.code,period:options.period},id=JSON.stringify(key);
    if(current?.id!==id){reset();selected='';tool='select';}
    if(states.get(id)?.failed)states.delete(id);
    if(!states.has(id)){
      const state={id,key,revision:0,drawings:[],undo:[],redo:[],loading:true};states.set(id,state);
      fetch('/api/trial/annotations?'+new URLSearchParams(key)).then(async r=>{const d=await r.json();if(!r.ok||!d.ok)throw Error(d.error);Object.assign(state,{revision:d.revision,drawings:d.drawings,loading:false});if(current===state)refresh();}).catch(()=>{state.loading=false;state.failed=true;if(current===state)refresh();});
    }
    current=states.get(id);context={...options,svg};svg.parentNode.before(bar);refresh();
  }};
})();
