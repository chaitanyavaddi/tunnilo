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
})();
