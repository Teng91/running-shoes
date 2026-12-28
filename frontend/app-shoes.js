// SPEC-187: the last inline save of each shoe, by ID, and the version it started from. Whatever is
// edited next was drawn before that save arrived, so it waits for the save and continues from it.
const inlineSaves = new Map();

// The shoe as this page last saved it, when only its own inline saves changed the shoe since it was
// shown; null when there is none or when the shoe also changed elsewhere.
async function ownLaterSave(shoe) {
  const save = inlineSaves.get(shoe.id);
  const saved = await save?.done.catch(() => null);
  return saved && save.from <= shoe.version && shoe.version < saved.version ? saved : null;
}

// Sends an edit with the version its shoe was shown at, or with the one of this page's own later
// save. A change from elsewhere still ends in a version conflict.
function sendShoeEdit(shoe, send) {
  if (!inlineSaves.has(shoe.id)) return send(shoe.version);
  const session = captureAuthSession();
  return ownLaterSave(shoe).then(saved => {
    requireAuthSession(session);
    return send((saved || shoe).version);
  });
}

function saveInline(shoe, changes) {
  const earlier = inlineSaves.get(shoe.id);
  const save = { from: shoe.version };
  save.done = sendShoeEdit(shoe, version => {
    if (version !== shoe.version) save.from = earlier.from;
    return appApi.apiPut('/shoes/' + shoe.id, { ...changes, expected_version: version });
  });
  inlineSaves.set(shoe.id, save);
  return save.done;
}

// ====== Inline Edit (double-click) ======
// 現役與退役共用的表格內即時編輯：差別只在操作哪個陣列（arr）
async function inlineEditRow(arr, idx, field, el) {
  if (el.querySelector('.inline-input')) return;
  const operations = appForms.getFormOperations('shoes');
  const operation = operations.capture();
  const input = document.createElement('input');
  input.type = 'number';
  input.className = 'inline-input';
  input.value = arr[idx][field];
  const shoe = { ...arr[idx] };
  let committed = false;
  const editor = appInlineEdits.beginInlineEdit(el.closest('tbody').id, () => { committed = true; input.remove?.(); }, { kind: 'shoe', base: shoe, field, input });
  const commit = async () => {
    if (committed || !operations.current(operation)) return;
    committed = true;
    appInlineEdits.finishInlineEdit(editor);
    input.disabled = true;
    const val = parseFloat(input.value);
    const changed = shoe[field] == null || val !== Number(shoe[field]);
    if (Number.isFinite(val) && val >= 0 && changed) {
      try {
        await saveInline(shoe, { [field]: val });
        if (operations.current(operation)) {
          discardWorkspaceEditor('shoe', shoe.id);
          persistWorkspaceDrafts();
          await appShell.loadData({ mutation: 'shoe' });
        }
      } catch (e) {
        if (operations.current(operation) && e.name !== 'AbortError') alert(e.message || '更新失敗');
      }
    } else if (operations.current(operation)) {
      discardWorkspaceEditor('shoe', shoe.id);
      persistWorkspaceDrafts();
    }
    if (operations.current(operation)) appShell.refreshPanels('shoes');
  };
  input.addEventListener('blur', commit);
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') commit();
    if (e.key === 'Escape') { committed = true; appInlineEdits.finishInlineEdit(editor); appShell.refreshPanels('shoes'); }
  });
  el.innerHTML = '';
  el.appendChild(input);
  input.focus();
}

// ====== Shoe Category Helpers ======
function getSelectedCategories() {
  const checked = document.querySelectorAll('#f-category-group input[type="checkbox"]:checked');
  return Array.from(checked).map(cb => cb.value);
}

