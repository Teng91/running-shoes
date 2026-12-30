// Preserve live table inputs across resource, theme and calendar rendering.
const inlineEditors = new Map();
const inlineTableRows = new Map();
// SPEC-135: an open inline edit postpones an automatic update (SPEC-059).
appFeatures.registerBusyCheck(() => inlineEditors.size > 0);

function beginInlineEdit(table, cancel, draft = null) {
  inlineEditors.get(table)?.cancel();
  const editor = { table, cancel, draft };
  inlineEditors.set(table, editor);
  return editor;
}

function finishInlineEdit(editor) {
  if (inlineEditors.get(editor.table) === editor) inlineEditors.delete(editor.table);
}

// SPEC-156: the draft of the first open inline edit, as the workspace saves it with the account.
function activeInlineDraft() {
  for (const editor of inlineEditors.values()) {
    if (editor.draft) return { kind: editor.draft.kind, base: editor.draft.base,
      inline: { field: editor.draft.field, value: editor.draft.input.value } };
  }
  return null;
}

function preserveInlineTable(table) {
  return inlineEditors.has(table);
}

appFeatures.registerFeatureReset('inline-editors', () => {
  for (const editor of inlineEditors.values()) editor.cancel();
  inlineEditors.clear();
  inlineTableRows.clear();
});

// SPEC-156: what other scripts use from the live tables, as one frozen namespace; the open
// editors themselves stay private to this file.
const appInlineEdits = Object.freeze({ beginInlineEdit, finishInlineEdit, preserveInlineTable, inlineTableRows, activeInlineDraft });
