// Application bootstrap; dialogs close through the registry in app-lifecycle.js (SPEC-135).

// Check stored token on load
async function init() {
  // Every new document starts at the home page, regardless of legacy saved tabs.
  resetAppLayout();
  document.getElementById('run-date').value = appCalendar.localDateISO();
  refreshDateLimits();  // every date input's max
  document.getElementById('run-month').value = appCalendar.localDateISO().slice(0, 7);
  document.getElementById('report-month').value = previousMonthValue();
  if (captureAuthSession().token) {
    const session = captureAuthSession();
    try {
      const me = await appApi.withRequestDeadline(async signal => {
        const response = await appApi.authenticatedFetch(appApi.API_BASE + '/auth/me', { headers: appApi.authHeaders(), signal });
        if (!response.ok) throw new Error('驗證服務暫時無法使用');
        return appApi.readAuthenticatedBody(response);
      });
      if (!isCurrentAuthSession(session)) return;
      showAppView({ keepBoot: true, me });
      await appShell.loadData();
      hideAppBoot();
    } catch (error) {
      if (error.name === 'AbortError' || !isCurrentAuthSession(session)) return;
      // 離線或伺服器暫時無法連線時保留 token，避免 PWA 被迫重新登入。
      console.warn('無法驗證登入狀態，保留目前工作階段:', error);
      showAppView({ keepBoot: true });
      await appShell.loadData();
      hideAppBoot();
    }
  } else {
    showLoginView();
  }
}

appFeatures.initializeFeatureLifecycle().then(() => {
  return initializeRunFeature();
}).then(() => {
  return initializeDataResources();
}).then(() => {
  return initializeStravaFeature();
}).then(() => {
  return initializeAccountRestoreFeature();
}).then(() => {
  return initializeLocalWorkspace();
}).then(() => {
  initializeDialogs();
  initializeAuthSync();
  initializeAppUpdates();
  return init();
}).catch(error => {
  console.error('應用程式初始化失敗:', error);
  showAppBootError();
});

// Back/forward cache restores a live document without running init again.
window.addEventListener('pageshow', event => {
  if (!event.persisted) return;
  resetAppLayout();
  if (captureAuthSession().token) appShell.renderActivePanel();
});