// ====== Modal (Shoe) ======
class ShoeModal {
  constructor() {
    this.el = document.getElementById('modal');
    this.formIds = {
      brand: 'f-brand', model: 'f-model', date: 'f-date', size: 'f-size',
      price: 'f-price', orig: 'f-orig', mileage: 'f-mileage',
      expected: 'f-expected'
    };
    this.btnDelete = document.getElementById('btn-delete');
    this.btnMove = document.getElementById('btn-move');
    this.titleEl = document.getElementById('modal-title');
    // SPEC-137: saving, deleting, moving and closing go through registerUiActions and
    // registerDialog below, like every other dialog.
  }

  // ── 公開 API ──────────────────────────────────────────────
  openForCreate() {
    this.mode = 'create';
    this.shoe = null;
    this.context = { mode: this.mode, shoe: null, session: captureAuthSession(), saving: false };
    this._resetForm();
    this._updateUI({ title: '新增跑鞋', showDelete: false, showMove: false });
    this._show();
  }

  openForEdit(shoe, isRetired) {
    this.mode = isRetired ? 'editRetired' : 'editActive';
    this.shoe = { ...shoe };
    this.context = { mode: this.mode, shoe: this.shoe, session: captureAuthSession(), saving: false };
    this._fillForm(shoe);
    this._updateUI({
      title: isRetired ? '編輯退役跑鞋' : '編輯跑鞋',
      showDelete: true,
      showMove: true,
      moveText: isRetired ? '移至現役' : '移至退役',
    });
    this.context.draftBase = this._payload();
    this._show();
    void this._followInlineSave(this.context);
  }

  // SPEC-187: a form opened while its row is still being saved shows the saved shoe once it arrives;
  // what was typed in the meantime stays.
  async _followInlineSave(context) {
    if (!inlineSaves.has(context.shoe.id)) return;
    const opened = this._formSnapshot();
    const saved = await ownLaterSave(context.shoe);
    if (!saved || this.context !== context || context.saving || !isCurrentAuthSession(context.session)) return;
    this._rebase(context, saved, opened);
    persistWorkspaceDrafts();
  }

  // ── 內部邏輯 ──────────────────────────────────────────────
  _resetForm() {
    Object.values(this.formIds).forEach(id => document.getElementById(id).value = '');
    document.getElementById('f-date').value = appCalendar.localDateISO();
    document.getElementById('f-expected').value = 800;
    // Reset category checkboxes — default to "Daily" checked
    document.querySelectorAll('#f-category-group input[type="checkbox"]')
      .forEach(cb => cb.checked = cb.value === 'Daily');
  }

  _fillForm(s) {
    Object.entries(this.formIds).forEach(([k, id]) => {
      const field = k === 'orig' ? 'orig_price' : k === 'expected' ? 'expected_mileage' : k;
      document.getElementById(id).value = s[field] ?? '';
    });
    // Check category checkboxes based on the shoe's categories
    const cats = shoeFormat.shoeCategories(s);
    document.querySelectorAll('#f-category-group input[type="checkbox"]')
      .forEach(cb => cb.checked = cats.includes(cb.value));
  }

  _updateUI({ title, showDelete, showMove, moveText }) {
    this.titleEl.textContent = title;
    this.btnDelete.hidden = !showDelete;
    this.btnMove.hidden = !showMove;
    document.getElementById('shoe-secondary-actions').hidden = !showDelete && !showMove;
    this.btnMove.textContent = moveText || '';
  }

  _setBusy(busy) {
    this.saving = busy;
    this.el.querySelector('.btn-primary').disabled = busy;
    this.btnDelete.disabled = busy;
    this.btnMove.disabled = busy;
  }

  _show() { this._setBusy(false); this.el.classList.add('active'); }
  close() { this.context = null; this._setBusy(false); this.el.classList.remove('active'); this.shoe = null; }

  _canSubmit(context) {
    return context && !context.saving && isCurrentAuthSession(context.session);
  }

