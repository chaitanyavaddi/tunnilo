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
})();
