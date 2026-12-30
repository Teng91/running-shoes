// SPEC-115: spending's own sort and money format (it is their only user).
const byDate = (a, b) => String(a.date || '').localeCompare(String(b.date || ''));
function fmtMoney(v) {
  return '$' + Math.round(v).toLocaleString();
}

const spendingLoadRequests = appRequests.create();
let spendingLoadPending = false;
let spendingShown = false; // SPEC-190: what is on screen stays while it is read again
// The chosen year of the spending chart; only this feature reads it (SPEC-154).
let selectedSpendingYear = null;

appFeatures.registerFeatureReset('spending', () => {
  selectedSpendingYear = null;
  spendingLoadRequests.invalidate();
  spendingLoadPending = false;
  spendingShown = false;
  appResources.applyCoreResource('spending', null);
  document.getElementById('spending-table').replaceChildren();
  document.getElementById('spending-cards').replaceChildren();
  document.getElementById('spending-year-select').innerHTML = '<option value="">無資料</option>';
});

// Nothing to show yet, or it could not be read: one card says so.
function clearSpending(card) {
  spendingShown = false;
  appCharts.dropCharts('spending', 'spendingYearly');
  document.getElementById('spending-table').replaceChildren();
  document.getElementById('spending-cards').innerHTML = `<div class="card">${card}</div>`;
}

async function loadSpendingData() {
  if (spendingLoadPending) return;
  const session = appSession.captureAuthSession();
  const requestId = spendingLoadRequests.begin();
  spendingLoadPending = true;
  try {
    const summary = await appApi.apiGet('/spending/summary');
    await new Promise(appShell.afterPress);
    if (!appSession.isCurrentAuthSession(session) || !spendingLoadRequests.owns(requestId)) return;
    appResources.applyCoreResource('spending', summary);  // rejects a malformed summary (SPEC-094)
    if (document.querySelector('.tab-panel.active')?.dataset.panel === 'shoes') renderSpendingCharts();
    else appShell.markPanelStale('shoes');
  } catch (error) {
    await new Promise(appShell.afterPress);
    if (error.name === 'AbortError' || !appSession.isCurrentAuthSession(session) || !spendingLoadRequests.owns(requestId)) return;
    appShell.markPanelStale('shoes');
    clearSpending(`<div class="card-sub">支出載入失敗：${esc(error.message)}</div><button class="btn btn-edit" data-click="load-spending">重試</button>`);
  } finally {
    if (spendingLoadRequests.owns(requestId)) spendingLoadPending = false;
  }
}

// Spending summaries, charts, and detail table.
function renderSpendingCharts() {
  if (!coreData.spendingSummary) {
    if (!spendingShown) clearSpending('<div class="card-sub">支出載入中…</div>');
    loadSpendingData();
    return;
  }
  renderSpendingCards();
  populateSpendingYearSelect();
  renderSpendingChart();
  renderSpendingYearlyChart();
  renderSpendingTable();
  spendingShown = true;
}

function populateSpendingYearSelect() {
  const sel = document.getElementById('spending-year-select');
  const years = [...new Set(coreData.monthlySpending.map(m => m.year))].sort((a, b) => b - a);
  if (years.length === 0) {
    sel.innerHTML = '<option value="">無資料</option>';
    selectedSpendingYear = null;
    return;
  }
  if (!selectedSpendingYear || !years.includes(selectedSpendingYear)) {
    selectedSpendingYear = years[0];
  }
  sel.innerHTML = years.map(y => `<option value="${y}" ${y === selectedSpendingYear ? 'selected' : ''}>${y} 年</option>`).join('');
}

function onSpendingYearChange() {
  const sel = document.getElementById('spending-year-select');
  selectedSpendingYear = parseInt(sel.value, 10) || null;
  renderSpendingChart();
}

function renderSpendingCards() {
  const summary = coreData.spendingSummary;
  const start = appDates.calendarMonthParts(summary.start_month);
  const highest = summary.highest_month;
  const spanLabel = start ? `從 ${start.year}/${String(start.month).padStart(2, '0')} 到今月，共 ${summary.month_span} 個月` : '無購買紀錄';
  const cards = [
    { label: '總花費', value: fmtMoney(summary.total_paid), sub: '買價總和' },
    { label: '原價總和', value: fmtMoney(summary.total_original), sub: '原始價格' },
    { label: '省下金額', value: fmtMoney(summary.savings), sub: '總折扣' },
    { label: '平均折數', value: summary.average_discount_percent === null ? '—' : Number(summary.average_discount_percent).toFixed(1) + '%', sub: `${fmtMoney(summary.total_paid)} / ${fmtMoney(summary.total_original)}` },
    { label: '平均月支出', value: fmtMoney(summary.average_monthly_paid), sub: spanLabel },
    { label: '最高支出月', value: fmtMoney(highest?.total_paid || 0), sub: highest ? `${highest.year}/${String(highest.month).padStart(2, '0')}` : '無' },
  ];
  document.getElementById('spending-cards').innerHTML = cards.map(card =>
    `<div class="card"><div class="card-label">${card.label}</div><div class="card-value">${card.value}</div><div class="card-sub">${card.sub}</div></div>`
  ).join('');
}

