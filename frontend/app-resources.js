// Compatibility bridge: native ownership/policy, legacy feature cache adapters.
let resourceStore = null;
// Native owner of the core account data (SPEC-095); created before any data arrives.
let coreDataStore = null;

async function initializeDataResources() {
  const version = document.querySelector('meta[name="app-asset-version"]').content;
  // SPEC-137: independent modules load together (the page preloads every module).
  const [{ createResourceStore }, { createCoreDataStore }] = await Promise.all([
    import('./runtime/resource-store.mjs?v=' + encodeURIComponent(version)),
    import('./runtime/core-data.mjs?v=' + encodeURIComponent(version)),
  ]);
  useCoreDataStore(createCoreDataStore());
  resourceStore = createResourceStore({ session: { capture: captureAuthSession, current: isCurrentAuthSession },
    onErrors: showDataLoadErrors });
  registerResourceCaches();
}

// Installs the store whose read-only view every script reads as `coreData`.
function useCoreDataStore(store) {
  coreDataStore = store;
  coreData = store.view;
}

// The only way data enters the core store (SPEC-094/095): a loaded resource becomes
// exactly the fields runtime/core-data.mjs returns for it.
function applyCoreResource(resource, value) {
  // A feature reset can run before initializeDataResources() installed the store: nothing to clear.
  if (!coreDataStore) return {};
  return coreDataStore.apply(resource, value);
}

registerFeatureReset('dashboard-data', () => coreDataStore?.reset());

// SPEC-106: a feature registers what invalidating one of its caches resets, when it loads;
// the hooks are installed once the store exists.
const resourceCacheHooks = [];

function registerResourceCache(name, onInvalidate) {
  resourceCacheHooks.push([name, onInvalidate]);
}

function registerResourceCaches() {
  for (const [name, onInvalidate] of resourceCacheHooks) resourceStore.registerCache(name, onInvalidate);
  resourceStore.registerCache('annual', () => {
    resourceStore.invalidate(['annual-summary', 'training-trends', 'shoe-timeline', 'pace-analysis', 'race-readiness', 'race-results', 'run-totals']);
  });
  resourceStore.registerCache('dashboard', () => {
    resourceStore.invalidate(['dashboard-analytics', 'shoe-timeline', 'home-summary', 'year-review', 'shoe-distance-mix', 'run-totals', 'personal-bests']);
  });
}

// SPEC-184: the one banner for data that could not be read, whichever feature asked for it.
function showDataLoadErrors(failed) {
  document.getElementById('data-load-error').hidden = !failed;
}

function invalidateDataResources(resources) {
  resourceStore.invalidate(resources);
}
registerFeatureReset('data-resources', () => resourceStore?.reset());