  async _mutate(context, request, errorMessage, acknowledged = null, { forceClose = false } = {}) {
    const operations = appForms.getFormOperations('shoes');
    const operation = operations.begin(context, this._formSnapshot());
    if (!operation) return;
    context.saving = true;
    this._setBusy(true);
    try {
      const saved = await request();
      if (!operations.owns(context, operation)) return;
      const baseline = acknowledged || operation.form;
      if (this.context === context && (forceClose || (appForms.matchesForm(baseline.fields)
          && JSON.stringify(getSelectedCategories()) === baseline.categories))) {
        discardWorkspaceEditor('shoe', context.mode === 'create' ? null : context.shoe?.id);
        this.close();
      }
      if (this.context === context && saved?.version !== undefined) {
        this._rebase(context, saved, baseline);
      }
      persistWorkspaceDrafts();
      await appShell.loadData({ mutation: 'shoe' });
    } catch (error) {
      if (this.context === context && operations.owns(context, operation) && error.name !== 'AbortError') {
        alert(error.message || errorMessage);
      }
    } finally {
      context.saving = false;
      if (operations.finish(context, operation) && this.context === context) this._setBusy(false);
    }
  }

  _rebase(context, saved, submitted) {
    const draft = this._formSnapshot();
    const dirtyFields = Object.keys(draft.fields).filter(id => draft.fields[id] !== submitted.fields[id]);
    const dirtyCategories = draft.categories !== submitted.categories;
    context.shoe = this.shoe = { ...saved };
    // A create form retained for the next shoe remains a create form.
    if (context.mode === 'create') return;
    const retired = Boolean(saved.is_retired);
    context.mode = this.mode = retired ? 'editRetired' : 'editActive';
    this._fillForm(saved);
    this._updateUI({ title: retired ? '編輯退役跑鞋' : '編輯跑鞋', showDelete: true, showMove: true,
      moveText: retired ? '移至現役' : '移至退役' });
    context.draftBase = this._payload();
    for (const id of dirtyFields) document.getElementById(id).value = draft.fields[id];
    if (dirtyCategories) {
      const categories = JSON.parse(draft.categories);
      document.querySelectorAll('#f-category-group input[type="checkbox"]')
        .forEach(checkbox => checkbox.checked = categories.includes(checkbox.value));
    }
  }

  _formSnapshot() {
    return { fields: appForms.readForm(Object.values(this.formIds)), categories: JSON.stringify(getSelectedCategories()) };
  }

  _payload() {
    const get = id => document.getElementById(id).value;
    const num = id => parseFloat(get(id)) || 0;
    return {
      brand: get('f-brand').trim(),
      model: get('f-model').trim(),
      date: get('f-date'),
      size: get('f-size').trim(),
      price: num('f-price'),
      orig_price: num('f-orig'),
      mileage: num('f-mileage'),
      expected_mileage: num('f-expected'),
      categories: getSelectedCategories(),
      is_retired: this.mode === 'editRetired'
    };
  }

