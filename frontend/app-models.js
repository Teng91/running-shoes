// Shared provider/model menus; no conversation state or Markdown.
// SPEC-174: a response that is no longer wanted (signed out, or a newer load) changes nothing.
let agentModelsRequestId = 0;
let agentModelsRefreshOp = 0;
let agentModelsRefreshActiveOp = 0;

registerFeatureReset('agent-models', () => {
  agentModelsRequestId += 1;
  agentModelsRefreshOp += 1;
  agentModelsRefreshActiveOp = 0;
  const btn = document.getElementById('agent-refresh-btn');
  if (btn) { btn.disabled = false; btn.textContent = '↻ 刷新模型列表'; }
});

async function loadAgentModels() {
  const session = captureAuthSession();
  const requestId = ++agentModelsRequestId;
  try {
    const providers = await appApi.apiGet('/agent/providers');
    if (!isCurrentAuthSession(session) || requestId !== agentModelsRequestId) return;
    const orProv = providers.find(p => p.id === 'openrouter');
    if (!orProv) return;
    for (const selectId of ['agent-model', 'report-model']) {
      const modelSel = document.getElementById(selectId);
      const previous = modelSel.value;
      modelSel.replaceChildren();
      if (orProv.models.length) {
        orProv.models.forEach((model, index) => {
          const option = document.createElement('option');
          option.value = model.id;
          option.textContent = '#' + (index + 1) + ' ' + model.display;
          modelSel.appendChild(option);
        });
        if (orProv.models.some(model => model.id === previous)) {
          modelSel.value = previous;
        }
      } else {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '今日沒有可用的熱門免費工具模型';
        modelSel.appendChild(option);
      }
      modelSel.disabled = !orProv.models.length;
    }
  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session)) return;
    console.error('載入模型清單失敗:', e);
  }
}

async function refreshAgentModels() {
  if (agentModelsRefreshActiveOp) return;
  const session = captureAuthSession();
  const op = ++agentModelsRefreshOp;
  agentModelsRefreshActiveOp = op;
  const btn = document.getElementById('agent-refresh-btn');
  btn.disabled = true;
  btn.textContent = '⏳';
  try {
    await appApi.apiPost('/agent/models/refresh', {});
    if (!isCurrentAuthSession(session) || agentModelsRefreshActiveOp !== op) return;
    await loadAgentModels();
  } catch (e) {
    if (e.name === 'AbortError' || !isCurrentAuthSession(session) || agentModelsRefreshActiveOp !== op) return;
    alert('刷新模型列表失敗：' + e.message);
  } finally {
    if (agentModelsRefreshActiveOp === op) {
      agentModelsRefreshActiveOp = 0;
      btn.disabled = false;
      btn.textContent = '↻ 刷新模型列表';
    }
  }
}

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
  click: {
    'refresh-models': () => refreshAgentModels(),
  },
});
