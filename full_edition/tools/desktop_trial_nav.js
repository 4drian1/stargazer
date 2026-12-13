(() => {
  const root = document.getElementById('root');
  const pages = [['strategy', '策略规则']];
  let current = '';
  let main;
  const workspaceHost=document.createElement('div');
  workspaceHost.id='trial-workspaces';
  let frame = document.createElement('iframe');
  workspaceHost.append(frame);
  const workspaceFrames={strategy:frame};
  frame.id = 'trial-module-frame';
  frame.title = '规则与复盘工作区';
  frame.style.cssText = 'display:none;border:0;width:100%;height:calc(100vh - 98px);';
  const reviewModes = document.createElement('div');
  reviewModes.id = 'trial-review-modes';
  reviewModes.hidden = true;
  reviewModes.innerHTML = '<button type="button" class="outline-btn" data-review-mode="">交易复盘</button><button type="button" class="outline-btn" data-review-mode="review">回放与因子研究</button>';
  reviewModes.addEventListener('click', event => {
    const button = event.target.closest('[data-review-mode]');
    if (button) show(button.dataset.reviewMode, root.querySelector('.main-nav'));
  });
  const overview = document.createElement('dialog');
  overview.id = 'trial-overview';
  overview.innerHTML = `
    <div class="trial-dialog-head"><strong>模型与设置</strong><button type="button" class="outline-btn" data-close-overview>关闭</button></div>
    <div class="trial-stats">
      ${['数据更新至', '选股日 P / 观察日 D', '最近运行', '选股模型', '数据来源'].map((name, i) => `
        <div class="panel trial-stat"><div class="muted">${name}</div><b data-value="${i}">读取中…</b><small data-note="${i}"></small></div>`).join('')}
    </div>
    <div class="trial-overview-tools">
      <section class="panel">
        <div class="section-title">模型开关</div>
        <div class="trial-controls">
          <button type="button" role="switch" aria-checked="false" aria-label="Tarot 选股评分" class="trial-switch" id="trial-selection" disabled><span></span></button>
          <span>Tarot 选股评分</span><span id="trial-model-state" class="muted">读取中…</span>
          <span class="muted">规则筛选后按模型排序</span>
        </div>
      </section>
      <section class="panel">
        <div class="section-title">数据源与推送</div>
        <div class="trial-controls">
          <button class="outline-btn" data-settings="data">配置数据来源</button>
          <button class="outline-btn" data-settings="push">推送配置</button>
          <button class="outline-btn" id="trial-daily-config">每日塔罗</button>
          <span id="trial-push-channel" class="muted"></span>
        </div>
      </section>
    </div>
    <div class="muted" role="status" id="trial-overview-status"></div>`;
  overview.querySelector('[data-close-overview]').onclick=()=>overview.close();
  document.body.append(overview);
  const overviewButton=document.createElement('button');
  overviewButton.id='trial-overview-open';overviewButton.type='button';overviewButton.className='outline-btn';
  overviewButton.textContent='模型与设置';
  overviewButton.onclick=()=>{overview.showModal();loadOverview();};


  const candidates = document.createElement('dialog');
  candidates.id = 'trial-candidates';
  candidates.innerHTML = '<div class="trial-dialog-head"><strong>更多候选</strong><button type="button" class="outline-btn">关闭</button></div><div class="trial-candidate-body"></div>';
  candidates.querySelector('button').onclick = () => candidates.close();
  document.body.append(candidates);
  const more = document.createElement('button');
  more.type = 'button';
  more.className = 'outline-btn';
  more.id = 'trial-more-candidates';
  more.textContent = '更多候选';
  more.onclick = async () => {
    const body = candidates.querySelector('.trial-candidate-body');
    body.textContent = '正在读取…';
    candidates.showModal();
    try {
      const {result, watched_codes} = await trialRequest('/api/trial/candidates');
      body.replaceChildren();
      if (!result) {
        body.textContent = '请先运行盘后选股。';
        return;
      }
      const info = document.createElement('p');
      info.textContent = result.rule_title + ' · ' + result.rule_ref + ' · 数据日 ' + dateText(result.p_day) +
        ' · 观察日 ' + dateText(result.day) + ' · 计划 ' + result.in_plan.length + ' 只 · 剩余 ' + result.remaining.length + ' 只';
      body.append(info);
      const watched = new Set(watched_codes);
      const controls = new Map();
      for (const board of result.boards) {
        const rows = result.remaining.filter(row => row.boards.includes(board));
        const group = document.createElement('details');
        const heading = document.createElement('summary');
        const source = result.constituents[board];
        const pending = source && source.member_count == null;
        heading.textContent = board + ' · ' + rows.length + ' 只' + (pending ? ' · 板块成分待核验' : '');
        group.append(heading);
        for (const row of rows) {
          const line = document.createElement('div');
          line.className = 'trial-candidate-row';
          const name = document.createElement('span');
          const zone = row.zones.map(z => z.lower.toFixed(4)+'–'+z.upper.toFixed(4)).join('、');
          name.textContent = row.code + ' ' + row.name + ' · ' + (zone || '推荐黄金位待核验') +
            (result.model_enabled ? ' · ' + (row.tarot_score == null ? row.tarot_reason : 'Tarot ' + row.tarot_score.toPrecision(5)) : '');
          const add = document.createElement('button');
          add.type = 'button';
          add.className = 'outline-btn';
          add.disabled = watched.has(row.code);
          add.textContent = add.disabled ? '已加入观察名单' : '加入观察名单';
          if (!controls.has(row.code)) controls.set(row.code, []);
          controls.get(row.code).push(add);
          add.onclick = async () => {
            add.disabled = true;
            add.textContent = '加入中…';
            try {
              await trialRequest('/api/trial/candidates/watch', {id:result.id, code:row.code});
              watched.add(row.code);
              for (const sibling of controls.get(row.code)) {
                sibling.disabled = true;
                sibling.textContent = '已加入观察名单';
              }
              window.dispatchEvent(new Event('trial-watch-changed'));
            } catch (error) {
              add.textContent = error.message;
              add.disabled = false;
            }
          };
          line.append(name,add);
          group.append(line);
        }
        body.append(group);
      }
    } catch (error) {
      body.textContent = error.message;
    }
  };

  const boards = document.createElement('dialog');
  boards.id = 'trial-watch-boards';
  boards.setAttribute('aria-labelledby', 'trial-watch-boards-title');
  boards.innerHTML = `<div class="trial-dialog-head"><strong id="trial-watch-boards-title">添加/删除板块</strong>
    <button type="button" class="outline-btn" data-close>关闭</button></div>
    <form class="trial-board-form"><label for="trial-board-name">板块名称或指数代码</label>
      <div><input id="trial-board-name" placeholder="例如 低空经济" required><button class="primary-btn">添加板块</button></div>
      <div role="status"></div></form>
    <div class="trial-board-list"></div><p class="trial-monitor-status"></p>`;
  boards.querySelector('[data-close]').onclick = () => boards.close();
  document.body.append(boards);
  const boardButton = document.createElement('button');
  boardButton.type = 'button';
  boardButton.id = 'trial-board-manage';
  boardButton.className = 'outline-btn';
  boardButton.textContent = '添加/删除板块';
  boardButton.onclick = () => {
    boardStatus.textContent = '';
    boards.showModal();
    loadBoards();
  };
  const boardForm = boards.querySelector('form');
  const boardList = boards.querySelector('.trial-board-list');
  const boardStatus = boards.querySelector('[role=status]');
  async function loadBoards() {
    try {
      const data = await trialRequest('/api/trial/boards');
      boardList.replaceChildren();
      for (const board of data.boards) {
        const item = document.createElement('div');
        const label = document.createElement('span');
        label.textContent = board;
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'mini-outline';
        remove.textContent = '删除';
        remove.setAttribute('aria-label','删除 '+board);
        remove.onclick = () => updateBoards({action:'remove', board});
        item.append(label, remove);
        boardList.append(item);
      }
      const m = data.monitor;
      const labels = {OUT_OF_SESSION:'休市', WAIT_MONITOR:'等待首轮监控', LIVE_RULES:'监控中', NO_RULE_TARGETS:'暂无规则观察对象'};
      const checks = {OUTSIDE_ZONE:'区外', CONDITIONS_NOT_MET:'条件未满足', CONDITIONS_UNVERIFIED:'条件待核验', NO_VALID_QUOTE:'报价待核验', MATCHED:'匹配',FACTS_UNAVAILABLE:'行情或结构读取异常'};
      const deliveries = {PENDING:'待推送',SENDING:'发送中',SENT:'已送达',FAILED:'发送失败',UNKNOWN:'送达待确认',LOCAL_ONLY:'仅本地',CANCELLED_BINDING_CHANGED:'监控条件已变更'};
      const counts = (values,names) => Object.entries(values).map(([key,value])=>(names[key]||key)+' '+value).join(' · ');
      boards.querySelector('.trial-monitor-status').textContent =
        [labels[m.status] || m.status, '规则监控 '+m.target_count+' 只', '钉钉'+(m.dingtalk_ready?'已配置':'待配置'),
         counts(m.checks,checks),counts(m.deliveries,deliveries),m.error].filter(Boolean).join(' · ');
    } catch (error) {
      boardStatus.textContent = error.message;
    }
  }
  async function updateBoards(payload) {
    const button = boardForm.querySelector('button');
    if (button.disabled) return;
    button.disabled = true;
    boardStatus.textContent = '';
    try {
      await trialRequest('/api/trial/boards',payload);
      if (payload.action === 'add') boardForm.querySelector('input').value = '';
      await loadBoards();
    } catch (error) {
      boardStatus.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }
  boardForm.onsubmit = event => {
    event.preventDefault();
    updateBoards({action:'add', board:boardForm.querySelector('input').value.trim()});
  };
  setInterval(() => { if (boards.open && !boardForm.querySelector('button').disabled) loadBoards(); }, 20000);

  const replayFrame = document.createElement('iframe');
  replayFrame.id = 'trial-replay';
  replayFrame.title = '历史回放与回执';
  replayFrame.style.cssText = 'display:block;border:0;width:100%;height:220px';
  workspaceHost.append(replayFrame);
  window.addEventListener('message', event => {
    if (event.source !== replayFrame.contentWindow || event.origin !== trialRulesUrl) return;
    const height = event.data?.trialReplayHeight;
    if (Number.isFinite(height)) replayFrame.style.height = Math.min(1500,Math.max(160,height))+'px';
  });

  async function trialRequest(path, body) {
    const response = await fetch(path, body === undefined ? {cache:'no-store'} :
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok || !data.ok) throw Error(data.error || '请求失败');
    return data;
  }
  window.trialSaveDraft = async (id,edits) => {
    try { return await trialRequest('/api/trial/plan/edit',{id,edits}); }
    catch (error) { return {error:error.message}; }
  };

  overview.querySelector('#trial-daily-config').onclick=async()=>{
    const d=document.createElement('dialog');
    d.className='structure-dialog';
    d.innerHTML='<h3>每日塔罗 · 克莱恩</h3><p>与选股模型开关独立。工作日按北京时间发送；AI不可用时使用本地文案。</p><label><input type="checkbox" data-enabled> 启用每日塔罗</label> <label>时间 <input type="time" data-time></label> <label><input type="checkbox" data-ai> DeepSeek润色</label><p data-status></p><button class="primary-btn" data-save>保存</button> <button class="outline-btn" data-close>关闭</button>';
    document.body.append(d);d.showModal();
    d.querySelector('[data-close]').onclick=()=>d.close();d.onclose=()=>d.remove();
    const status=d.querySelector('[data-status]');
    try{
      const r=await trialRequest('/api/trial/daily-tarot');
      d.querySelector('[data-enabled]').checked=r.settings.enabled!==false;
      d.querySelector('[data-time]').value=r.settings.time||'09:00';
      d.querySelector('[data-ai]').checked=r.settings.use_llm!==false;
      status.textContent=`DeepSeek：${r.deepseek_configured?'已配置':'未配置，使用本地文案'}；定时负责人：${r.owner}；渠道沿用推送配置。`;
      d.querySelector('[data-save]').onclick=async()=>{
        try{await trialRequest('/api/trial/daily-tarot',{enabled:d.querySelector('[data-enabled]').checked,time:d.querySelector('[data-time]').value,use_llm:d.querySelector('[data-ai]').checked});status.textContent='已保存，重启和升级保留。';}
        catch(e){status.textContent=e.message;}
      };
    }catch(e){status.textContent=e.message;d.querySelector('[data-save]').disabled=true;}
  };

  const dialog = document.createElement('dialog');
  dialog.id = 'trial-settings';
  dialog.setAttribute('aria-labelledby', 'trial-settings-title');
  dialog.innerHTML = '<div class="trial-dialog-head"><strong id="trial-settings-title"></strong><button class="outline-btn">关闭</button></div><iframe title="功能配置"></iframe>';
  dialog.querySelector('button').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    dialog.querySelector('iframe').src = 'about:blank';
    if (overview.isConnected) loadOverview();
  });
  document.body.append(dialog);

  function dateText(value) {
    return String(value || '未同步').replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
  }

  let overviewEpoch=0,modelSaving=false;
  async function loadOverview() {
    const epoch=++overviewEpoch;
    const status = overview.querySelector('#trial-overview-status');
    try {
      const response = await fetch('/api/trial/overview', {cache:'no-store'});
      const data = await response.json();
      if (!response.ok) throw Error(data.error || '完整版模块暂不可用');
      if(epoch!==overviewEpoch)return;
      const {state, last, push} = data;
      const modelEnabled = state.model_switch.selection;
      const values = [dateText(state.data_through), dateText(state.p_day).slice(5)+' → '+dateText(state.monitor_day).slice(5),
                      last.run_id || '尚未运行', modelEnabled ? '已开启' : '已关闭',
                      state.source.source === 'stockdb' ? 'StockDB' : '本地通达信'];
      const lastNote = last.manual_only ? `人工选择 ${last.selected_n} 只，需核对确认` : last.run_id ? `规则候选 ${last.frozen_n ?? '—'} · 入选 ${last.selected_n ?? '—'}` : '';
      const notes = ['规则快照', '数据日 → 观察日', lastNote, 'Tarot 选股评分', ''];
      values.forEach((value, i) => {
        overview.querySelector(`[data-value="${i}"]`).textContent = value;
        overview.querySelector(`[data-note="${i}"]`).textContent = notes[i];
      });
      const selection = overview.querySelector('#trial-selection');
      if(!modelSaving){
        selection.setAttribute('aria-checked',String(modelEnabled));
        selection.disabled = false;
        overview.querySelector('#trial-model-state').textContent=modelEnabled?'已开启':'已关闭';
      }
      overview.querySelector('#trial-push-channel').textContent =
        ({none:'仅本地收件箱', dingtalk:'钉钉机器人', pushplus:'Pushplus'}[push.channel] || '渠道待核验');
      status.textContent = last.zero_result?'本次入选0只，没有可确认的自动选股计划。模型未准入原因：'+Object.entries(last.reasons||{}).map(([reason,n])=>reason+' '+n+'只').join('；'):'';
    } catch (error) {
      status.textContent = error.message;
    }
  }

  overview.addEventListener('click', async event => {
    const settings = event.target.closest('[data-settings]')?.dataset.settings;
    if (settings) {
      dialog.dataset.settings = settings;
      dialog.querySelector('strong').textContent = settings === 'data' ? '数据来源与更新' : '推送配置';
      dialog.querySelector('iframe').src = trialRulesUrl + '/trial-module/' + settings;
      dialog.showModal();
    } else if (event.target.closest('#trial-selection')) {
      const status = overview.querySelector('#trial-overview-status');
      const selection=overview.querySelector('#trial-selection');
      const previous=selection.getAttribute('aria-checked')==='true';
      modelSaving=true;++overviewEpoch;
      selection.disabled = true;
      selection.setAttribute('aria-checked',String(!previous));
      overview.querySelector('#trial-model-state').textContent='保存中…';
      try {
        const response = await fetch('/api/trial/model-switch', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({selection:!previous})
        });
        if (!response.ok) throw Error('保存开关失败');
        modelSaving=false;
        await loadOverview();
      } catch (error) {
        selection.setAttribute('aria-checked',String(previous));
        overview.querySelector('#trial-model-state').textContent=previous?'已开启':'已关闭';
        status.textContent = error.message;
      } finally {
        modelSaving=false;
        selection.disabled = false;
      }
    }
  });

  function show(page, nav) {
    current = page;
    for (const tab of nav.querySelectorAll('[data-trial-page]')) {
      const selected = tab.dataset.trialPage === page;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-pressed', String(selected));
    }
    nav.classList.toggle('trial-module-open', page === 'strategy');
    reviewModes.hidden = page === 'strategy' || !(main.querySelector('.review-layout'));
    for (const button of reviewModes.querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(button.dataset.reviewMode === page));
    }
    for(const [key,item] of Object.entries(workspaceFrames)){
      item.style.display='none';item.id='trial-workspace-'+key;
    }
    main.hidden = Boolean(page);
    replayFrame.style.display='none';
    if (page) {
      if(!workspaceFrames[page]){
        const item=document.createElement('iframe');
        item.title='规则与复盘工作区';item.style.cssText=frame.style.cssText;
        workspaceFrames[page]=item;workspaceHost.append(item);
      }
      frame=workspaceFrames[page];frame.id='trial-module-frame';frame.style.display='block';
      const url = trialRulesUrl + '/trial-module/' + page;
      if (frame.src !== url) frame.src = url;
    }
  }

  function mount() {
    const brand=root.querySelector('.brand span');
    if(brand && brand.textContent!=='Stargazer')brand.textContent='Stargazer';
    const subtitle=root.querySelector('.brand small');
    if(subtitle)subtitle.remove();
    const nav = root.querySelector('.main-nav');
    const content = root.querySelector('main.main-content');
    if (!nav || !content) return;
    if (main !== content) {
      main = content;
      main.before(reviewModes);
      if(!workspaceHost.isConnected)main.after(workspaceHost);
      main.hidden = Boolean(current);
    }
    const heading = main.querySelector('.page-heading');
    const title = heading?.querySelector('h1');
    const onOverview = title?.textContent.trim() === '总览';
    const onReview = title?.textContent.trim() === '复盘' || title?.textContent.trim() === '复盘研究';

    const onPlans = title?.textContent.trim() === '交易计划';
    const actions = heading?.querySelector('.heading-actions');
    if (onPlans && actions && more.parentNode !== actions) actions.append(more);
    const onWatch = title?.textContent.trim() === '观察名单';
    if (onWatch && actions && boardButton.parentNode !== actions) {
      actions.prepend(boardButton);
      window.dispatchEvent(new Event('trial-watch-changed'));
    }
    if (!onWatch && boards.open) boards.close();
    const layout = onReview && !current ? main.querySelector('.review-layout') : null;
    const positions = layout && [...layout.querySelectorAll('.section-title,.panel-title')]
      .some(element => element.textContent.trim() === '持仓对照');
    if (positions) {
      replayFrame.style.display='block';
      if (!replayFrame.src) replayFrame.src = trialRulesUrl + '/trial-module/replay';
    } else {
      replayFrame.style.display='none';
    }
    if (onReview && title.textContent !== '复盘研究') title.textContent = '复盘研究';
    reviewModes.hidden = !onReview || current === 'strategy';
    for (const button of reviewModes.querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(button.dataset.reviewMode === current));
    }
    for (const button of nav.querySelectorAll('button')) {
      if (button.textContent.trim() !== '复盘') continue;
      const label = [...button.childNodes].find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim() === '复盘');
      if (label) label.textContent = '复盘研究';
    }
    if (onOverview && overviewButton.parentNode !== heading) {
      heading.insertBefore(overviewButton,heading.lastElementChild);
      loadOverview();
    } else if (!onOverview && overview.open) {
      overview.close();
    }
    if (nav.querySelector('[data-trial-page]')) return;
    for (const [page, label] of pages) {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.dataset.trialPage = page;
      tab.textContent = label;
      tab.setAttribute('aria-pressed', 'false');
      tab.addEventListener('click', () => show(page, nav));
      nav.append(tab);
    }
    nav.addEventListener('click', event => {
      const tab = event.target.closest('button');
      if (tab && current && !tab.dataset.trialPage) show('', nav);
    }, true);
  }

  const style = document.createElement('style');
  style.textContent = `
    main[hidden]{display:none!important}
    .trial-module-open button.active:not([data-trial-page]){background:transparent;color:#9ba1a7;font-weight:normal}
    .topbar>.brand,.topbar>.top-status{flex:none;min-width:0}
    .topbar>.main-nav{min-width:0;overflow-x:auto}
    .topbar>.main-nav button{flex:0 0 auto;white-space:nowrap}
    .topbar>.main-nav svg{flex:none}
    .main-content>*{min-width:0;max-width:100%}
    .main-content .panel,.main-content .table-wrap,.main-content .side-stack{min-width:0;max-width:100%}
    .main-content .table-wrap{overflow-x:auto}
    .main-content td small,.main-content .cell-wrap{overflow-wrap:anywhere}
    .main-content .sg-corvus-grid{grid-template-columns:minmax(0,1fr)}
    .main-content .sg-assistant{grid-template-columns:minmax(160px,205px) minmax(0,1fr)}
    .main-content .sg-chat{min-width:0}
    .main-content .plan-layout:has(>.side-stack:empty){grid-template-columns:minmax(0,1fr)}
    .main-content .plan-layout>.side-stack:empty{display:none}
    #trial-review-modes:not([hidden]){max-width:1800px;margin:0 auto;display:flex;gap:8px;padding:14px 24px 0}
    #trial-review-modes button[aria-pressed=true]{color:var(--orange2);border-color:var(--orange)}
    .statusbar{overflow-x:auto;white-space:nowrap}
    #trial-overview{padding:0;width:min(760px,94vw);max-height:85vh;color:inherit;overflow:auto}
    #trial-overview:not([open]){display:none}
    #trial-overview>.trial-stats,#trial-overview>.trial-overview-tools{margin:12px}
    .page-heading:has(>#trial-overview-open){display:flex;align-items:center;justify-content:flex-start;gap:12px}
    .page-heading:has(>#trial-overview-open)>:first-child{margin-right:auto}
    .page-heading:has(>#trial-overview-open)>button{align-self:center;margin:0}
    .trial-stats,.trial-overview-tools{display:grid;gap:12px}
    .trial-stats{grid-template-columns:repeat(5,minmax(0,1fr))}
    .trial-overview-tools{grid-template-columns:repeat(2,minmax(0,1fr))}
    .trial-stat{padding:12px 14px;overflow-wrap:anywhere}
    .trial-stat b,.trial-stat small{display:block;margin-top:4px}
    .trial-stat small{color:var(--muted)}
    .trial-controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:12px 14px}

    #trial-candidates{width:min(1000px,calc(100vw - 32px));max-height:86vh;padding:0;background:var(--bg);color:inherit;border:1px solid #3b4045;border-radius:5px}
    #trial-candidates::backdrop{background:#000a}
    .trial-candidate-body{padding:12px 16px;overflow-wrap:anywhere}
    .trial-candidate-body details{padding:7px 0}
    .trial-candidate-body summary{cursor:pointer}
    .trial-candidate-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:6px 8px}
    .trial-candidate-row button{flex:none}
    #trial-replay{margin:12px 0}
    #trial-watch-boards{width:min(530px,calc(100vw - 32px));max-height:80vh;padding:0;background:var(--bg);color:inherit;border:1px solid #3b4045;border-radius:5px}
    #trial-watch-boards::backdrop{background:#000a}
    .trial-board-form{padding:14px 16px 8px;display:grid;gap:8px}
    .trial-board-form>div:first-of-type{display:flex;gap:8px}
    .trial-board-form input{flex:1;min-width:0;background:var(--bg);color:inherit;border:1px solid #3b4045;border-radius:4px;padding:6px 8px}
    .trial-board-form [role=status]:empty{display:none}
    .trial-board-list{padding:0 16px}
    .trial-board-list>div{display:flex;align-items:center;justify-content:space-between;min-height:36px;border-bottom:1px solid #343a3e}
    .trial-monitor-status{margin:0;padding:10px 16px;color:var(--muted)}
    #trial-overview-status:empty{display:none}
    #trial-settings{padding:0;width:min(850px,calc(100vw - 24px));max-width:100%;background:var(--bg);color:inherit;border:1px solid #3b4045;border-radius:5px}
    #trial-settings::backdrop{background:#000a}
    #trial-settings iframe{display:block;width:100%;height:min(72vh,640px);border:0}
    #trial-settings[data-settings=data]{width:min(660px,calc(100vw - 24px))}
    #trial-settings[data-settings=data] iframe{height:min(208px,65vh)}
    .trial-dialog-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 12px;border-bottom:1px solid #3b4045}
    @media(max-width:1370px){
      .top-status>.top-muted,.top-status>b{display:none}
    }
    @media(max-width:1050px){
      .holdings-layout,.watch-layout,.review-layout,.assistant-layout,.plan-layout,.plan-layout>.side-stack{grid-template-columns:minmax(0,1fr)}
      .assistant-right{grid-template-columns:minmax(0,1fr)}
      .trial-stats{grid-template-columns:repeat(3,minmax(0,1fr))}
    }
    @media(max-width:740px){
      .overview-grid,.trial-overview-tools{grid-template-columns:minmax(0,1fr)}
      .main-content .sg-assistant{grid-template-columns:minmax(0,1fr)}
      .trial-stats{grid-template-columns:repeat(2,minmax(0,1fr))}
    }`;
  document.head.append(style);
  new MutationObserver(mount).observe(root, {childList:true, subtree:true});
  mount();
  const selectionStatus=document.createElement('div');
  selectionStatus.id='trial-selection-status';
  root.before(selectionStatus);
  let selectionPolling=false;
  async function pollSelection(){
    if(selectionPolling)return;
    selectionPolling=true;
    try{
      const state=await trialRequest('/api/pentacles/state');
      selectionStatus.textContent=state.running?'盘后选股正在后台运行，切换页面不会中断。':
        state.analysis_status==='SUCCEEDED'?'盘后选股已完成，返回交易计划可核对新草案。':
        state.analysis_status==='FAILED'?'盘后选股失败：'+(state.error||'请检查数据状态'):'';
      for(const b of root.querySelectorAll('.heading-actions button')){
        if(b.textContent.trim()==='盘后选股' || b.dataset.backgroundSelection){
          if(state.running){b.dataset.backgroundSelection='true';b.disabled=true;}
          else if(b.dataset.backgroundSelection){delete b.dataset.backgroundSelection;b.disabled=false;}
        }
      }
    }catch(error){/* The next poll restores status after a transient local request failure. */}
    finally{selectionPolling=false;}
  }
  setInterval(pollSelection,3000);
  pollSelection();
})();
