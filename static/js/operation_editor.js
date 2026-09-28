/* The operation editor's instructions box: autosave, and the `{{` picker.
 *
 * Autosave posts `markdown` — OperationService.autosave derives body_html
 * and re-attaches every {{tool:slug}} / {{knowledge:slug}} it finds
 * (sync_references), so writing a reference is the same act as attaching
 * the tool, which is the whole point of the syntax (see agents/operations.py).
 *
 * The picker only offers what item 9's feedback asked for: the tools and
 * knowledge already enabled on *this* operation (the pane beside the editor,
 * `data-references` filtered to `on: true`), not the org's whole catalogue —
 * typing {{ while writing this operation's own instructions should suggest
 * what it can already reach, not everything that exists.
 */
(function () {
  'use strict';

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  document.addEventListener('DOMContentLoaded', function () {
    var editor = document.querySelector('[data-editable]');
    if (!editor) return;

    var saveUrl = editor.dataset.saveUrl || '';
    var refs = [];
    try {
      refs = JSON.parse(editor.dataset.references || '[]').filter(function (r) { return r.on; });
    } catch (e) { refs = []; }

    var picker = null;

    function closePicker() {
      if (picker) { picker.remove(); picker = null; }
    }

    function addSection(title, rows) {
      if (!rows.length) return;
      var heading = document.createElement('p');
      heading.className = 'm-0 px-3 pb-1 pt-2 text-label font-medium uppercase tracking-[0.06em] text-faint';
      heading.textContent = title;
      picker.appendChild(heading);
      rows.forEach(function (ref) {
        var item = document.createElement('button');
        item.type = 'button';
        item.className = 'flex h-8 w-full items-center gap-2 whitespace-nowrap border-0 bg-transparent px-3 text-left text-body text-text hover:bg-surface-subtle';
        item.textContent = ref.name;
        item.addEventListener('mousedown', function (event) {
          event.preventDefault();
          insertReference(ref);
        });
        picker.appendChild(item);
      });
    }

    function openPicker(rect) {
      closePicker();
      picker = document.createElement('div');
      picker.setAttribute('role', 'listbox');
      picker.setAttribute('aria-label', 'Reference a tool or knowledge');
      picker.className = 'fixed z-50 w-[240px] max-h-[240px] overflow-y-auto rounded-control border border-border bg-surface py-1.5 shadow-lg scroll-thin';
      picker.style.left = rect.left + 'px';
      picker.style.top = (rect.bottom + 4) + 'px';

      var tools = refs.filter(function (r) { return r.kind === 'tool'; });
      var knowledge = refs.filter(function (r) { return r.kind === 'knowledge'; });
      addSection('Tools', tools);
      addSection('Knowledge', knowledge);
      if (!tools.length && !knowledge.length) {
        var empty = document.createElement('p');
        empty.className = 'm-0 px-3 py-2 text-small text-muted';
        empty.textContent = 'No tools or knowledge enabled on this operation yet.';
        picker.appendChild(empty);
      }
      document.body.appendChild(picker);
    }

    function insertReference(ref) {
      var selection = window.getSelection();
      if (selection.rangeCount) {
        var range = selection.getRangeAt(0);
        var node = range.startContainer;
        if (node.nodeType === Node.TEXT_NODE) {
          var text = node.textContent;
          var idx = text.slice(0, range.startOffset).lastIndexOf('{{');
          if (idx !== -1) {
            var before = text.slice(0, idx);
            var after = text.slice(range.startOffset);
            var token = '{{' + ref.kind + ':' + ref.slug + '}} ';
            node.textContent = before + token + after;
            var newRange = document.createRange();
            newRange.setStart(node, (before + token).length);
            newRange.collapse(true);
            selection.removeAllRanges();
            selection.addRange(newRange);
          }
        }
      }
      closePicker();
      editor.focus();
      scheduleSave();
    }

    editor.addEventListener('keyup', function () {
      var selection = window.getSelection();
      if (!selection.rangeCount) { closePicker(); return; }
      var range = selection.getRangeAt(0);
      var node = range.startContainer;
      if (node.nodeType !== Node.TEXT_NODE) { closePicker(); return; }
      var before = node.textContent.slice(0, range.startOffset);
      if (before.slice(-2) === '{{') {
        var rect = range.getClientRects()[0] || node.parentElement.getBoundingClientRect();
        openPicker(rect);
      } else {
        var lastOpen = before.lastIndexOf('{{');
        if (lastOpen === -1 || before.slice(lastOpen).indexOf('}}') !== -1) closePicker();
      }
    });

    document.addEventListener('mousedown', function (event) {
      if (picker && !picker.contains(event.target) && event.target !== editor) closePicker();
    });

    var saveTimer = null;
    function scheduleSave() {
      if (saveTimer) clearTimeout(saveTimer);
      saveTimer = setTimeout(save, 700);
    }
    function save() {
      if (!saveUrl) return;
      fetch(saveUrl, {
        method: 'POST',
        headers: { 'X-CSRFToken': csrfToken(), 'Content-Type': 'application/x-www-form-urlencoded' },
        body: 'markdown=' + encodeURIComponent(editor.innerText),
      });
    }
    editor.addEventListener('input', scheduleSave);
    editor.addEventListener('blur', save);
  });
})();
