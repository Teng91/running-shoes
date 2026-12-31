// SPEC-127: the weekly race training plan's table rows and note, without DOM or transport.
// The backend owns every number (SPEC-119); this module only lays them out. Formatting
// helpers are injected, so the classic scripts share no new global names.

export const RACE_PLAN_PHASES = Object.freeze({ build: '累積', recovery: '恢復週', peak: '高峰', taper: '減量', race: '比賽週' });
const RACE_PLAN_STATUS = Object.freeze({ done: '達成', partial: '部分完成', missed: '未達', current: '本週', upcoming: '' });
// Mirrors backend/read_models/race_plan.{MIN,MAX}_PLAN_WEEKS (checked by unit_tests/test_race_plan.py).
const MIN_PLAN_WEEKS = 4;
const MAX_PLAN_WEEKS = 24;

const phaseName = phase => RACE_PLAN_PHASES[phase] || phase;

// SPEC-121/124: every zone with runs or a suggestion shows "actual/suggested" (e.g. 0/1, 1/0, 1/1),
// started or upcoming, so the column stays consistent.
function zoneText(week, zones, format) {
  const started = week.status !== 'upcoming';
  const parts = zones.map(zone => {
    const target = week.quality_runs?.[zone.key] || 0;
    const actual = started ? week.zone_runs?.[zone.key] || 0 : 0;
    if (!target && !actual) return '';
    const count = `${actual}/${target}`;
    const met = started && target && actual >= target ? ' race-plan-zone-met' : '';
    return `<span class="race-plan-zone${met}"><i style="background:${format.zoneColor(zone.key)}"></i>${format.esc(zone.label)} ${count}</span>`;
  });
  return parts.join('') || '—';
}

// SPEC-124: this week's suggested quality runs with their pace ranges.
function qualityText(week, zones, format) {
  const runs = zones.filter(zone => week.quality_runs?.[zone.key])
    .map(zone => `${zone.label} ${week.quality_runs[zone.key]} 次（${format.zoneRangeText(zone)}）`);
  return runs.length ? `強度建議：${runs.join('、')}，其餘輕鬆跑。` : '';
}

// SPEC-151: what each suggested run is called; quality runs use their zone's label.
const RUN_KINDS = Object.freeze({ long: '長跑', easy: '輕鬆', event: '比賽' });
const kmText = km => String(Number(km));

// Consecutive runs of the same kind and distance, so three 6 km easy runs read as one group.
function runGroups(week, zones) {
  const groups = [];
  for (const run of week.runs || []) {
    const last = groups[groups.length - 1];
    if (last && last.kind === run.kind && last.km === run.km) last.count += 1;
    else groups.push({ kind: run.kind, km: run.km, count: 1 });
  }
  return groups.map(group => ({ ...group, zone: zones.find(zone => zone.key === group.kind),
    label: RUN_KINDS[group.kind] || zones.find(zone => zone.key === group.kind)?.label || group.kind }));
}

// SPEC-151: the table's runs, e.g. 長跑 13 · 比賽配速 6 · 輕鬆 6×2.
function runsCell(week, zones, format) {
  const groups = runGroups(week, zones);
  if (!groups.length) return '—';
  return groups.map(group => format.esc(`${group.label} ${kmText(group.km)}${group.count > 1 ? `×${group.count}` : ''}`)).join(' · ');
}

// SPEC-152: race-pace and faster runs may be done as repeats.
const SPLIT_KINDS = new Set(['race', 'fast']);

// SPEC-151: this week's runs with their distances and the quality runs' pace ranges.
function runsText(week, zones, format) {
  const groups = runGroups(week, zones);
  if (!groups.length) return qualityText(week, zones, format);
  const parts = groups.map(group => {
    const split = SPLIT_KINDS.has(group.kind) ? '，可分段' : '';
    const pace = group.zone && group.kind !== 'easy' ? `（${format.zoneRangeText(group.zone)}${split}）` : '';
    return `${group.label} ${kmText(group.km)} km${pace}${group.count > 1 ? ` × ${group.count}` : ''}`;
  });
  return `本週建議跑 ${week.runs.length} 次：${parts.join('、')}。`;
}

