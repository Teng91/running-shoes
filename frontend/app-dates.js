// Calendar dates are not UTC timestamps. Never parse YYYY-MM-DD as an instant.
let lastCalendarDay = null;
// SPEC-161: the day the drawn results follow. Clicks and opened forms move the date limits to a
// new day too, so the results keep their own day: a click after midnight never swallows the redraw.
let lastResultsDay = null;

function calendarMonthParts(value) {
  const match = /^(\d{4})-(\d{2})(?:-\d{2})?$/.exec(String(value || ''));
  return match ? { year: Number(match[1]), month: Number(match[2]) } : null;
}

// A server timestamp (an instant, not a calendar date) in the viewer's clock; shared by the
// report and history views (SPEC-134, moved from app-reports.js).
function formatLocalTimestamp(value) {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value || '');
  return parsed.toLocaleString('zh-TW', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit',
  });
}

function previousMonthValue(now = new Date()) {
  const { year, month: currentMonth } = appCalendar.appCalendarDate(now);
  const month = currentMonth - 1;
  return month === 0 ? `${year - 1}-12` : `${year}-${String(month).padStart(2, '0')}`;
}

function refreshDateLimits() {
  const today = appCalendar.localDateISO();
  ['run-date', 'edit-run-date', 'strava-start-date', 'strava-end-date'].forEach(id => {
    const input = document.getElementById(id);
    if (!input) return;
    // SPEC-184: an edited run may keep the date it has, also after the account moved to an earlier zone.
    const saved = input.dataset?.savedDate || '';
    const limit = saved > today ? saved : today;
    // SPEC-185: this runs on every press. Chromium scrolls back to a focused date field whenever
    // its limit is written, even with the same day, and the pressed button misses its click.
    if (input.max !== limit) input.max = limit;
  });
  const changed = lastCalendarDay !== null && lastCalendarDay !== today;
  lastCalendarDay = today;
  if (lastResultsDay === null) lastResultsDay = today;
  return changed;
}

// Every result that depends on the account's today (windows, streaks, days to race, plan week).
const CALENDAR_DAY_RESOURCES = Object.freeze([
  'dashboard-analytics', 'goal-progress', 'home-summary', 'race-readiness', 'race-results',
  'training-trends', 'year-review', 'shoe-timeline', 'pace-analysis',
]);

// Move the untouched default run date/month to the new calendar day; a picked date, month
// or in-progress run draft stays untouched (SPEC-017 AC-3, SPEC-147, SPEC-171).
function followCalendarDay(previous, today) {
  if (previous === null || previous === today) return;
  const hasDraft = Boolean(document.getElementById('run-km')?.value || document.getElementById('run-duration')?.value);
  if (hasDraft) return;
  const input = document.getElementById('run-date');
  if (input && input.value === previous) input.value = today;
  const month = document.getElementById('run-month');
  if (month && month.value === previous.slice(0, 7)) month.value = today.slice(0, 7);
}

function resumeCalendarDay() {
  const previous = lastResultsDay;
  refreshDateLimits();
  const changed = previous !== null && previous !== lastCalendarDay;
  lastResultsDay = lastCalendarDay;
  if (!changed) return;
  followCalendarDay(previous, lastCalendarDay);
  if (!appSession.captureAuthSession().token) return;
  // Invalidate date-based results, but leave tab, picked month, picked date and drafts alone.
  appResources.store.invalidate(CALENDAR_DAY_RESOURCES);
  appShell.refreshPanels();
  // SPEC-178: refresh server-computed 90-day shoe forecasts (and spending month span) once loaded.
  if (appResources.store.peek?.('shoes') !== undefined) void appShell.loadData?.({ mutation: 'shoe' });
}

// SPEC-147: the account's zone can move "today" (app-state.js applies it first, since its
// listener was added earlier).
window.addEventListener('account-timezone', resumeCalendarDay);

window.addEventListener('focus', resumeCalendarDay);
window.addEventListener('pageshow', event => {
  if (event.persisted) resumeCalendarDay();
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') resumeCalendarDay();
});
// Pointer/keyboard capture runs before native form validation (onsubmit is too late).
document.addEventListener('pointerdown', refreshDateLimits, true);
document.addEventListener('keydown', event => {
  if (event.key === 'Enter') refreshDateLimits();
}, true);

const appDates = Object.freeze({ calendarMonthParts, formatLocalTimestamp, previousMonthValue, refreshDateLimits });
