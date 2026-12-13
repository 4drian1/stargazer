let panel;
let poll;

async function request(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.status || `HTTP ${response.status}`);
  return body;
}

function setStatus(current, message) {
  current.status.textContent = message;
}

function setPolling(enabled) {
  if (enabled && poll == null) poll = setInterval(() => refresh(panel), 5000);
  if (!enabled && poll != null) {
    clearInterval(poll);
    poll = undefined;
  }
}

async function refresh(current) {
  if (!current || current.checking) return;
  current.checking = true;
  try {
    const data = await request('/api/market_data/state');
    if (current !== panel) return;
    const day = String(data.data_asof ?? '');
    const formatted = /^\d{8}$/.test(day)
      ? `${day.slice(0, 4)}-${day.slice(4, 6)}-${day.slice(6)}` : '待核验';
    current.date.textContent = `数据更新至 ${formatted}`;
    const state = data.state ?? {};
    const running = Boolean(state.running || current.starting);
    const rootMismatch = data.update_vipdoc !== data.vipdoc;
    const steps = state.steps ?? {};
    const statusText = {
      WAITING_SOURCE: '等待数据源更新',
      PARTIAL: '部分数据待补',
      FINISHED: '更新完成',
      INTERRUPTED: '上次更新中断，可以重试',
      FAILED: '更新失败，可以重试',
    };
    const boardGap = Object.entries(steps.ths_boards?.boards ?? {})
      .filter(([, board]) => !board.ok)
      .map(([name, board]) => {
        if (board.status === 'IDENTITY_UNRESOLVED') return `${name} 身份待核验`;
        const missing = [!board.daily_ready && '日K', !board.minutes_ready && '五分钟K'].filter(Boolean);
        const reason = board.m5?.error || board.daily?.error;
        const label = missing.length ? `${name} 缺 ${missing.join('、')}` : `${name} 日K与五分钟K待对账`;
        return reason ? `${label}（${reason}）` : label;
      });
    const indexNames = {sh999999:'沪指', sz399001:'深证成指', sz399006:'创业板指'};
    const minuteSources = data.gaps?.sources?.tdx_minutes;
    const indexGap = Object.entries(minuteSources?.indices ?? {})
      .filter(([, date]) => data.target_day && (!date || Number(date) < Number(data.target_day)))
      .map(([code]) => indexNames[code] ?? code);
    const missingDaily = steps.tdx_minutes?.missing_daily_indices?.length;
    const metadata = steps.tdx_metadata?.missing ?? [];
    const details = [
      '日期依据：本地三大指数日线及完整五分钟行情的共同交易日',
      `计划依据数据日 ${current.date.parentElement.dataset.planDay ?? '未提供'}`,
      minuteSources?.gap_codes != null
        ? `通达信分钟缺口 ${minuteSources.gap_codes} 项${minuteSources.target_gap_codes != null ? `，其中目标日 ${minuteSources.target_gap_codes} 项` : ''}` : '',
      indexGap.length ? `指数目标日五分钟K未齐 ${indexGap.join('、')}` : '',
      ...Object.entries(steps.tdx_minutes?.historical_delisted ?? {})
        .map(([code, row]) => `${row.name} ${code.slice(2)}：退市前历史五分钟K缺 ${row.missing_days.length} 个交易日`),
      steps.ths_boards?.ok ? `同花顺上次更新的板块行情 ${steps.ths_boards.ok}` : '',
      steps.ths_constituents?.ok ? `同花顺上次更新写入的成分 ${steps.ths_constituents.ok}` : '',
      missingDaily ? `通达信 ${missingDaily} 个指数缺目标日线，分钟更新待启动` : '',
      metadata.length ? `通达信资料待更新 ${metadata.join('、')}` : '',
      ...Object.entries(steps.tdx_metadata?.errors ?? {}).map(([name, message]) => `${name} ${message}`),
      ...boardGap,
      ...[state.fatal, state.index_data_error, steps.tdx_daily?.error, steps.tdx_minutes?.error].filter(Boolean),
    ].filter(Boolean).join('\n');
    current.date.parentElement.title = details;
    current.button.title = details;
    current.button.disabled = !data.configured || rootMismatch || running;
    current.button.textContent = running ? '更新中…' : '更新数据';
    if (rootMismatch) setStatus(current, '数据更新的读写目录不一致');
    else if (running) setStatus(current, '正在更新盘后数据');
    else if (state.status) {
      const currentDay = Number(data.data_asof) === Number(data.target_day) && Boolean(data.target_day);
      const message = indexGap.length ? `指数五分钟K待补 · ${indexGap.join('、')}` :
        currentDay && metadata.length ? '指数行情已齐 · 通达信资料待更新' :
        currentDay && minuteSources?.gap_codes > 0 && minuteSources?.target_gap_codes === 0 &&
          !boardGap.length ? '指数行情已齐 · 个股历史分钟待补' : statusText[state.status] ?? '';
      const suffix = message && state.status !== 'FINISHED' && steps.ths_boards?.ok
        ? ` · 板块行情 ${steps.ths_boards.ok}` : '';
      setStatus(current, message + suffix);
    }
    setPolling(running);
  } catch (error) {
    if (current === panel) setStatus(current, `数据状态读取失败，${error.message}`);
  } finally {
    current.checking = false;
  }
}

async function start(current) {
  current.starting = true;
  current.button.disabled = true;
  current.button.textContent = '更新中…';
  setStatus(current, '正在启动数据更新');
  try {
    const result = await request('/api/market_data/update', { method: 'POST' });
    if (!result.ok && result.status !== 'ALREADY_RUNNING') throw new Error(result.status);
    if (current === panel) setPolling(true);
  } catch (error) {
    setStatus(current, `无法启动更新，${error.message}`);
    current.button.disabled = false;
    current.button.textContent = '更新数据';
  } finally {
    current.starting = false;
  }
}

function mount() {
  const action = document.getElementById('plan-market-action');
  if (action === panel?.action) return;
  const dateSlot = document.getElementById('plan-market-date');
  const status = document.getElementById('plan-market-status');
  setPolling(false);
  panel = undefined;
  if (!action || !dateSlot || !status) return;
  const date = document.createElement('b');
  date.textContent = '数据更新至 待核验';
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'outline-btn';
  button.textContent = '更新数据';
  button.disabled = true;
  status.setAttribute('role', 'status');
  const current = { action, button, date, status };
  panel = current;
  dateSlot.append(date);
  action.append(button);
  button.addEventListener('click', () => start(current));
  refresh(current);
}

new MutationObserver(mount).observe(document.getElementById('root'), { childList: true, subtree: true });
mount();
