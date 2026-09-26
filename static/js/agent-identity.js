/* The Identity tab — an agent written as a document.
 *
 * Two Quill surfaces (goal, backstory) plus two plain inputs (name, role),
 * autosaved together. Shares the skill editor's stylesheet and toolbar
 * config, so formatting behaves identically in both places; it does not share
 * its file, because a skill is a blank page and an identity has a fixed shape
 * — no headings to add, nothing to reorder, no media.
 *
 * Boots off #agent-identity-root and does nothing when that is absent, so it
 * is inert on every other tab and every other page.
 *
 * What is saved is HTML. The server derives the text an agent is actually
 * given from it (AgentService.autosave_identity), because an <em> in a prompt
 * is noise.
 */
(function () {
  'use strict';

  var root = document.getElementById('agent-identity-root');
  if (!root || typeof Quill === 'undefined') return;

  var AUTOSAVE_URL = root.dataset.autosaveUrl;
  var csrfToken = root.querySelector('[name=csrfmiddlewaretoken]').value;

  // Inline marks only. A goal is prose, and a heading inside one would be a
  // heading inside a section that already has a heading.
  var TOOLBAR = [['bold', 'italic', 'code'], ['blockquote', 'link'],
                 [{ list: 'bullet' }, { list: 'ordered' }], ['clean']];

  function editor(id, placeholder) {
    return new Quill('#' + id, {
      theme: 'bubble',
      placeholder: placeholder,
      modules: { toolbar: TOOLBAR },
    });
  }

  var goal = editor('agent-identity-goal', 'What is this agent trying to achieve?');
  var backstory = editor('agent-identity-backstory', 'Narrative context that shapes how it reasons…');
  var nameEl = document.getElementById('agent-identity-name');
  var roleEl = document.getElementById('agent-identity-role');
  var statusEl = document.getElementById('autosave-status');

  /* Quill leaves an empty editor holding "<p><br></p>", which is not nothing —
   * it would round-trip into a prompt as a blank line and make a goal that was
   * never written look like one that was cleared. */
  function html(q) {
    var value = q.root.innerHTML;
    return q.getText().trim() ? value : '';
  }

  // ── Autosave ────────────────────────────────────────────────────
  var timer = null;
  var abort = null;

  function setStatus(text, cls) {
    if (!statusEl) return;
    statusEl.textContent = text;
    statusEl.className = 'autosave-status pb-2' + (cls ? ' ' + cls : '');
  }

  function schedule() {
    clearTimeout(timer);
    setStatus('Unsaved', '');
    timer = setTimeout(save, 1200);
  }

  function save() {
    clearTimeout(timer);
    timer = null;
    // A keystroke during a save makes the in-flight request stale, not wrong —
    // aborting it is cheaper than letting two answers race.
    if (abort) abort.abort();
    abort = new AbortController();
    setStatus('Saving…', 'status-saving');

    var body = new FormData();
    body.append('name', nameEl.value.trim());
    body.append('role', roleEl.value.trim());
    body.append('goal_html', html(goal));
    body.append('backstory_html', html(backstory));

    fetch(AUTOSAVE_URL, {
      method: 'POST',
      headers: { 'X-CSRFToken': csrfToken },
      body: body,
      signal: abort.signal,
      credentials: 'same-origin',
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        abort = null;
        if (data.error) { setStatus('Error', 'status-error'); return; }
        setStatus('Saved', 'status-saved');
        // The name is the page's own title in three other places; keeping them
        // in step beats a reload nobody asked for.
        document.querySelectorAll('[data-agent-name]').forEach(function (el) {
          el.textContent = data.name;
        });
      })
      .catch(function (err) {
        if (err && err.name === 'AbortError') return;
        abort = null;
        setStatus('Error', 'status-error');
      });
  }

  function onUserEdit(_delta, _old, source) {
    if (source === 'user') schedule();
  }
  goal.on('text-change', onUserEdit);
  backstory.on('text-change', onUserEdit);
  nameEl.addEventListener('input', schedule);
  roleEl.addEventListener('input', schedule);

  /* Enter in a one-line field means "done here", not "newline" — it moves on
   * rather than submitting a form that does not exist. */
  [nameEl, roleEl].forEach(function (el) {
    el.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      (el === nameEl ? roleEl : goal).focus();
    });
  });

  // Leaving with an edit still queued would lose it.
  window.addEventListener('beforeunload', function () {
    if (timer !== null) save();
  });
})();
