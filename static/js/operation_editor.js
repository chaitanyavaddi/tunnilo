/* The operation editor: autosave, {{ picker, toolbar, and reference chips.

 * Chips render `{{tool:slug}}` / `{{knowledge:slug}}` as dismissible pills
 * (design: Operation.dc.html). Typing `{{` opens a picker of tools already
 * added on this operation. Saving serializes chips back to tokens so
 * OperationService.sync_references still attaches what was named.
 */
(function () {
  'use strict';

  var REF_RE = /\{\{\s*(tool|knowledge)\s*:\s*([a-z0-9][a-z0-9_-]*)\s*\}\}/gi;

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  /* Exposed so an htmx soft-nav onto the editor can wire the same handlers
   * without a full page load (DOMContentLoaded already fired). */
  window.tunnelInitOperationEditor = function () {
    var editor = document.querySelector('[data-editable]');
    if (!editor || editor.dataset.opEditorReady === '1') return;
    editor.dataset.opEditorReady = '1';

    var saveUrl = editor.dataset.saveUrl || '';
    var refs = [];
    try {
      refs = JSON.parse(editor.dataset.references || '[]');
    } catch (e) { refs = []; }

    var byKey = {};
    refs.forEach(function (r) { byKey[r.kind + ':' + r.slug] = r; });

    var picker = null;

    function closePicker() {
      if (picker) { picker.remove(); picker = null; }
    }

    function chipFor(kind, slug) {
      var meta = byKey[kind + ':' + slug] || { name: slug, kind: kind, slug: slug };
      var chip = document.createElement('span');
      chip.className = 'op-ref-chip';
      chip.contentEditable = 'false';
      chip.dataset.ref = kind + ':' + slug;
      chip.setAttribute('data-kind', kind);

      var label = document.createElement('span');
      label.className = 'op-ref-chip__label';
      label.textContent = meta.name || slug;
      chip.appendChild(label);

      var dismiss = document.createElement('button');
      dismiss.type = 'button';
      dismiss.className = 'op-ref-chip__x';
      dismiss.setAttribute('aria-label', 'Remove ' + (meta.name || slug));
      dismiss.textContent = '×';
      dismiss.addEventListener('mousedown', function (event) {
        event.preventDefault();
        event.stopPropagation();
        chip.remove();
        scheduleSave();
      });
      chip.appendChild(dismiss);
      return chip;
    }

    function decorate(root) {
      var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
      var nodes = [];
      while (walker.nextNode()) nodes.push(walker.currentNode);
      nodes.forEach(function (textNode) {
        var text = textNode.textContent;
        if (!text || text.indexOf('{{') === -1) return;
        REF_RE.lastIndex = 0;
        if (!REF_RE.test(text)) return;
        REF_RE.lastIndex = 0;

        var frag = document.createDocumentFragment();
        var last = 0;
        var match;
        while ((match = REF_RE.exec(text)) !== null) {
          if (match.index > last) {
            frag.appendChild(document.createTextNode(text.slice(last, match.index)));
          }
          frag.appendChild(chipFor(match[1].toLowerCase(), match[2].toLowerCase()));
          last = match.index + match[0].length;
        }
        if (last < text.length) {
          frag.appendChild(document.createTextNode(text.slice(last)));
        }
        textNode.parentNode.replaceChild(frag, textNode);
      });
    }

    function serialize(root) {
      var parts = [];
      function walk(node) {
        if (node.nodeType === Node.TEXT_NODE) {
          parts.push(node.textContent);
          return;
        }
        if (node.nodeType !== Node.ELEMENT_NODE) return;
        if (node.dataset && node.dataset.ref) {
          parts.push('{{' + node.dataset.ref + '}}');
          return;
        }
        if (node.tagName === 'BR') {
          parts.push('\n');
          return;
        }
        var block = /^(DIV|P|LI|H[1-6]|TR)$/.test(node.tagName);
        if (block && parts.length && parts[parts.length - 1] !== '\n') {
          parts.push('\n');
        }
        for (var i = 0; i < node.childNodes.length; i++) walk(node.childNodes[i]);
        if (block) parts.push('\n');
      }
      walk(root);
      return parts.join('').replace(/\n{3,}/g, '\n\n').trim();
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
        var name = document.createElement('span');
        name.className = 'min-w-0 flex-1 truncate font-medium text-ink';
        name.textContent = ref.name;
        item.appendChild(name);
        item.addEventListener('mousedown', function (event) {
          event.preventDefault();
          insertReference(ref);
        });
        picker.appendChild(item);
      });
    }

    function openPicker(rect, query) {
      closePicker();
      picker = document.createElement('div');
      picker.setAttribute('role', 'listbox');
      picker.setAttribute('aria-label', 'Reference a tool or knowledge');
      picker.className = 'fixed z-50 w-[260px] max-h-[260px] overflow-y-auto rounded-control border border-border bg-surface py-1.5 shadow-lg scroll-thin';
      picker.style.left = Math.min(rect.left, window.innerWidth - 280) + 'px';
      picker.style.top = (rect.bottom + 4) + 'px';

      var q = (query || '').toLowerCase();
      // Only tools/knowledge already added to this operation.
      var tools = refs.filter(function (r) {
        return r.kind === 'tool' && r.on !== false
          && (!q || r.name.toLowerCase().indexOf(q) !== -1 || r.slug.indexOf(q) !== -1);
      });
      var knowledge = refs.filter(function (r) {
        return r.kind === 'knowledge' && r.on !== false
          && (!q || r.name.toLowerCase().indexOf(q) !== -1 || r.slug.indexOf(q) !== -1);
      });
      addSection('Tools', tools);
      addSection('Knowledge', knowledge);
      if (!tools.length && !knowledge.length) {
        var empty = document.createElement('p');
        empty.className = 'm-0 px-3 py-2 text-small text-muted';
        empty.textContent = refs.length
          ? 'No matches.'
          : 'Add tools in the Tools pane first, then type {{ to reference them.';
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
            // Drop a trailing partial token like `tool:gma` typed after {{.
            after = after.replace(/^[a-z0-9:_-]*/i, '');
            if (after.charAt(0) === '}') {
              after = after.replace(/^\}+/, '');
            }

            var parent = node.parentNode;
            var beforeNode = document.createTextNode(before);
            var chip = chipFor(ref.kind, ref.slug);
            var space = document.createTextNode(' ');
            var afterNode = document.createTextNode(after);
            parent.insertBefore(beforeNode, node);
            parent.insertBefore(chip, node);
            parent.insertBefore(space, node);
            parent.insertBefore(afterNode, node);
            parent.removeChild(node);

            var newRange = document.createRange();
            newRange.setStart(space, 1);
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

    function pickerQuery(before) {
      var open = before.lastIndexOf('{{');
      if (open === -1) return null;
      var frag = before.slice(open + 2);
      if (frag.indexOf('}}') !== -1) return null;
      return frag;
    }

    editor.addEventListener('keyup', function () {
      var selection = window.getSelection();
      if (!selection.rangeCount) { closePicker(); return; }
      var range = selection.getRangeAt(0);
      var node = range.startContainer;
      if (node.nodeType !== Node.TEXT_NODE) { closePicker(); return; }
      var before = node.textContent.slice(0, range.startOffset);
      var query = pickerQuery(before);
      if (query !== null) {
        var rect = range.getClientRects()[0] || node.parentElement.getBoundingClientRect();
        openPicker(rect, query);
      } else {
        closePicker();
      }
    });

    document.addEventListener('mousedown', function (event) {
      if (picker && !picker.contains(event.target) && event.target !== editor) closePicker();
    });

    // ── Toolbar: keep selection, then run the command ───────────────
    var toolbar = document.querySelector('[data-editor-toolbar]');
    var headingMenu = document.querySelector('[data-heading-menu]');
    var headingLabels = { p: 'Paragraph', h1: 'Heading 1', h2: 'Heading 2', h3: 'Heading 3' };

    function runFormat(cmd, value) {
      editor.focus();
      if (cmd === 'createLink') {
        var url = window.prompt('Link URL');
        if (!url) return;
        document.execCommand('createLink', false, url);
      } else if (cmd === 'insertImage') {
        var src = window.prompt('Image URL');
        if (!src) return;
        document.execCommand('insertImage', false, src);
      } else if (cmd === 'formatBlock') {
        // Browsers differ: some want "h2", some want "<h2>".
        var block = value || 'p';
        if (block.charAt(0) !== '<') block = '<' + block + '>';
        document.execCommand('formatBlock', false, block);
      } else {
        document.execCommand(cmd, false, value || null);
      }
      scheduleSave();
    }

    if (toolbar) {
      // mousedown (not click) so the editor does not lose the selection.
      toolbar.addEventListener('mousedown', function (event) {
        var btn = event.target.closest('[data-cmd], [data-format], [data-heading-trigger]');
        if (!btn || !toolbar.contains(btn)) return;
        event.preventDefault();

        if (btn.hasAttribute('data-heading-trigger') && headingMenu) {
          headingMenu.dataset.open = headingMenu.dataset.open === 'true' ? 'false' : 'true';
          return;
        }
        if (btn.hasAttribute('data-format')) {
          var tag = btn.getAttribute('data-format');
          runFormat('formatBlock', tag === 'p' ? 'p' : tag);
          if (headingMenu) {
            headingMenu.dataset.open = 'false';
            var label = headingMenu.querySelector('[data-heading-label]');
            if (label) label.textContent = headingLabels[tag] || 'Heading';
          }
          return;
        }
        if (btn.hasAttribute('data-cmd')) {
          runFormat(btn.getAttribute('data-cmd'));
        }
      });
    }

    // Toolbar {{ button
    var insertBtn = document.querySelector('[aria-label="Insert a reference"]');
    if (insertBtn) {
      insertBtn.addEventListener('mousedown', function (event) {
        event.preventDefault();
        editor.focus();
        document.execCommand('insertText', false, '{{');
        var selection = window.getSelection();
        if (selection.rangeCount) {
          var range = selection.getRangeAt(0);
          var rect = range.getClientRects()[0] || editor.getBoundingClientRect();
          openPicker(rect, '');
        }
      });
    }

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
        body: 'markdown=' + encodeURIComponent(serialize(editor)),
      });
    }
    editor.addEventListener('input', scheduleSave);
    editor.addEventListener('blur', save);

    decorate(editor);
  };

  document.addEventListener('DOMContentLoaded', function () {
    window.tunnelInitOperationEditor();
  });
})();
