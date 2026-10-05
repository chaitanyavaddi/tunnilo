/* htmx setup. Everything else on the page is hx-live expressions and hx-on:
 * handlers in the components themselves — see PORT_PLAN.md section 2.1. Keep
 * this file small: a behaviour that lives here is a behaviour you cannot see
 * from the markup that uses it.
 *
 * htmx 4 is NOT htmx 2, and the differences are not in the names you would
 * check. Both of these were found by driving the app in a browser, because
 * both failed silently — every page rendered, every POST 403'd:
 *
 *   - Events are colon-separated. `htmx:config:request`, not
 *     `htmx:configRequest`. A listener on the old name never fires and never
 *     complains.
 *   - The request is built on `event.detail.ctx.request`, not
 *     `event.detail`. There is no `detail.headers` and no `detail.verb`.
 *   - `hx-headers` on <body> does not reach descendants, so the declarative
 *     version of this does not work either.
 *
 * Check any htmx name against the pinned dist before trusting htmx 2 docs for
 * it.
 */
(function () {
  'use strict';

  var SAFE = /^(GET|HEAD|OPTIONS|TRACE)$/i;

  /* Chat SSE turns (Slack pagination, etc.) routinely exceed the 60s default.
   * Per-form hx-request timeout also applies; this covers every other stream. */
  if (window.htmx && window.htmx.config) {
    window.htmx.config.defaultTimeout = 180000;
  }

  function csrfToken() {
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  /* Django wants the CSRF token on every unsafe request. Sent as a header
   * rather than a hidden input per form, so a partial that swaps in already
   * has it and no template has to remember. */
  document.addEventListener('htmx:config:request', function (event) {
    var request = event.detail && event.detail.ctx && event.detail.ctx.request;
    if (!request || SAFE.test(request.method || 'GET')) return;
    var token = csrfToken();
    if (!token) return;
    request.headers = request.headers || {};
    request.headers['X-CSRFToken'] = token;
  });

  /* A failed request leaves the user looking at stale markup with no clue
   * why. Surfaced rather than swallowed; the server's own error page is not
   * shown, because an htmx target is a fragment of a screen, not a screen. */
  document.addEventListener('htmx:response:error', function (event) {
    var ctx = (event.detail && event.detail.ctx) || {};
    console.error('htmx request failed',
                  ctx.status || (event.detail && event.detail.status),
                  (ctx.request && ctx.request.action) || '');
  });

  /* The sidebar's agent drag-and-drop (AgentMoveView and its folder
   * equivalent). Plain fetch rather than htmx: a drop is one fire-and-forget
   * POST with no fragment to swap back in, and the simplest honest way to
   * reflect the new tree is to reload — the sidebar has no partial-refresh
   * wiring of its own yet. Exposed on `window` because `hx-on:drop` is an
   * inline attribute, not a module that could import this. */
  window.tunnelDragMove = function (url, body) {
    var token = csrfToken();
    fetch(url, {
      method: 'POST',
      headers: { 'X-CSRFToken': token, 'Content-Type': 'application/x-www-form-urlencoded' },
      body: body,
    }).then(function (r) { if (r.ok) location.reload(); });
  };

  /* Routine flow step reorder. HTML5 drag on the step card; the drop target
   * is the list of [data-step-row] wrappers. After a drop we POST the new
   * order and swap #routine-flow in ourselves (a plain fetch, not an HTMX
   * request — see tunnelRoutineDrop).
   *
   * dragstart/dragend are bound once, by delegation, on the list container
   * (#routine-steps) rather than per-row. A per-row hx-on:dragstart only
   * gets wired up the first time, because htmx has to *process* a node to
   * turn hx-on: into a real listener, and that only happens through htmx's
   * own swap pipeline — never for the raw replaceWith() below. Delegating on
   * the list itself survives any number of row replacements for free. */
  var _routineDragId = null;

  function routineDragStart(event) {
    var row = event.target.closest('[data-step-row]');
    if (!row) return;
    _routineDragId = row.getAttribute('data-step-id');
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', _routineDragId || '');
    row.classList.add('opacity-50');
  }

  function routineDragEnd() {
    _routineDragId = null;
    document.querySelectorAll('[data-step-row].opacity-50').forEach(function (el) {
      el.classList.remove('opacity-50');
    });
    document.querySelectorAll('[data-step-row].ring-1').forEach(function (el) {
      el.classList.remove('ring-1', 'ring-accent');
    });
  }

  window.tunnelRoutineDragOver = function (event) {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    var row = event.target.closest('[data-step-row]');
    var list = event.currentTarget;
    if (!row || !list || !_routineDragId) return;
    document.querySelectorAll('[data-step-row].ring-1').forEach(function (el) {
      if (el !== row) el.classList.remove('ring-1', 'ring-accent');
    });
    row.classList.add('ring-1', 'ring-accent');
    var dragging = list.querySelector('[data-step-row][data-step-id="' + _routineDragId + '"]');
    if (!dragging || dragging === row) return;
    var rect = row.getBoundingClientRect();
    var before = event.clientY < rect.top + rect.height / 2;
    if (before) list.insertBefore(dragging, row);
    else list.insertBefore(dragging, row.nextSibling);
  };

  window.tunnelRoutineDrop = function (event) {
    event.preventDefault();
    var list = event.currentTarget;
    if (!list) return;
    var ids = Array.prototype.map.call(
      list.querySelectorAll('[data-step-row]'),
      function (el) { return el.getAttribute('data-step-id'); }
    ).filter(Boolean);
    var url = list.getAttribute('data-reorder-url');
    if (!url || !ids.length) return;
    var body = new URLSearchParams();
    body.set('order', ids.join(','));
    fetch(url, {
      method: 'POST',
      headers: {
        'X-CSRFToken': csrfToken(),
        'HX-Request': 'true',
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: body.toString(),
    }).then(function (r) { return r.text(); }).then(function (html) {
      var tmp = document.createElement('div');
      tmp.innerHTML = html.trim();
      var next = tmp.firstElementChild;
      var cur = document.getElementById('routine-flow');
      if (next && cur) cur.replaceWith(next);
      window.tunnelRoutineBindFlow && window.tunnelRoutineBindFlow();
    });
  };

  window.tunnelRoutineBindFlow = function () {
    var list = document.getElementById('routine-steps');
    if (!list || list.dataset.bound === '1') return;
    list.dataset.bound = '1';
    list.addEventListener('dragover', window.tunnelRoutineDragOver);
    list.addEventListener('drop', window.tunnelRoutineDrop);
    list.addEventListener('dragstart', routineDragStart);
    list.addEventListener('dragend', routineDragEnd);
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      window.tunnelRoutineBindFlow && window.tunnelRoutineBindFlow();
    });
  } else {
    window.tunnelRoutineBindFlow && window.tunnelRoutineBindFlow();
  }

  /* The create-task modal's agent picker: one checkbox is both the value
   * TaskCreateView reads (`name="agents"`) and the thing that drives the
   * visible chip list, so the two can never drift apart the way a hidden
   * list and a separately-maintained visible one would. */
  window.tunnelSyncAgentChips = function (form) {
    var checked = form.querySelectorAll('[name=agents]:checked');
    var chips = form.querySelector('[data-agent-chips]');
    if (!chips) return;
    chips.innerHTML = '';
    checked.forEach(function (input) {
      var chip = document.createElement('span');
      chip.className = 'flex h-8 items-center gap-1.5 rounded-control border border-border bg-surface-subtle pl-2.5 pr-1.5 text-body text-ink';
      var label = document.createElement('span');
      label.className = 'max-w-[140px] truncate';
      label.textContent = input.dataset.agentName || input.value;
      var remove = document.createElement('button');
      remove.type = 'button';
      remove.setAttribute('aria-label', 'Remove ' + (input.dataset.agentName || ''));
      remove.className = 'flex size-4 shrink-0 items-center justify-center rounded-full text-muted hover:bg-surface-muted hover:text-ink';
      remove.textContent = '×';
      remove.onclick = function () { input.checked = false; window.tunnelSyncAgentChips(form); };
      chip.appendChild(label);
      chip.appendChild(remove);
      chips.appendChild(chip);
    });
    form.dataset.multi = checked.length > 1 ? 'many' : 'one';
  };

  /* The same modal's file attachments. Uploads immediately on pick (so the
   * pill that appears is the file that is actually saved, not a promise of
   * one), tagged with the form's draft_key so TaskCreateView can find and
   * re-parent them once the task itself exists. */
  window.tunnelAddAttachment = function (form, files) {
    var draftKey = form.querySelector('[name=draft_key]').value;
    var uploadUrl = form.dataset.uploadUrl;
    var pills = form.querySelector('[data-attachment-pills]');
    var token = csrfToken();
    Array.prototype.forEach.call(files, function (file) {
      var body = new FormData();
      body.append('file', file);
      body.append('draft_key', draftKey);
      fetch(uploadUrl, { method: 'POST', headers: { 'X-CSRFToken': token }, body: body })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          if (data.error) { window.alert(data.error); return; }
          var pill = document.createElement('span');
          pill.className = 'flex h-7 items-center gap-1.5 rounded-pill border border-border bg-surface px-2.5 text-small text-ink';
          var label = document.createElement('span');
          label.className = 'max-w-[160px] truncate';
          label.textContent = data.name;
          var remove = document.createElement('button');
          remove.type = 'button';
          remove.setAttribute('aria-label', 'Remove ' + data.name);
          remove.className = 'flex size-4 shrink-0 items-center justify-center rounded-full text-muted hover:bg-surface-muted hover:text-ink';
          remove.textContent = '×';
          remove.onclick = function () {
            fetch('/tasks/attachments/' + data.id + '/delete/', { method: 'POST', headers: { 'X-CSRFToken': token } });
            pill.remove();
          };
          pill.appendChild(label);
          pill.appendChild(remove);
          pills.appendChild(pill);
        });
    });
  };

  /* The bottom "type a task title" bar. Prefills the modal's title from
   * whatever was typed there and puts the cursor in the description instead
   * of leaving it in the (now hidden) title field, which is what "press
   * Enter and keep typing" implies. */
  /* One Composio action's checkbox, in a tool card's accordion. Fire-and-
   * forget like the drag-and-drop move: the checked state the person just
   * set is already what they see, so there is nothing to swap back in on
   * success — only a failure needs to say anything. */
  window.tunnelToggleToolAction = function (toolId, actionSlug, enabled) {
    var token = csrfToken();
    fetch('/tools/' + toolId + '/actions/toggle/', {
      method: 'POST',
      headers: { 'X-CSRFToken': token, 'Content-Type': 'application/x-www-form-urlencoded' },
      body: 'action=' + encodeURIComponent(actionSlug) + '&enabled=' + (enabled ? 'true' : 'false'),
    }).then(function (r) { if (!r.ok) window.alert('Could not save that change.'); });
  };

  /* Keeping a chat pinned to the newest turn.
   *
   * One observer on the document rather than one per log, because a log is
   * not a stable element: opening a task swaps the whole pane in, and an
   * observer bound to the old `#chat-log` dies with it. Watching the body
   * covers the swap, the streamed `<hx-partial>` frames, and the text nodes
   * a reply grows by, all from the same place.
   *
   * A log the script has not seen before is pinned outright — it has just
   * been rendered and the newest turn is the point of it. One already on
   * screen is only pinned when the reader is near the bottom, since yanking
   * someone back down mid-history is worse than a message arriving off
   * screen. */
  var NEAR_BOTTOM_PX = 120;
  var SEEN = 'tunnelChatPinned';

  function pinChatLogs() {
    document.querySelectorAll('#chat-log').forEach(function (log) {
      if (!log.dataset[SEEN]) {
        log.dataset[SEEN] = '1';
        log.scrollTop = log.scrollHeight;
        return;
      }
      var distance = log.scrollHeight - log.scrollTop - log.clientHeight;
      if (distance < NEAR_BOTTOM_PX) log.scrollTop = log.scrollHeight;
    });
  }

  window.tunnelStickChatToBottom = pinChatLogs;

  // Wired at parse time, not on DOMContentLoaded: this file is deferred, so
  // the body is already there, and a page restored from bfcache or swapped in
  // by htmx never fires that event again.
  new MutationObserver(pinChatLogs).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true,
  });
  pinChatLogs();

  /* Chat tool steps: when a new in-progress step is appended, the previous
   * ones flip to a green check — Amazon Q–style progress rather than a stack
   * of forever-spinning cards. The final message re-render already ships
   * every step as done; this only covers the live stream. */
  var TOOL_STEP_CHECK =
    '<svg class="chat-tool-step__icon chat-tool-step__icon--check" viewBox="0 0 16 16" width="14" height="14" fill="none">' +
      '<circle cx="8" cy="8" r="6.25" stroke="currentColor" stroke-width="1.4"/>' +
      '<path d="M4.75 8.15l2.1 2.1 4.4-4.5" stroke="currentColor" stroke-width="1.5" ' +
             'stroke-linecap="round" stroke-linejoin="round"/>' +
    '</svg>';

  function markPriorToolStepsDone(root) {
    var lists = root.querySelectorAll
      ? root.querySelectorAll('[data-tool-steps]')
      : [];
    if (root.matches && root.matches('[data-tool-steps]')) {
      lists = [root];
    }
    lists.forEach(function (list) {
      var steps = list.querySelectorAll('[data-tool-step]');
      if (steps.length < 2) return;
      for (var i = 0; i < steps.length - 1; i += 1) {
        var step = steps[i];
        if (step.dataset.status !== 'in-progress') continue;
        step.dataset.status = 'done';
        var icon = step.querySelector('[data-tool-step-icon]');
        if (icon) icon.innerHTML = TOOL_STEP_CHECK;
      }
    });
  }

  new MutationObserver(function (records) {
    records.forEach(function (record) {
      record.addedNodes.forEach(function (node) {
        if (node.nodeType !== 1) return;
        if (node.matches && node.matches('[data-tool-step]')) {
          var list = node.closest('[data-tool-steps]');
          if (list) markPriorToolStepsDone(list);
          return;
        }
        if (node.querySelectorAll) {
          node.querySelectorAll('[data-tool-step]').forEach(function (step) {
            var list = step.closest('[data-tool-steps]');
            if (list) markPriorToolStepsDone(list);
          });
        }
      });
    });
  }).observe(document.documentElement, { childList: true, subtree: true });

  /* "Select all" on a tool card's action accordion. Drives the individual
   * checkboxes rather than posting a bulk endpoint of its own, so there is
   * still exactly one code path writing an action's enabled state. */
  window.tunnelToggleAllToolActions = function (master, toolId) {
    var boxes = master.closest('details').querySelectorAll('[data-tool-action]');
    boxes.forEach(function (box) {
      if (box.checked !== master.checked) {
        box.checked = master.checked;
        window.tunnelToggleToolAction(toolId, box.value, box.checked);
      }
    });
  };

  window.tunnelOpenNewTask = function (prefillTitle) {
    var dialog = document.getElementById('new-task');
    if (!dialog) { location.href = '/tasks/'; return; }
    var form = dialog.querySelector('form');
    if (prefillTitle) form.querySelector('[name=title]').value = prefillTitle;
    dialog.showModal();
    if (prefillTitle) {
      var editor = form.querySelector('[data-description-editor]');
      if (editor) editor.focus();
    }
  };

  /* Create-team modal: clone a plain <template> row so the form can grow
   * as many email + role pairs as needed without a round trip. */
  window.tunnelAddTeamMemberRow = function (form) {
    var tpl = document.getElementById('new-team-member-row');
    var list = form && form.querySelector('[data-member-rows]');
    if (!tpl || !list) return;
    list.appendChild(tpl.content.cloneNode(true));
    var rows = list.querySelectorAll('[data-member-row]');
    var last = rows[rows.length - 1];
    var email = last && last.querySelector('[name=member_email]');
    if (email) email.focus();
  };

  /* Sidebar folder expand/collapse — DOM only, so switching agents over
   * htmx does not reset which shelves are open. Mirrors into ?open= with
   * replaceState so a reload / shared link still lands the same way, but
   * never asks the server just to toggle a chevron. */
  window.tunnelToggleSidebarFolder = function (btn) {
    var shelf = btn && btn.closest('[data-folder]');
    if (!shelf) return;
    var open = shelf.dataset.open !== 'true';
    shelf.dataset.open = open ? 'true' : 'false';
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    var kids = shelf.querySelector('[data-folder-children]');
    if (kids) kids.classList.toggle('hidden', !open);

    var key = shelf.dataset.key;
    if (!key || !window.history || !history.replaceState) return;
    try {
      var url = new URL(window.location.href);
      var keys = (url.searchParams.get('open') || '').split(',').filter(Boolean);
      var idx = keys.indexOf(key);
      if (open && idx < 0) keys.push(key);
      if (!open && idx >= 0) keys.splice(idx, 1);
      if (keys.length) url.searchParams.set('open', keys.join(','));
      else url.searchParams.delete('open');
      history.replaceState(null, '', url.pathname + url.search + url.hash);
    } catch (e) { /* ignore malformed URL environments */ }
  };

  /* Map a team-app URL to its sidebar nav key (home/tasks/…). */
  window.tunnelSidebarNavKey = function (href) {
    try {
      var path = new URL(href, window.location.href).pathname;
      if (path.indexOf('/dashboard') === 0) return 'home';
      if (path.indexOf('/tasks') === 0) return 'tasks';
      if (path.indexOf('/routines') === 0) return 'routines';
      if (path.indexOf('/library') === 0) return 'library';
      if (path.indexOf('/integrations') === 0) return 'integrations';
      if (path.indexOf('/agents') === 0) return 'agents';
    } catch (e) { /* ignore */ }
    return '';
  };

  /* Highlight a primary sidebar destination; clear agent selection when
   * leaving /agents so Home/Tasks/… don't share a selected row with an agent. */
  window.tunnelMarkSidebarNav = function (href) {
    var key = window.tunnelSidebarNavKey(href);
    document.querySelectorAll('[data-sidebar-nav]').forEach(function (row) {
      var on = !!key && row.getAttribute('data-sidebar-nav') === key;
      if (on) row.setAttribute('aria-current', 'page');
      else row.removeAttribute('aria-current');
      row.classList.toggle('bg-accent-soft', on);
      row.classList.toggle('font-medium', on);
      row.classList.toggle('text-ink', on);
      row.classList.toggle('text-text', !on);
      row.classList.toggle('hover:bg-surface-muted', !on);
      var icon = row.querySelector('svg');
      if (icon) {
        icon.classList.toggle('text-primary', on);
        icon.classList.toggle('text-muted', !on);
      }
    });
    if (key !== 'agents') {
      document.querySelectorAll('[data-sidebar-agent]').forEach(function (row) {
        row.removeAttribute('aria-current');
        row.classList.remove('bg-accent-soft', 'font-medium', 'text-ink');
        row.classList.add('text-text', 'hover:bg-surface-muted');
      });
    }
  };

  /* Highlight the clicked agent immediately; the htmx swap only replaces
   * #main-swap, so the sidebar would otherwise keep the old aria-current. */
  window.tunnelMarkSidebarAgent = function (el) {
    if (!el) return;
    document.querySelectorAll('[data-sidebar-nav]').forEach(function (row) {
      row.removeAttribute('aria-current');
      row.classList.remove('bg-accent-soft', 'font-medium', 'text-ink');
      row.classList.add('text-text', 'hover:bg-surface-muted');
      var icon = row.querySelector('svg');
      if (icon) {
        icon.classList.remove('text-primary');
        icon.classList.add('text-muted');
      }
    });
    var list = el.closest('[data-agent-list]') || document;
    list.querySelectorAll('[data-sidebar-agent]').forEach(function (row) {
      var on = row === el;
      if (on) row.setAttribute('aria-current', 'page');
      else row.removeAttribute('aria-current');
      row.classList.toggle('bg-accent-soft', on);
      row.classList.toggle('font-medium', on);
      row.classList.toggle('text-ink', on);
      row.classList.toggle('text-text', !on);
      row.classList.toggle('hover:bg-surface-muted', !on);
    });
    var label = el.querySelector('[data-agent-label]');
    if (label && label.textContent) {
      document.title = label.textContent.trim();
    }
  };

  /* Soft-nav destinations that render `#main-swap` — every team-app page. */
  window.tunnelIsSoftNavUrl = function (href) {
    try {
      var path = new URL(href, window.location.href).pathname;
      return /^\/(dashboard|tasks|routines|library|integrations|agents)(\/|$)/.test(path);
    } catch (e) {
      return false;
    }
  };

  window.tunnelCanSoftNav = function () {
    return !!document.getElementById('main-swap');
  };

  /* Swap `#main-swap` over htmx so the sidebar (and open folders) stay put.
   * No loading spinner here — add one later only for routes that are slow. */
  window.tunnelSoftNav = function (url, event) {
    if (event) event.preventDefault();
    var abs = new URL(url, window.location.href);
    var href = abs.pathname + abs.search + abs.hash;
    if (!window.tunnelCanSoftNav() || !window.tunnelIsSoftNavUrl(href)) {
      window.location.href = href;
      return;
    }
    if (typeof htmx === 'undefined' || !htmx.ajax) {
      window.location.href = href;
      return;
    }
    htmx.ajax('GET', href, {
      target: '#main-swap',
      select: '#main-swap',
      swap: 'outerHTML',
      push: href,
    }).then(function () {
      window.tunnelMarkSidebarNav(href);
      var agentPath = abs.pathname.replace(/\/$/, '');
      var agentLink = document.querySelector('[data-sidebar-agent][href="' + agentPath + '"]') ||
                      document.querySelector('[data-sidebar-agent][href="' + agentPath + '/"]');
      if (agentLink) window.tunnelMarkSidebarAgent(agentLink);
      if (typeof window.tunnelInitOperationEditor === 'function') {
        window.tunnelInitOperationEditor();
      }
      var h1 = document.querySelector('#main-swap h1');
      if (h1 && h1.textContent) document.title = h1.textContent.trim();
    });
  };

  /* Agent sidebar click → soft-nav when the swap region is mounted. */
  window.tunnelOpenSidebarAgent = function (el, event) {
    if (!el || !window.tunnelCanSoftNav()) return;
    if (event) event.preventDefault();
    window.tunnelMarkSidebarAgent(el);
    window.tunnelSoftNav(el.getAttribute('href'));
  };

  /* Delegated soft-nav for sidebar destinations, tabs, ops rows, crumbs.
   * `data-soft-nav` alone uses href; `data-soft-nav="?tab=…"` is for buttons.
   * Capture phase so a nested stopPropagation cannot swallow the nav. */
  document.addEventListener('click', function (event) {
    var el = event.target.closest('[data-soft-nav]');
    if (!el || !window.tunnelCanSoftNav()) return;
    var marked = el.getAttribute('data-soft-nav');
    var url = (marked && marked !== 'true') ? marked : el.getAttribute('href');
    if (!url) return;
    if (url.charAt(0) === '?') url = window.location.pathname + url;
    if (!window.tunnelIsSoftNavUrl(url)) return;
    event.preventDefault();
    event.stopPropagation();
    if (el.hasAttribute('data-sidebar-nav')) window.tunnelMarkSidebarNav(url);
    window.tunnelSoftNav(url);
  }, true);

  /* Operation editor — per-platform tool dropdown: search, select-all, count. */
  window.tunnelFilterPlatformTools = function (root) {
    if (!root) return;
    var q = (root.querySelector('[data-tools-search]') || {}).value || '';
    q = q.trim().toLowerCase();
    root.querySelectorAll('[data-tool-row]').forEach(function (row) {
      var hit = !q || (row.dataset.search || '').indexOf(q) !== -1;
      row.classList.toggle('hidden', !hit);
    });
  };

  window.tunnelFilterAddTools = window.tunnelFilterPlatformTools;

  window.tunnelFilterAddToolkit = function (root) {
    if (!root) return;
    var q = (root.querySelector('[data-toolkit-search]') || {}).value || '';
    q = q.trim().toLowerCase();
    root.querySelectorAll('[data-toolkit-row]').forEach(function (row) {
      var hit = !q || (row.dataset.search || '').indexOf(q) !== -1;
      row.classList.toggle('hidden', !hit);
    });
  };

  window.tunnelTogglePlatformTools = function (master) {
    var root = master.closest('[data-add-tools]');
    if (!root) return;
    root.querySelectorAll('[data-tool-check]').forEach(function (box) {
      box.checked = master.checked;
    });
    window.tunnelUpdateAddToolsCount(root);
  };

  /* Whole-row click (name, logo, padding) toggles — not only the box. */
  document.addEventListener('click', function (event) {
    var platformLabel = event.target.closest('[data-platform-toggle]');
    if (platformLabel) {
      var root = platformLabel.closest('[data-add-tools]');
      if (!root) return;
      event.preventDefault();
      var master = platformLabel.querySelector('input[type=checkbox]');
      if (!master) return;
      master.checked = !master.checked;
      window.tunnelTogglePlatformTools(master);
      return;
    }
    var toolRow = event.target.closest('[data-tool-row]');
    if (toolRow) {
      var toolsRoot = toolRow.closest('[data-add-tools]');
      if (!toolsRoot) return;
      event.preventDefault();
      var box = toolRow.querySelector('[data-tool-check]');
      if (!box) return;
      box.checked = !box.checked;
      window.tunnelUpdateAddToolsCount(toolsRoot);
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    var row = event.target.closest('[data-platform-toggle], [data-tool-row]');
    if (!row || !row.closest('[data-add-tools]')) return;
    event.preventDefault();
    row.click();
  });

  /* A dropdown panel is positioned `left-0` or `right-0` against whatever
   * small inline trigger opens it — a fixed guess that can still overflow
   * the nearest clipping ancestor (an `overflow-hidden` pane, say) once that
   * trigger sits somewhere the guess didn't anticipate, e.g. after a chip
   * row wraps. Called right after a panel opens: measures it against the
   * nearest clipping ancestor and nudges it back in with an inline `left`,
   * rather than trusting the CSS guess to always be right. */
  window.tunnelClampDropdown = function (panel, boundsEl) {
    if (!panel) return;
    panel.style.left = '';
    panel.style.right = '';
    var bound = boundsEl || panel.closest('aside, [role=dialog], body');
    if (!bound) return;
    var rect = panel.getBoundingClientRect();
    var boundRect = bound.getBoundingClientRect();
    var margin = 8;
    var wrapper = panel.offsetParent;
    if (!wrapper) return;
    var wrapperRect = wrapper.getBoundingClientRect();
    if (rect.left < boundRect.left + margin) {
      panel.style.right = 'auto';
      panel.style.left = (boundRect.left + margin - wrapperRect.left) + 'px';
    } else if (rect.right > boundRect.right - margin) {
      panel.style.left = 'auto';
      panel.style.right = (wrapperRect.right - (boundRect.right - margin)) + 'px';
    }
  };

  /* Integrations pane — searchable sensitive-action picker. */
  window.tunnelFilterSensitiveActions = function (root) {
    if (!root) return;
    var q = (root.querySelector('[data-sensitive-search]') || {}).value || '';
    q = q.trim().toLowerCase();
    root.querySelectorAll('[data-sensitive-row]').forEach(function (row) {
      var hit = !q || (row.dataset.search || '').indexOf(q) !== -1;
      row.classList.toggle('hidden', !hit);
    });
  };

  document.addEventListener('click', function (event) {
    var row = event.target.closest('[data-sensitive-row]');
    if (!row) return;
    var root = row.closest('[data-sensitive-add]');
    if (!root) return;
    event.preventDefault();
    var slug = root.querySelector('[data-sensitive-slug]');
    var label = root.querySelector('[data-sensitive-label]');
    var trigger = root.querySelector('[data-sensitive-trigger]');
    if (slug) slug.value = row.dataset.slug || '';
    if (label) {
      label.textContent = row.dataset.name || 'Choose an action…';
      label.classList.toggle('text-muted', !row.dataset.slug);
      label.classList.toggle('text-ink', !!row.dataset.slug);
    }
    root.dataset.open = 'false';
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    var row = event.target.closest('[data-sensitive-row]');
    if (!row || !row.closest('[data-sensitive-add]')) return;
    event.preventDefault();
    row.click();
  });

  /* "Who works on it" agent picker — same search/count/Apply shape as the
   * operation editor's tool picker above. Checking a box only updates the
   * count and un-disables Apply; the visible chip row (and therefore what a
   * glance at the step shows) only changes once Apply is clicked, same as
   * that picker never touches the server until its own Apply. */
  window.tunnelFilterAgentsPicker = function (root) {
    if (!root) return;
    var q = (root.querySelector('[data-agents-search]') || {}).value || '';
    q = q.trim().toLowerCase();
    root.querySelectorAll('[data-agent-row]').forEach(function (row) {
      var hit = !q || (row.dataset.search || '').indexOf(q) !== -1;
      row.classList.toggle('hidden', !hit);
    });
  };

  window.tunnelUpdateAgentsCount = function (root) {
    if (!root) return;
    var boxes = root.querySelectorAll('[data-agent-check]');
    var total = boxes.length;
    var selected = 0;
    var changed = false;
    boxes.forEach(function (box) {
      if (box.checked) selected += 1;
      if (box.checked !== (box.dataset.was === '1')) changed = true;
    });
    var label = root.querySelector('[data-agents-count]');
    if (label) label.textContent = selected + ' of ' + total + ' selected';
    var apply = root.querySelector('[data-agents-apply]');
    if (apply) {
      if (changed) apply.removeAttribute('disabled');
      else apply.setAttribute('disabled', '');
    }
  };

  window.tunnelApplyAgentsPicker = function (root) {
    if (!root) return;
    var form = root.closest('form');
    if (form) window.tunnelSyncAgentChips(form);
    root.querySelectorAll('[data-agent-check]').forEach(function (box) {
      box.dataset.was = box.checked ? '1' : '0';
    });
    var apply = root.querySelector('[data-agents-apply]');
    if (apply) apply.setAttribute('disabled', '');
    root.dataset.open = 'false';
  };

  document.addEventListener('click', function (event) {
    var row = event.target.closest('[data-agent-row]');
    if (!row) return;
    var root = row.closest('[data-add-agents]');
    if (!root) return;
    event.preventDefault();
    var box = row.querySelector('[data-agent-check]');
    if (!box) return;
    box.checked = !box.checked;
    window.tunnelUpdateAgentsCount(root);
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    var row = event.target.closest('[data-agent-row]');
    if (!row || !row.closest('[data-add-agents]')) return;
    event.preventDefault();
    row.click();
  });

  window.tunnelUpdateAddToolsCount = function (root) {
    if (!root) return;
    var boxes = root.querySelectorAll('[data-tool-check]');
    var total = boxes.length;
    var selected = 0;
    var changed = false;
    boxes.forEach(function (box) {
      if (box.checked) selected += 1;
      if (box.checked !== (box.dataset.was === '1')) changed = true;
    });
    var label = root.querySelector('[data-tools-count]');
    if (label) label.textContent = selected + ' of ' + total + ' selected';
    var add = root.querySelector('[data-tools-add]');
    if (add) {
      if (changed) {
        add.removeAttribute('disabled');
      } else {
        add.setAttribute('disabled', '');
      }
    }
    var master = root.querySelector('[data-platform-toggle] input[type=checkbox]');
    if (master && boxes.length) {
      var on = 0;
      boxes.forEach(function (box) { if (box.checked) on += 1; });
      master.checked = on === boxes.length;
      master.indeterminate = on > 0 && on < boxes.length;
    }
  };

  /* <c-primitives.copy-button>: copy, then flip data-copied so the CSS
   * cross-fades link → check. A second click inside the 1.6s restarts the
   * timer rather than stacking a second one that would flip it back early.
   * Relative URLs (a `?task=` link) are resolved against the page first —
   * a pasted "?task=TUN005" is no use to anyone. */
  /* The async Clipboard API can be refused (no permission, an embedded
   * webview) — fall back to the old selection copy, and only show "Copied"
   * when one of the two actually succeeded. */
  function legacyCopy(value) {
    var area = document.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    area.remove();
    return ok ? Promise.resolve() : Promise.reject(new Error('copy refused'));
  }

  window.tunnelCopy = function (btn, text) {
    if (!btn) return;
    var value = String(text || '');
    if (value.charAt(0) === '?' || value.charAt(0) === '/') {
      value = new URL(value, window.location.href).href;
    }
    var write = navigator.clipboard && window.isSecureContext
      ? navigator.clipboard.writeText(value).catch(function () { return legacyCopy(value); })
      : legacyCopy(value);
    write.then(function () {
      var label = btn.getAttribute('data-copy-label') || 'Copy';
      var status = btn.querySelector('[data-copy-status]');
      btn.dataset.copied = 'true';
      btn.setAttribute('aria-label', 'Copied');
      btn.setAttribute('title', 'Copied');
      if (status) status.textContent = 'Copied';
      clearTimeout(btn._tunnelCopyTimer);
      btn._tunnelCopyTimer = setTimeout(function () {
        btn.dataset.copied = 'false';
        btn.setAttribute('aria-label', label);
        btn.setAttribute('title', label);
        if (status) status.textContent = '';
      }, 1600);
    }, function () { /* both refused: stay on the link icon, claim nothing */ });
  };
})();

