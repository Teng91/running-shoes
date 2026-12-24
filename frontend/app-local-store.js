// IndexedDB transactions resolve only after commit, including lease compare/update.
// Browsers may close a live connection (WebKit/iOS Safari after backgrounding or under memory
// pressure, or a versionchange); the next operation reopens instead of failing until reload.
// WebKit also reports a broken IndexedDB backend as UnknownError ("An internal error was
// encountered in the Indexed Database server"); opening or a transaction is retried once on a
// fresh connection. An aborted transaction wrote nothing, so the retry cannot apply twice.
async function openLocalWorkspaceStore() {
  // SPEC-114: one connection handle shared by the open, transaction and record steps below.
  const handle = { database: null, opening: null };
  await openWorkspaceDatabase(handle).catch(error => {
    if (!isTransientWorkspaceError(error)) throw error;
    return openWorkspaceDatabase(handle);
  });
  return workspaceStoreRecords((mode, job) => retryWorkspaceTransaction(handle, mode, job));
}

function isTransientWorkspaceError(error) {
  return error?.name === 'UnknownError';
}

async function retryWorkspaceTransaction(handle, mode, job) {
  try { return await runWorkspaceTransaction(handle, mode, job); }
  catch (error) {
    if (!isTransientWorkspaceError(error)) throw error;
    const broken = handle.database;
    handle.database = null;
    try { broken?.close(); } catch { /* already closed */ }
    return runWorkspaceTransaction(handle, mode, job);
  }
}

function openWorkspaceDatabase(handle) {
  handle.opening ||= new Promise((resolve, reject) => {
    const request = indexedDB.open('running-shoes-workspace', 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore('records', { keyPath: 'key' });
      store.createIndex('account', 'account');
    };
    let settled = false;
    const timer = setTimeout(() => { settled = true; reject(Error('本機資料庫開啟逾時')); }, 5000);
    request.onsuccess = () => { clearTimeout(timer); if (settled) request.result.close(); else { settled = true; resolve(request.result); } };
    request.onerror = () => { settled = true; clearTimeout(timer); reject(request.error); };
    request.onblocked = () => { settled = true; clearTimeout(timer); reject(Error('本機資料庫正在升級，請關閉其他舊分頁後重試')); };
  }).then(connection => {
    const forget = () => { if (handle.database === connection) handle.database = null; };
    connection.onversionchange = () => { connection.close(); forget(); };
    connection.onclose = forget;
    handle.database = connection;
    return connection;
  }).finally(() => { handle.opening = null; });
  return handle.opening;
}

async function runWorkspaceTransaction(handle, mode, job) {
  let tx;
  for (let attempt = 0; !tx; attempt++) {
    const connection = handle.database || await openWorkspaceDatabase(handle);
    try { tx = connection.transaction('records', mode); }
    catch (error) {
      // A closing connection cannot start transactions; nothing ran, so reopen and retry once.
      if (error?.name !== 'InvalidStateError' || attempt > 0) throw error;
      if (handle.database === connection) handle.database = null;
    }
  }
  return new Promise((resolve, reject) => {
    const store = tx.objectStore('records');
    let result, failure;
    tx.oncomplete = () => resolve(result);
    // Request errors bubble here while tx.error is still null; keep the cause and wait for onabort so rollback has finished.
    tx.onerror = event => { failure ||= event?.target?.error || tx.error; };
    tx.onabort = () => reject(failure || tx.error || Error('本機儲存已中止'));
    try { job(store, value => { result = value; }, error => { failure = error; tx.abort(); }); }
    catch (error) { failure = error; tx.abort(); }
  });
}

// Reads one record, applies change and lets write store the result; a throw aborts the transaction.
function changeWorkspaceRecord(store, key, change, write, done, fail) {
  const request = store.get(key);
  request.onsuccess = () => {
    try {
      const value = change(request.result);
      write(value);
      done(value);
    } catch (error) { fail(error); }
  };
}

// A queued run consumes the add-run draft it came from, in the same transaction.
function consumeRunDraft(store, account, draftId) {
  const draft = store.get([account, 'drafts', 'forms']);
  draft.onsuccess = () => {
    const record = draft.result || { key: [account, 'drafts', 'forms'], account, value: { forms: {} } };
    record.value.consumedRunDraftId = draftId;
    if (record.value.runDraftId === draftId) delete record.value.forms.run;
    store.put(record);
  };
}

function workspaceStoreRecords(transaction) {
  return Object.freeze({
    list(account, kind = null) {
      return transaction('readonly', (store, done) => {
        const request = store.index('account').getAll(account);
        request.onsuccess = () => done(request.result.filter(row => !kind || row.key[1] === kind));
      });
    },
    update(key, change) {
      return transaction('readwrite', (store, done, fail) => changeWorkspaceRecord(store, key, change, value => {
        if (value) store.put({ ...value, key, account: key[0] }); else store.delete(key);
      }, done, fail));
    },
    enqueue(key, change, draftId) {
      return transaction('readwrite', (store, done, fail) => changeWorkspaceRecord(store, key, change, value => {
        store.put({ ...value, key, account: key[0] });
        if (draftId) consumeRunDraft(store, key[0], draftId);
      }, done, fail));
    },
    move(key, change) {
      return transaction('readwrite', (store, done, fail) => changeWorkspaceRecord(store, key, change, value => {
        store.put({ ...value, account: key[0] }); store.delete(key);
      }, done, fail));
    },
    // SPEC-129: moves records of legacy partitions (isLegacy(name)) into `account` in one
    // transaction; a record the account already has wins, and leases travel with the record.
    adopt(account, isLegacy) {
      return transaction('readwrite', (store, done) => {
        const request = store.getAll();
        request.onsuccess = () => {
          const rows = request.result;
          const own = new Set(rows.filter(row => row.account === account).map(row => JSON.stringify(row.key.slice(1))));
          let moved = 0;
          for (const row of rows) {
            if (row.account === account || !isLegacy(row.account)) continue;
            const rest = JSON.stringify(row.key.slice(1));
            if (!own.has(rest)) { store.put({ ...row, key: [account, ...row.key.slice(1)], account }); own.add(rest); moved++; }
            store.delete(row.key);
          }
          done(moved);
        };
      });
    },
    clear(account, validate = () => {}) {
      return transaction('readwrite', (store, done, fail) => {
        const request = store.index('account').getAll(account);
        request.onsuccess = () => {
          try {
            validate(request.result);
            request.result.forEach(row => store.delete(row.key)); done();
          } catch (error) { fail(error); }
        };
      });
    },
  });
}
