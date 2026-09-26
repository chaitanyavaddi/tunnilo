/* The operation editor: autosave, and the {{ }} reference picker.
 *
 * Two jobs that share one textarea, which is why they share one file. Both are
 * things HTML cannot do on its own: a debounce with a flush on the way out,
 * and a popup anchored to a caret.
 *
 * Everything else on this screen is htmx. Nothing here renders markup the
 * server could have rendered — the picker's rows come from data-refs, which
 * the server already built for the panel beside the editor.
 */
(function () {
  const SAVE_AFTER = 700;

  function init() {
    const root = document.getElementById('operation-editor');
    if (!root || root._init) return;
    root._init = true;

    const name   = root.querySelector('#operation-name');
    const desc   = root.querySelector('#operation-description');
    const body   = root.querySelector('#operation-body');
    const status = root.querySelector('#operation-status');
    const picker = root.querySelector('#operation-ref-picker');
    const list   = root.querySelector('#operation-ref-list');
    const token  = root.querySelector('[name=csrfmiddlewaretoken]');
    const refs   = JSON.parse(root.dataset.refs || '[]');

    let timer = null;
    let pending = false;

    function save() {
      clearTimeout(timer);
      if (!pending) return Promise.resolve();
      pending = false;
      status.textContent = 'Saving…';

      const form = new FormData();
      form.append('csrfmiddlewaretoken', token.value);
      form.append('op', root.dataset.op);
      form.append('name', name.value);
      form.append('description', desc.value);
      form.append('markdown', body.value);

      return fetch(root.dataset.saveUrl, { method: 'POST', body: form })
        .then(r => r.ok ? r.json() : Promise.reject(r.status))
        .then(() => { status.textContent = 'Saved'; })
        .catch(() => { status.textContent = 'Not saved'; pending = true; });
    }

    function queue() {
      pending = true;
      status.textContent = 'Editing…';
      clearTimeout(timer);
      timer = setTimeout(save, SAVE_AFTER);
    }

    [name, desc, body].forEach(el => el.addEventListener('input', queue));

    /* A queued save must survive leaving the page — otherwise the last thing
       typed is the one thing that is lost. */
    window.addEventListener('beforeunload', () => { if (pending) save(); });
    document.addEventListener('click', e => {
      const link = e.target.closest('a[href]');
      if (link && pending && !link.target) save();
    }, true);

    /* ── The {{ }} picker ───────────────────────────────────────── */

    let open = false;
    let start = -1;   // index of the `{{` that opened it
    let active = 0;
    let shown = [];

    function close() {
      open = false; start = -1;
      picker.classList.add('hidden');
    }

    /* Where the caret is, in page coordinates. Measured with a mirror div
       rather than guessed from line height: a textarea gives no caret
       geometry of its own, and a popup a line off is worse than none. */
    function caretPoint() {
      const mirror = document.createElement('div');
      const style = getComputedStyle(body);
      for (const prop of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight',
                          'letterSpacing', 'paddingTop', 'paddingRight',
                          'paddingBottom', 'paddingLeft', 'borderWidth',
                          'whiteSpace', 'wordWrap', 'textTransform']) {
        mirror.style[prop] = style[prop];
      }
      mirror.style.position = 'absolute';
      mirror.style.visibility = 'hidden';
      mirror.style.width = body.clientWidth + 'px';
      mirror.style.whiteSpace = 'pre-wrap';
      mirror.style.wordWrap = 'break-word';

      mirror.textContent = body.value.slice(0, body.selectionStart);
      const marker = document.createElement('span');
      marker.textContent = '​';
      mirror.appendChild(marker);
      document.body.appendChild(mirror);

      const box = body.getBoundingClientRect();
      const x = box.left + marker.offsetLeft;
      const y = box.top + marker.offsetTop - body.scrollTop
                + parseFloat(style.lineHeight || '18');
      mirror.remove();
      return { x, y };
    }

    function draw(term) {
      const needle = term.toLowerCase();
      shown = refs.filter(r => !needle || r.name.toLowerCase().includes(needle)
                                       || r.slug.includes(needle)).slice(0, 8);
      if (!shown.length) return close();

      active = Math.min(active, shown.length - 1);
      list.replaceChildren(...shown.map((ref, i) => {
        const row = document.createElement('button');
        row.type = 'button';
        row.dataset.index = i;
        row.className = 'flex w-full cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-left '
          + (i === active ? 'bg-bg-sec' : 'hover:bg-bg-sec');
        row.innerHTML =
          '<span class="flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-md bg-bg-sec text-2xs text-muted">'
          + (ref.kind === 'tool' ? '⚒' : '☰') + '</span>'
          + '<span class="min-w-0 flex-1"><span class="block truncate text-sm text-ink"></span>'
          + '<span class="block truncate text-2xs text-muted"></span></span>';
        const [label, detail] = row.querySelectorAll('span > span');
        label.textContent = ref.name;
        detail.textContent = ref.detail;
        row.addEventListener('mousedown', e => { e.preventDefault(); pick(i); });
        return row;
      }));

      const at = caretPoint();
      picker.style.left = Math.min(at.x, window.innerWidth - 300) + 'px';
      picker.style.top = Math.min(at.y, window.innerHeight - 240) + 'px';
      picker.classList.remove('hidden');
      open = true;
    }

    function pick(i) {
      const ref = shown[i];
      if (!ref) return close();
      const before = body.value.slice(0, start);
      const after = body.value.slice(body.selectionStart);
      const insert = '{{' + ref.kind + ':' + ref.slug + '}}';
      body.value = before + insert + after;
      const caret = before.length + insert.length;
      body.setSelectionRange(caret, caret);
      close();
      body.focus();
      queue();
    }

    body.addEventListener('input', () => {
      const upto = body.value.slice(0, body.selectionStart);
      const at = upto.lastIndexOf('{{');
      /* Still inside the braces we opened, and nothing has closed them since. */
      if (at === -1 || upto.slice(at).includes('}}') || upto.slice(at).includes('\n')) return close();
      start = at;
      draw(upto.slice(at + 2));
    });

    body.addEventListener('keydown', e => {
      if (!open) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); active = (active + 1) % shown.length; draw(body.value.slice(start + 2, body.selectionStart)); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); active = (active - 1 + shown.length) % shown.length; draw(body.value.slice(start + 2, body.selectionStart)); }
      else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick(active); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });

    body.addEventListener('blur', () => setTimeout(close, 120));

    /* Clicking a name in the panel beside the editor writes its reference at
       the caret. Delegated from the document, because that panel is an htmx
       target and is replaced whenever something is attached or made. */
    document.addEventListener('click', e => {
      const chip = e.target.closest('[data-insert-slug]');
      if (!chip) return;
      const ref = '{{' + chip.dataset.insertKind + ':' + chip.dataset.insertSlug + '}}';
      const at = body.selectionStart ?? body.value.length;
      body.value = body.value.slice(0, at) + ref + body.value.slice(body.selectionEnd ?? at);
      body.setSelectionRange(at + ref.length, at + ref.length);
      body.focus();
      queue();
    });
  }

  init();
  /* The editor arrives by full page load today, but the agent page swaps its
     panes, so this has to survive one. */
  document.body.addEventListener('htmx:after:swap', init);
})();
