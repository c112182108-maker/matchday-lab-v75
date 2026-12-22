'use strict';

const $ = id => document.getElementById(id);
const pct = value => value == null ? '—' : `${(100 * value).toFixed(1)}%`;
const esc = value => String(value ?? '—').replace(/[&<>"']/g,
  char => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[char]);
const option = (value, label) => new Option(label, value);
const positionLabels = {attack: '前鋒', mid: '中場', def: '後衛', gk: '門將'};
const statusLabels = {injured: '傷兵', suspended: '停賽', doubtful: '出賽存疑'};
let generation = 0;
let squadGeneration = 0;
let recordGeneration = 0;
let today = '';
let pending = false;
let report = null;
let fixtures = [];
let suggested = [];
let rosterSides = {};
let rosterLoading = false;
const tierCodes = ['S','A','B','C','D','E'];
const personalTiers = new Map();
let tierRows = [];
let teamCrests = Object.create(null);
let espnCrests = Object.create(null);
let standingsGeneration = 0;
const standingsCache = new Map();
const standingsCodes = {EPL:'eng.1',LaLiga:'esp.1',SerieA:'ita.1',Bundesliga:'ger.1',Ligue1:'fra.1',UCL:'uefa.champions'};
let tierLeague = '';

function link(url, text) {
  try {
    const parsed = new URL(url);
    if (['http:', 'https:'].includes(parsed.protocol)) {
      return `<a href="${esc(parsed.href)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
    }
  } catch { /* Missing source. */ }
  return esc(text);
}

function table(headers, rows, selected = null, cell = esc) {
  const head = headers.map(h => `<th scope="col">${esc(h)}</th>`).join('');
  const body = rows.map(row => `<tr${row[0] === selected ? ' class="selected"' : ''}>${row.map((value, column) => `<td>${cell(value, column)}</td>`).join('')}</tr>`).join('');
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function notice(text, isError = false) {
  $('status').textContent = text;
  $('status').classList.toggle('error', isError);
}

async function api(path, body, token = '', retry = 0) {
  const response = await fetch(path, {
    cache: 'no-store',
    ...(body ? {
      method: 'POST',
      headers: {'Content-Type': 'application/json', ...(token ? {Authorization: `Bearer ${token}`} : {})},
      body: JSON.stringify(body),
    } : {}),
  });
  if (!body && response.status === 503 && retry < 3 && /^\/api\/(teams|elo|leagues|health|standings)\b/.test(path)) {
    await new Promise(resolve => setTimeout(resolve, 1100 * (2 ** retry)));
    return api(path, body, token, retry+1);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw Error(typeof data?.detail === 'string' ? data.detail :
      response.status === 422 ? '請確認日期、球隊和缺席球員欄位。' : `服務暫時無法使用（HTTP ${response.status}）。`);
  }
  return data;
}

function localCrestCredit(crest) {
  if (crest?.source === 'user supplied') return '使用者提供';
  if (crest?.provider === 'football-logos.cc') return 'football-logos.cc';
  return 'Wikimedia Commons';
}

function crestMarkup(team, large = false, local = teamCrests[team]) {
  const item = espnCrests[team] || local;
  const initials = team.split(/\s+/).filter(Boolean).slice(0,3).map(s => Array.from(s)[0]).join('').toUpperCase();
  const fallback = `<span class="crest-fallback" aria-hidden="true">${esc(initials)}</span>`;
  const localUrl = local?.url && /^\/crests\/[0-9a-f]{24}\.(png|jpg)$/.test(local.url) ? local.url : '';
  const remote = item?.source === 'ESPN' && /^https:\/\/a[1-5]?\.espncdn\.com\/i\/teamlogos\/soccer\//.test(item.url);
  const url = localUrl || (remote ? item.url : '');
  const useRemote = !localUrl && remote;
  const credit = localCrestCredit(local);
  const image = url ? `<img class="club-crest-image" src="${esc(url)}" alt="" loading="${large ? 'eager' : 'lazy'}" decoding="async" referrerpolicy="no-referrer" data-local="" data-local-credit="${esc(credit)}" title="${esc(team)} — ${useRemote ? 'ESPN' : esc(credit)}" />` : '';
  return `<span data-crest-team="${esc(team)}" class="club-crest${large?' crest-large':''}${image?' has-image':''}">${fallback}${image}</span>`;
}

function clubMarkup(team, large = false, local) {
  return `<span class="club-identity">${crestMarkup(team, large, local)}<span>${esc(team)}</span></span>`;
}

document.addEventListener('load', event => {
  if (event.target instanceof HTMLImageElement && event.target.classList.contains('club-crest-image')) {
    event.target.parentElement?.classList.add('crest-loaded');
  }
}, true);

document.addEventListener('error', event => {
  if (event.target instanceof HTMLImageElement && event.target.classList.contains('club-crest-image')) {
    const img = event.target, parent = img.parentElement;
    if (!parent) return;
    parent.classList.remove('crest-loaded');
    if (img.dataset.local) {
      const fallback = img.dataset.local;
      img.dataset.local = '';
      img.title = img.dataset.localCredit;
      img.src = fallback;
      return;
    }
    parent.classList.remove('has-image');
    img.remove();
  }
}, true);

function renderMatchCrests() {
  const {home, away} = selection();
  $('match-crests').innerHTML = home && away ? clubMarkup(home, true) + '<span class="crest-vs">VS</span>' + clubMarkup(away, true) : '';
}

function selection() {
  return {league: $('league').value, home: $('home').value, away: $('away').value, match_date: $('date').value};
}

function syncButtons() {
  const {home, away, match_date} = selection();
  const valid = report && home && away && home !== away && match_date && $('date').validity.valid;
  const incomplete = [...$('absences').children].some(row => !absenceName(row));
  $('predict').disabled = pending || !valid || incomplete;
  $('save').disabled = pending || !valid || match_date <= today || $('absences').childElementCount > 0;
  $('add').disabled = !valid || $('absences').childElementCount >= 20;
}

async function load() {
  const requestId = ++generation;
  pending = true;
  syncButtons();
  try {
    const [health, leagues] = await Promise.all([api('/api/health'), api('/api/leagues')]);
    if (requestId !== generation) return;
    today = health.today;
    $('date').min = today;
    $('date').max = health.last_predictable_date;
    if (!$('date').value || $('date').value < today) $('date').value = today;
    $('token-label').hidden = true;
    const selected = $('league').value;
    $('league').replaceChildren(...leagues.map(l => option(l.id, l.name + (l.ready ? '' : '（未訓練）'))));
    $('league').value = selected || leagues.find(l => l.ready)?.id || leagues[0]?.id;
    await loadTeams();
  } catch (err) {
    if (requestId !== generation) return;
    pending = false;
    syncButtons();
    notice(err.message, true);
  }
}

async function loadTeams() {
  const requestId = ++generation;
  ++squadGeneration;
  rosterSides = {};
  rosterLoading = false;
  teamCrests = Object.create(null);
  espnCrests = Object.create(null);
  ++standingsGeneration;
  $('standings-status').textContent = '載入排名…';
  $('standings-table').replaceChildren();
  $('standings-source').href = 'https://www.espn.com/soccer/standings/_/league/' + standingsCodes[$('league').value];
  loadStandings();
  $('match-crests').replaceChildren();
  report = null;
  pending = true;
  $('evaluation').hidden = true;
  $('tier-section').hidden = true;
  $('results').hidden = true;
  $('fixture-label').hidden = true;
  for (const id of ['home', 'away', 'squads', 'absences']) $(id).replaceChildren();
  syncButtons();
  renderTactics();
  try {
    const data = await api('/api/teams?league=' + encodeURIComponent($('league').value));
    if (requestId !== generation) return;
    fixtures = data.fixtures;
    for (const id of ['home', 'away']) $(id).replaceChildren(...data.teams.map(team => option(team, team)));
    if (data.teams.length > 1) $('away').selectedIndex = 1;
    $('fixture').replaceChildren(option('', '自訂對戰'), ...fixtures.map((f, i) => option(i, `${f.date} · ${f.home} – ${f.away}`)));
    $('fixture-label').hidden = !fixtures.length;
    report = data.report;
    teamCrests = Object.assign(Object.create(null), data.crests || {});
    renderMatchCrests();
    const dataEnd = report.serving_data_end ?? report.data_end;
    const matchCount = report.serving_matches ?? report.matches;
    const age = Math.round((Date.parse(today) - Date.parse(dataEnd)) / 86400000);
    notice(`預測資料截至 ${dataEnd}｜${matchCount.toLocaleString()} 場已完成｜${report.selected} 為驗證集選定模型${age > 14 ? `｜賽果快照距今 ${age} 天` : ''}`);
    renderBacktest();
    loadTiers(data);
    loadSquads();
    if (standingsCache.has($('league').value)) renderStandings(standingsCache.get($('league').value));
  } catch (err) {
    if (requestId === generation) notice(err.message, true);
  } finally {
    if (requestId === generation) {
      pending = false;
      syncButtons();
    }
  }
}

function renderStandings(data) {
  $('standings-source').href = data.source_url;
  $('standings-status').textContent = data.live
    ? 'ESPN · 取得時間 ' + new Date(data.retrieved_at).toLocaleString('zh-TW') + ' · ' + data.note
    : '資料截至 ' + (data.data_end || '未知') + ' · ' + data.note;
  const before = JSON.stringify(espnCrests);
  espnCrests = Object.assign(Object.create(null), data.logos || {});
  if (JSON.stringify(espnCrests) !== before) {
    for (const node of document.querySelectorAll('[data-crest-team]')) {
      if (node.closest('#standings-table')) continue;
      node.outerHTML = crestMarkup(node.dataset.crestTeam, node.classList.contains('crest-large'));
    }
  }
  $('standings-table').innerHTML = data.groups.length ? data.groups.map(g => '<h3>'+esc(g.name)+'</h3>'+table(
    ['排名','球隊','場','勝','和','負','進','失','淨勝','積分'],
    g.rows.map(r=>[r.rank,r.team,r.played,r.wins,r.draws,r.losses,r.gf,r.ga,r.gd,r.points]),
    null, (value, column) => column === 1 ? clubMarkup(value, false, data.crests?.[value]) : esc(value)
  )).join('') : '<p>目前無可核對的排名資料，請使用上方來源連結。</p>';
}
async function loadStandings() {
  const league = $('league').value;
  if (!standingsCodes[league]) return;
  const id = ++standingsGeneration;
  if (standingsCache.has(league)) renderStandings(standingsCache.get(league));
  try {
    const data = await api('/api/standings?league=' + encodeURIComponent(league));
    if (id !== standingsGeneration || league !== $('league').value) return;
    if (data.league !== league) throw Error('聯賽資料不符');
    standingsCache.set(league,data);
    renderStandings(data);
  } catch (err) {
    if (id === standingsGeneration) $('standings-status').textContent = '排名暫時無法更新：'+err.message+(standingsCache.has(league)?'（保留前次結果）':'；請使用上方來源連結或按更新排名。');
  }
}

function changeMatch(keepFixture = false) {
  ++generation;
  pending = false;
  $('results').hidden = true;
  if (!keepFixture) $('fixture').value = '';
  renderMatchCrests();
  $('absences').replaceChildren();
  syncButtons();
  loadSquads();
}

function personalTierKey() { return 'matchday.personal-tiers.v1.' + tierLeague; }

function loadPersonalTiers() {
  if (personalTiers.has(tierLeague)) return personalTiers.get(tierLeague);
  const data = Object.create(null);
  try {
    const raw = JSON.parse(localStorage.getItem(personalTierKey()) || '{}');
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
      for (const [team, tier] of Object.entries(raw)) if (tierCodes.includes(tier)) data[team] = tier;
    }
  } catch { /* Browser storage unavailable or invalid. */ }
  personalTiers.set(tierLeague, data);
  return data;
}

function savePersonalTiers() {
  try {
    localStorage.setItem(personalTierKey(), JSON.stringify(loadPersonalTiers()));
    $('tier-save-status').textContent = '個人分級已保存在此瀏覽器。';
  } catch {
    $('tier-save-status').textContent = '瀏覽器無法儲存，分級僅保留於本頁。';
  }
}

function eloDetails(row) {
  if (row.elo == null) return '<small>尚無評分</small>';
  const last = row.last, diff = row.rank_change;
  const cls = n => n > 0 ? 'elo-plus' : n < 0 ? 'elo-minus' : '';
  const move = diff == null ? '' : diff > 0 ? '↑'+diff : diff < 0 ? '↓'+Math.abs(diff) : '持平';
  const change = last ? (last.change>0?'+':'')+last.change.toFixed(1) : '';
  return `<small class="elo-score"><span>#${row.rank} <b class="${cls(diff)}">${move}</b></span>
    <span>${row.elo.toFixed(1)} <b class="${cls(last?.change)}">${change}</b></span></small>`+
    (last ? `<small class="elo-match">${esc(last.day.slice(5))} · ${esc(last.result)} · 對 ${esc(last.opponent)}</small>` : '');
}

function renderTiers(eloOnly=false) {
  const own = loadPersonalTiers();
  const groups = [...tierCodes, '未分級'];
  function board(personal) {
    return groups.map((tier, i) => {
      const members = tierRows.filter(row => ((personal ? own[row.team] : row.tier) || '未分級') === tier);
      return `<div class="tier-row"><strong class="tier-label tier-${i}">${tier}</strong><div class="tier-members">${members.length ? members.map(row =>
        `<span class="tier-team">${clubMarkup(row.team)}${personal ? '' : eloDetails(row)}</span>`).join('') : '<span class="tier-empty">—</span>'}</div></div>`;
    }).join('');
  }
  $('elo-tier-board').innerHTML = board(false);
  if (eloOnly) return;
  $('personal-tier-board').innerHTML = board(true);
  $('tier-editor').replaceChildren(...tierRows.map(row => {
    const label = document.createElement('label');
    label.className = 'tier-editor-row';
    const name = document.createElement('span');
    name.innerHTML = clubMarkup(row.team);
    const select = document.createElement('select');
    select.setAttribute('aria-label', row.team + ' 個人分級');
    select.dataset.team = row.team;
    select.replaceChildren(option('', '未分級'), ...tierCodes.map(t => option(t, t)));
    select.value = own[row.team] || '';
    select.onchange = () => {
      if (tierCodes.includes(select.value)) own[row.team] = select.value;
      else delete own[row.team];
      savePersonalTiers();
      $('personal-tier-board').innerHTML = board(true);
    };
    label.append(name, select);
    return label;
  }));
}

function loadTiers(data) {
  tierLeague = $('league').value;
  tierRows = data.elo_rankings || [];
  tierContext(data);
  $('tier-save-status').textContent = '個人分級僅存於此瀏覽器，不影響模型。';
  renderTiers();
  $('tier-section').hidden = false;
}

function tierContext(data) {
  const label = $('league').selectedOptions[0]?.textContent || tierLeague;
  const when = data.elo_checked ? ' · 最近查詢 '+data.elo_checked.slice(5,16).replace('T',' ')+'（台灣）' : '';
  $('tier-context').textContent = `${label} · 賽果截至 ${data.elo_date || data.report?.serving_data_end}${when}。分數旁的正負值是上一場 Elo 變動，排名箭頭與該場比賽日開始前相比。依賽事內排名分六級，同分同級。`;
}
let tierRequest = 0;
async function refreshTiers() {
  if (document.hidden || $('view-tiers').hidden || $('tier-section').hidden || tierLeague !== $('league').value) return;
  const league = tierLeague, id = ++tierRequest;
  try {
    const data = await api('/api/elo?league='+encodeURIComponent(league));
    if (league!==tierLeague || id!==tierRequest || league!==$('league').value) return;
    tierContext(data);
    if (JSON.stringify(data.elo_rankings)!==JSON.stringify(tierRows)) {
      tierRows=data.elo_rankings;
      renderTiers(true);
    }
  } catch {
    if (league===tierLeague) $('tier-context').textContent='暫時無法更新，保留上次分級。';
  }
}
document.addEventListener('visibilitychange', refreshTiers);
setInterval(refreshTiers, 300000);

function renderBacktest() {
  if (!report) return;
  const split = $('split').value;
  $('evaluation-context').textContent = `回測資料截至 ${report.data_end} · 訓練 ${report.train_n} 場 · 驗證 ${report.validation_n} 場（${report.validation_start} 起） · 測試 ${report.test_n} 場（${report.test_start} 起）。以驗證集比分 Log Loss 選模。`;
  $('backtest').innerHTML = table(['模型', '勝和負', '精確比分', '前五比分', '比分 Log Loss', '勝和負 Log Loss'],
    Object.entries(report[split]).map(([n, m]) => [n, pct(m.outcome), pct(m.exact), pct(m.top5), m.score_log_loss.toFixed(3), m.wdl_log_loss.toFixed(3)]), report.selected);
  const sources = report.sources.map(s => `<li>${s.url ? link(s.url, `${s.season}/${s.season + 1} · ${s.license}`) : esc(s.file)}${s.unscored_past_fixtures ? ` · ${esc(s.unscored_past_fixtures)} 筆過往賽程無比分` : ''}${(s.supplements ?? []).map(x => ` · ${link(x.url, `補齊 ${x.filled} 場`)}`).join('')}</li>`);
  const coverage = Object.entries(report.serving_calendar_coverage ?? report.calendar_coverage).map(([l, end]) => `${esc(l)} 至 ${esc(end)}`).join('、');
  const live = report.live_source;
  const recent = live ? `<p>補充 ${esc(live.additional_results)} 場近期賽果。${link(live.source, live.provider)} · ${link(live.license_url, live.license)}</p>` : '';
  $('sources').innerHTML = `${recent}<p>預測賽程密度涵蓋以下賽事。${coverage}</p><ul>${sources.join('')}</ul>`;
  $('evaluation').hidden = false;
}

function absenceName(row) {
  const value = row.querySelector('.name').value;
  return value === '__manual__' ? row.querySelector('.manual-name').value.trim() : value.trim();
}

function syncAbsencePlayer(row, preferred = '', position = '') {
  const side = row.querySelector('.side').value;
  const select = row.querySelector('.name');
  const manual = row.querySelector('.manual-name');
  const players = rosterSides[side]?.players ?? [];
  const selected = players.find(p => p.name === preferred);
  select.replaceChildren(option('', rosterLoading ? '名單載入中…' : '請選擇球員姓名'),
    ...players.map(p => option(p.name, `${p.jersey ?? '—'} · ${p.name} · ${positionLabels[p.position] ?? ''}`)));
  if (preferred && !selected && preferred !== '__manual__') {
    select.append(option(preferred, preferred + '（其他已選球員）'));
  }
  select.append(option('__manual__', '其他球員（手動輸入）'));
  select.value = preferred || '';
  manual.closest('label').hidden = select.value !== '__manual__';
  if (selected) row.querySelector('.position').value = selected.position;
  else if (position) row.querySelector('.position').value = position;
  row.querySelector('.roster-note').textContent = rosterLoading ? '正在載入球員名單' :
    players.length ? `${players.length} 位球員可選` : '目前無可用名單，可選擇其他球員手動輸入。';
}

function addAbsence(prefill = {}) {
  if ($('absences').childElementCount >= 20) return;
  const row = document.createElement('div');
  row.className = 'absence';
  row.innerHTML = `<label>球隊<select class="side"><option value="home">主隊</option><option value="away">客隊</option></select></label>
    <label>球員姓名<select class="name" aria-label="球員姓名"></select><small class="roster-note"></small></label>
    <label class="manual-label" hidden>其他球員姓名<input class="manual-name" maxlength="100"></label>
    <label>位置（可自行調整）<select class="position">${Object.entries(positionLabels).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
    <label>情境權重<select class="importance"><option value=".18">核心主力</option><option value=".10">固定先發</option><option value=".05" selected>輪換</option><option value=".02">替補</option></select></label>
    <label>缺席狀態<select class="availability"><option value="1">缺席</option><option value=".5">存疑</option></select></label>
    <button class="secondary" type="button">移除</button>`;
  if (prefill.name && [...$('absences').children].some(r => absenceName(r).toLowerCase() === prefill.name.toLowerCase() && r.querySelector('.side').value === (prefill.side ?? 'home'))) return;
  row.querySelector('.side').value = prefill.side ?? 'home';
  row.querySelector('.position').value = prefill.position ?? 'attack';
  row.querySelector('.availability').value = prefill.status === 'doubtful' ? '.5' : '1';
  syncAbsencePlayer(row, prefill.name ?? '', prefill.position ?? '');
  row.querySelector('.side').onchange = () => {
    row.querySelector('.manual-name').value = '';
    row.querySelector('.position').value = 'attack';
    syncAbsencePlayer(row);
    syncButtons();
  };
  row.querySelector('.name').onchange = () => {
    const value = row.querySelector('.name').value;
    const player = (rosterSides[row.querySelector('.side').value]?.players ?? []).find(p => p.name === value);
    row.querySelector('.manual-label').hidden = value !== '__manual__';
    if (player) row.querySelector('.position').value = player.position;
    syncButtons();
  };
  row.querySelector('.manual-name').oninput = syncButtons;
  row.querySelector('button').onclick = () => { row.remove(); syncButtons(); };
  $('absences').append(row);
  syncButtons();
}

async function loadSquads() {
  const requestId = ++squadGeneration;
  suggested = [];
  rosterSides = {};
  rosterLoading = false;
  $('squads').replaceChildren();
  const match = selection();
  rosterLoading = Boolean(report && match.home && match.away && match.home !== match.away && match.match_date);
  renderTactics();
  if (!rosterLoading) return;
  $('squads').textContent = '正在載入球員名單…';
  try {
    const sides = await api('/api/squads?' + new URLSearchParams(match));
    if (requestId !== squadGeneration) return;
    rosterSides = sides;
    rosterLoading = false;
    renderTactics();
    for (const row of $('absences').children) syncAbsencePlayer(row, row.querySelector('.name').value, row.querySelector('.position').value);
    syncButtons();
    $('squads').innerHTML = Object.entries(sides).map(([side, s]) => {
      const roster = s.snapshot ? `<p>${link(s.snapshot.source_url, s.snapshot.provider)} · ${esc(s.snapshot.as_of)} 快照${s.snapshot.stale ? ' · 已逾 30 天' : ''}${s.snapshot.stats_scope ? ` · ${esc(s.snapshot.stats_scope)}` : ''}</p>` : '';
      const select = s.players.length ? `<label>直接選擇缺席球員<select data-roster-select="${side}"><option value="">選擇球員姓名</option>${s.players.map(p => { const id = suggested.push({name:p.name, position:p.position, side}) - 1; return `<option value="${id}">${esc(p.jersey ?? '')} ${esc(p.name)} · ${esc(positionLabels[p.position])}</option>`; }).join('')}</select></label>` : '';
      const players = s.players.length ? `<details open><summary>${s.players.length} 位球員（點選加入缺席情境）</summary><div class="scroll"><table><thead><tr><th>背號</th><th>球員</th><th>位置</th><th>分鐘</th><th>進球</th><th>助攻</th><th>進球＋助攻 / 90 分鐘</th><th>操作</th></tr></thead><tbody>${s.players.map(p => {
        const id = suggested.push({name: p.name, position: p.position, side}) - 1;
        return `<tr><td>${esc(p.jersey)}</td><td>${esc(p.name)}</td><td>${esc(positionLabels[p.position])}</td><td>${esc(p.minutes)}</td><td>${esc(p.goals)}</td><td>${esc(p.assists)}</td><td>${esc(p.goal_contributions_per_90?.toFixed(2))}</td><td><button type="button" class="secondary" data-absence="${id}">選擇缺席</button></td></tr>`;
      }).join('')}</tbody></table></div></details>` : '<p>目前無可核對的名單（來源暫時不可用或未支援此隊）。可查閱 ESPN 或手動新增缺席球員。</p>';
      const absences = s.availability.map(item => {
        const id = suggested.push({...item, side}) - 1;
        return `<p>${esc(item.name)} · ${esc(statusLabels[item.status])} · ${link(item.source_url, item.reported_on)} <button class="secondary" data-absence="${id}">加入情境</button></p>`;
      });
      return `<div class="scroll"><h3>${clubMarkup(s.club)}</h3><p>${link(s.espn_url, '前往 ESPN 查閱名單')}</p>${roster}${s.snapshot?.provider === 'Wikipedia' ? '<p>Wikipedia 一隊名單 · <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener">CC BY-SA 4.0</a> · 已轉換位置與背號；不代表本場先發或傷停。</p>' : ''}${select}${players}${absences.join('') || '<p>本場無可核對的傷停資訊。</p>'}</div>`;
    }).join('');
  } catch (err) {
    if (requestId === squadGeneration) {
      rosterLoading = false;
      renderTactics();
      $('squads').textContent = err.message;
      for (const row of $('absences').children) syncAbsencePlayer(row, row.querySelector('.name').value, row.querySelector('.position').value);
      syncButtons();
    }
  }
}

function trend(rows) {
  if (rows.length < 2) return '<p>近期 Elo 走勢樣本不足。</p>';
  const lo = Math.floor(Math.min(...rows.map(r => r.elo))) - 10;
  const hi = Math.ceil(Math.max(...rows.map(r => r.elo))) + 10;
  const points = rows.map((r, i) => `${32 + i * 254 / (rows.length - 1)},${82 - (r.elo - lo) * 68 / (hi - lo)}`).join(' ');
  return `<svg class="chart" viewBox="0 0 300 98" role="img" aria-label="近 ${rows.length} 場 Elo，縱軸 ${lo} 至 ${hi}">
    <path d="M31 14v68h255" stroke="#c4d2c8" fill="none"/>
    <text x="1" y="18" font-size="9" fill="#52635a">${hi}</text><text x="1" y="82" font-size="9" fill="#52635a">${lo}</text>
    <polyline points="${points}" stroke="#176247" stroke-width="2" fill="none"/>
    </svg><small>${esc(rows[0].date)} 至 ${esc(rows.at(-1).date)} · 按場次排列</small>`;
}

function renderMatchContext(data) {
  const c = data.match_context;
  $('match-context').hidden = !c;
  if (!c) return;
  $('context-scope').textContent = c.scope + ' 賽果截至 ' + data.data_end;
  const w = c.h2h_summary;
  $('h2h').innerHTML = '<h3>最近五次交手</h3><p>'+esc(data.home.name)+' '+esc(w.home_wins)+' 勝 · '+esc(w.draws)+' 和 · '+esc(data.away.name)+' '+esc(w.away_wins)+' 勝</p>' +
    (c.h2h.length ? table(['日期','主隊','比分','客隊'], c.h2h.map(r=>[r.date,r.home,r.home_goals+' : '+r.away_goals,r.away])) : '<p>所選賽事的資料範圍內無交手紀錄。</p>');
  const sides = [[data.home.name,c.home],[data.away.name,c.away]];
  $('team-season-stats').innerHTML = '<h3>'+esc(c.season)+' 賽季表現與近期對手強度</h3>'+table(
    ['項目',data.home.name,data.away.name],
    [['場次',...sides.map(([,s])=>s.season.played)],
     ['勝／和／負',...sides.map(([,s])=>[s.season.wins,s.season.draws,s.season.losses].join('／'))],
     ['進／失球',...sides.map(([,s])=>[s.season.gf,s.season.ga].join('／'))],
     ['積分（未計扣分）',...sides.map(([,s])=>s.season.points)],
     ['場均積分',...sides.map(([,s])=>s.season.ppg)],
     ['場均進球',...sides.map(([,s])=>s.season.gf_per_game)],
     ['場均失球',...sides.map(([,s])=>s.season.ga_per_game)],
     ['近期對手平均 Elo',...sides.map(([,s])=>s.opponent_elo_mean)],
     ['對手樣本數',...sides.map(([,s])=>s.opponent_sample)]]);
  $('opponent-elo').innerHTML = sides.map(([name,s])=>'<div class="scroll"><h3>'+esc(name)+'</h3>'+table(['日期','對手','賽前 Elo'],s.opponents.map(r=>[r.date,r.team,r.pre_match_elo]))+'</div>').join('');
}

function renderPrediction(data) {
  const p = data.prediction;
  $('match').innerHTML = clubMarkup(data.home.name, true) + ' <span class="crest-vs">–</span> ' + clubMarkup(data.away.name, true);
  $('score').textContent = p.score;
  $('prob').innerHTML = [['主勝', p.home_win], ['和局', p.draw], ['客勝', p.away_win]]
    .map(([label, value]) => `<div>${label}<strong>${pct(value)}</strong></div>`).join('');
  $('details').textContent = `${data.match_date} · ${data.scenario ? '缺席情境' : data.model} · 預期進球 ${p.expected_goals.map(v => v.toFixed(2)).join(' : ')}。${data.warning}`;
  $('top').innerHTML = table(['前五比分', '機率'], p.top_scores.map(s => [s.score, pct(s.probability)]));
  const goals = p.heatmap.map((_, i) => i);
  const max = Math.max(...p.heatmap.flat());
  const covered = p.heatmap.flat().reduce((total, p) => total + p, 0);
  $('heat-coverage').textContent = `主客各 0–5 球，涵蓋 ${pct(covered)} 的比分機率。`;
  $('heat').innerHTML = `<table class="heat"><thead><tr><th scope="col">主＼客</th>${goals.map(n => `<th scope="col">${n}</th>`).join('')}</tr></thead><tbody>${p.heatmap.map((row, i) =>
    `<tr><th scope="row">${i}</th>${row.map(v => `<td style="background:rgba(23,98,71,${.40 * v / max})">${pct(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  $('models').innerHTML = table(['模型', '比分', '主勝', '和局', '客勝'],
    Object.entries(data.models).map(([name, m]) => [name, m.score, pct(m.home_win), pct(m.draw), pct(m.away_win)]), data.model);
  $('recent').innerHTML = [data.home, data.away].map((team, i) => `<div class="scroll">
    <h3>${esc(team.name)}</h3><p>Elo ${esc(team.elo)} · 近十場修正場均積分 ${esc(team.points_per_game)}</p>
    <p>${i ? '客場' : '主場'}修正場均進／失球 ${esc(team.venue_goals_for)}／${esc(team.venue_goals_against)}<br>
    已匯入賽事 · 上次出賽距今 ${esc(team.rest_days)} 天 · 賽前 14 天 ${esc(team.matches_14d)} 場</p>
    ${trend(team.trend)}${table(['日期', '對手', '主客', '進／失球'], team.recent.map(g => [g.date, g.opponent, g.venue === 'H' ? '主' : '客', `${g.gf} : ${g.ga}`]))}</div>`).join('');
  renderMatchContext(data);
  $('results').hidden = false;
}

async function predict(save) {
  const requestId = generation;
  pending = true;
  syncButtons();
  try {
    const absences = [...$('absences').children].map(row => ({
      name: absenceName(row), side: row.querySelector('.side').value,
      position: row.querySelector('.position').value, importance: Number(row.querySelector('.importance').value),
      availability: Number(row.querySelector('.availability').value),
    }));
    const data = await api('/api/predict', {...selection(), absences, save}, save ? $('record-token').value.trim() : '');
    if (!save && $('count-my')) {
      countRequest++;
      updatePersonal(true);
      showCounts(data.counts);
    }
    if (data.saved) loadRecords();
    if (requestId !== generation) return;
    renderPrediction(data);
    notice(data.saved ? '已保存賽前基準預測。' : `分析完成｜${data.personal_pick ? '已記錄：'+data.personal_pick+'（待核對）' : '個人紀錄未儲存，請稍後再試'}｜賽果截至 ${data.data_end}`);
  } catch (err) {
    if (requestId === generation) notice(err.message, true);
  } finally {
    if (requestId === generation) {
      pending = false;
      syncButtons();
    }
  }
}

let nextPick = null;
function pickRow(r) {
  const when = new Date(r.created).toLocaleString('zh-TW',{timeZone:'Asia/Taipei',hour12:false});
  const cls = r.actual == null ? '' : r.pick === r.actual ? 'hit' : 'miss';
  return `<article class="pick-row">
    <small>${esc(r.league)} · ${esc(r.game_day)}</small>
    <h3>${esc(r.home)} vs ${esc(r.away)}</h3>
    <div><span>預測　${esc(r.pick)}</span><span>賽果　${esc(r.actual)}</span>
    <b class="${cls}">${esc(r.verdict)}</b></div>
    <small>分析時間　${esc(when)}（台灣）</small></article>`;
}

let historyExpanded = false;
function refreshVisibleHistory() {
  if (!document.hidden && !$('view-records').hidden && !historyExpanded &&
      !$('more-picks').disabled) loadRecords();
}
document.addEventListener('visibilitychange', refreshVisibleHistory);
setInterval(refreshVisibleHistory, 300000);

async function loadRecords(more = false) {
  const id = ++recordGeneration;
  $('record-stats').textContent = '正在核對賽果…';
  $('more-picks').disabled = true;
  try {
    const data = await api('/api/my-predictions' + (more && nextPick ? '?before='+nextPick : ''));
    if (id !== recordGeneration) return;
    const {wins,settled,total,rows} = data;
    $('record-stats').textContent = `命中率 ${pct(settled ? wins/settled : null)} ｜ 成功 ${wins} ｜ 失敗 ${settled-wins} ｜ 待核對 ${total-settled}`;
    historyExpanded = more;
    if (!more) $('records').replaceChildren();
    $('records').insertAdjacentHTML('beforeend',rows.map(pickRow).join(''));
    if (!total) $('records').textContent = '尚無紀錄。按「分析對戰」後，系統會自動記住這次預測。';
    nextPick = data.more ? rows[rows.length-1].id : null;
    $('more-picks').hidden = !nextPick;
  } catch (err) {
    if (id === recordGeneration) $('record-stats').textContent = err.message;
  } finally {
    if (id === recordGeneration) $('more-picks').disabled = false;
  }
}

function renderTactics() {
  tacticalBoard.update(selection(), rosterSides, rosterLoading);
}

$('tactics-match').onclick = () => {
  showView('prediction');
  $('home').focus();
};
$('open-tactics').onclick = () => {
  showView('tactics');
  $('page-title').focus({preventScroll: true});
};

const viewDescriptions = {
  tactics: '點選位置編排主客隊。此處為手動戰術草稿，正式預測沿用原模型。',
  prediction: '選隊、傷停與比分分析集中在同一頁。',
  standings: '查看所選聯賽的積分排名及資料日期。',
  tiers: '比較理論 Elo 分級及自己的球隊分級。',
  backtest: '查看各模型的獨立歷史回測與資料來源。',
  records: '我的預測依主勝、和局、客勝判定。',
};
let seasonData, seasonLimit = 20;
function seasonStats(rows) {
  const wins = rows.filter(x => x.hit).length;
  return [rows.length, wins, rows.length-wins, pct(rows.length ? wins/rows.length : null)];
}
function drawSeason() {
  if (!seasonData) return;
  const selected = seasonData.filter(l => !$('season-league').value || l.league === $('season-league').value);
  const all = selected.flatMap(l => l.rows.map(r => ({...r,label:l.label}))).sort((a,b)=>b.day.localeCompare(a.day));
  const high = all.filter(r=>r.confidence>=.8);
  const card = (title,rows) => {
    const [n,w,f,rate] = seasonStats(rows);
    return `<article class="pick-row"><small>${title} ・ ${n} 場</small><h3>命中率 ${rate}</h3>成功 ${w}　失敗 ${f}</article>`;
  };
  $('season-all').innerHTML = card('全部回測',all);
  $('season-stats').innerHTML = card('高信心歷史回測（模型機率 ≥ 80%）',high)+
    `<p><small>高信心場次占所選回測場次的 ${pct(all.length ? high.length/all.length : null)}。</small></p>`;
  $('season-summary').innerHTML = table(['賽事','場次','成功','失敗','命中率'],selected.map(l=>[l.label,...seasonStats(l.rows)]));
  $('season-sources').innerHTML = selected.map(l=>`<li>${esc(l.label)} ・ ${esc(l.model)} ・ 訓練 ${esc(l.train_n)} 場，至 ${esc(l.train_end)} ・ ${link(l.source.source,l.source.provider)}（${link(l.source.license_url,l.source.license)}）${l.source.official ? link(l.source.official,"12/21 官方賽報") : ""}</li>`).join('');
  const mode = $('season-filter').value;
  const items = mode==='high' ? high : mode==='miss' ? all.filter(x=>!x.hit) : all;
  $('season-list').innerHTML = items.slice(0,seasonLimit).map(x=>`<article class="pick-row">
    <small>${esc(x.day)} ・ ${esc(x.label)} ・ 歷史回測</small><h3>${esc(x.home)} vs ${esc(x.away)}</h3>
    <div><span>預測 ${esc(x.pick)}（${pct(x.confidence)}）</span><span>賽果 ${esc(x.actual)}</span>
    <b class="${x.hit?'hit':'miss'}">${x.hit?'命中':'未命中'}</b></div></article>`).join('') || '<p>沒有符合的場次。</p>';
  $('season-more').hidden = items.length<=seasonLimit;
}
async function loadSeason() {
  if (seasonData) return;
  try {
    const result = await api('/api/season-replay');
    if (seasonData) return;
    seasonData = result;
    for (const l of result) $('season-league').add(option(l.league,l.label));
    drawSeason();
  } catch (error) { $('season-stats').textContent = error.message; }
}
$('season-more').onclick = () => { seasonLimit+=20; drawSeason(); };
$('season-filter').onchange = $('season-league').onchange = () => { seasonLimit=20; drawSeason(); };

function showView(view, scroll = true) {
  const selected = document.querySelector('.nav-button[data-view="'+view+'"]');
  if (!selected || !Object.hasOwn(viewDescriptions, view)) return;
  for (const pane of document.querySelectorAll('[data-pane]')) pane.hidden = pane.dataset.pane !== view;
  for (const button of document.querySelectorAll('.nav-button')) {
    if (button === selected) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  }
  $('page-title').textContent = selected.textContent;
  $('page-description').textContent = viewDescriptions[view];
  if (view === 'tactics') renderTactics();
  if (view === 'records') loadRecords();
  if (view === 'backtest') loadSeason();
  if (view === 'tiers') refreshTiers();
  if (scroll) window.scrollTo(0,0);
}
for (const button of document.querySelectorAll('.nav-button')) {
  button.onclick = () => showView(button.dataset.view);
}
const initialView = new URLSearchParams(location.search).get('view');
showView(['tactics','records','backtest','tiers'].includes(initialView) ? initialView : 'prediction', false);
$('league').onchange = loadTeams;
for (const id of ['home', 'away', 'date']) $(id).onchange = () => changeMatch();
$('fixture').onchange = () => {
  if ($('fixture').value === '') return;
  const {home, away, date} = fixtures[Number($('fixture').value)];
  $('home').value = home;
  $('away').value = away;
  $('date').value = date;
  changeMatch(true);
};
$('split').onchange = renderBacktest;
$('predict').onclick = () => predict(false);
$('save').onclick = () => predict(true);
$('refresh').onclick = load;
$('add').onclick = () => addAbsence();
$('clear').onclick = () => { $('absences').replaceChildren(); syncButtons(); };
$('squads').onchange = event => {
  const select = event.target.closest('select[data-roster-select]');
  if (select && select.value !== '') { addAbsence(suggested[Number(select.value)]); select.value = ''; }
};
$('squads').onclick = event => {
  const index = event.target.closest('button[data-absence]')?.dataset.absence;
  if (index !== undefined) addAbsence(suggested[Number(index)]);
};
$('tier-copy').onclick = () => {
  const own = loadPersonalTiers();
  if (Object.keys(own).length && !confirm('以 Elo 分級覆蓋此聯賽的個人分級？')) return;
  for (const key of Object.keys(own)) delete own[key];
  for (const row of tierRows) if (tierCodes.includes(row.tier)) own[row.team] = row.tier;
  savePersonalTiers(); renderTiers();
};
$('tier-reset').onclick = () => {
  if (!confirm('清除此聯賽的個人分級？')) return;
  const own = loadPersonalTiers();
  for (const key of Object.keys(own)) delete own[key];
  savePersonalTiers(); renderTiers();
};
$('records-btn').onclick = () => loadRecords();
$('more-picks').onclick = () => loadRecords(true);
$('open-history').onclick = () => showView('records');
$('standings-refresh').onclick = loadStandings;
setInterval(() => { if (!document.hidden) loadStandings(); }, 300000);
load();


const countKey = 'matchday.v77.predictions';
let countRequest = 0;
let personalCount = 0;
let localOnly = false;
const countFormat = new Intl.NumberFormat('zh-TW');

function showCounts(stats) {
  $('count-total').textContent = stats ? countFormat.format(stats.total) : '—';
  $('count-today').textContent = stats ? countFormat.format(stats.today) : '—';
  $('count-my').textContent = countFormat.format(personalCount);
  $('count-note').textContent = (stats ? '今日依台灣時間計算。' : '全站統計暫時無法讀取。') +
    (localOnly ? '個人次數僅限本次開啟期間。' : '我的累計僅限此瀏覽器。');
}

function updatePersonal(add) {
  try {
    if (!localOnly) personalCount = Number(localStorage.getItem(countKey)) || 0;
  } catch { localOnly = true; }
  if (add) {
    personalCount++;
    try { localStorage.setItem(countKey, String(personalCount)); }
    catch { localOnly = true; }
  }
  $('count-my').textContent = countFormat.format(personalCount);
}

async function refreshCounts() {
  const id = ++countRequest;
  let stats = null;
  try {
    const response = await fetch('/api/prediction-counts', {cache:'no-store'});
    if (response.ok) stats = await response.json();
  } catch { /* Preserve the personal count while offline. */ }
  if (id === countRequest) showCounts(stats);
}

updatePersonal(false);
refreshCounts();
window.addEventListener('storage', e => {
  if (e.key === countKey || e.key === null) updatePersonal(false);
});
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refreshCounts();
});
setInterval(() => { if (!document.hidden) refreshCounts(); }, 120000);