// SPEC-123/150: a week planned from what was actually run says which way it moved.
const adjustedText = week => (week.adjusted ? '<small> · 已調降</small>' : week.raised ? '<small> · 已調升</small>' : '');

function weekRow(week, zones, format) {
  const { esc } = format;
  const started = week.status !== 'upcoming';
  const actual = started ? `${Number(week.actual_km).toFixed(1)}<small> · 最長 ${Number(week.actual_longest_km).toFixed(1)}</small>` : '—';
  const longText = week.phase === 'race' ? `比賽 ${Number(week.long_km).toFixed(1)}` : `${week.long_km}`;
  const status = RACE_PLAN_STATUS[week.status];
  return `<tr class="race-plan-${esc(week.status)}${week.phase === 'recovery' || week.phase === 'taper' ? ' race-plan-light' : ''}">
      <td>第 ${week.week} 週</td>
      <td>${esc(format.raceShortDate(week.week_start))}</td>
      <td>${esc(phaseName(week.phase))}${adjustedText(week)}</td>
      <td class="numeric">${week.km}</td>
      <td class="numeric">${esc(longText)}</td>
      <td>${runsCell(week, zones, format)}</td>
      <td class="numeric">${actual}</td>
      <td>${zoneText(week, zones, format)}</td>
      <td>${status ? `<span class="race-plan-status">${esc(status)}</span>` : ''}</td>
    </tr>`;
}

function currentText(plan, zones, format) {
  const week = plan.weeks.find(row => row.status === 'current');
  if (!week) return '';
  const left = Math.round((week.km - week.actual_km) * 10) / 10;
  const done = Number(week.actual_km).toFixed(1);
  const progress = left > 0 ? `已跑 ${done} km，還差 ${left.toFixed(1)} km` : `已跑 ${done} km，達到建議跑量`;
  const long = week.phase === 'race' ? `比賽 ${Number(week.long_km).toFixed(1)} km` : `最長一次 ${week.long_km} km`;
  return `本週是第 ${week.week} 週（${phaseName(week.phase)}）：建議 ${week.km} km、${long}，${progress}。${runsText(week, zones, format)}`;
}

// SPEC-122: the backend says which plan length or weekly base would reach the long-run threshold.
function longText(plan) {
  const options = [];
  if (plan.long_weeks_needed) options.push(`把課表拉長到 ${plan.long_weeks_needed} 週（按「調整比賽」）`);
  if (plan.long_base_needed_km) options.push(`先把平常週跑量提高到約 ${plan.long_base_needed_km} km`);
  const advice = options.length ? `${options.join('，或')}，就排得到。` : '可以考慮選較晚的比賽或較短的距離。';
  return `依目前跑量，課表最長只排到 ${plan.longest_planned_km} km，不到比賽距離 75% 的 ${Number(plan.long_threshold_km).toFixed(1)} km；${advice}`;
}

// SPEC-124/151/152: how the week's runs and the intensity column are built; a plan without
// `runs_per_week` (an older response) keeps the SPEC-124 wording.
function scheduleText(plan, easyPace) {
  const zones = '每次有填時間的路跑依平均配速歸到下方強度分布的區間。達到建議跑量與最長一次的 9 成算達成。';
  if (!plan.runs_per_week) {
    return `輕鬆跑配速 ${easyPace} 以上；強度欄是「實際／建議」次數：每週 1 次比賽配速跑，累積期跑量夠時再加 1 次更快或穩定的跑步，其餘輕鬆跑，比賽週只有比賽；${zones}`;
  }
  return `每週照課表開始前 4 週平均每週跑的次數排 ${plan.runs_per_week} 次（3～6 次）：1 次長跑、1 次比賽配速跑，`
    + '每週跑 4 次以上時，累積期跑量夠再加 1 次更快或穩定的跑步。品質跑每次約週跑量 2 成，合計最多 4 成，也不超過長跑和比賽距離；'
    + '比賽配速和更快的跑步可以分段跑，例如 1 km × 5、中間慢跑休息，但整次平均配速會變慢，強度欄可能算到較慢的區間。'
    + '剩下的平分成輕鬆跑，每次至少 3 km、不比長跑長，所以跑量少的週會少排幾次，輕鬆跑太長時會多排幾次（最多 6 次）；比賽週是比賽加輕鬆跑。'
    + `長跑與輕鬆跑配速 ${easyPace} 以上；強度欄是「實際／建議」次數，長跑算輕鬆、比賽算比賽配速；${zones}`;
}

