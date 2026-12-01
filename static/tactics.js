'use strict';

const tacticalBoard = (() => {
  const formations = [
    '4-4-2', '4-3-3', '4-2-3-1', '4-1-4-1', '4-3-2-1', '4-4-1-1',
    '4-1-2-1-2', '4-2-2-2', '3-5-2', '3-4-3', '3-4-2-1', '3-4-1-2',
    '5-3-2', '5-4-1', '5-2-3', '4-5-1',
  ];
  const sideNames = {home: '主隊', away: '客隊'};
  let matchKey;
  let drafts = {};
  let match, squads, loading;

  function newSide() {
    return {formation: '4-4-2', active: 0, players: Array(11).fill('')};
  }

  function positions(formation) {
    const lines = [1, ...formation.split('-').map(Number)];
    return lines.map((count, line) => {
      if (!line) return ['門將'];
      let role = '中場';
      if (line === 1) role = '後衛';
      else if (line === lines.length - 1) role = '前鋒';
      else if (lines.length > 4 && line === 2) role = '後腰';
      else if (lines.length > 4 && line === lines.length - 2) role = '前腰';
      return Array.from({length: count}, (_, index) => role + (count > 1 ? ' ' + (index + 1) : ''));
    });
  }

  function panel(side) {
    const draft = drafts[side];
    const squad = squads[side];
    const players = squad?.players || [];
    const availability = squad?.availability || [];
    const reported = name => availability.find(item => item.name === name);
    const lines = positions(draft.formation);
    const roles = lines.flat();
    let index = 0;
    const field = lines.map(row => '<div class="pitch-row">' + row.map(role => {
      const slot = index++;
      const name = draft.players[slot];
      const report = reported(name);
      return `<button type="button" class="pitch-slot" data-slot="${slot}" aria-pressed="${slot === draft.active}"
        aria-label="${esc(role)}，${esc(name || '空位')}"><span>${esc(role)}</span>${name ? '<b>' + esc(name) + '</b>' : ''}${report ? '<span class="tactical-availability">' + esc(statusLabels[report.status] || report.status) + '</span>' : ''}</button>`;
    }).join('') + '</div>').join('');
    const selected = draft.players[draft.active];
    const player = players.find(p => p.name === selected);
    const report = reported(selected);
    const card = player ? `<div class="tactical-player-card" data-player-card><strong>${esc(player.name)}</strong><p>背號 ${esc(player.jersey)} · ${esc(positionLabels[player.position] || player.position)}</p><p>出場分鐘：${esc(player.minutes)} · 進球：${esc(player.goals)} · 助攻：${esc(player.assists)}</p><p>${report ? esc(statusLabels[report.status] || report.status) + ' · ' + link(report.source_url, report.reported_on || '來源') : '本場無可核對的缺席報告；不代表確認可出賽。'}</p><button type="button" class="secondary" data-tactical-absence>加入缺席預測情境</button></div>` : '';
    const options = players.map(p => {
      const occupied = draft.players.includes(p.name) && p.name !== selected;
      return `<option value="${esc(p.name)}" ${p.name === selected ? 'selected' : ''} ${occupied ? 'disabled' : ''}>${esc(p.name)}${occupied ? '（已上場）' : ''}</option>`;
    }).join('');
    const source = squad?.snapshot;
    const info = loading ? '正在載入名單…' : players.length && source
      ? link(source.source_url, source.provider) + ' · ' + esc(source.as_of)
      : '可核對的球員名單資料不足';
    return `<section data-side="${side}" aria-labelledby="tactics-${side}">
      <div class="section-heading"><h2 id="tactics-${side}"><small>${sideNames[side]}</small> ${clubMarkup(match[side])}</h2>
        <label>陣型<select data-formation>${formations.map(f => '<option' + (f === draft.formation ? ' selected' : '') + '>' + f + '</option>').join('')}</select></label></div>
      <div class="tactical-pitch" role="group" aria-label="${sideNames[side]}位置，向上進攻">
        <span class="pitch-box pitch-box-attack" aria-hidden="true"></span>
        <span class="pitch-box pitch-box-defense" aria-hidden="true"></span>
        ${field}
      </div>
      <label>${esc(roles[draft.active])} · 安排球員<select data-player ${!players.length ? 'disabled' : ''}><option value="">空位</option>${options}</select></label>
      ${card}<small>${info}</small></section>`;
  }

  const boards = document.getElementById('tactics-boards');
  function render() {
    const valid = match.home && match.away && match.home !== match.away && match.match_date;
    document.getElementById('tactics-date').textContent = match.match_date;
    document.getElementById('tactics-status').textContent = valid
      ? '兩隊均向上進攻。位置代表手動配置，尚未指定的球員留白。'
      : '請在比分預測選擇兩支不同球隊和比賽日期。';
    boards.innerHTML = valid ? panel('home') + panel('away') : '';
  }

  function update(matchSelection, rosters, isLoading) {
    const key = JSON.stringify(matchSelection);
    if (key !== matchKey) {
      drafts = {home: newSide(), away: newSide()};
      matchKey = key;
    }
    match = matchSelection;
    squads = rosters;
    loading = isLoading;
    if (!document.getElementById('view-tactics').hidden) render();
  }

  function refreshSide(side, selector) {
    const card = boards.querySelector('[data-side="' + side + '"]');
    card.outerHTML = panel(side);
    boards.querySelector('[data-side="' + side + '"] ' + selector).focus({preventScroll: true});
  }
  boards.addEventListener('click', event => {
    const add = event.target.closest('[data-tactical-absence]');
    if (add) {
      const side = add.closest('[data-side]').dataset.side;
      const name = drafts[side].players[drafts[side].active];
      const p = squads[side]?.players?.find(player => player.name === name);
      const report = squads[side]?.availability?.find(item => item.name === name);
      if (p) {
        addAbsence({name:p.name, position:p.position, side, status:report?.status});
        showView('prediction');
        document.getElementById('absences').scrollIntoView({block:'center'});
      }
      return;
    }
    const button = event.target.closest('[data-slot]');
    if (!button) return;
    const side = button.closest('[data-side]').dataset.side;
    drafts[side].active = Number(button.dataset.slot);
    refreshSide(side, '[data-slot="' + button.dataset.slot + '"]');
  });
  boards.addEventListener('change', event => {
    const target = event.target;
    const side = target.closest('[data-side]').dataset.side;
    const draft = drafts[side];
    if (target.matches('[data-formation]') && formations.includes(target.value)) {
      draft.formation = target.value;
      refreshSide(side, '[data-formation]');
    } else if (target.matches('[data-player]')) {
      draft.players[draft.active] = target.value;
      refreshSide(side, '[data-player]');
    }
  });
  return {update};
})();
