/* Drag a row onto a folder, or onto the list itself to take it back out.
 *
 * Delegated from document so it survives every htmx swap, the same way
 * agent-chat.js does. The rail is server-rendered and every row is a working
 * link without this file — dragging is the only thing that needs JS, so with
 * it broken or blocked the sidebar still navigates.
 *
 * The move is a POST to the row's own data-move-url, and the page reloads
 * afterwards rather than re-parenting the node by hand: the server decides
 * where a row belongs (a folder you do not own is refused), and reloading is
 * how the answer and the drawing stay the same thing. */
(function () {
  'use strict';

  /* Parameters that mean "do this once, now": open the new-channel dialog
   * (?new=group&folder=), or put a folder's name into an input (?rename=).
   *
   * Every row in the rail carries the current query string forward, so left
   * in place these would follow the reader around — re-opening the dialog, or
   * re-opening a rename box, on the next thing they clicked. The server has
   * already rendered what they asked for by the time this runs, so taking
   * them out of the address bar changes nothing on screen. */
  (function stripOneShotParams() {
    if (!window.history || !window.history.replaceState) return;
    var once = ['new', 'folder', 'rename'];
    var url = new URL(window.location.href);
    if (!once.some(function (key) { return url.searchParams.has(key); })) return;
    once.forEach(function (key) { url.searchParams.delete(key); });
    window.history.replaceState({}, '', url.pathname + (url.search || '') + url.hash);
  })();

  var DRAG_TYPE = 'application/x-tunnel-row';
  var OVER = 'ring-1 ring-accent';
  var dragging = null;

  function csrf() {
    var field = document.querySelector('input[name=csrfmiddlewaretoken]');
    return field ? field.value : '';
  }

  function rowOf(target) {
    return target && target.closest ? target.closest('[data-drag-kind]') : null;
  }

  /* Where a drop would file the thing: a folder row, or the list's own
   * background, which means the top level. */
  function targetOf(el) {
    if (!el || !el.closest) return null;
    var folder = el.closest('[data-drop-folder]');
    if (folder) return { el: folder, folderId: folder.dataset.dropFolder };
    var root = el.closest('[data-drop-root]');
    if (root) return { el: root, folderId: '' };
    return null;
  }

  function highlight(el, on) {
    if (!el) return;
    OVER.split(' ').forEach(function (cls) { el.classList.toggle(cls, on); });
  }

  document.addEventListener('dragstart', function (event) {
    var row = rowOf(event.target);
    if (!row) return;
    dragging = row;
    event.dataTransfer.effectAllowed = 'move';
    /* Firefox refuses to start a drag with nothing on the transfer. */
    event.dataTransfer.setData(DRAG_TYPE, row.dataset.dragSlug || '');
    row.classList.add('opacity-50');
  });

  document.addEventListener('dragend', function () {
    if (dragging) dragging.classList.remove('opacity-50');
    document.querySelectorAll('[data-drop-folder], [data-drop-root]')
      .forEach(function (el) { highlight(el, false); });
    dragging = null;
  });

  document.addEventListener('dragover', function (event) {
    if (!dragging) return;
    var drop = targetOf(event.target);
    if (!drop) return;
    /* Only within the half it came from — an agent does not go on a shelf of
     * channels, and the server would refuse it anyway. */
    if (!sameTree(dragging, drop.el)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    highlight(drop.el, true);
  });

  document.addEventListener('dragleave', function (event) {
    var drop = targetOf(event.target);
    if (drop) highlight(drop.el, false);
  });

  document.addEventListener('drop', function (event) {
    if (!dragging) return;
    var drop = targetOf(event.target);
    if (!drop || !sameTree(dragging, drop.el)) return;
    event.preventDefault();
    highlight(drop.el, false);
    move(dragging.dataset.moveUrl, drop.folderId);
  });

  function sameTree(row, target) {
    var from = row.closest('[data-drop-root]');
    var to = target.closest ? target.closest('[data-drop-root]') : null;
    return !!from && from === to;
  }

  function move(url, folderId) {
    if (!url) return;
    var body = new FormData();
    body.append('csrfmiddlewaretoken', csrf());
    body.append('folder_id', folderId || '');
    fetch(url, { method: 'POST', body: body, credentials: 'same-origin' })
      .then(function (response) {
        if (response.ok) window.location.reload();
      });
  }
})();