function noteText(race, format) {
  const { plan, zones } = race;
  const date = format.raceShortDate;
  const easy = zones.find(zone => zone.key === 'easy');
  const parts = [currentText(plan, zones, format), raceOverText(race, format) || (plan.started
    ? `課表從 ${date(plan.start_date)} 開始共 ${plan.weeks_total} 週，已過 ${plan.weeks_past} 週、達成 ${plan.weeks_done} 週。`
    : `課表會從 ${date(plan.start_date)} 開始，共 ${plan.weeks_total} 週。`)];
  const floor = plan.baseline_km < 15 ? '，不到 15 km 以 15 km 起算' : '';
  parts.push(`起點是 ${date(plan.baseline_start)}–${date(plan.baseline_end)} 平均每週 ${Number(plan.baseline_km).toFixed(1)} km${floor}，每週最多加 10%，每 4 週一次恢復週，最後減量進入比賽週。`);
  parts.push(scheduleText(plan, format.paceClock(easy?.min_pace)));
  if (!plan.weeks_chosen && !plan.race_over) {
    const fromNow = Number.isFinite(plan.weeks_until_race) && plan.weeks_until_race <= MAX_PLAN_WEEKS
      ? Math.max(MIN_PLAN_WEEKS, plan.weeks_until_race) : null;
    const example = fromNow !== null && fromNow !== plan.default_weeks ? `，例如從本週開始的 ${fromNow} 週` : '';
    parts.push(`課表週數沿用${format.raceDistanceName(race.goal.distance_km)}預設的 ${plan.default_weeks} 週；`
      + `按「調整比賽」可以改成 ${MIN_PLAN_WEEKS}～${MAX_PLAN_WEEKS} 週${example}。`);
  }
  const adjusted = plan.weeks.filter(week => week.adjusted).pop();
  if (adjusted) {
    // SPEC-123: a shortfall lowers the weeks ahead; started weeks keep their targets.
    parts.push(`前兩週不到建議跑量的 6 成，第 ${adjusted.week} 週起改從實際跑量重新累積，之後的週跟著調整，已開始的週不變。`);
  }
  const raised = plan.weeks.filter(week => week.raised).pop();
  if (raised) {
    // SPEC-150: two weeks both 10% over their target raise the weeks ahead to what was run.
    parts.push(`前兩週都比建議多跑 1 成以上，第 ${raised.week} 週起改從實際跑量往上排，之後的週跟著調整，最長一次照原本慢慢加，已開始的週不變。`);
  }
  if (plan.long_below_threshold && !plan.race_over) parts.push(longText(plan));
  return parts.join('');
}

// SPEC-153: after the race the plan stays as a record until the next race is set; SPEC-155: then
// it moves to the finished races, where a kept race (`race.kept`) shows the same summary.
function raceOverText(race, format) {
  const { plan } = race;
  if (!plan.race_over) return '';
  const partial = plan.weeks.filter(week => week.status === 'partial').length;
  const partly = partial ? `、部分完成 ${partial} 週` : '';
  const next = race.kept ? ''
    : '可以在下方「比賽紀錄」記下完賽時間；按「調整比賽」改成下一場，就會排新的課表，這場比賽和課表會留在比賽紀錄。';
  return `比賽已在 ${format.raceShortDate(race.goal.race_date)} 結束：課表從 ${format.raceShortDate(plan.start_date)} 開始共 ${plan.weeks_total} 週，`
    + `達成 ${plan.weeks_done} 週${partly}。${next}`;
}

/**
 * The plan's table rows (HTML) and note (plain text) for `race` (GET /api/analytics/race).
 * `format` supplies { esc, paceClock, zoneColor, zoneRangeText, raceShortDate, raceDistanceName }.
 */
export function racePlanView(race, format) {
  if (!race?.plan) return null;
  return {
    rows: race.plan.weeks.map(week => weekRow(week, race.zones, format)).join(''),
    note: noteText(race, format),
  };
}
