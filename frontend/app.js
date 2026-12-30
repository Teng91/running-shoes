// Application bootstrap; dialogs close through the registry in app-lifecycle.js (SPEC-135).

// Check stored token on load
async function init() {
  // Every new document starts at the home page, regardless of legacy saved tabs.
  appAuth.resetAppLayout();
  document.getElementById('run-date').value = appCalendar.localDateISO();
  appDates.refreshDateLimits();  // every date input's max
  document.getElementById('run-month').value = appCalendar.localDateISO().slice(0, 7);
  document.getElementById('report-month').value = appDates.previousMonthValue();
  if (appSession.captureAuthSession().token) {
    const session = appSession.captureAuthSession();
    try {
      const me = await appApi.withRequestDeadline(async signal => {
        const response = await appApi.authenticatedFetch(appApi.API_BASE + '/auth/me', { headers: appApi.authHeaders(), signal });
        if (!response.ok) throw new Error('驗證服務暫時無法使用');
        return appApi.readAuthenticatedBody(response);
      });
      if (!appSession.isCurrentAuthSession(session)) return;
      appAuth.showAppView({ keepBoot: true, me });
      await appShell.loadData();
      if (appSession.isCurrentAuthSession(session)) appBoot.hideAppBoot();
    } catch (error) {
      if (error.name === 'AbortError' || !appSession.isCurrentAuthSession(session)) return;
      // 離線或伺服器暫時無法連線時保留 token，避免 PWA 被迫重新登入。
      console.warn('無法驗證登入狀態，保留目前工作階段:', error);
      appAuth.showAppView({ keepBoot: true });
      await appShell.loadData();
      if (appSession.isCurrentAuthSession(session)) appBoot.hideAppBoot();
    }
  } else {
    appAuth.showLoginView();
  }
}

appFeatures.initializeFeatureLifecycle().then(() => {
  return appBoot.initializeAppBoot();
}).then(() => {
  return init();
}).catch(error => {
  console.error('應用程式初始化失敗:', error);
  appBoot.showAppBootError();
});

// Back/forward cache restores a live document without running init again.
window.addEventListener('pageshow', event => {
  if (!event.persisted) return;
  appAuth.resetAppLayout();
  if (appSession.captureAuthSession().token) appShell.renderActivePanel();
});