function _spendingMonthMap(year) {
  // Build label/data arrays for all 12 months of the given year, filling 0
  const labels = Array.from({length: 12}, (_, i) => (i + 1) + ' 月');
  const paid = Array(12).fill(0);
  coreData.monthlySpending.forEach(m => {
    if (m.year === year) {
      paid[m.month - 1] = m.total_paid;
    }
  });
  return { labels, paid };
}

function renderSpendingChart() {
  appCharts.dropCharts('spending');

  const sel = document.getElementById('spending-year-select');
  const year = parseInt(sel.value, 10);
  if (!year) return;

  const textColor = getThemeColor('--text-dim', '#8b8d9a');
  const gridColor = getThemeColor('--chart-grid', '#f1f5f9');

  const { labels, paid } = _spendingMonthMap(year);

  appCharts.drawChart('spending', 'chart-spending', {
    type: 'bar',
    data: {
      labels,
      datasets: [{
        label: '花費',
        data: paid,
        backgroundColor: getThemeColor('--chart-2', '#2fd8f0'),
        borderRadius: 4,
      }],
    },
    options: {
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: ctx => fmtMoney(ctx.raw),
          },
        },
      },
      responsive: true,
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: textColor, font: { size: 11 } },
        },
        y: {
          grid: { color: gridColor },
          ticks: { color: textColor, callback: v => '$' + v },
          beginAtZero: true,
        },
      },
    },
  });
}

function renderSpendingYearlyChart() {
  appCharts.dropCharts('spendingYearly');
  if (coreData.monthlySpending.length === 0) return;

  const textColor = getThemeColor('--text-dim', '#8b8d9a');
  const gridColor = getThemeColor('--chart-grid', '#f1f5f9');

  const yearMap = new Map();
  coreData.monthlySpending.forEach(m => {
    if (!yearMap.has(m.year)) yearMap.set(m.year, { paid: 0 });
    yearMap.get(m.year).paid += m.total_paid;
  });
  const years = [...yearMap.keys()].sort((a, b) => a - b);
  const paidTotals = years.map(y => yearMap.get(y).paid);

  appCharts.drawChart('spendingYearly', 'chart-spending-yearly', {
    type: 'bar',
    data: {
      labels: years.map(String),
      datasets: [{
        label: '年度花費',
        data: paidTotals,
        backgroundColor: getThemeColor('--chart-2', '#2fd8f0'),
        borderRadius: 4,
      }],
    },
    options: {
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: ctx => fmtMoney(ctx.raw),
          },
        },
      },
      responsive: true,
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: textColor },
        },
        y: {
          grid: { color: gridColor },
          ticks: { color: textColor, callback: v => '$' + v },
          beginAtZero: true,
        },
      },
    },
  });
}

function renderSpendingTable() {
  const tbody = document.getElementById('spending-table');
  const allShoes = [...coreData.shoes, ...coreData.retiredShoes].sort(byDate);
  tbody.innerHTML = allShoes.map(s => {
    const discount = s.discount_percent === null || s.discount_percent === undefined ? '—' : s.discount_percent.toFixed(1) + '%';
    const status = s.is_retired ? '已退役' : '使用中';
    return `<tr>
      <td>${esc(s.date.replace(/-/g, '/'))}</td>
      <td>${esc(s.brand)}</td>
      <td>${esc(s.model)}</td>
      <td>${esc(s.size || '—')}</td>
      <td class="numeric">${fmtMoney(s.price)}</td>
      <td class="numeric">${fmtMoney(s.orig_price)}</td>
      <td class="numeric">${discount}</td>
      <td>${esc(shoeFormat.shoeCategories(s).join(', ') || '未分類')}</td>
      <td>${status}</td>
    </tr>`;
  }).join('');
}


// ====== Init ======

// SPEC-101: spending lives at the bottom of the shoes tab.
appFeatures.registerPanel('shoes', { render: () => renderSpendingCharts() });

// SPEC-106: invalidating spending drops the loaded summary and any read in flight.
appResources.registerResourceCache('spending', () => {
  appResources.applyCoreResource('spending', null); spendingLoadRequests.invalidate(); spendingLoadPending = false;
});

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'load-spending': () => loadSpendingData(),
  },
  change: {
    'spending-year': () => onSpendingYearChange(),
  },
});
