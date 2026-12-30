const { test, assert, fs, path, vm, htmlSource, scriptPaths, scriptSource, styleSource, source, authOperationContext, streamContext, editContext, tableHeaders, extract, featureRegistrations, transportContext } = require('./helpers.cjs');

test('startup and login show progress until the application is ready', () => {
  assert.match(htmlSource, /id="app-boot"[^>]+role="status"[^>]+aria-live="polite"/);
  assert.match(htmlSource, /id="app-boot-message">正在準備應用程式/);
  assert.match(htmlSource, /id="app-boot-retry"[^>]+hidden>重新載入/);
  assert.ok(htmlSource.indexOf('id="app-boot"') < htmlSource.indexOf('src="/vendor/chart.umd.min.js"'));
  assert.match(htmlSource, /__appBootLegacyPoll/);
  assert.match(htmlSource, /Critical startup UI must not depend[\s\S]+body \{ margin: 0; opacity: 1 !important; \}/);
  assert.match(htmlSource, /id="app-styles" rel="preload" href="\/styles\.css\?v=[^"]+" as="style"/);
  assert.match(htmlSource, /link\.dataset\.ready = 'true';\s+window\.dispatchEvent\(new Event\('appstylesready'\)\);/);
  assert.match(source, /\.app-boot\.is-hidden \{ opacity: 0; visibility: hidden/);
  assert.match(source, /@media \(prefers-reduced-motion: reduce\)/);
  assert.doesNotMatch(source, /body \{[^}]*opacity:\s*0/);

  const initSource = extract('init');
  const loginSource = extract('handleLogin') + extract('openSignedInApp');
  assert.match(initSource, /showAppView\(\{ keepBoot: true \}\)[\s\S]+await appShell\.loadData\(\);[\s\S]+hideAppBoot\(\)/);
  assert.match(loginSource, /showAppBoot\('正在登入並載入資料…'\)[\s\S]+await openSignedInApp\(authenticatedSession\);[\s\S]+await appShell\.loadData\(\);[\s\S]+hideAppBoot\(\)/);
  assert.match(source, /showAppBootError\('載入時間比預期久/);
  assert.match(source, /appFeatures\.initializeFeatureLifecycle\(\)\.then\(/);
  assert.match(source, /return init\(\);[\s\S]+\.catch\(error =>/);
});

test('the legacy boot poll waits until a view is really shown', () => {
  const script = htmlSource.match(/<script>([^<]*__appBootLegacyPoll[^<]*)<\/script>/)[1];
  const element = extra => ({ hidden: true, style: { display: '' }, dataset: {}, classList: { added: [], add(name) { this.added.push(name); }, contains: () => false }, setAttribute() {}, addEventListener() {}, textContent: '', ...extra });
  const nodes = { 'auth-view': element(), 'app-view': element(), 'app-styles': element({ dataset: { ready: 'true' } }), 'app-boot': element({ hidden: false }), 'app-boot-message': element(), 'app-boot-retry': element() };
  let poll = null, cleared = 0;
  const window = { setTimeout: () => 1, clearTimeout() {}, setInterval: fn => { poll = fn; return 2; }, clearInterval: () => { cleared++; } };
  vm.runInNewContext(script, { window, document: { getElementById: id => nodes[id] } });
  poll();
  assert.deepEqual(nodes['app-boot'].classList.added, [], 'hidden views keep the boot screen and its watchdog');
  assert.equal(cleared, 0);
  nodes['auth-view'].hidden = false;
  poll();
  assert.deepEqual(nodes['app-boot'].classList.added, ['is-hidden']);
  assert.equal(cleared, 1);
});

test('successful login and logout clear every authentication field', () => {
  const ids = [
    'login-username', 'login-password',
    'reg-username', 'reg-password', 'reg-password2',
    'account-old-password', 'account-new-password', 'account-new-password2',
  ];
  const elements = Object.fromEntries(ids.map(id => [id, { value: 'previous-user-secret' }]));
  const context = vm.createContext({ document: { getElementById: id => elements[id] } });
  vm.runInContext(`const AUTH_INPUT_IDS = ${JSON.stringify(ids)};\n${extract('resetAuthInputs')}`, context);
  context.resetAuthInputs();
  assert.deepEqual(ids.map(id => elements[id].value), ids.map(() => ''));
  assert.match(extract('clearAuth'), /resetAuthInputs\(\)/);
  for (const name of ['handleLogin', 'handleRegister']) {
    assert.match(extract(name), /setAuth\(data\.access_token, username\);[\s\S]+await openSignedInApp\(authenticatedSession\);/, name);
  }
  assert.match(extract('openSignedInApp'), /resetAuthInputs\(\)/);
  // SPEC-055 supersedes the disabled autocomplete: fields are still cleared on every
  // auth transition, and password managers may fill them on the owner's request.
  assert.match(htmlSource, /id="login-password" type="password" autocomplete="current-password"/);
});

test('mobile page gutters preserve standalone safe-area insets', () => {
  assert.match(source, /padding:\s*calc\(var\(--page-gutter\) \+ env\(safe-area-inset-top\)\)[\s\S]*max\(var\(--page-gutter\), env\(safe-area-inset-right\)\)[\s\S]*max\(var\(--page-gutter\), env\(safe-area-inset-bottom\)\)[\s\S]*max\(var\(--page-gutter\), env\(safe-area-inset-left\)\)/);
  assert.match(source, /@media \(max-width: 760px\)[\s\S]*?\.container \{ --page-gutter: 16px; \}/);
  assert.match(source, /@media \(max-width: 380px\)[\s\S]*?\.container \{ --page-gutter: 12px; \}/);
  assert.doesNotMatch(source, /@media \(max-width: (?:760|380)px\)[\s\S]*?\.container \{ padding:/);
});

test('monthly reports progressively render markdown with document styling', () => {
  assert.match(source, /class="agent-msg-content report-content"/);
  assert.match(source, /\.report-content h2 \{/);
  assert.match(source, /\.report-content blockquote \{/);
  assert.match(source, /scheduleReportMarkdown\(report\)/);
  assert.match(source, /report\.content\.classList\.add\('is-streaming'\)/);
});

test('temporary auth connectivity failures preserve the stored session', () => {
  const initSource = source.slice(source.indexOf('async function init()'), source.indexOf('\ninit();'));
  assert.match(initSource, /appApi\.authenticatedFetch\(appApi\.API_BASE \+ '\/auth\/me'/);
  assert.match(extract('authenticatedFetch'), /response\.status === 401/);
  assert.match(initSource, /catch \(error\)[\s\S]+showAppView\(\{ keepBoot: true \}\);[\s\S]+await appShell\.loadData\(\);/);
  assert.doesNotMatch(initSource.match(/catch \(error\) \{[\s\S]+?\n    \}/)[0], /clearAuth\(\)/);
});

test('monthly shoe share draws values in the doughnut without a separate legend', () => {
  assert.doesNotMatch(source, /id="chart-value-legend"/);
  assert.match(source, /id: 'shoeShareLabels'/);
  assert.match(source, /strokeText\(`\$\{km\} km`/);
  assert.match(source, /percentage\.toFixed\(1\)/);
});

test('SPEC-050 the share doughnut shows each active shoe’s 90-day monthly average and their total', () => {
  const configs = {};
  const context = vm.createContext({
    document: { getElementById: id => ({ id }) },
    shoes: [
      { id: 1, brand: 'Mizuno', model: 'Rider', monthly_km: 40, actual_monthly_km_90_days: 30 },
      { id: 2, brand: 'PUMA', model: 'Nitro', monthly_km: 10, actual_monthly_km_90_days: 12.44 },
      // No runs in 90 days (or a record cached before the field existed): no slice, planned km ignored.
      { id: 3, brand: 'Adidas', model: 'Boston', monthly_km: 30 },
    ],
    chartInstances: {}, getThemeColor: (_, fallback) => fallback, shoeColor: () => '#123456',
    progressColor: () => '#123456', fitChartLabel: label => label, registerFeatureReset() {},
    Chart: function(canvas, config) { configs[canvas.id] = config; this.destroy = () => {}; },
  });
  vm.runInContext(`${['calc', 'fmtDate'].map(extract).join('\n')}\n${fs.readFileSync('frontend/app-shoe-charts.js', 'utf8')}`, context);
  context.renderShoeTimeline = context.renderDistanceMix = () => {};
  context.renderCharts();
  const doughnut = configs['chart-value'];
  assert.deepEqual(doughnut.data.datasets[0].data, [30, 12.44, 0]);
  assert.equal(doughnut.options.plugins.tooltip.callbacks.label({ raw: 12.44 }), '近 90 天月均 12.4 km');
  const written = [];
  const ctx = { save() {}, restore() {}, fillText: text => written.push(text) };
  doughnut.plugins.find(plugin => plugin.id === 'centerText')
    .afterDraw({ ctx, chartArea: { top: 0, bottom: 200, left: 0, right: 200 } });
  assert.deepEqual(written, ['近 90 天月均', '42.4 km']);
  assert.match(htmlSource, /<h3>近 90 天月均里程佔比<\/h3><div class="chart-canvas"><canvas id="chart-value">/);
  assert.doesNotMatch(htmlSource, /月跑量佔比/);
});

test('SPEC-168 the share doughnut says a pair worn under two weeks is estimated over 14 days', () => {
  const configs = {};
  const context = vm.createContext({
    document: { getElementById: id => ({ id }) },
    shoes: [
      { id: 1, brand: 'Mizuno', model: 'Rider', actual_monthly_km_90_days: 30, forecast_source: 'recent_90_days' },
      { id: 2, brand: 'adidas', model: 'EVO SL', actual_monthly_km_90_days: 10.87, forecast_source: 'first_14_days' },
    ],
    chartInstances: {}, getThemeColor: (_, fallback) => fallback, shoeColor: () => '#123456',
    progressColor: () => '#123456', fitChartLabel: label => label, registerFeatureReset() {},
    Chart: function(canvas, config) { configs[canvas.id] = config; this.destroy = () => {}; },
  });
  vm.runInContext(`${['calc', 'fmtDate'].map(extract).join('\n')}\n${fs.readFileSync('frontend/app-shoe-charts.js', 'utf8')}`, context);
  context.renderShoeTimeline = context.renderDistanceMix = () => {};
  context.renderCharts();
  const label = configs['chart-value'].options.plugins.tooltip.callbacks.label;
  assert.equal(label({ raw: 10.87, dataIndex: 1 }), '近 90 天月均 10.9 km（未滿兩週，以 14 天估算）');
  assert.equal(label({ raw: 30, dataIndex: 0 }), '近 90 天月均 30 km');
});

test('SPEC-174 the retirement chart keeps its axis around the dates it shows, or says there are none', () => {
  const configs = {};
  const nodes = {};
  const shoe = (id, date) => ({ id, brand: 'Mizuno', model: 'Rider ' + id, forecast_retirement_date: date });
  const context = vm.createContext({
    document: { getElementById: id => (nodes[id] ||= { id }) }, shoes: [shoe(1, null)],
    chartInstances: {}, getThemeColor: (_, fallback) => fallback, shoeColor: () => '#123456',
    progressColor: () => '#123456', fitChartLabel: label => label, registerFeatureReset() {},
    Chart: function(canvas, config) { configs[canvas.id] = config; this.destroy = () => {}; },
  });
  vm.runInContext(`${['calc', 'fmtDate'].map(extract).join('\n')}\n${fs.readFileSync('frontend/app-shoe-charts.js', 'utf8')}`, context);
  context.renderShoeTimeline = context.renderDistanceMix = () => {};
  const labels = () => {
    const { x } = configs['chart-retire'].options.scales;
    const axis = {};
    x.afterBuildTicks(axis);
    assert.equal(x.min, axis.ticks[0].value);
    assert.equal(x.max, axis.ticks.at(-1).value);
    return Array.from(axis.ticks, tick => x.ticks.callback(tick.value));
  };
  context.renderCharts();
  assert.equal(configs['chart-retire'], undefined, 'no dates, no 1970 axis');
  assert.equal(nodes['retire-note'].hidden, false);
  context.coreData = { shoes: [shoe(1, null), shoe(2, '2027-01-31')] };
  context.renderCharts();
  assert.equal(nodes['retire-note'].hidden, true);
  assert.deepEqual(labels(), ['2026/12', '2027/1', '2027/2']);
  context.coreData = { shoes: [shoe(1, '2027-01-31'), shoe(2, '2030-03-01')] };
  context.renderCharts();
  const wide = labels();
  assert.ok(wide.length <= 8 && new Set(wide).size === wide.length, wide.join());
  assert.equal(wide[0], '2026/12');
  assert.ok(configs['chart-retire'].options.scales.x.max > new Date(2030, 2, 1).getTime());
});

test('run shoe distribution shows monthly percentage, mileage, and wear count', () => {
  const legend = {};
  const context = vm.createContext({
    document: { getElementById: () => legend },
    runShoe: id => ({ brand: 'Test', model: `Shoe ${id}` }),
    brandColor: () => '#123456', shoeColor: () => '#123456', esc: value => value, getThemeColor: (_name, fallback) => fallback, drawChart() {},
  });
  vm.runInContext(extract('renderRunShoeChart'), context);
  context.renderRunShoeChart(new Map([
    [1, { km: 15, count: 2 }],
    [2, { km: 5, count: 1 }],
  ]));
  assert.match(legend.innerHTML, /75\.0%<\/span><span class="run-shoe-legend-km">15\.00 km<\/span><span class="run-shoe-legend-count">2 次/);
  assert.match(legend.innerHTML, /25\.0%<\/span><span class="run-shoe-legend-km">5\.00 km<\/span><span class="run-shoe-legend-count">1 次/);
});

test('shoe analytics ignores stale responses after a second open or close', () => {
  const openAnalytics = extract('openShoeAnalytics');
  const closeAnalytics = extract('closeShoeAnalytics');
  assert.match(source, /const shoeAnalyticsRequests = appRequests\.create\(\)/);
  assert.match(openAnalytics, /const requestId = shoeAnalyticsRequests\.begin\(\)/);
  assert.match(openAnalytics, /!shoeAnalyticsRequests\.owns\(requestId\)/);
  assert.match(closeAnalytics, /shoeAnalyticsRequests\.invalidate\(\)/);
});

test('shoe analytics uses the requested six-card order without cost or reconciliation copy', () => {
  const analytics = extract('renderShoeAnalytics');
  const cards = analytics.slice(analytics.indexOf('const cards'), analytics.indexOf('const recentRows'));
  const labels = [...cards.matchAll(/label: '([^']+)'/g)].map(match => match[1]);
  assert.deepEqual(labels, ['總里程', '穿著次數', '近 30／90 天', '最後使用', '壽命進度', '預估退役']);
  assert.doesNotMatch(analytics, /每公里成本|每次穿著|日誌 .*歷史調整/);
  assert.match(analytics, /card\.sub \? `<div class="insight-card-sub">/);
});

test('unclassified shoes stay unclassified when the form is saved', () => {
  const context = vm.createContext({ document: { querySelectorAll: () => [] } });
  vm.runInContext(extract('getSelectedCategories'), context);
  assert.deepEqual(Array.from(context.getSelectedCategories()), []);
});

function loadUiActions(globals = {}) {
  const plainVm = require('node:vm');
  class Element {}
  const listeners = {};
  const context = plainVm.createContext({ Element, console, ...globals,
    document: { addEventListener: (type, listener) => { listeners[type] = listener; } } });
  // SPEC-113: the real registry, every feature's registerUiActions() statement, then the dispatcher.
  const lifecycle = fs.readFileSync('frontend/app-lifecycle.js', 'utf8').replace(/\r\n/g, '\n');
  plainVm.runInContext(`${lifecycle}\n${featureRegistrations(/^appFeatures\.registerUiActions\(/gm)}\n`
    + fs.readFileSync('frontend/app-actions.js', 'utf8') + '\nthis.UI_ACTIONS = UI_ACTIONS;', context);
  const element = (attributes, parent = null, tagName = 'BUTTON') => Object.assign(new Element(), {
    tagName, parent, dataset: attributes.dataset || {},
    getAttribute: name => attributes[name],
    closest(selector) {
      const name = selector.slice(1, -1);
      for (let node = this; node; node = node.parent) if (node.getAttribute(name) !== undefined) return node;
      return null;
    },
  });
  return { context, listeners, element };
}

test('SPEC-047 markup declares UI actions instead of inline JavaScript handlers', () => {
  const inline = /\son(?:click|dblclick|change|input|submit|keydown|keyup|focus|blur|error|load)=/g;
  // SPEC-054 moved the last exception, the stylesheet onload, into a hashed script.
  assert.deepEqual(htmlSource.match(inline) || [], []);
  assert.match(htmlSource, /<link id="app-styles" rel="preload" href="[^"]+" as="style">\n<script>/, 'the stylesheet loader runs before any application script');
  assert.equal((scriptSource.match(inline) || []).length, 0, 'generated rows declare data actions');
  assert.match(htmlSource, /getElementById\('app-boot-retry'\)\.addEventListener\('click'/, 'boot retry works without the app bundle');
});

test('SPEC-047 every declared data action has exactly one registered handler', () => {
  const { context, listeners } = loadUiActions();
  const declared = new Map();
  for (const [, type, name] of `${htmlSource}\n${scriptSource}`.matchAll(/data-(click|dblclick|change|input|submit|keydown|focusout)="([a-z-]+)"/g)) {
    declared.set(`${type}:${name}`, [type, name]);
  }
  for (const [type, name] of declared.values()) {
    assert.equal(typeof context.UI_ACTIONS[type][name], 'function', `${type}:${name} is registered`);
  }
  const registered = Object.entries(context.UI_ACTIONS).flatMap(([type, actions]) => Object.keys(actions).map(name => `${type}:${name}`));
  assert.deepEqual(registered.filter(key => !declared.has(key)), [], 'no registered action is unused');
  assert.deepEqual(Object.keys(listeners).sort(), ['change', 'click', 'dblclick', 'focusout', 'input', 'keydown', 'submit']);
});

test('SPEC-113 features register their own UI actions; duplicates fail and the table freezes', () => {
  const { context } = loadUiActions();
  assert.ok(Object.isFrozen(context.UI_ACTIONS) && Object.isFrozen(context.UI_ACTIONS.click));
  assert.throws(() => context.registerUiActions({ click: { 'late-action': () => {} } }), /already installed/);
  const plainVm = require('node:vm');
  const fresh = plainVm.createContext({});
  const lifecycle = fs.readFileSync('frontend/app-lifecycle.js', 'utf8').replace(/\r\n/g, '\n');
  plainVm.runInContext(lifecycle, fresh);
  plainVm.runInContext("registerUiActions({ click: { 'run-page': () => 1 } });", fresh);
  assert.throws(() => plainVm.runInContext("registerUiActions({ click: { 'run-page': () => 2 } });", fresh),
    /UI action click:run-page is registered twice/);
  // The dispatcher names no feature function: every handler lives with its feature.
  const dispatcher = fs.readFileSync('frontend/app-actions.js', 'utf8');
  for (const name of ['openRunModal', 'switchTab', 'handleLogin', 'sendAgentMessage', 'saveRunningGoal']) {
    assert.doesNotMatch(dispatcher, new RegExp(`\\b${name}\\(`), name);
  }
});

test('SPEC-047 delegated dispatch runs only the nearest action and owns navigation defaults', () => {
  const calls = [];
  const { listeners, element } = loadUiActions({
    selectRunCalendarDate: (date, event) => calls.push(['day', date, event.type]),
    openRunModal: id => calls.push(['run', id]),
    handleLogin: () => calls.push(['login']),
    showLoginForm: () => calls.push(['show-login']),
    sendAgentMessage: () => calls.push(['send']),
  });
  const event = (type, target, extra = {}) => {
    const value = { type, target, prevented: false, preventDefault() { this.prevented = true; }, ...extra };
    listeners[type](value);
    return value;
  };
  const day = element({ 'data-click': 'select-calendar-date', dataset: { date: '2026-11-01' } });
  const runButton = element({ 'data-click': 'open-run', dataset: { runId: '42' } }, day);
  const label = element({}, runButton, 'SPAN');
  event('click', label);
  event('click', day);
  assert.deepEqual(calls.splice(0), [['run', 42], ['day', '2026-11-01', 'click']]);

  assert.equal(event('submit', element({ 'data-submit': 'login' }, null, 'FORM')).prevented, true);
  assert.equal(event('click', element({ 'data-click': 'show-login-form' }, null, 'A')).prevented, true);
  assert.equal(event('click', element({ 'data-click': 'open-run', dataset: { runId: '7' } })).prevented, false);
  const compose = element({ 'data-keydown': 'agent-compose' }, null, 'TEXTAREA');
  assert.equal(event('keydown', compose, { key: 'Enter', shiftKey: true }).prevented, false);
  assert.equal(event('keydown', compose, { key: 'Enter', shiftKey: false }).prevented, true);
  assert.deepEqual(calls, [['login'], ['show-login'], ['run', 7], ['send']]);
});

test('SPEC-169 the cost chart names every bar by its model on whole-word lines', () => {
  const configs = {};
  const context = vm.createContext({
    document: { getElementById: id => ({ id }) },
    shoes: [
      { id: 1, brand: 'Mizuno', model: 'Wave Rider 28', price: 4000, mileage: 1000, expected_mileage: 800 },
      { id: 2, brand: 'New Balance', model: 'FuelCell Rebel v4', price: 4500, mileage: 300, expected_mileage: 600 },
      { id: 3, brand: 'New Balance', model: 'SC Elite v4', price: 7000, mileage: 200, expected_mileage: 400 },
    ],
    chartInstances: {}, getThemeColor: (_, fallback) => fallback, shoeColor: () => '#123456',
    progressColor: () => '#123456', fitChartLabel: label => label, registerFeatureReset() {}, chartFont: size => `${size}px sans-serif`,
    Chart: function(canvas, config) { configs[canvas.id] = config; this.destroy = () => {}; },
  });
  vm.runInContext(`${['calc', 'fmtDate', 'wrapChartLabel', 'shortenToWidth'].map(extract).join('\n')}\n${fs.readFileSync('frontend/app-shoe-charts.js', 'utf8')}`, context);
  context.renderShoeTimeline = context.renderDistanceMix = () => {};
  context.renderCharts();
  const cost = configs['chart-cost'];
  assert.deepEqual([...cost.data.labels], ['Mizuno Wave Rider 28', 'New Balance FuelCell Rebel v4', 'New Balance SC Elite v4']);
  const ticks = cost.options.scales.x.ticks;
  assert.equal(ticks.autoSkip, false);
  // 6 px a character; 3 bars on 340 px leave 96 px (16 characters) a line.
  const chart = { width: 340, ctx: { save() {}, restore() {}, measureText: text => ({ width: Array.from(text).length * 6 }) } };
  const label = value => [...ticks.callback.call({ chart }, value)];
  assert.deepEqual(label(0), ['Wave Rider 28']);
  assert.deepEqual(label(1), ['FuelCell Rebel', 'v4']);
  assert.deepEqual(label(2), ['SC Elite v4']);
  // Narrow screens wrap at words; a fourth line joins the third and only then shortens.
  const narrow = { ...chart, width: 120 };
  assert.deepEqual([...ticks.callback.call({ chart: narrow }, 0)], ['Wave', 'Rider', '28']);
  assert.deepEqual([...context.wrapChartLabel('Gel Nimbus 26 Lite', narrow, 30)], ['Gel', 'Nimb…', '26 L…']);
});
