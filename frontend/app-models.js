// Shared provider/model menus; no conversation state or Markdown.
// SPEC-174: a response that is no longer wanted (signed out, or a newer load) changes nothing.
const agentModelsRequests = appRequests.create();

appFeatures.registerFeatureReset('agent-models', () => {
  agentModelsRequests.invalidate();
  const btn = document.getElementById('agent-refresh-btn');
  if (btn) { btn.disabled = false; btn.textContent = '↻ 刷新模型列表'; }
});

async function loadAgentModels() {
  const session = appSession.captureAuthSession();
  const requestId = agentModelsRequests.begin();
  try {
    const providers = await appApi.apiGet('/agent/providers');
    if (!appSession.isCurrentAuthSession(session) || !agentModelsRequests.owns(requestId)) return;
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
      // A report being written keeps its menu locked (SPEC-192).
      modelSel.disabled = !orProv.models.length || modelSel.dataset.locked === 'true';
    }
  } catch (e) {
    if (e.name === 'AbortError' || !appSession.isCurrentAuthSession(session)) return;
    console.error('載入模型清單失敗:', e);
  }
}

async function refreshAgentModels() {
  const operations = appForms.getFormOperations('agent-models');
  const operation = operations.begin('refresh');
  if (!operation) return;
  const btn = document.getElementById('agent-refresh-btn');
  btn.disabled = true;
  btn.textContent = '⏳';
  try {
    await appApi.apiPost('/agent/models/refresh', {});
    if (!operations.owns('refresh', operation)) return;
    await loadAgentModels();
  } catch (e) {
    if (e.name === 'AbortError' || !operations.owns('refresh', operation)) return;
    alert('刷新模型列表失敗：' + e.message);
  } finally {
    if (operations.finish('refresh', operation)) {
      btn.disabled = false;
      btn.textContent = '↻ 刷新模型列表';
    }
  }
}

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
appFeatures.registerUiActions({
  click: {
    'refresh-models': () => refreshAgentModels(),
  },
});
