(function () {
  function csrfToken() {
    var el = document.querySelector('[name=csrfmiddlewaretoken]');
    return el ? el.value : '';
  }

  function renderLogoPreview(area, url) {
    area.innerHTML =
      '<img src="' + url + '" class="block h-8 w-8 rounded-md object-cover" id="logo-preview" alt="Logo">' +
      '<button type="button" id="logo-remove-btn" title="Remove logo" class="absolute -top-[5px] -right-[5px] flex h-3.5 w-3.5 items-center justify-center rounded-full border border-border bg-white text-muted shadow-[0_1px_3px_rgba(0,0,0,0.14)] transition-colors hover:border-red-300 hover:text-red-600">' +
      '<svg width="8" height="8" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>' +
      '</button>';
  }

  function renderLogoEmpty(area) {
    area.innerHTML =
      '<label id="logo-upload-label" class="flex h-full w-full cursor-pointer items-center justify-center rounded-md border-[1.5px] border-dashed border-border text-muted transition-colors hover:border-gray-400 hover:bg-bg-sec hover:text-ink">' +
      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>' +
      '<input type="file" id="logo-file-input" accept="image/jpeg,image/png,image/webp,image/gif" class="hidden">' +
      '</label>';
  }

  function closeModal() {
    var modal = document.getElementById('delete-modal');
    if (modal) modal.hidden = true;
  }

  // Color picker <-> text field sync + reset buttons + delete-org modal +
  // logo tab selection + DNS/CNAME helpers — all
  // delegated on document so they keep working after htmx swaps
  // #dash-content with a fresh copy of this markup (no rebinding needed).
  document.addEventListener('click', function (e) {
    var resetBtn = e.target.closest('.settings-reset-btn');
    if (resetBtn) {
      var picker = document.getElementById(resetBtn.dataset.resetPicker);
      var text = document.getElementById(resetBtn.dataset.resetText);
      var def = resetBtn.dataset.resetDefault;
      if (picker) picker.value = def;
      if (text) text.value = def;
      return;
    }

    if (e.target.closest('#delete-org-btn')) {
      var modal = document.getElementById('delete-modal');
      if (modal) modal.hidden = false;
      return;
    }

    var openModal = document.getElementById('delete-modal');
    if (openModal && !openModal.hidden) {
      if (e.target.closest('#modal-cancel-btn')) {
        closeModal();
        return;
      }
      if (e.target.closest('#modal-confirm-btn')) {
        var form = document.getElementById('delete-org-form');
        if (form) form.submit();
        return;
      }
      // Clicking the dialog's own backdrop padding (outside modal-box) closes it.
      if (e.target === openModal) {
        closeModal();
        return;
      }
    }

    if (e.target.closest('#get-cname-btn')) {
      var domainInput = document.getElementById('custom-domain-input');
      var domain = domainInput ? domainInput.value.trim() : '';
      var box = document.getElementById('domain-dns-box');
      var nameEl = document.getElementById('dns-name-val');
      if (nameEl && domain) nameEl.textContent = domain;
      if (box) box.classList.remove('hidden');
      return;
    }

    var copyBtn = e.target.closest('.dns-copy-btn');
    if (copyBtn) {
      var text2 = copyBtn.dataset.copy;
      var orig = copyBtn.innerHTML;
      var tick = '<svg width="13" height="13" viewBox="0 0 20 20" fill="none" class="text-success"><path d="M4 10l5 5 7-8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      function showTick() { copyBtn.innerHTML = tick; setTimeout(function () { copyBtn.innerHTML = orig; }, 1500); }
      if (navigator.clipboard) { navigator.clipboard.writeText(text2).then(showTick); }
      else {
        var ta = document.createElement('textarea'); ta.value = text2; document.body.appendChild(ta);
        ta.select(); document.execCommand('copy'); document.body.removeChild(ta); showTick();
      }
      return;
    }

    var verifyBtn = e.target.closest('#verify-domain-btn');
    if (verifyBtn) {
      verifyBtn.disabled = true; verifyBtn.textContent = 'Checking…';
      var container = document.getElementById('dashboard-settings-body');
      var verifyUrl = container ? container.dataset.verifyUrl : '';
      fetch(verifyUrl, { method: 'POST', headers: { 'X-CSRFToken': csrfToken() } })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var row = verifyBtn.closest('.domain-verify-row');
          if (data.verified) {
            row.innerHTML = '<span class="domain-status domain-status--ok"><svg width="13" height="13" viewBox="0 0 20 20" fill="none"><path d="M4 10l5 5 7-8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg> Verified</span>';
          } else {
            verifyBtn.disabled = false; verifyBtn.textContent = 'Verify now';
          }
        })
        .catch(function () { verifyBtn.disabled = false; verifyBtn.textContent = 'Verify now'; });
      return;
    }

    var removeBtn = e.target.closest('.logo-remove-btn');
    if (removeBtn) {
      var area = document.getElementById('logo-upload-area');
      var container2 = document.getElementById('dashboard-settings-body');
      var delUrl = container2 ? container2.dataset.logoDeleteUrl : '';
      fetch(delUrl, { method: 'POST', headers: { 'X-CSRFToken': csrfToken() } })
        .then(function () { renderLogoEmpty(area); });
      return;
    }

    var tab = e.target.closest('.logo-tab');
    if (tab) {
      var radio = tab.querySelector('input[type=radio]');
      var activeClasses = ['border-ink', 'bg-ink', 'text-white'];
      var inactiveClasses = ['border-border', 'text-muted', 'hover:bg-bg-sec', 'hover:text-ink'];
      document.querySelectorAll('.logo-tab').forEach(function (t) {
        var r = t.querySelector('input[type=radio]');
        var active = r && radio && r.value === radio.value;
        t.classList.remove.apply(t.classList, active ? inactiveClasses : activeClasses);
        t.classList.add.apply(t.classList, active ? activeClasses : inactiveClasses);
        if (active) r.checked = true;
      });
      return;
    }
  });

  document.addEventListener('input', function (e) {
    var row = e.target.closest('.settings-color-row');
    if (!row) return;
    var picker = row.querySelector('.settings-color-picker');
    var text = row.querySelector('input[type=text]');
    if (!picker || !text) return;
    if (e.target === picker) {
      text.value = picker.value;
    } else if (e.target === text && /^#[0-9a-fA-F]{6}$/.test(text.value)) {
      picker.value = text.value;
    }
  });

  document.addEventListener('change', function (e) {
    if (e.target.id !== 'logo-file-input') return;
    var input = e.target;
    var file = input.files[0];
    if (!file) return;
    var area = document.getElementById('logo-upload-area');
    var container = document.getElementById('dashboard-settings-body');
    var uploadUrl = container ? container.dataset.logoUploadUrl : '';
    var fd = new FormData();
    fd.append('logo', file);
    area.classList.add('opacity-50');
    fetch(uploadUrl, { method: 'POST', headers: { 'X-CSRFToken': csrfToken() }, body: fd })
      .then(function (r) { return r.json(); })
      .then(function (data) { area.classList.remove('opacity-50'); if (data.url) renderLogoPreview(area, data.url); })
      .catch(function () { area.classList.remove('opacity-50'); });
  });

  // Accordion sections
  // We need to manage the active state manually for htmx preservation
  document.addEventListener('click', function(e) {
    var toggleBtn = e.target.closest('.dash-accordion-btn');
    if (toggleBtn) {
      // 1. Tell HTMX to explicitly ignore this button click
      // so it doesn't try to submit the parent form
      e.preventDefault();
      e.stopPropagation();
      
      var item = toggleBtn.closest('.dash-accordion');
      
      if (item) {
        var isActive = item.classList.contains('is-open');
        
        // Toggle clicked one
        if (isActive) {
          item.classList.remove('is-open');
        } else {
          item.classList.add('is-open');
        }
      }
    }
  }, true); // Use capture phase to intercept before HTMX or other libraries

  // Preserve open collapse sections across htmx swaps
  document.body.addEventListener('htmx:configRequest', function(evt) {
    var open = document.querySelector('#dashboard-settings-body .dash-accordion.is-open');
    if (open) {
      var titleEl = open.querySelector('.dash-accordion-title');
      var sectionTitle = titleEl ? titleEl.textContent.trim().toLowerCase() : '';
      // Extremely basic mapping based on our titles
      var sectionName = 'general';
      if(sectionTitle.includes('appear')) sectionName = 'appearance';
      if(sectionTitle.includes('domain')) sectionName = 'domain';
      if(sectionTitle.includes('team')) sectionName = 'teams';
      if(sectionTitle.includes('feature')) sectionName = 'features';
      if(sectionTitle.includes('glossary')) sectionName = 'glossary';
      if(sectionTitle.includes('account')) sectionName = 'account';
      if(sectionTitle.includes('danger')) sectionName = 'danger';
      evt.detail.parameters['open_section'] = sectionName;
    }
  });

  function scrollToOpenSection() {
    var open = document.querySelector('#dashboard-settings-body .dash-accordion.is-open');
    if (open) {
      setTimeout(function () { open.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 80);
      if (window.location.pathname !== '/dashboard/settings/') {
        history.replaceState(null, '', '/dashboard/settings/');
      }
    }
  }
  scrollToOpenSection();
  document.body.addEventListener('htmx:afterSwap', scrollToOpenSection);
})();
