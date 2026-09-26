/* A group's name and goal, autosaved.
 *
 * The same debounce-and-flush the operation editor uses, and the same reason:
 * a field that saves on blur loses whatever was typed when somebody closes
 * the tab, and a field with a Save button beside it is a field people forget
 * to save.
 */
(function () {
  const root = document.getElementById('group-editor');
  if (!root) return;

  const name   = root.querySelector('#group-name');
  const goal   = root.querySelector('#group-goal');
  const status = root.querySelector('#group-status');
  const token  = root.querySelector('[name=csrfmiddlewaretoken]');

  let timer = null;
  let pending = false;

  function save() {
    clearTimeout(timer);
    if (!pending) return;
    pending = false;
    status.textContent = 'Saving…';

    const form = new FormData();
    form.append('csrfmiddlewaretoken', token.value);
    form.append('name', name.value);
    form.append('goal', goal.value);

    fetch(root.dataset.saveUrl, { method: 'POST', body: form })
      .then(r => r.ok ? r.json() : Promise.reject(r.status))
      .then(() => { status.textContent = 'Saved'; })
      .catch(() => { status.textContent = 'Not saved'; pending = true; });
  }

  [name, goal].forEach(el => el.addEventListener('input', () => {
    pending = true;
    status.textContent = 'Editing…';
    clearTimeout(timer);
    timer = setTimeout(save, 700);
  }));

  window.addEventListener('beforeunload', () => { if (pending) save(); });
  document.addEventListener('click', e => {
    const link = e.target.closest('a[href]');
    if (link && pending && !link.target) save();
  }, true);
})();
