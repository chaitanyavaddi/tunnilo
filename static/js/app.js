/* htmx setup. Everything else on the page is hx-live expressions in the
 * components themselves — see PORT_PLAN.md section 2.1. Keep this file small:
 * a behaviour that lives here is a behaviour you cannot see from the markup
 * that uses it.
 */
(function () {
  'use strict';

  /* Django wants the CSRF token on every unsafe request. Sent as a header
   * rather than a hidden input per form, so a partial that swaps in already
   * has it and no template has to remember. */
  document.addEventListener('htmx:configRequest', function (event) {
    if (/^(GET|HEAD|OPTIONS|TRACE)$/.test(event.detail.verb.toUpperCase())) return;
    var token = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
    if (token) event.detail.headers['X-CSRFToken'] = decodeURIComponent(token[1]);
  });

  /* A failed swap leaves the user looking at stale markup with no clue why.
   * Surfaced rather than swallowed; the server's own error page is not shown
   * because an htmx target is a fragment of a screen, not a screen. */
  document.addEventListener('htmx:responseError', function (event) {
    console.error('htmx request failed', event.detail.xhr.status, event.detail.pathInfo.requestPath);
  });
})();
