// Resource ownership and caches are independent of DOM, transport and auth storage.
function dataRefreshPolicy(mutation) {
  const policies = { shoe: ['shoes'],
    run: ['shoes', 'monthly', 'runs'], strava: ['shoes', 'monthly', 'runs'] };
  if (mutation && !policies[mutation]) throw new Error('Unknown mutation: ' + mutation);
  return { resources: [...(policies[mutation] || ['shoes', 'monthly', 'runs', 'goal'])],
    history: !mutation || mutation === 'strava' };
}

// The derived caches that newly accepted core data makes out of date.
function staleCaches(accepted, mutation) {
  const names = new Set();
  for (const { status, resource } of accepted) {
    if (status !== 'fulfilled') continue;
    if (resource === 'shoes') {
      names.add('dashboard');
      if (!mutation || mutation === 'shoe') names.add('spending');
    }
    if (resource === 'runs' || resource === 'goal') { names.add('goal'); names.add('dashboard'); }
    if (resource === 'runs') names.add('annual');
  }
  return names;
}

// onErrors(failed) hears whether any read is still failed each time that can have changed. A reader
// that shows its own message passes ownMessage, and its failure is only in getError() (SPEC-184).
export function createResourceStore({ session, onErrors = () => {} }) {
  const records = new Map(), errors = new Map(), cacheHooks = new Map();
  let epoch = 0;
  const current = result => result && result.ticket.epoch === epoch
    && records.get(result.resource) === result.ticket && session.current(result.ticket.session);
  function invalidate(resources) {
    for (const resource of resources) { records.delete(resource); errors.delete(resource); }
    onErrors(hasErrors());
  }
  const hasErrors = () => [...errors.values()].some(entry => !entry.ownMessage && session.current(entry.session));
  function read(resource, { key = '', loader, refresh = true, ownMessage = false }) {
    const previous = records.get(resource);
    if (previous?.key === key && session.current(previous.session)) {
      if (previous.pending) return previous.pending;
      if (!refresh && previous.result?.status === 'fulfilled') return Promise.resolve(previous.result);
    }
    const ticket = { key, epoch, session: session.capture(), consumed: false };
    records.set(resource, ticket);
    // Deferring loader also coalesces calls made in the same synchronous turn.
    const promise = Promise.resolve().then(() => {
      // Dispatch in the same captured session even when auth changes before
      // this microtask. A discarded read must never borrow a new account token.
      if (ticket.epoch !== epoch || records.get(resource) !== ticket || !session.current(ticket.session)) {
        throw Object.assign(new Error('Resource owner expired'), { name: 'AbortError' });
      }
      return loader();
    }).then(
      value => ({ resource, key, ticket, status: 'fulfilled', value }),
      error => ({ resource, key, ticket, status: 'rejected', error }),
    ).then(result => {
      ticket.pending = null;
      ticket.result = result;
      if (current(result)) {
        if (result.status === 'rejected') errors.set(resource, { session: ticket.session, error: result.error, ownMessage });
        else errors.delete(resource);
        onErrors(hasErrors());
      }
      return result;
    });
    ticket.pending = promise;
    return promise;
  }
  return Object.freeze({
    read, current, invalidate, policy: dataRefreshPolicy,
    // The read of a resource that is still under way, or null.
    pending(resource) {
      const ticket = records.get(resource);
      return (ticket && session.current(ticket.session) && ticket.pending) || null;
    },
    peek(resource) {
      const result = records.get(resource)?.result;
      return result?.status === 'fulfilled' && current(result) ? result.value : undefined;
    },
    async refresh(mutation, readers, keys = {}, onResult = () => {}) {
      const policy = dataRefreshPolicy(mutation);
      if (mutation) invalidate(policy.resources);
      return Promise.all(policy.resources.map(resource => read(resource, {
        key: keys[resource] || '', loader: readers[resource],
      }).then(result => { onResult(result); return result; })));
    },
    accept(results, mutation = null) {
      const accepted = results.filter(result => current(result) && !result.ticket.consumed);
      for (const result of accepted) result.ticket.consumed = true;
      for (const name of staleCaches(accepted, mutation)) cacheHooks.get(name)?.();
      return accepted;
    },
    hasErrors,
    getError(resource) {
      const entry = errors.get(resource);
      return entry && session.current(entry.session) ? entry.error : undefined;
    },
    registerCache(name, invalidateCache) { cacheHooks.set(name, invalidateCache); },
    reset() { epoch++; records.clear(); errors.clear(); onErrors(false); },
  });
}
