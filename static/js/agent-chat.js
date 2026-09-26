/* Chat pane behaviour: autoscroll and Enter-to-send.
 *
 * The composer grows itself with CSS `field-sizing: content`, so nothing here
 * measures or sets a height.
 *
 * Loaded once by the dashboard layout, never inline in a template. Everything
 * is delegated from `document`, because both the composer and the whole chat
 * pane get swapped out by htmx — the composer on every turn, the pane on every
 * thread switch. A listener bound to either element would be discarded with it,
 * and this way nothing depends on whether htmx re-executes scripts inside
 * swapped content.
 *
 * Inert on pages with no chat pane: every handler looks for its element first.
 */
(function () {
  'use strict';

  var SCROLLER = '#chat-scroll';
  var LOG = '#chat-log';
  var INPUT = '[data-chat-input]';

  // Whether to keep following new content. Goes false as soon as the user
  // scrolls up to read something earlier — yanking them back down mid-read is
  // worse than not following at all.
  var stick = true;

  function scroller() { return document.querySelector(SCROLLER); }

  function atBottom(el) {
    // Within a line or so of the end: "was the user reading the latest message".
    return el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  }

  function toBottom() {
    var el = scroller();
    if (el) el.scrollTop = el.scrollHeight;
  }

  function focusInput() {
    var el = document.querySelector(INPUT);
    if (el) el.focus();
  }

  // ── autoscroll ────────────────────────────────────────────────────
  // One observer on body/subtree rather than on #chat-log, since the log is
  // replaced wholesale on a thread switch and an observer on it would be
  // watching a detached node. Text deltas arrive as bare text nodes appended
  // into the reply, so characterData matters as much as childList.
  new MutationObserver(function () {
    if (!document.querySelector(LOG)) return;
    if (stick) toBottom();
  }).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true,
  });

  document.addEventListener('scroll', function (e) {
    if (e.target && e.target.id === 'chat-scroll') stick = atBottom(e.target);
  }, true);   // capture: scroll does not bubble

  // ── composer ──────────────────────────────────────────────────────
  document.addEventListener('keydown', function (e) {
    var el = e.target.closest && e.target.closest(INPUT);
    if (!el) return;
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (el.value.trim()) el.form.requestSubmit();
    }
  });

  // ── htmx lifecycle ────────────────────────────────────────────────
  // Clear the box once the stream is open, not before the request: the server
  // can't clear it for us (#chat-composer owns the SSE connection, so swapping
  // it would tear the stream down mid-reply), and waiting for the connection
  // means this can't race htmx's own form serialisation.
  document.addEventListener('htmx:sse:after:connection', function (e) {
    var form = e.target.closest && e.target.closest('#chat-composer');
    if (!form) return;
    var el = form.querySelector(INPUT);
    if (el) el.value = '';
    stick = true;          // a new turn is worth following
    toBottom();
  });

  // A swapped-in pane starts at the bottom of the transcript, like a freshly
  // loaded page would.
  document.addEventListener('htmx:after:swap', function (e) {
    if (!e.target || !e.target.querySelector) return;
    if (e.target.id === 'chat-pane' || e.target.querySelector(SCROLLER)) {
      stick = true;
      toBottom();
      focusInput();
    }
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { toBottom(); focusInput(); });
  } else {
    toBottom();
    focusInput();
  }
})();
