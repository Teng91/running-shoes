// Shared chart registry and label utilities.
// SPEC-156: the drawn charts by key. Features draw and drop their own charts through appCharts;
// only this file holds the map, and the shell drops them all when it resets rendering.
const drawnCharts = new Map();
// SPEC-051: one numeric chart face and a carbon tooltip that reads in both themes.
const CHART_FONT_FAMILY = '"DIN Alternate", Bahnschrift, "Segoe UI", system-ui, sans-serif';
if (typeof Chart !== 'undefined') {
  Chart.defaults.font.family = CHART_FONT_FAMILY;
  Object.assign(Chart.defaults.plugins.tooltip, {
    backgroundColor: 'rgba(7, 9, 12, .94)', borderColor: 'rgba(200, 255, 60, .35)', borderWidth: 1,
    titleColor: '#d7ff73', bodyColor: '#edf1f5', footerColor: '#8893a2', padding: 10, cornerRadius: 8, boxPadding: 4,
  });
}

// The canvas font of text a chart draws itself, in the same face as its axes.
function chartFont(size, weight = '') {
  return `${weight} ${size}px ${CHART_FONT_FAMILY}`.trim();
}

// Keep full data labels for tooltips; only shorten the axis presentation.
function fitChartLabel(label, chart, widthFraction) {
  const ctx = chart.ctx;
  ctx.save();
  ctx.font = chartFont(11);
  const result = shortenToWidth(ctx, String(label ?? ''), Math.min(160, chart.width * widthFraction));
  ctx.restore();
  return result;
}

// SPEC-169: an axis label as whole words on up to maxLines lines of maxWidth, so every label
// shows without an ellipsis; only a single word wider than the line is still shortened.
function wrapChartLabel(label, chart, maxWidth, maxLines = 3) {
  const ctx = chart.ctx;
  ctx.save();
  ctx.font = chartFont(11);
  const lines = [];
  for (const word of String(label ?? '').trim().split(/\s+/).filter(Boolean)) {
    const joined = lines.length ? `${lines[lines.length - 1]} ${word}` : '';
    if (joined && ctx.measureText(joined).width <= maxWidth) lines[lines.length - 1] = joined;
    else lines.push(word);
  }
  if (lines.length > maxLines) lines.splice(maxLines - 1, Infinity, lines.slice(maxLines - 1).join(' '));
  const result = lines.map(line => shortenToWidth(ctx, line, maxWidth));
  ctx.restore();
  return result;
}

function shortenToWidth(ctx, text, maxWidth) {
  if (ctx.measureText(text).width <= maxWidth) return text;
  const chars = Array.from(text);
  while (chars.length && ctx.measureText(chars.join('') + '…').width > maxWidth) chars.pop();
  return chars.join('') + '…';
}

// Draws a chart on the canvas with this ID, replacing the chart drawn under the same key. Without
// Chart.js (it failed to load) only the charts are missing: cards, notes, tables and forms around
// them still show, because no feature checks for it (SPEC-192).
function drawChart(key, canvasId, config) {
  dropCharts(key);
  if (typeof Chart === 'undefined') return null;
  const chart = new Chart(document.getElementById(canvasId), config);
  drawnCharts.set(key, chart);
  return chart;
}

function dropCharts(...keys) {
  for (const key of keys) {
    drawnCharts.get(key)?.destroy();
    drawnCharts.delete(key);
  }
}

function dropAllCharts() {
  dropCharts(...drawnCharts.keys());
}

// The charts drawn now (browser checks wait until each one has data).
function chartList() {
  return [...drawnCharts.values()];
}

// One summary card of the year review and race readiness (SPEC-105).
function reviewCard(label, value, sub = '') {
  return `<div class="review-card"><div class="review-label">${label}</div><div class="review-value">${value}</div>${sub ? `<div class="review-sub">${sub}</div>` : ''}</div>`;
}

const appCharts = Object.freeze({ drawChart, dropCharts, dropAllCharts, chartList, chartFont, fitChartLabel, wrapChartLabel, reviewCard });
