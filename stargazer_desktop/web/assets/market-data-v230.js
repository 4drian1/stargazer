const section = document.createElement('section');
section.className = 'panel';
section.id = 'postclose-market-data';
const heading = document.createElement('h2');
heading.textContent = '盘后数据';
const button = document.createElement('button');
button.type = 'button';
button.className = 'outline-btn';
button.textContent = '更新盘后数据';
const status = document.createElement('p');
status.setAttribute('role', 'status');
const details = document.createElement('div');
details.className = 'news-list';
section.style.padding = '12px';
section.append(heading, button, status, details);

let checking = false;
let starting = false;
let wasRunning = false;
let poll;
const text = value => value ?? '待核验';

function render(rows) {
  details.replaceChildren(...rows.map(value => {
    const line = document.createElement('div');
    line.className = 'news-row';
    line.textContent = value;
    return line;
  }));
}

async function request(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.status || `HTTP ${response.status}`);
  return body;
}

async function refresh() {
  if (!section.isConnected || checking) return;
  checking = true;
  try {
    const data = await request('/api/market_data/state');
    const state = data.state ?? {};
    const gaps = data.gaps?.sources ?? {};
    const steps = state.steps ?? {};
    const waiting = state.waiting_sources ?? [];
    const targets = {
      WAITING_SOURCE: '等待数据源更新',
      PARTIAL: '更新完成，部分数据待补',
      FINISHED: '更新完成',
      INTERRUPTED: '上次更新中断，可以重试',
    };
    const rootMismatch = data.update_vipdoc !== data.vipdoc;
    button.disabled = !data.configured || rootMismatch || state.running || starting;
    button.textContent = state.running || starting ? '更新中…' : '更新盘后数据';
    status.textContent = rootMismatch ? '读写目录不一致' : state.running ? '正在更新盘后数据' : (targets[state.status] ?? '');
    if (state.running) wasRunning = true;
    render([
      `目标交易日 ${text(data.target_day)} · 读取 ${text(data.vipdoc)}`,
      `通达信日线最新 ${text(gaps.tdx_daily?.latest)} · 指数分钟最新 ${text(gaps.tdx_minutes?.latest)}`,
      `通达信分钟缺口 ${text(gaps.tdx_minutes?.gap_codes)} · 同花顺关注板块 ${text(steps.ths_boards?.ok)} · 成分 ${text(steps.ths_constituents?.ok)}`,
      ...(steps.ths_catalog ? [`同花顺目录 ${steps.ths_catalog.ok_n}/${steps.ths_catalog.total} 完成，${steps.ths_catalog.failed_n} 待补`] : []),
      ...waiting.map(source => `等待 ${source}`),
      ...Object.entries(steps.ths_boards?.boards ?? {}).filter(([, board]) => !board.ok)
        .slice(0, 6).map(([name, board]) => `${name} ${text(board.daily?.error ?? board.m5?.error ?? board.status)}`),
      ...[state.fatal, steps.tdx_daily?.error, steps.tdx_metadata?.error, steps.tdx_minutes?.error].filter(Boolean),
    ]);
    if (wasRunning && !state.running && !starting) {
      clearInterval(poll);
      poll = undefined;
      wasRunning = false;
    }
    if (state.running && !poll) poll = setInterval(refresh, 5000);
  } catch (error) {
    status.textContent = `读取盘后数据状态失败，${error.message}`;
  } finally {
    checking = false;
  }
}

button.addEventListener('click', async () => {
  button.disabled = true;
  starting = true;
  status.textContent = '正在启动更新';
  try {
    const result = await request('/api/market_data/update', { method: 'POST' });
    if (!result.ok && result.status !== 'ALREADY_RUNNING') throw new Error(result.status);
    wasRunning = true;
    if (!poll) poll = setInterval(refresh, 5000);
  } catch (error) {
    status.textContent = `无法启动更新，${error.message}`;
    button.disabled = false;
  } finally {
    starting = false;
  }
});

const mount = () => {
  const active = document.querySelector('.main-nav button.active')?.textContent?.trim();
  const main = document.querySelector('.main-content');
  if (active === '总览' && main && !section.isConnected) {
    main.prepend(section);
    refresh();
  } else if (active !== '总览' && section.isConnected) {
    section.remove();
    clearInterval(poll);
    poll = undefined;
  }
};
new MutationObserver(mount).observe(document.getElementById('root'), { childList: true, subtree: true });
mount();