  async submit() {
    const context = this.context;
    if (!this._canSubmit(context)) return;
    const data = this._payload();
    if (!data.brand || !data.model || !data.date) return alert('請填寫品牌、鞋款、日期');
    return this._mutate(context, () => {
      if (context.mode === 'create') return appApi.apiPost('/shoes', data);
      const changes = Object.fromEntries(Object.entries(data).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify((context.draftBase || context.shoe)[key])));
      return sendShoeEdit(context.shoe, version => appApi.apiPut('/shoes/' + context.shoe.id, { ...changes, expected_version: version }));
    }, '儲存失敗');
  }

  async delete() {
    const context = this.context;
    if (!this._canSubmit(context) || !context.shoe) return;
    const shoe = context.shoe;
    if (!confirm(`確定刪除 ${shoe.brand} ${shoe.model}？跑步紀錄會保留；誤刪可到「資料與同步」的異動歷史復原。`)) return;
    return this._mutate(
      context,
      () => sendShoeEdit(shoe, version => appApi.apiDelete('/shoes/' + shoe.id + '?expected_version=' + (version || 0))),
      '刪除失敗',
      null,
      { forceClose: true },
    );
  }

  async move() {
    const context = this.context;
    if (!this._canSubmit(context) || !context.shoe) return;
    const shoe = context.shoe;
    const targetRetired = context.mode === 'editActive';
    if (!confirm(`確定要移至${targetRetired ? '退役' : '現役'}？`)) return;
    // Movement acknowledges only lifecycle fields; unsaved descriptive fields retain
    // their original baseline, including edits made before clicking Move.
    const baseline = this._formSnapshot();
    for (const [name, id] of Object.entries(this.formIds)) {
      const key = ({ orig: 'orig_price', expected: 'expected_mileage' })[name] || name;
      baseline.fields[id] = String(context.draftBase[key] ?? '');
    }
    baseline.categories = JSON.stringify(context.draftBase.categories);
    return this._mutate(context, () => sendShoeEdit(shoe, version => appApi.apiPut('/shoes/' + shoe.id,
      { is_retired: targetRetired, expected_version: version })), '移動失敗', baseline);
  }
}

// 初始化一次
const shoeModal = new ShoeModal();
registerFeatureReset('shoe-editor', () => { shoeModal.close(); inlineSaves.clear(); });

// 給舊呼叫處用的精簡 wrapper
function openAddModal()      { shoeModal.openForCreate(); }
// SPEC-186: a button's index is the row as it was drawn; the form opens with that shoe's newest data,
// which may have arrived since (during this very press, after an inline edit of the same row).
function shoeInRow(table, shoes, i) {
  const drawn = (appInlineEdits.inlineTableRows.get(table) || shoes)[i];
  return shoes.find(shoe => shoe.id === drawn?.id) || drawn;
}
function openEditModal(i)    { shoeModal.openForEdit(shoeInRow('shoe-table', coreData.shoes, i), false); }
function openRetiredEditModal(i) { shoeModal.openForEdit(shoeInRow('retired-table', coreData.retiredShoes, i), true); }
function closeModal()        { shoeModal.close(); }

// SPEC-107: an open shoe form is saved as a workspace draft and can be resumed later.
registerWorkspaceEditor('shoe', {
  capture: () => {
    if (!document.getElementById('modal').classList.contains('active') || !shoeModal.context) return null;
    return { kind: 'shoe', base: shoeModal.mode === 'create' ? null : shoeModal.context.shoe, mode: shoeModal.mode,
      values: appForms.readForm(Object.values(shoeModal.formIds)), categories: getSelectedCategories() };
  },
  resume: draft => {
    if (draft.base) shoeModal.openForEdit(draft.base, draft.base.is_retired);
    else shoeModal.openForCreate();
    if (draft.categories) document.querySelectorAll('#f-category-group input').forEach(input => { input.checked = draft.categories.includes(input.value); });
  },
});

// SPEC-135: Escape closes this dialog through the shared registry (app-lifecycle.js).
// SPEC-137: a backdrop click closes it too, as its own click handler used to.
registerDialog('modal', { close: closeModal, backdrop: true });

// SPEC-113: this feature's delegated UI actions; markup names them with data-click and the like.
registerUiActions({
  click: {
    'add-shoe': () => openAddModal(),
    'edit-shoe': element => openEditModal(Number(element.dataset.index)),
    'edit-retired-shoe': element => openRetiredEditModal(Number(element.dataset.index)),
    'close-shoe-modal': () => closeModal(),
    'delete-shoe': () => shoeModal.delete(),
    'move-shoe': () => shoeModal.move(),
  },
  submit: {
    'save-shoe': () => shoeModal.submit(),
  },
  dblclick: {
    'inline-edit': element => inlineEditRow(
      appInlineEdits.inlineTableRows.get(element.dataset.table), Number(element.dataset.index), element.dataset.field, element,
    ),
  },
});