/* ── Add knowledge dialog ───────────────────────────────────────────
 * What is queued lives on the server as drafts; the page only remembers that
 * the dialog was open, as ?add=<tab> in its URL, so a reload reopens it on the
 * same tab with the same queue. */
(function () {
  function setAddParam(tab) {
    var url = new URL(window.location.href);
    if (tab) url.searchParams.set('add', tab); else url.searchParams.delete('add');
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
  }

  window.tunnelLoadAddKnowledge = function (tab) {
    var dialog = document.getElementById('add-knowledge');
    if (!dialog || typeof htmx === 'undefined') return;
    var url = dialog.dataset.url + '?context=' + encodeURIComponent(dialog.dataset.context) +
              '&tab=' + encodeURIComponent(tab || 'file');
    setAddParam(tab || 'file');
    htmx.ajax('GET', url, {target: '#add-knowledge-body', swap: 'outerHTML'});
  };

  window.tunnelOpenAddKnowledge = function (tab) {
    var dialog = document.getElementById('add-knowledge');
    if (!dialog) return;
    if (!dialog.open) dialog.showModal();
    window.tunnelLoadAddKnowledge(tab);
  };

  window.tunnelClosedAddKnowledge = function () { setAddParam(null); };

  // After any swap of the body, keep ?add= on the tab now showing.
  document.addEventListener('htmx:after:swap', function (event) {
    var body = document.getElementById('add-knowledge-body');
    if (body && body.dataset.tab && document.getElementById('add-knowledge').open) {
      setAddParam(body.dataset.tab);
    }
  });

  function reopen() {
    var tab = new URL(window.location.href).searchParams.get('add');
    if (tab && document.getElementById('add-knowledge')) window.tunnelOpenAddKnowledge(tab);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', reopen);
  else reopen();
})();
