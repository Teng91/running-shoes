// Authenticated HTTP helpers shared by feature modules.
const API_BASE = window.location.origin + '/api';
const authenticatedResponses = new WeakMap();
const JSON_TIMEOUT_MS = 20_000;
// Files are up to 10 MB, so uploads and downloads get longer than a JSON answer.
const TRANSFER_TIMEOUT_MS = 90_000;
const activeHttpRequests = new Set();
// SPEC-135: a request in flight postpones an automatic update (SPEC-059).
appFeatures.registerBusyCheck(() => activeHttpRequests.size > 0);
const mutationKeys = new Map();
function newOperationKey() {
  return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}-${Math.random()}`;
}
function mutationRequest(url, method, body, suppliedKey) {
  const fingerprint = JSON.stringify([appSession.captureAuthSession().generation, url, method, body, suppliedKey || null]);
  if (!mutationKeys.has(fingerprint)) mutationKeys.set(fingerprint, suppliedKey || newOperationKey());
  return { fingerprint, key: mutationKeys.get(fingerprint) };
}
appFeatures.registerFeatureReset('http-requests', () => {
  for (const controller of activeHttpRequests) controller.abort();
  mutationKeys.clear();
});

// The job reads the body too: once it settles, the timer stops, sign-out no longer cancels the request
// and an automatic update no longer waits for it (#282).
async function withRequestDeadline(job, { signal, timeoutMs = JSON_TIMEOUT_MS } = {}) {
  const controller = new AbortController();
  activeHttpRequests.add(controller);
  let timer, abort;
  const cancelled = new Promise((_, reject) => {
    abort = () => reject(controller.signal.reason || new DOMException('請求已取消', 'AbortError'));
    controller.signal.addEventListener('abort', abort, { once: true });
  });
  const forward = () => controller.abort(signal.reason);
  signal?.addEventListener('abort', forward, { once: true });
  if (signal?.aborted) forward();
  timer = setTimeout(() => {
    const error = new Error('連線逾時，請重試。若剛才正在儲存，請沿用原表單重試以確認結果。');
    error.name = 'TimeoutError';
    controller.abort(error);
  }, timeoutMs);
  try {
    const pending = controller.signal.aborted ? Promise.reject(controller.signal.reason) : job(controller.signal);
    return await Promise.race([cancelled, pending]);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', forward);
    controller.signal.removeEventListener('abort', abort);
    activeHttpRequests.delete(controller);
  }
}

// A connection that fails rejects with a TypeError whose text is the browser's own English ("Failed to
// fetch", "Load failed"). It stays a TypeError, which the GET retry and the streams look for.
async function fetchResponse(url, options) {
  try {
    return await fetch(url, options);
  } catch (error) {
    throw error.name === 'TypeError' ? new TypeError('無法連線到伺服器，請檢查網路後重試。', { cause: error }) : error;
  }
}

async function authRequest(url, options) {
  return withRequestDeadline(async signal => {
    const response = await fetchResponse(url, { ...options, signal });
    let body = {};
    try { body = await response.json(); } catch (error) {
      if (signal.aborted) throw signal.reason;
      if (response.ok) throw new Error('登入服務回傳格式錯誤，請稍後重試。');
    }
    return { ok: response.ok, status: response.status, json: async () => body };
  }, { signal: options.signal });
}

async function authenticatedFetch(url, options = {}) {
  const session = appSession.captureAuthSession();
  let response;
  try {
    response = await fetchResponse(url, options);
  } catch (error) {
    appSession.requireAuthSession(session);
    throw error;
  }
  appSession.requireAuthSession(session);
  if (response.status === 401) {
    // This response is already complete; let its explicit 401 error win over
    // session teardown, which cancels all other pending requests.
    for (const controller of activeHttpRequests) {
      if (controller.signal === options.signal) activeHttpRequests.delete(controller);
    }
    // SPEC-108: app-auth.js signs out (synchronously) when it hears this.
    window.dispatchEvent(new Event('auth-session-expired'));
    const error = new Error('登入已過期，請重新登入。');
    error.status = 401;
    throw error;
  }
  authenticatedResponses.set(response, session);
  return response;
}

async function readAuthenticatedBody(response, method = 'json') {
  const session = authenticatedResponses.get(response);
  appSession.requireAuthSession(session);
  let body;
  try {
    body = await response[method]();
  } catch (error) {
    appSession.requireAuthSession(session);
    throw error;
  }
  appSession.requireAuthSession(session);
  return body;
}

// The session an authenticated response was fetched in, so a stream can keep checking it.
function responseSession(response) {
  return authenticatedResponses.get(response);
}

async function readAuthenticatedError(response) {
  try {
    return await readAuthenticatedBody(response);
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    return {};
  }
}

function authHeaders() {
  const headers = { 'Content-Type': 'application/json' };
  const { token } = appSession.captureAuthSession();
  if (token) headers['Authorization'] = 'Bearer ' + token;
  return headers;
}

// SPEC-180: a 422 lists the refused fields in pydantic's English. Name each field and the limit it
// broke in Chinese; what no rule below knows still reads as a sentence, never as English.
// unit_tests/fixtures/refused_fields.json ties these patterns to the backend's own messages.
const FIELD_LABELS_ZH = {
  username: '帳號', password: '密碼', old_password: '密碼', new_password: '密碼',
  brand: '品牌', model: '鞋款', date: '日期', size: '尺寸', price: '買價', orig_price: '原價',
  mileage: '跑鞋里程', expected_mileage: '預期里程', categories: '用途',
  km: '距離', duration_seconds: '跑步時間', monthly_km: '每月目標', start_year: '開始年份',
  race_name: '比賽名稱', race_date: '比賽日期', distance_km: '比賽距離', target_seconds: '目標時間',
  reference_distance_km: '參考成績距離', reference_seconds: '參考成績時間', reference_temperature_c: '當天氣溫',
  plan_weeks: '課表週數', user_message: '訊息',
};
const limitText = value => Number(value).toLocaleString('en-US');
const REFUSED_REASONS_ZH = [
  [/^Field required$/, () => '必須填寫'],
  [/at most (\d+) UTF-8 bytes/, limit => `最多 ${limit} 個位元組（約 ${Math.floor(limit / 3)} 個中文字）`],
  [/at most (\d+) characters?/, limit => `最多 ${limitText(limit)} 個字元`],
  [/at least 1 character|(?:must not|cannot) be blank/, () => '不可空白'],
  [/must be non-negative/, () => '不可為負數'],
  [/must not be in the future/, () => '不可晚於今天'],
  [/must give a pace between (\S+) and (\S+) per km/, (fastest, slowest) => `換算的配速要在每公里 ${fastest}～${slowest} 之間`],
  [/(?:greater than or equal to|must be at least) (-?[\d.]+)/, (limit, unit) => `不可小於 ${limitText(limit)}${unit}`],
  [/(?:less than or equal to|must be at most) (-?[\d.]+(?:e\+\d+)?)/, (limit, unit) => `不可大於 ${limitText(limit)}${unit}`],
  [/greater than (-?[\d.]+)/, (limit, unit) => `必須大於 ${limitText(limit)}${unit}`],
];

function refusedFieldText({ loc = [], msg = '' }) {
  // A rule over several fields has no field of its own in loc; its message starts with the one it is about.
  const named = [...loc].reverse().concat(/^Value error, (\w+) must/.exec(msg)?.[1]);
  const field = named.find(name => Object.hasOwn(FIELD_LABELS_ZH, String(name)));
  if (!field) return '輸入資料格式不正確';
  for (const [pattern, reason] of REFUSED_REASONS_ZH) {
    const match = pattern.exec(msg);
    if (match) return FIELD_LABELS_ZH[field] + reason(...match.slice(1), field.endsWith('_seconds') ? ' 秒' : '');
  }
  return FIELD_LABELS_ZH[field] + '格式不正確';
}

function refusedFieldsText(fields) {
  return [...new Set(fields.map(refusedFieldText))].join('；');
}

async function jsonRequest(url, options = {}, deadline = {}) {
  const session = appSession.captureAuthSession();
  const method = options.method || 'GET';
  for (let attempt = 0; ; attempt++) {
    try {
      return await withRequestDeadline(async signal => {
        const res = await authenticatedFetch(API_BASE + url, { ...options, signal });
        if (!res.ok) {
          const body = await readAuthenticatedError(res);
          const detail = Array.isArray(body.detail) ? refusedFieldsText(body.detail) : body.detail;
          const error = new Error(typeof detail === 'string' ? detail : `請求失敗（HTTP ${res.status}）`);
          error.status = res.status;
          error.code = body.error?.code || '';
          throw error;
        }
        return readAuthenticatedBody(res);
      }, { ...deadline, signal: options.signal });
    } catch (error) {
      if (error.status === 401) throw error;
      appSession.requireAuthSession(session);
      if (method === 'GET' && attempt === 0 && !options.signal?.aborted &&
          (error.name === 'TimeoutError' || error.name === 'TypeError' || [502, 503, 504].includes(error.status))) continue;
      throw error;
    }
  }
}

async function apiGet(url, options = {}) {
  return jsonRequest(url, { headers: authHeaders(), signal: options.signal }, options);
}

async function apiPost(url, body, options = {}) {
  const headers = authHeaders();
  const tracked = ['/runs', '/shoes'].includes(url);
  const operation = tracked ? mutationRequest(url, 'POST', body, options.idempotencyKey) : null;
  if (operation || options.idempotencyKey) headers['Idempotency-Key'] = operation?.key || options.idempotencyKey;
  const value = await jsonRequest(url, { method: 'POST', headers, body: JSON.stringify(body), signal: options.signal }, options);
  if (operation) mutationKeys.delete(operation.fingerprint);
  return value;
}

async function apiPut(url, body) {
  const operation = mutationRequest(url, 'PUT', body);
  const value = await jsonRequest(url, { method: 'PUT', headers: { ...authHeaders(), 'Idempotency-Key': operation.key }, body: JSON.stringify(body) });
  mutationKeys.delete(operation.fingerprint); return value;
}

async function apiDelete(url) {
  const operation = mutationRequest(url, 'DELETE');
  const value = await jsonRequest(url, { method: 'DELETE', headers: { ...authHeaders(), 'Idempotency-Key': operation.key } });
  mutationKeys.delete(operation.fingerprint); return value;
}

async function apiUpload(url, file, fields = {}, signal = undefined) {
  const form = new FormData();
  form.append('file', file);
  Object.entries(fields).forEach(([key, value]) => form.append(key, value));
  const headers = {};
  const { token } = appSession.captureAuthSession();
  if (token) headers['Authorization'] = 'Bearer ' + token;
  return jsonRequest(url, { method: 'POST', headers, body: form, signal }, { timeoutMs: TRANSFER_TIMEOUT_MS });
}

// SPEC-149: the transport's only name other scripts use. Features call appApi.apiGet(...) and
// friends, so app-api.js is one frozen dependency instead of fifteen bare globals; its request
// bookkeeping (activeHttpRequests, mutationKeys, authenticatedResponses) stays private to it.
const appApi = Object.freeze({
  API_BASE, TRANSFER_TIMEOUT_MS, apiGet, apiPost, apiPut, apiDelete, apiUpload, authHeaders, authRequest, authenticatedFetch,
  responseSession, jsonRequest, newOperationKey, readAuthenticatedBody, readAuthenticatedError, refusedFieldsText,
  withRequestDeadline,
});
