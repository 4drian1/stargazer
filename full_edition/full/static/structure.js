/* Shared charts and structure cards inside the original classic shell. */
(async () => {
  'use strict';
  const VERSION = 'STRUCTURE_UI_20261211_V35';
  const views=new Map();
  const viewStorage='stargazer.chartViews.v1';
  try{
    const stored=JSON.parse(localStorage.getItem(viewStorage)||'[]');
    if(Array.isArray(stored))for(const [key,value] of stored.slice(-200)){
      if(typeof key==='string'&&value&&['1d','5m'].includes(value.period)&&Array.isArray(value.toggles))views.set(key,value);
    }
  }catch(error){/* An unreadable view preference must not prevent charts from loading. */}
  let viewWrites=Promise.resolve();
  let viewKey='';
  function maSeries(bars) {
    const history=[],points=[];
    let total=0,series=0;
    for(const bar of bars){
      if(bar.complete===false)continue;
      if(bar.gap_before){history.length=0;total=0;series++;}
      history.push(bar.close);total+=bar.close;
      if(history.length>250)total-=history[history.length-251];
      if(history.length>=250)points.push({ts:bar.ts,value:total/250,series});
    }
    return points;
  }
  function priceRange(bars, averages) {
    const values=[...bars.flatMap(b=>[b.low,b.high]),...averages.map(p=>p.value)];
    return {high:Math.max(...values),low:Math.min(...values)};
  }
  function clippedMove(move,all,bars){
    if(!bars.length||move.end_at<bars[0].ts||move.start_at>bars.at(-1).ts)return null;
    const first=all.findIndex(b=>b.ts===move.start_at),last=all.findIndex(b=>b.ts===move.end_at),left=all.findIndex(b=>b.ts===bars[0].ts);
    if(first<0||last<=first)return null;
    const a=Math.max(first,left),b=Math.min(last,left+bars.length-1),at=i=>move.start_price+(move.end_price-move.start_price)*(i-first)/(last-first);
    return {a:a-left,b:b-left,low:at(a),high:at(b)};
  }
  function centerEvidence(structure) {
    const groups=new Map();
    for(const segment of structure.segments||[]){
      const key=JSON.stringify(segment.chain_key);
      groups.set(key,(groups.get(key)||0)+1);
    }
    const latest=(structure.pending||[]).find(p=>JSON.stringify(p.chain_key)===JSON.stringify(structure.current_chain));
    const reasons={WAIT_OPPOSING_END_ORDER:'反向端点顺序待确认',WAIT_ORIGINAL_FRACTAL:'原方向特征分型待确认',
      WAIT_REVERSE_FRACTAL:'反向特征分型待确认',CROSS_BOUNDARY_OWNERSHIP_UNRESOLVED:'跨边界线段归属待核验',
      WAIT_THREE_OVERLAPPING_PENS:'起始三笔重叠待确认',OLD_DIRECTION_RESUMED:'原方向延续'};
    const candidates=Object.values(latest?.candidates||{});
    const reason=candidates.length?reasons[candidates.at(-1)]||'线段转折证据待确认':
      reasons[latest?.state]||'线段转折证据待确认';
    const segments=(structure.segments||[]).length,maxChain=Math.max(0,...groups.values());
    return `程序尚未确认中枢：已确认线段${segments}条，同一结构链最多${maxChain}条。`+
      (maxChain<3?'尚未形成同一结构链内连续三条已确认线段；不能跨断链拼接中枢。':'连续线段仍须满足同级重叠与归属条件。')+
      `当前${reason}。这不等于认定该股不存在中枢。`;
  }
  const root = document.getElementById('root');
  if (!root) return;
  try{
    const saved=await request('/api/trial/chart-views');
    for(const [key,value] of saved.views)views.set(key,value);
  }catch(error){/* Local view preferences remain available during a backend restart. */}
  window.stargazerStructureBuild = VERSION;
  const names = {SSE:'沪指', SZSE:'深证成指', CYB:'创业板指', STAR50:'科创50'};
  const states = {STRUCTURE_PENDING:'结构待确认', RETURNED_TO_REFERENCE:'回到参考带',
    ACTIVE_CENTER_OSCILLATION:'当前正式枢内震荡', IN_HISTORICAL_REFERENCE:'历史参考带内',
    ATTEMPTING_REBOUND:'尝试反抽', BELOW_REFERENCE:'参考带下方', ABOVE_REFERENCE:'参考带上方'};
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const button = (text, action) => {
    const b = el('button', text, 'outline-btn'); b.type='button'; b.onclick=action; return b;
  };
  async function request(path, body) {
    const response = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)} : {cache:'no-store'});
    const data = await response.json();
    if (!response.ok || data.ok === false) throw Error(data.reason || data.error || '数据暂不可用');
    return data;
  }
  const price = v => typeof v === 'number' ? v.toFixed(4).replace(/0+$/, '').replace(/\.$/, '') : '待核实';
  const stamp = v => String(v || '待核实').replace(/^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})$/, '$1-$2-$3 $4:$5:$6');
  const band = z => z ? `${price(z.lower)}—${price(z.upper)} · ${z.independent_groups}组独立来源` : '无已确认强共振';
  const dialog = el('dialog', undefined, 'structure-dialog');
  dialog.id = 'structure-chart';
  dialog.dataset.build=VERSION;
  const head = el('div', undefined, 'structure-head');
  const title = el('strong');
  head.append(title, button('关闭', () => dialog.close()));
  const tools = el('div', undefined, 'structure-tools');
  const cutoffLabel = el('label', '观察截止 '), cutoff = el('input');
  cutoff.type='datetime-local'; cutoffLabel.append(cutoff);
  let selected = '', period='1d', snapshot=null, count=100, offset=0;
  let toggles = new Set(['golden', 'center']);
  function setOverlay(key){
    toggles.has(key)?toggles.delete(key):toggles.add(key);
    syncIndexLayers();render();
  }
  function syncIndexLayers(){
    const match=viewKey.match(/^(总览行情|总览:详细结构):(SSE|SZSE|CYB|STAR50)$/);
    if(!match)return;
    const other=(match[1]==='总览行情'?'总览:详细结构:':'总览行情:')+match[2];
    const previous=views.get(other)||{period:'1d',count:100,offset:0,cutoff:'',toggles:['golden','center']};
    const layers=new Set(previous.toggles);
    for(const layer of ['golden','center'])toggles.has(layer)?layers.add(layer):layers.delete(layer);
    const value={...previous,toggles:[...layers]};views.set(other,value);
    viewWrites=viewWrites.catch(()=>{}).then(()=>fetch('/api/trial/chart-views',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({key:other,value})}));
  }
  function saveView(){
    if(viewKey){
      const key=viewKey,value={period,count,offset,cutoff:cutoff.value,toggles:[...toggles]};
      if(JSON.stringify(views.get(key))===JSON.stringify(value))return;
      views.delete(key);views.set(key,value);
      if(views.size>200)views.delete(views.keys().next().value);
      try{localStorage.setItem(viewStorage,JSON.stringify([...views]));}catch(error){/* Retain this session's view if browser storage is unavailable. */}
      viewWrites=viewWrites.catch(()=>{}).then(()=>fetch('/api/trial/chart-views',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({key,value})}));
    }
  }
  const status = el('p', '', 'muted'); status.setAttribute('role','status');
  const chart = el('div', undefined, 'structure-plot');
  const quoteStrip=el('div',undefined,'structure-quote');
  const details = el('div', undefined, 'structure-evidence');
  const events = el('div', undefined, 'structure-evidence');
  const explanationPanel=el('section',undefined,'structure-evidence');
  explanationPanel.dataset.factExplanation='';explanationPanel.hidden=true;
  const explanations=new Map();
  function showExplanation(){
    const value=explanations.get(viewKey);
    explanationPanel.hidden=!value;
    explanationPanel.replaceChildren();
    if(value)explanationPanel.append(el('strong','规则事实解释'),el('p',value.note),el('pre',value.text));
  }
  const inlinePanel=el('section',undefined,'panel trial-unified-market');
  const inlineTitle=el('div','统一行情与结构图','section-title');
  const inlineTabs=el('div',undefined,'structure-tools trial-index-tabs');
  const inlineBar=el('div',undefined,'trial-index-toolbar');
  let indexCode='SSE';
  const indexSelect=el('select');indexSelect.setAttribute('aria-label','选择大盘指数');
  for(const [code,name] of Object.entries(names))indexSelect.add(new Option(name,code));
  indexSelect.onchange=()=>open(indexSelect.value);inlineTabs.append(indexSelect);
  const detailButton=button('详细结构 ↗',()=>open(indexCode,true));detailButton.classList.add('trial-detail-open');inlineTabs.append(detailButton);
  inlineBar.append(inlineTabs);inlinePanel.append(inlineTitle,inlineBar);
  dialog.addEventListener('close',()=>{if(!dialog.open&&inlinePanel.isConnected)open(indexCode);});
  const timebar = el('input'); timebar.type='range'; timebar.min='0'; timebar.value='0'; timebar.setAttribute('aria-label','滚动历史K线');
  timebar.oninput=() => { offset=Number(timebar.value); render(); };
  for (const [value,label] of [['1d','日K'], ['5m','5分钟K']]) {
    const b=button(label, () => {period=value; offset=0; render();}); b.dataset.period=value; tools.append(b);
  }
  for (const [key,label] of [['fractals','分型'], ['pens','笔'], ['segments','线段'], ['center','中枢'], ['golden','黄金位'], ['ma250','MA250']]) {
    const b=button(label, () => setOverlay(key));
    b.dataset.overlay=key; tools.append(b);
  }
  for(const [label,keys] of [['指标',['ma250']],['图层',['center','golden','fractals','pens','segments']]]){
    const menu=el('details',undefined,'inline-chart-menu'),summary=el('summary',label+'⌄'),body=el('div');
    menu.append(summary,body);
    for(const key of keys){const source=tools.querySelector(`[data-overlay="${key}"]`),b=button(source.textContent,()=>setOverlay(key));b.dataset.layerChoice=key;body.append(b);}
    inlineBar.append(menu);
  }
  tools.append(button('自动结构', () => {for(const key of ['fractals','pens','segments','center','golden'])toggles.add(key);syncIndexLayers();render();}));
  tools.append(button('放大', () => {count=Math.max(20, Math.round(count*.7));render();}),
    button('缩小', () => {count=Math.min(500, Math.round(count*1.4));render();}),
    cutoffLabel,
    button('按截止重算', () => {offset=0;load();}),button('返回实时',()=>{cutoff.value='';offset=0;load();}), button('规则事实解释', async () => {
      if(!snapshot){status.textContent='请等待图表数据加载完成后再解释';return;}
      const key=viewKey,code=selected,at=snapshot.cutoff;
      explanations.set(key,{note:'正在读取规则事实…',text:''});showExplanation();
      try {
        const data=await request('/api/structure/explain', {code, cutoff:at, paid_api:false});
        if(!data.explanation?.text)throw Error('解释正文为空，请重试');
        explanations.set(key,{note:`已生成本地规则解释 · ${code} · 截至 ${stamp(at)}`,text:data.explanation.text});
      }catch(error){explanations.set(key,{note:'规则解释读取失败，请重试',text:error.message});}
      if(viewKey===key)showExplanation();
    }));
  dialog.append(head,tools,status,quoteStrip,explanationPanel,chart,timebar,details,events); document.body.append(dialog);
  const css=el('style');
  css.textContent=`section[data-structure]>:not(.section-title):not(.structure-card-body):not(.workbench-sidebar-extra){display:none!important}.structure-dialog{background:#111315;color:#e7e8e9;border:1px solid #51402c;border-radius:10px;width:min(1160px,94vw);max-height:92vh;padding:16px;overflow:auto}.structure-dialog::backdrop{background:#000b}.structure-head,.structure-tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px;justify-content:space-between}.structure-tools{justify-content:flex-start;margin:12px 0}.structure-tools button[aria-pressed=true]{border-color:#ed9c42;color:#ed9c42}.structure-tools input{background:#1b1e22;color:inherit;border:1px solid #555;max-width:220px}.structure-plot{width:100%;min-height:300px;overflow:hidden}.structure-plot svg{width:100%;height:390px;display:block;touch-action:pan-y}.structure-evidence{font-size:13px;line-height:1.7;overflow-wrap:anywhere}.structure-evidence pre{white-space:pre-wrap}.structure-evidence summary{cursor:pointer;color:#efa951}.structure-dialog input[type=range]{width:100%}.structure-card-body{padding:12px;display:grid;gap:8px}.structure-card-body p{margin:0}.structure-card-body button{justify-self:start}.structure-stock-link{cursor:pointer;color:#f3b367;text-decoration:underline;text-underline-offset:3px}`;
  document.head.append(css);
  const svgNode = (tag, attrs, label) => {
    const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [key,value] of Object.entries(attrs || {}))node.setAttribute(key,String(value));
    if(label)node.appendChild(Object.assign(document.createElementNS(node.namespaceURI,'title'), {textContent:label}));
    return node;
  };
  function render() {
    saveView();showExplanation();
    if(!snapshot)return;
    const through=period==='1d'?snapshot.daily_through:snapshot.minute_through;
    const fresh=snapshot.source.minute_refresh;
    status.textContent=`${selected} · 请求截止 ${stamp(snapshot.cutoff)} · ${cutoff.value?'固定截止（暂停自动推进）':'实时模式，每15秒读取'} · 实际数据截至 ${stamp(through)} · 冻结日 ${snapshot.map.asof||'缺数'}${fresh?' · '+fresh.reason:''}${period==='5m'&&fresh?.expected_end&&(!through||through<fresh.expected_end)?' · 缺数：分钟数据未覆盖请求截止':''}`;
    const inputGaps=snapshot.quality?.daily_gaps||[];
    if(inputGaps.length)status.textContent+=' · 日线缺口：'+inputGaps.map(g=>`${g.first_missing}—${g.last_missing}（${g.missing_days}个交易日）`).join('、')+'，结构已分段，需补齐同源历史';
    if(snapshot.quality?.daily_missing)status.textContent+=' · 缺日线，无法计算日线结构与黄金地图';
    for(const b of tools.querySelectorAll('[data-period]'))b.setAttribute('aria-pressed',String(b.dataset.period===period));
    for(const b of inlineTabs.querySelectorAll('[data-index]'))b.setAttribute('aria-pressed',String(b.dataset.index===selected));
    for(const b of tools.querySelectorAll('[data-overlay]'))b.setAttribute('aria-pressed',String(toggles.has(b.dataset.overlay)));
    for(const b of inlineBar.querySelectorAll('[data-layer-choice]'))b.setAttribute('aria-pressed',String(toggles.has(b.dataset.layerChoice)));
    const all=period==='1d'?[...snapshot.daily_bars,...(!cutoff.value?snapshot.forming_daily || []:[])]:snapshot.minute_bars;
    offset=Math.min(offset,Math.max(0,all.length-count)); timebar.max=String(Math.max(0,all.length-count));timebar.value=String(offset);
    const bars=all.slice(Math.max(0,all.length-offset-count),all.length-offset);
    const visibleTimes=new Set(bars.map(b=>b.ts));
    const averages=toggles.has('ma250')?maSeries(period==='1d'?snapshot.chart_daily_ma_history||all:all).filter(p=>visibleTimes.has(p.ts)):[];
    chart.replaceChildren();details.replaceChildren();
    if(!bars.length){chart.textContent='所选周期缺数；不插值、不拼造K线。';return;}
    const width=1100, height=460, left=18, right=78, top=20, priceBottom=335, volumeTop=356, volumeBottom=425;
    const latest=bars.at(-1),volume=b=>b.volume??b.raw_volume;
    const compact=v=>typeof v==='number'?(Math.abs(v)>=1e8?(v/1e8).toFixed(2)+'亿':Math.abs(v)>=1e4?(v/1e4).toFixed(2)+'万':v.toFixed(0)):'缺数';
    quoteStrip.textContent=`${names[selected]||selected}  ${price(latest.close)}　开 ${price(latest.open)}　高 ${price(latest.high)}　低 ${price(latest.low)}　收 ${price(latest.close)}　成交量 ${compact(volume(latest))}　成交额 ${compact(latest.amount)}${latest.complete===false?' · 未收盘':''}`;
    const structure=period==='1d'?snapshot.daily_structure:snapshot.structure;
    const centers=structure.centers||[];
    const timeCenters=centers.filter(c=>c.start_at<=bars.at(-1).ts&&(c.display_end_at||c.end_at)>=bars[0].ts);
    const reference=period==='1d'?snapshot.map.center:null;
    const nearby=[snapshot.positions.support,snapshot.positions.pressure,...snapshot.positions.inside].filter(Boolean);
    const levels=[...(toggles.has('golden')?nearby.flatMap(z=>[z.lower,z.upper]):[]),...(toggles.has('center')?timeCenters.flatMap(c=>[c.zd,c.zg]):[])];
    const range=priceRange(bars,averages),high=Math.max(range.high,...levels),low=Math.min(range.low,...levels),span=(high-low)||high*.01;
    const ymax=high+span*.08, ymin=low-span*.08;
    const y=v=>top+(ymax-v)/(ymax-ymin)*(priceBottom-top);
    const dx=(width-left-right)/bars.length, x=i=>left+(i+.5)*dx;
    const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':`${selected} ${period} K线与结构`});
    const defs=svgNode('defs'), clip=svgNode('clipPath',{id:'structure-price-clip'});
    clip.append(svgNode('rect',{x:left,y:top,width:width-left-right,height:priceBottom-top}));defs.append(clip);svg.append(defs);
    for(let i=0;i<=5;i++){
      const value=ymin+(ymax-ymin)*i/5, yy=y(value);
      svg.append(svgNode('line',{x1:left,x2:width-right,y1:yy,y2:yy,stroke:'#30343a'}));
      const label=svgNode('text',{x:width-right+8,y:yy+4,fill:'#aaa','font-size':12});label.textContent=price(value);svg.append(label);
    }
    const layer=svgNode('g',{'clip-path':'url(#structure-price-clip)'});svg.append(layer);
    const horizontal = (lo,hi,color,label,dashed=false) => {
      if(hi<ymin||lo>ymax)return;
      const h=Math.max(1,y(lo)-y(hi));
      layer.append(svgNode('rect',{'data-auto-layer':'golden',x:left,y:y(hi),width:width-left-right,height:h,fill:color,'fill-opacity':.07,stroke:'none'},label));
      for(const value of [...new Set([lo,hi])])layer.append(svgNode('line',{x1:left,x2:width-right,y1:y(value),y2:y(value),stroke:color,'stroke-opacity':.7,'stroke-dasharray':dashed?'6 4':''},label));
    };
    if(toggles.has('golden')){
      const allBands=snapshot.positions.bands||[],bands=nearby,visible=bands.filter(z=>z.upper>=ymin&&z.lower<=ymax);
      for(const z of bands)horizontal(z.lower,z.upper,'#e4a042',`冻结强共振 ${price(z.lower)}—${price(z.upper)}；冻结日${snapshot.map.asof}；来源${JSON.stringify(z.sources || [])}`);
      const label=el('p',bands.length?`盘后冻结黄金参考共${allBands.length}档强共振；图上标注现价最近上下及带内共${bands.length}档，当前视窗显示${visible.length}档。区间：${bands.map(z=>`${price(z.lower)}—${price(z.upper)}`).join('、')}。原计划观察区不随此图改变。`:'本次冻结地图未检出合格强共振，弱位置不补位。');
      label.dataset.goldenStatus=bands.length?'CONFIRMED':'MISSING';details.append(label);
    }
    if(toggles.has('center')){
      const visible=timeCenters.filter(c=>c.zg>=ymin&&c.zd<=ymax);
      const at=t=>{let i=0;while(i<bars.length&&bars[i].ts<t)i++;return Math.min(bars.length-1,i);};
      for(const c of visible){const a=Math.max(left,x(at(c.start_at))-dx/2),b=Math.min(width-right,x(at(c.display_end_at||c.end_at))+dx/2);layer.append(svgNode('rect',{'data-auto-layer':'center',x:a,y:y(c.zg),width:Math.max(1,b-a),height:Math.max(1,y(c.zd)-y(c.zg)),fill:'#7799df','fill-opacity':.08,stroke:'#7799df'},`已确认中枢；形成${stamp(c.start_at)}—${stamp(c.end_at)}；首次确认${stamp(c.known_at)}`));}
      if(reference){for(const value of [reference.zd,reference.zg])layer.append(svgNode('line',{'data-auto-layer':'center',x1:left,x2:width-right,y1:y(value),y2:y(value),stroke:'#7799df','stroke-opacity':.5,'stroke-dasharray':'5 5'},'冻结5分钟中枢价位参照，不是日线中枢'));}
      const evidence=el('p',centers.length?`已确认中枢${centers.length}个，当前视窗显示${visible.length}个；最近${price(centers.at(-1).zd)}—${price(centers.at(-1).zg)}。${reference?'虚线为冻结5分钟中枢价位参照。':''}`:centerEvidence(structure)+(reference?' 虚线为冻结5分钟中枢价位参照，并非日线中枢。':''));
      evidence.dataset.centerStatus=centers.length?'CONFIRMED':'PENDING';details.append(evidence);
    }
    bars.forEach((b,i)=>{
      const color=b.close>=b.open?'#e6786e':'#5fb49a';
      layer.append(svgNode('line',{x1:x(i),x2:x(i),y1:y(b.high),y2:y(b.low),stroke:color},`${stamp(b.ts)} O${price(b.open)} H${price(b.high)} L${price(b.low)} C${price(b.close)}`));
      layer.append(svgNode('rect',{'data-candle':b.ts,'data-complete':b.complete!==false,x:x(i)-Math.min(9,dx*.65)/2,y:y(Math.max(b.open,b.close)),width:Math.min(9,dx*.65),height:Math.max(1,Math.abs(y(b.open)-y(b.close))),fill:color}));
      if(i===0||i===bars.length-1||i===Math.floor(bars.length/2)){
        const text=svgNode('text',{x:x(i),y:height-13,fill:'#aaa','font-size':12,'text-anchor':i===0?'start':i===bars.length-1?'end':'middle'});text.textContent=stamp(b.ts);svg.append(text);
      }
    });
    const volumes=bars.map(volume).filter(v=>typeof v==='number'&&Number.isFinite(v)&&v>=0),maxVolume=Math.max(1,...volumes);
    svg.append(svgNode('line',{x1:left,x2:width-right,y1:volumeTop-8,y2:volumeTop-8,stroke:'#30343a'}));
    const missingVolumes=bars.length-volumes.length;
    const volumeLabel=svgNode('text',{x:left,y:volumeTop+8,fill:'#a29a91','font-size':12});volumeLabel.textContent=volumes.length?`成交量 · 来源原始单位${missingVolumes?' · '+missingVolumes+'根缺数':''}`:'成交量缺数 · 当前分钟源未提供，需更新通达信分钟数据';svg.append(volumeLabel);
    bars.forEach((b,i)=>{const value=volume(b);if(typeof value!=='number'||!Number.isFinite(value)||value<0)return;const h=value/maxVolume*(volumeBottom-volumeTop-14);svg.append(svgNode('rect',{'data-volume':b.ts,x:x(i)-Math.min(9,dx*.65)/2,y:volumeBottom-h,width:Math.min(9,dx*.65),height:h,fill:b.close>=b.open?'#e6786e':'#5fb49a','fill-opacity':.7},`${stamp(b.ts)} 成交量${compact(value)} · 成交额${compact(b.amount)}`));});
    const index=new Map(bars.map((b,i)=>[b.ts,i]));
    if(toggles.has('fractals'))for(const m of structure.fractals || []){
      if(!index.has(m.extreme_at))continue;
      const bottom=m.side==='BOTTOM', yy=y(m.price)+(bottom?11:-11), xx=x(index.get(m.extreme_at));
      layer.append(svgNode('path',{d:`M${xx-5},${yy+(bottom?4:-4)} L${xx},${yy+(bottom?-4:4)} L${xx+5},${yy+(bottom?4:-4)} Z`,fill:'#edac55'},`${bottom?'底':'顶'}分型；端点${stamp(m.extreme_at)}；首次可见${stamp(m.known_at)}；后续封定${stamp(m.sealed_at)}`));
    }
    for(const key of ['pens','segments'])if(toggles.has(key))for(const p of [...(structure[key] || []),...(key==='pens'?structure.pending_pens || []:structure.pending_segments || [])]){
      const clipped=clippedMove(p,all,bars);if(!clipped)continue;
      layer.append(svgNode('line',{'data-structure-move':key,x1:x(clipped.a),x2:x(clipped.b),y1:y(clipped.low),y2:y(clipped.high),stroke:key==='pens'?'#efac62':'#d19bed','stroke-width':key==='pens'?1.6:2.5,'stroke-dasharray':p.confirmed?'':'6 4'},`${key==='pens'?'笔':'线段'}；${p.confirmed?'确认':'当前证据截至'}${stamp(p.known_at)}；${p.confirmed?'已确认':'待确认参考，不参与中枢计算'}`));
    }
    if(toggles.has('segments')){const last=structure.segments?.at(-1),pending=structure.pending?.find(p=>JSON.stringify(p.chain_key)===JSON.stringify(structure.current_chain));details.append(el('p',`线段已确认${structure.segments?.length||0}条${last?'；最近终点'+stamp(last.end_at):''}。${pending?'当前尾部待确认：'+pending.state:'当前尚无完整线段证据'}。`));}
    if(toggles.has('ma250')){
      const series=new Map();for(const p of averages){if(!series.has(p.series))series.set(p.series,[]);series.get(p.series).push(`${x(index.get(p.ts))},${y(p.value)}`);}
      for(const points of series.values())layer.append(svgNode('polyline',{points:points.join(' '),'data-ma250':period,fill:'none',stroke:'#e5c496','stroke-width':1.8},`MA250，250根完整${period==='1d'?'日K':'5分钟K'}`));
      details.append(el('p',averages.length?`当前周期MA250（${period==='1d'?'日K':'5分钟K'}）：${price(averages.at(-1).value)}；已绘制${averages.length}点。`:'当前周期不足250根完整K线，MA250暂缺。'));
      if(averages.length<bars.filter(b=>b.complete!==false).length){
        const history=period==='1d'?snapshot.chart_daily_ma_history||all:all;
        details.append(el('p',`可用${period==='1d'?'日线':'5分钟'}历史${history.filter(b=>b.complete!==false).length}根；前249根用于MA250预热。当前窗口部分位置缺少此前历史，需补充同源历史数据才能延长均线。`,'muted'));
      }
    }
    const crosshair=svgNode('g',{'data-crosshair':'','pointer-events':'none',display:'none'});
    const vertical=svgNode('line',{stroke:'#ae9a81','stroke-dasharray':'4 4',y1:top,y2:volumeBottom});
    const horizontalCursor=svgNode('line',{stroke:'#ae9a81','stroke-dasharray':'4 4',x1:left,x2:width-right});
    const timeBox=svgNode('rect',{y:height-27,width:170,height:23,rx:2,fill:'#24201b',stroke:'#b87d43'});
    const timeText=svgNode('text',{'data-crosshair-time':'',y:height-11,fill:'#f4dfc6','font-size':12,'text-anchor':'middle'});
    const priceBox=svgNode('rect',{x:width-right,width:right,height:23,rx:2,fill:'#24201b',stroke:'#b87d43'});
    const priceText=svgNode('text',{'data-crosshair-price':'',x:width-right+5,fill:'#f4dfc6','font-size':11});
    crosshair.append(vertical,horizontalCursor,timeBox,timeText,priceBox,priceText);svg.append(crosshair);
    const latestQuote=quoteStrip.textContent;
    svg.addEventListener('pointermove',event=>{
      if(event.pointerType==='touch')return;
      const point=svg.createSVGPoint();point.x=event.clientX;point.y=event.clientY;
      const matrix=svg.getScreenCTM();if(!matrix)return;
      const at=point.matrixTransform(matrix.inverse());
      if(at.x<left||at.x>width-right||at.y<top||at.y>volumeBottom){
        crosshair.setAttribute('display','none');quoteStrip.textContent=latestQuote;return;
      }
      const i=Math.max(0,Math.min(bars.length-1,Math.floor((at.x-left)/dx))),bar=bars[i],xx=x(i);
      vertical.setAttribute('x1',xx);vertical.setAttribute('x2',xx);
      const boxX=Math.max(left,Math.min(width-right-170,xx-85));
      timeBox.setAttribute('x',boxX);timeText.setAttribute('x',boxX+85);timeText.textContent=stamp(bar.ts);
      const inPrice=at.y<=priceBottom;
      for(const node of [horizontalCursor,priceBox,priceText])node.setAttribute('visibility',inPrice?'visible':'hidden');
      horizontalCursor.setAttribute('y1',at.y);horizontalCursor.setAttribute('y2',at.y);
      const labelY=Math.max(top,Math.min(priceBottom-23,at.y-11.5));
      priceBox.setAttribute('y',labelY);priceText.setAttribute('y',labelY+16);
      priceText.textContent=price(ymax-(at.y-top)/(priceBottom-top)*(ymax-ymin));
      quoteStrip.textContent=`${names[selected]||selected}  ${stamp(bar.ts)}　开 ${price(bar.open)}　高 ${price(bar.high)}　低 ${price(bar.low)}　收 ${price(bar.close)}　成交量 ${compact(volume(bar))}　成交额 ${compact(bar.amount)}`;
      crosshair.setAttribute('display','block');svg.append(crosshair);
    });
    svg.addEventListener('pointerleave',()=>{crosshair.setAttribute('display','none');quoteStrip.textContent=latestQuote;});
    chart.append(svg);
    window.StargazerDrawings?.mount(svg,{workspace:viewKey,code:selected,period,inline:dialog.classList.contains('structure-inline'),bars,x,y,unY:yy=>ymax-(yy-top)/(priceBottom-top)*(ymax-ymin),left,right,top,priceBottom,width});
    indexSelect.value=indexCode;
    details.append(el('p',`1分钟：${snapshot.periods['1'].status==='MISSING'?'缺数（不由5分钟伪造）':'已接入'}；5分钟：${snapshot.periods['5'].status}；15分钟：${stamp(snapshot.periods['15'].last_at)}，仅辅助。`));
    details.append(el('p',`日线MA250参照：${snapshot.ma250.value?price(snapshot.ma250.value):'不足250根完整日K'}；接近容差未定，只展示距离。`));
    const quality=snapshot.quality||{};for(const gap of quality.daily_gaps||[])details.append(el('p',`日线缺口 ${gap.first_missing}—${gap.last_missing}，缺${gap.missing_days}个交易日。已断开结构计算，请补齐同源历史后重算。`,'structure-quality-warning'));
    for(const z of snapshot.ma250.golden_distances || [])details.append(el('p',`MA250距黄金带 ${price(z.lower)}—${price(z.upper)}：${(z.distance_to_lower*100).toFixed(2)}% 至 ${(z.distance_to_upper*100).toFixed(2)}%；均线不增加黄金独立来源。`));
    const evidence=el('details'), summary=el('summary','查看确认时刻、冻结地图及待定结构');
    evidence.append(summary,el('pre',JSON.stringify({execution_map:snapshot.map,chart_map:snapshot.chart_map,chart_strong_bands:snapshot.positions.bands,structure_pending:structure.pending,fractals:structure.fractals.slice(-12)},null,2)));details.append(evidence);
  }
  let requestEpoch=0;
  async function load(){
    saveView();
    const epoch=++requestEpoch;
    if(cutoff.validity.badInput || (cutoff.value && !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(cutoff.value))){status.textContent='请选择完整的观察日期和时间（北京时间）';return;}
    status.textContent='正在按截止读取同源事实…';
    const code=selected, selectedCutoff=cutoff.value.replace(/[-:T]/g,'');
    const suffix=selectedCutoff?`&cutoff=${selectedCutoff.padEnd(14,'0')}`:'';
    try{
      const data=await request(`/api/structure/snapshot?code=${encodeURIComponent(code)}${suffix}&refresh=1`);
      if(selected!==code || epoch!==requestEpoch)return;snapshot=data.snapshot;render();
      events.replaceChildren();
      if(!names[code]){
        const ledger=await request('/api/structure/events?code='+code);
        for(const e of Object.values(ledger.book.events || {}).slice(-12))events.append(el('p',`${stamp(e.at)} · ${e.kind} · ${e.note} · ${e.delivery}`));
      }
    }catch(error){if(epoch!==requestEpoch)return;status.textContent=error.message;chart.replaceChildren();}
  }
  function open(code,forceModal=false,scope='',options={}){
    saveView();
    const inline=Boolean(names[code]&&inlinePanel.isConnected&&!forceModal);
    const page=scope||root.querySelector('main .page-heading h1')?.textContent.trim()||'图表';
    viewKey=`${inline?'总览行情':page+':详细结构'}:${code}`;
    const saved=views.get(viewKey);
    toggles=new Set(saved?.toggles||['golden','center']);
    if(names[code]&&(inline||page==='总览')){
      const shared=views.get('总览:详细结构:'+code)||views.get('总览行情:'+code);
      if(shared)for(const layer of ['golden','center']){
        if(shared.toggles.includes(layer))toggles.add(layer);else toggles.delete(layer);
      }
    }
    period=saved?.period||'1d';count=saved?.count||100;offset=saved?.offset||0;cutoff.value=saved?.cutoff||'';
    if(options.period)period=options.period;
    if(options.layers)toggles=new Set(options.layers);
    if(options.count){count=options.count;offset=0;}
    if(options.cutoff){const t=String(options.cutoff);cutoff.value=`${t.slice(0,4)}-${t.slice(4,6)}-${t.slice(6,8)}T${t.slice(8,10)}:${t.slice(10,12)}:${t.slice(12,14)}`;}
    showExplanation();
    if(inline){
      indexCode=code;
      if(cardCode!==code){cardCode=code;if(card?.isConnected)refreshCard();}
      if(dialog.open&&!dialog.classList.contains('structure-inline'))dialog.close();
      dialog.classList.add('structure-inline');
      if(dialog.parentNode!==inlinePanel)inlinePanel.append(dialog);
      inlineBar.append(tools);
      for(const b of inlineBar.querySelectorAll('button')){b.classList.remove('outline-btn');b.classList.add('mini-outline');}
      dialog.setAttribute('open','');
    }else{
      dialog.insertBefore(tools,status);
      for(const b of tools.querySelectorAll('button')){b.classList.remove('mini-outline');b.classList.add('outline-btn');}
      if(dialog.classList.contains('structure-inline')){
        dialog.close();dialog.classList.remove('structure-inline');document.body.append(dialog);
      }
      if(!dialog.open)dialog.showModal();
    }
    selected=code;snapshot=null;chart.replaceChildren();details.replaceChildren();events.replaceChildren();title.textContent=(names[code]||code)+' · 统一行情与结构图';load();
  }
  let refreshing=false;
  setInterval(async()=>{
    if(refreshing || document.hidden)return;
    refreshing=true;
    try{
      if(dialog.open && !cutoff.value && !window.StargazerDrawings?.busy())await load();
      if(card?.isConnected)await refreshCard();
    }finally{refreshing=false;}
  },15000);
  window.openStargazerChart=open;
  let card=null, cardCode='SSE';
  async function refreshCard(){
    if(!card?.isConnected)return;
    const body=card.querySelector('.structure-card-body');body.textContent='正在读取冻结结构…';
    const code=cardCode;
    try{
      const data=await request('/api/structure/snapshot?code='+code+'&refresh=1'), s=data.snapshot;
      if(!body.isConnected||cardCode!==code)return;
      card.dataset.index=code;
      body.replaceChildren();
      const tabs=el('div',undefined,'structure-tools');for(const [code,name] of Object.entries(names)){const b=button(name,()=>{cardCode=code;refreshCard();});b.setAttribute('aria-pressed',String(code===cardCode));tabs.append(b);}body.append(tabs);
      body.append(el('p',s.positions.inside.length?`当前位于强共振带：${s.positions.inside.map(z=>`${z.lower.toFixed(2)}～${z.upper.toFixed(2)}`).join('、')}`:'当前位置：强共振带外'));
      body.append(el('p',`上方：${s.positions.pressure?band(s.positions.pressure):'未检出更高的强共振压力，不代表没有阻力'}`),el('p',`下方强共振支撑：${band(s.positions.support)}`));
      const c=s.map.center;
      body.append(el('p',c?`${s.reference.historical_reference?'历史位置参照':'活动中枢'} ${price(c.zd)}—${price(c.zg)}；确认 ${stamp(c.known_at)}`:'中枢证据不足，待确认'));
      body.append(el('p',`${states[s.reference.status]||'结构待确认'}；距离${typeof s.reference.distance==='number'?(s.reference.distance*100).toFixed(2)+'%':'待核实'}；冻结${s.map.asof||'缺数'}；数据截至${stamp(s.data_through)}`));
    }catch(error){body.textContent=error.message;body.append(button('重试',refreshCard));}
  }
  let scheduled=false;
  function mount(){
    scheduled=false;
    const onOverview=root.querySelector('main .page-heading h1')?.textContent.trim()==='总览';
    if(!onOverview&&inlinePanel.isConnected){
      if(dialog.classList.contains('structure-inline')){
        dialog.insertBefore(tools,status);
        for(const b of tools.querySelectorAll('button')){b.classList.remove('mini-outline');b.classList.add('outline-btn');}
        dialog.removeAttribute('open');dialog.classList.remove('structure-inline');document.body.append(dialog);
      }
      inlinePanel.remove();
    }
    for(const panel of root.querySelectorAll('section.panel')){
      const heading=panel.querySelector('.section-title > span');
      if(onOverview&&heading?.textContent.trim()==='指数 K 线'){
        panel.dataset.originalMarket='true';
        if(!inlinePanel.isConnected){panel.before(inlinePanel);open(indexCode);}
      }
      if(['风险分析','风险模型分析'].includes(heading?.textContent.trim())){
        heading.textContent='大盘结构与关键位置';
        panel.append(el('div','', 'structure-card-body'));panel.dataset.structure=VERSION;card=panel;refreshCard();
      }
    }
    for(const target of root.querySelectorAll('td:first-child b,.stock-identity b,.plan-stock-code,.stock-code')){
      const code=target.textContent.trim();
      if(!/^\d{6}$/.test(code)||target.dataset.structureChart)return;
      target.dataset.structureChart=code;target.classList.add('structure-stock-link');target.setAttribute('role','button');target.tabIndex=0;
      target.onclick=e=>{e.stopPropagation();open(code);};target.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open(code);}};
    }
  }
  new MutationObserver(()=>{if(!scheduled){scheduled=true;queueMicrotask(mount);}}).observe(root,{childList:true,subtree:true});
  chart.addEventListener('wheel',e=>{e.preventDefault();count=Math.max(20,Math.min(500,Math.round(count*(e.deltaY>0?1.15:.85))));render();},{passive:false});
  mount();
})();
