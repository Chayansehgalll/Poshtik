/* Poshtik front-end — vanilla JS, no build step */
(function () {
  'use strict';
  const CFG = JSON.parse(document.getElementById('app-config').textContent || '{}');
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const csrf = CFG.csrf || '';
  const today = CFG.today || '';
  const sizes = Object.assign({ katori_ml: 150, bowl_ml: 180, glass_ml: 240, cup_ml: 200 }, CFG.sizes || {});
  const nf = (v, d = 0) => (v === null || v === undefined || isNaN(v)) ? '—' : Number(v).toFixed(d);
  const esc = (s) => String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const round = (v, d = 1) => Math.round(v * Math.pow(10, d)) / Math.pow(10, d);

  function toast(msg, type) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.className = 'alert ' + (type || 'error');
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add('hidden'), 5000);
  }

  async function api(url, opts) {
    opts = opts || {};
    const headers = Object.assign({ 'X-CSRF-Token': csrf }, opts.headers || {});
    let body = opts.body;
    if (body && !(body instanceof FormData) && typeof body !== 'string') {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, Object.assign({}, opts, { headers, body }));
    } catch (e) {
      throw new Error('Network error. Check your connection and try again.');
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* ignore */ }
    if (!res.ok) {
      const msg = (data && data.error) || ('Request failed (' + res.status + ')');
      const err = new Error(msg); err.status = res.status; throw err;
    }
    return data || {};
  }

  function reloadDate(date) {
    if (date && date !== today) location.href = '/dashboard?date=' + encodeURIComponent(date);
    else location.reload();
  }

  document.addEventListener('submit', (e) => {
    const f = e.target.closest('form[data-confirm]');
    if (f && !confirm(f.dataset.confirm)) e.preventDefault();
  }, true);

  /* ---------------- flashes ---------------- */
  setTimeout(() => { $$('#flashes .alert').forEach(a => a.classList.add('hidden')); }, 6000);

  /* ---------------- modals ---------------- */
  function openModal(el) { if (el) { el.classList.remove('hidden'); document.body.style.overflow = 'hidden'; } }
  function closeModal(el) {
    if (!el) return;
    el.classList.add('hidden'); document.body.style.overflow = '';
    if (el.id === 'add-modal') { const p = $('#ai-preview'); if (p) p.classList.add('hidden'); }
  }
  document.addEventListener('click', (e) => {
    const closeBtn = e.target.closest('[data-close-modal]');
    if (closeBtn) closeModal(closeBtn.closest('.modal-backdrop'));
    const backdrop = e.target.classList && e.target.classList.contains('modal-backdrop') ? e.target : null;
    if (backdrop) closeModal(backdrop);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') $$('.modal-backdrop:not(.hidden)').forEach(closeModal);
  });

  /* ---------------- add-food modal ---------------- */
  const addModal = $('#add-modal');
  let analysis = null;
  let analysisKind = 'text';
  let selectedFood = null;
  let quickLoaded = false;
  const lastSelected = {};
  const unitList = [
    ['g', 'grams'], ['katori', 'katori'], ['medium_bowl', 'medium bowl'], ['small_bowl', 'small bowl'],
    ['large_bowl', 'large bowl'], ['cup', 'cup'], ['glass', 'glass'], ['tbsp', 'tablespoon'], ['tsp', 'teaspoon'],
    ['piece', 'piece'], ['roti', 'roti'], ['slice', 'slice'], ['plate', 'plate'], ['serving', 'serving'], ['ml', 'ml']
  ];

  function inferMeal() {
    const h = new Date().getHours();
    if (h < 10) return 'breakfast';
    if (h < 12) return 'breakfast';
    if (h < 16) return 'lunch';
    if (h < 19) return 'snacks';
    return 'dinner';
  }

  function switchTab(name) {
    if (!addModal) return;
    $$('.tabs button', addModal).forEach(b => b.classList.toggle('active', b.dataset.tab === name));
    $$('.tab-panel', addModal).forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
    if (name === 'recent' && !quickLoaded) loadQuick();
    if (name === 'manual' && $('#manual-results') && !$('#manual-results').dataset.loaded) searchManual('');
  }

  function resetAddModal() {
    analysis = null; selectedFood = null; analysisKind = 'text';
    hide($('#ai-result')); hide($('#ai-error')); hide($('#ai-loading'));
    const t = $('#ai-text'); if (t) t.value = '';
    const img = $('#ai-image'); if (img) img.value = '';
    const pv = $('#ai-preview'); if (pv) { pv.classList.add('hidden'); pv.removeAttribute('src'); }
    const dz = $('#dropzone-text'); if (dz) dz.textContent = 'Tap to take or choose a photo of your plate';
    hide($('#manual-selected')); hide($('#custom-food'));
    const ms = $('#manual-search'); if (ms) ms.value = '';
    const mr = $('#manual-results'); if (mr) { mr.innerHTML = ''; delete mr.dataset.loaded; }
    $$('.tab-panel', addModal).forEach(p => { if (p.id === 'tab-manual' || p.id === 'tab-recent' || p.id === 'tab-photo') { /* keep */ } });
    switchTab('describe');
  }

  function hide(el) { if (el) el.classList.add('hidden'); }
  function show(el) { if (el) el.classList.remove('hidden'); }

  document.addEventListener('click', async (e) => {
    const opener = e.target.closest('[data-open-add]');
    if (opener && addModal) {
      resetAddModal();
      const meal = opener.dataset.meal || inferMeal();
      $('#add-meal-type').value = meal;
      $('#add-date').value = (document.querySelector('[data-date-context]') || {}).value || CFG.date || today;
      $('#add-date').max = today;
      openModal(addModal);
      if (opener.dataset.foodId) {
        switchTab('manual');
        try { const d = await api('/api/foods/' + opener.dataset.foodId); selectFood(d.food); }
        catch (err) { toast(err.message); }
      } else {
        if (opener.dataset.prefill) { const ta = $('#ai-text'); if (ta) ta.value = opener.dataset.prefill; }
        if (opener.dataset.tab) switchTab(opener.dataset.tab);
      }
      return;
    }
  });

  if (addModal) {
    $$('.tabs button', addModal).forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));
    const textarea = $('#ai-text');
    $$('#example-chips .chip').forEach(c => c.addEventListener('click', () => { textarea.value = c.dataset.example; textarea.focus(); }));

    /* --- AI analyze --- */
    function setAiLoading(on, text) {
      $('#ai-loading-text').textContent = text || 'Analyzing your meal…';
      $('#ai-loading').classList.toggle('hidden', !on);
      $('#btn-analyze-text').disabled = on;
      $('#btn-analyze-image').disabled = on;
      if (on) { hide($('#ai-error')); hide($('#ai-result')); }
    }
    function aiError(err) {
      const box = $('#ai-error');
      let msg = err.message || 'Something went wrong.';
      if (err.status === 413) msg = 'Photo upload is too large. Choose a smaller image and try again.';
      if (err.status === 503) msg += ' Add GEMINI_API_KEY to your environment to enable AI logging; manual search still works.';
      box.textContent = msg; show(box);
    }

    async function analyzeText() {
      const text = textarea.value.trim();
      if (text.length < 2) { toast('Describe what you ate first.'); textarea.focus(); return; }
      setAiLoading(true, 'Reading your description and Indian food composition…');
      try {
        const d = await api('/api/ai/analyze-text', { method: 'POST', body: { text } });
        analysisKind = 'text'; showAnalysis(d.analysis);
      } catch (err) { aiError(err); }
      finally { setAiLoading(false); }
    }
    $('#btn-analyze-text').addEventListener('click', analyzeText);
    textarea.addEventListener('keydown', (e) => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') analyzeText(); });

    /* voice */
    const voiceBtn = $('#btn-voice');
    if (voiceBtn) {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { voiceBtn.disabled = true; voiceBtn.title = 'Voice logging needs a browser with Speech Recognition (Chrome/Edge)'; }
      voiceBtn.addEventListener('click', () => {
        if (!SR) return;
        const rec = new SR();
        rec.lang = 'en-IN'; rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1;
        const status = $('#voice-status');
        let finalText = '';
        rec.onstart = () => { status.textContent = 'Listening… speak now'; voiceBtn.disabled = true; };
        rec.onresult = (ev) => {
          let interim = '';
          for (let i = ev.resultIndex; i < ev.results.length; i++) {
            const t = ev.results[i][0].transcript;
            if (ev.results[i].isFinal) finalText += t; else interim += t;
          }
          textarea.value = (finalText + interim).trim();
        };
        rec.onerror = (ev) => { status.textContent = ev.error === 'not-allowed' ? 'Microphone permission denied.' : 'Voice recognition error: ' + ev.error; };
        rec.onend = () => { voiceBtn.disabled = false; status.textContent = finalText ? 'Transcribed — review and press Analyze.' : ''; };
        try { rec.start(); } catch (e) { status.textContent = 'Could not start voice recognition.'; }
      });
    }

    /* image */
    const fileInput = $('#ai-image');
    const preview = $('#ai-preview');
    const maxSourceImageSize = 16 * 1024 * 1024;
    const maxUploadImageSize = 3.5 * 1024 * 1024;

    function loadImage(file) {
      return new Promise((resolve, reject) => {
        const url = URL.createObjectURL(file);
        const image = new Image();
        image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
        image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Could not read this image.')); };
        image.src = url;
      });
    }

    async function prepareImageUpload(file) {
      let image;
      try {
        image = typeof window.createImageBitmap === 'function'
          ? await window.createImageBitmap(file)
          : await loadImage(file);
      } catch (error) {
        try { image = await loadImage(file); }
        catch (fallbackError) {
          if (file.size <= maxUploadImageSize) return file;
          throw new Error('This photo format could not be resized. Choose a smaller JPEG, PNG or WebP image.');
        }
      }

      const width = image.width || image.naturalWidth;
      const height = image.height || image.naturalHeight;
      if (!width || !height) {
        if (image.close) image.close();
        if (file.size <= maxUploadImageSize) return file;
        throw new Error('Could not resize this photo. Choose a smaller image and try again.');
      }

      const canvas = document.createElement('canvas');
      const context = canvas.getContext('2d');
      if (!context) {
        if (image.close) image.close();
        if (file.size <= maxUploadImageSize) return file;
        throw new Error('Photo resizing is not supported in this browser.');
      }

      const dimensions = [1600, 1280, 1024, 820];
      const qualities = [0.84, 0.76, 0.68, 0.6];
      let compressed = null;
      for (let i = 0; i < dimensions.length; i++) {
        const scale = Math.min(1, dimensions[i] / Math.max(width, height));
        canvas.width = Math.round(width * scale);
        canvas.height = Math.round(height * scale);
        context.fillStyle = '#fff';
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.drawImage(image, 0, 0, canvas.width, canvas.height);
        compressed = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', qualities[i]));
        if (compressed && compressed.size <= maxUploadImageSize) break;
      }
      if (image.close) image.close();
      if (!compressed || compressed.size > maxUploadImageSize) {
        throw new Error('Could not reduce this photo enough to upload. Choose a smaller image.');
      }
      const name = file.name.replace(/\.[^.]+$/, '') || 'meal-photo';
      return new File([compressed], name + '.jpg', { type: 'image/jpeg', lastModified: file.lastModified });
    }

    fileInput.addEventListener('change', () => {
      const f = fileInput.files && fileInput.files[0];
      if (!f) return;
      if (f.size > maxSourceImageSize) { toast('Photo is too large (max 16 MB before resizing).'); fileInput.value = ''; return; }
      const url = URL.createObjectURL(f);
      preview.src = url; show(preview);
      $('#dropzone-text').textContent = f.name + ' selected — ready to analyze';
    });
    const dz = $('#dropzone');
    ['dragover', 'dragenter'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
    ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
    dz.addEventListener('drop', (e) => {
      const f = e.dataTransfer.files && e.dataTransfer.files[0];
      if (f && f.type.startsWith('image/')) {
        try { const dt = new DataTransfer(); dt.items.add(f); fileInput.files = dt.files; } catch (err) { }
        fileInput.dispatchEvent(new Event('change'));
      }
    });

    $('#btn-analyze-image').addEventListener('click', async () => {
      const f = fileInput.files && fileInput.files[0];
      if (!f) { toast('Choose or take a photo first.'); return; }
      setAiLoading(true, 'Preparing photo for upload…');
      try {
        const uploadFile = await prepareImageUpload(f);
        const fd = new FormData();
        fd.append('image', uploadFile, uploadFile.name);
        fd.append('hint', $('#ai-hint').value || '');
        setAiLoading(true, 'Looking at your plate and identifying each item…');
        const d = await api('/api/ai/analyze-image', { method: 'POST', body: fd });
        analysisKind = 'photo'; showAnalysis(d.analysis);
      } catch (err) { aiError(err); }
      finally { setAiLoading(false); }
    });

    /* --- results --- */
    function per100FromItem(it) {
      const g = Number(it.grams) || 0;
      const out = {};
      if (!g) return out;
      const n = it.nutrients || {};
      Object.keys(n).forEach(k => {
        if (n[k] !== null && n[k] !== undefined) out[k] = round(Number(n[k]) / g * 100, 4);
      });
      return out;
    }

    function showAnalysis(a) {
      analysis = a;
      analysis.items = (a.items || []).map(it => {
        const copy = Object.assign({}, it);
        if (!copy.per100) copy.per100 = per100FromItem(it);
        return copy;
      });
      $('#ai-summary').textContent = a.meal_summary || '';
      const oc = Number(a.overall_confidence || 0);
      const badge = $('#ai-confidence');
      badge.textContent = 'Confidence: ' + (oc >= 0.75 ? 'High' : oc >= 0.5 ? 'Medium' : 'Low') + ' (' + Math.round(oc * 100) + '%) · total ≈ ' + Math.round(a.total_kcal || 0) + ' kcal';
      badge.className = 'badge ' + (oc >= 0.75 ? 'green' : oc >= 0.5 ? 'orange' : 'danger');
      $('#ai-disclaimer').textContent = a.disclaimer || '';
      $('#ai-questions').classList.toggle('hidden', !(a.clarifying_questions && a.clarifying_questions.length));
      $('#ai-questions').innerHTML = (a.clarifying_questions && a.clarifying_questions.length)
        ? '<strong>Helpful to clarify (optional):</strong><ul style="margin:6px 0 0;padding-left:18px">' + a.clarifying_questions.map(q => '<li>' + esc(q) + '</li>').join('') + '</ul>' : '';
      renderResultItems();
      show($('#ai-result'));
      $('#ai-result').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function renderResultItems() {
      const box = $('#ai-items');
      if (!analysis || !analysis.items.length) { box.innerHTML = ''; hide($('#ai-result')); return; }
      box.innerHTML = analysis.items.map((it, i) => {
        const n = it.nutrients || {};
        const range = (it.kcal_low !== undefined) ? ('Range ≈ ' + Math.round(it.kcal_low) + '–' + Math.round(it.kcal_high) + ' kcal') : '';
        const src = it.source === 'database' ? '<span class="badge green">database match</span>' : '<span class="badge orange">AI estimate</span>';
        const quantity = Number(it.quantity);
        const unit = String(it.unit || '').trim();
        const hasQuantity = Number.isFinite(quantity) && quantity > 0 && unit && unit !== 'g';
        const unitOption = unitList.find(u => u[0] === unit);
        const unitLabel = unitOption ? unitOption[1] : unit;
        const meta = [];
        if (it.regional_variant) meta.push('Variant: ' + it.regional_variant);
        if (it.cooking_method) meta.push('Method: ' + it.cooking_method);
        if (it.hidden_fats) meta.push('Hidden fats: ' + it.hidden_fats);
        if (it.ingredients && it.ingredients.length) meta.push('Likely ingredients: ' + it.ingredients.join(', '));
        if (it.notes) meta.push(it.notes);
        return '<div class="result-item" data-ri="' + i + '">' +
          '<div class="ri-top">' +
          '<input type="text" data-ri-name value="' + esc(it.name) + '" aria-label="Food name">' +
          '<button type="button" class="icon-btn" data-ri-remove aria-label="Remove item" style="width:30px;height:30px">✕</button></div>' +
          '<div class="ri-portion">' +
          (hasQuantity
            ? '<label class="sr-only" for="ri-q-' + i + '">Quantity in ' + esc(unitLabel) + '</label>' +
              '<input id="ri-q-' + i + '" type="number" data-ri-quantity min="0.01" max="1000" step="0.1" value="' + esc(quantity) + '" inputmode="decimal" aria-label="Quantity">' +
              '<span class="muted">' + esc(unitLabel) + '</span><span class="muted">·</span>'
            : '') +
          '<label class="sr-only" for="ri-g-' + i + '">Portion grams</label>' +
          '<input id="ri-g-' + i + '" type="number" data-ri-grams min="1" max="5000" step="1" value="' + esc(it.grams) + '" inputmode="decimal" aria-label="Portion grams">' +
          '<span class="muted">g</span></div>' +
          '<div class="ri-macros"><span><b data-ri-kcal>' + nf(it.kcal) + '</b> kcal</span><span>P <b data-ri-p>' + nf(it.protein_g, 1) + '</b> g</span>' +
          '<span>C <b data-ri-c>' + nf(it.carbs_g, 1) + '</b> g</span><span>F <b data-ri-f>' + nf(it.fat_g, 1) + '</b> g</span>' +
          '<span>Fibre <b data-ri-fib>' + (it.fiber_g === null || it.fiber_g === undefined ? '—' : nf(it.fiber_g, 1)) + '</b> g</span>' +
          '<span class="ri-range" data-ri-range>' + esc(range) + '</span></div>' +
          '<div style="margin-top:6px">' + src + ' <span class="badge">conf ' + Math.round(Number(it.confidence || 0) * 100) + '%</span></div>' +
          '<div class="ri-note" data-ri-note>' + esc(it.data_note || '') + '</div>' +
          (meta.length ? '<div class="ri-note">' + esc(meta.join(' · ')) + '</div>' : '') +
          '</div>';
      }).join('');
    }

    async function recalcItem(i, changedField) {
      const it = analysis && analysis.items[i];
      if (!it) return;
      const card = $('[data-ri="' + i + '"]', $('#ai-items'));
      const name = $('[data-ri-name]', card).value.trim() || it.name;
      const gramsInput = $('[data-ri-grams]', card);
      const quantityInput = $('[data-ri-quantity]', card);
      let grams = parseFloat(gramsInput.value);
      let quantity = quantityInput ? parseFloat(quantityInput.value) : Number(it.quantity);
      if (quantityInput && (!Number.isFinite(quantity) || quantity <= 0 || quantity > 1000)) {
        toast('Enter a quantity between 0.01 and 1000.');
        return;
      }
      if (changedField === 'quantity') {
        grams = Number(it.grams) * quantity / Number(it.quantity);
      } else if (changedField === 'grams' && quantityInput) {
        quantity = Number(it.quantity) * grams / Number(it.grams);
        if (!Number.isFinite(quantity) || quantity <= 0 || quantity > 1000) { toast('The matching quantity must be between 0.01 and 1000.'); return; }
      }
      if (isNaN(grams) || grams < 1 || grams > 5000) { toast('Enter grams between 1 and 5000.'); return; }
      it.name = name; it.grams = round(grams, 1);
      if (quantityInput) it.quantity = round(quantity, 2);
      gramsInput.value = it.grams;
      if (quantityInput) quantityInput.value = it.quantity;
      try {
        const d = await api('/api/ai/recalculate', {
          method: 'POST',
          body: { name: name, grams: grams, food_id: it.matched ? it.food_id : null, per100: it.per100 || per100FromItem(it) }
        });
        const r = d.item;
        Object.assign(it, {
          matched: r.matched, food_id: r.food_id || null, db_name: r.db_name, nutrients: r.nutrients,
          kcal: r.kcal, protein_g: r.protein_g, carbs_g: r.carbs_g, fat_g: r.fat_g, fiber_g: r.fiber_g,
          source: r.source, data_confidence: r.data_confidence, data_note: r.data_note,
          kcal_low: r.kcal_low, kcal_high: r.kcal_high
        });
        renderResultItems();
      } catch (err) {
        if (err.status === 404) {
          // no DB match and no per-100 estimate: leave user's values; label as manual
          it.matched = false; it.food_id = null; it.source = 'ai_estimate'; it.data_confidence = 'estimated';
          it.nutrients = Object.assign({}, it.nutrients);
          it.data_note = 'No database match and no per-100g estimate available; edit values by logging then editing.';
          renderResultItems();
        } else toast(err.message);
      }
    }

    $('#ai-items').addEventListener('change', (e) => {
      const card = e.target.closest('[data-ri]');
      if (!card) return;
      const i = Number(card.dataset.ri);
      if (e.target.matches('[data-ri-name]')) recalcItem(i, 'name');
      else if (e.target.matches('[data-ri-grams]')) recalcItem(i, 'grams');
      else if (e.target.matches('[data-ri-quantity]')) recalcItem(i, 'quantity');
    });
    $('#ai-items').addEventListener('click', (e) => {
      if (!e.target.closest('[data-ri-remove]')) return;
      const card = e.target.closest('[data-ri]');
      const i = Number(card.dataset.ri);
      analysis.items.splice(i, 1);
      renderResultItems();
    });

    $('#ai-discard').addEventListener('click', () => { analysis = null; hide($('#ai-result')); });
    $('#ai-confirm').addEventListener('click', async () => {
      if (!analysis || !analysis.items.length) return;
      const meal = $('#add-meal-type').value;
      const date = $('#add-date').value || today;
      const items = analysis.items.map(it => ({
        name: it.matched && it.db_name ? (it.name || it.db_name) : it.name,
        food_id: it.matched ? it.food_id : null,
        grams: it.grams,
        quantity: it.quantity, unit: it.unit,
        nutrients: it.nutrients || {},
        meal_type: meal, log_date: date,
        source: it.source === 'database' ? 'database' : analysisKind,
        confidence: it.data_confidence || 'ai_estimate',
        notes: [it.notes, it.hidden_fats ? 'Hidden fats: ' + it.hidden_fats : '', it.ingredients && it.ingredients.length ? 'Ingredients: ' + it.ingredients.join(', ') : '', it.cooking_method ? 'Method: ' + it.cooking_method : ''].filter(Boolean).join(' · ').slice(0, 380)
      }));
      const btn = $('#ai-confirm'); btn.disabled = true; btn.textContent = 'Adding…';
      try {
        const d = await api('/api/meals/add-batch', { method: 'POST', body: { items, meal_type: meal, log_date: date } });
        if (d.errors && d.errors.length) toast(d.errors.join('; '));
        reloadDate(date);
      } catch (err) { toast(err.message); btn.disabled = false; btn.textContent = 'Add to log'; }
    });

    /* --- manual search --- */
    let searchTimer = null;
    const manualSearch = $('#manual-search');
    const manualResults = $('#manual-results');
    async function searchManual(q) {
      manualResults.innerHTML = '<div class="loading-box"><span class="spinner"></span> Searching…</div>';
      try {
        const d = await api('/api/foods/search?q=' + encodeURIComponent(q || ''));
        d.items.forEach(f => { _foodCache[f.id] = f; });
        manualResults.dataset.loaded = '1';
        if (!d.items.length) {
          manualResults.innerHTML = '<div class="empty search-empty"><span class="big-emoji">🍽️</span><p>No match for “' + esc(q) + '” in the database.</p>' +
            '<div class="quick-actions" style="justify-content:center">' +
            '<button type="button" class="btn small" data-goto-tab="describe" data-prefill="' + esc(q) + '">Describe it instead</button>' +
            '<button type="button" class="btn secondary small" data-goto-tab="photo">Add a photo</button>' +
            '</div><p class="hint" style="margin-top:10px">Or scroll down to add it as a custom food.</p></div>';
          return;
        }
        manualResults.innerHTML = d.items.map(f =>
          '<button type="button" class="food-row" data-food-id="' + f.id + '"><span><span class="fn">' + esc(f.name) + '</span>' +
          (f.hindi ? ' <span class="muted" lang="hi">' + esc(f.hindi) + '</span>' : '') +
          '<br><span class="fm">' + esc(f.category_label) + ' · ' + esc(f.state) + ' · ' + esc(f.diet) + ' · per 100 g: P ' + nf(f.protein_g, 1) + ' · C ' + nf(f.carbs_g, 1) + ' · F ' + nf(f.fat_g, 1) + '</span></span>' +
          '<span class="fk">' + nf(f.kcal) + ' kcal</span></button>').join('');
      } catch (err) { manualResults.innerHTML = '<div class="alert error">' + esc(err.message) + '</div>'; }
    }
    manualSearch.addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => searchManual(manualSearch.value.trim()), 280);
    });
    manualResults.addEventListener('click', (e) => {
      const row = e.target.closest('.food-row');
      if (!row) return;
      const f = _foodCache[row.dataset.foodId];
      if (f) selectFood(f);
      else api('/api/foods/' + row.dataset.foodId).then(d => selectFood(d.food)).catch(err => toast(err.message));
    });
    addModal.addEventListener('click', (e) => {
      const go = e.target.closest('[data-goto-tab]');
      if (!go) return;
      const to = go.dataset.gotoTab;
      if (to === 'describe') {
        const ta = $('#ai-text');
        const pre = go.dataset.prefill || manualSearch.value.trim();
        if (ta && pre) { ta.value = pre; ta.focus(); }
      }
      switchTab(to);
    });

    const _foodCache = {};

    function gramsFor(food, qty, unit) {
      qty = Number(qty) || 0;
      if (qty <= 0) return 0;
      const d = /milk|curd|yogurt|lassi|chaas|buttermilk|oil|ghee|water|tea|coffee|juice|sambar|rasam|soup/i.test(food.name || '') ? 1.03 : 1;
      if (unit === 'g') return qty;
      if (unit === 'ml') return qty * d;
      const vol = { tsp: 5, tbsp: 15, katori: sizes.katori_ml, small_bowl: 100, medium_bowl: sizes.bowl_ml, large_bowl: 250, glass: sizes.glass_ml, cup: sizes.cup_ml || 200 };
      if (vol[unit]) return qty * vol[unit] * (unit === 'katori' || /bowl|cup|glass/.test(unit) ? d : 1);
      if (unit === 'plate') return qty * 350;
      if (unit === 'roti' || unit === 'piece' || unit === 'slice' || unit === 'serving') {
        const s = (food.servings || []);
        const match = s.find(x => (x.unit || '').toLowerCase() === unit) || (unit === 'serving' ? s[0] : null) || (unit === 'piece' ? s[0] : null);
        if (match) return qty * Number(match.grams);
        return qty * Number(food.serving_grams || 100);
      }
      return 0;
    }

    function updateManualPreview() {
      if (!selectedFood) return;
      const gramsInput = $('#ms-grams');
      let grams = parseFloat(gramsInput.value);
      if (isNaN(grams) || grams <= 0) {
        grams = gramsFor(selectedFood, parseFloat($('#ms-quantity').value), $('#ms-unit').value);
      }
      if (!grams || grams <= 0) { $('#ms-preview').textContent = 'Enter a quantity and unit, or grams.'; return; }
      const f = 100 / grams;
      $('#ms-preview').textContent = '≈ ' + round(grams, 1) + ' g → ' + nf(selectedFood.kcal * grams / 100) + ' kcal · P ' + nf(selectedFood.protein_g * grams / 100, 1) + ' g · C ' + nf(selectedFood.carbs_g * grams / 100, 1) + ' g · F ' + nf(selectedFood.fat_g * grams / 100, 1) + ' g';
      $('#ms-preview').dataset.grams = grams;
    }

    function selectFood(f) {
      if (!f) return;
      selectedFood = f; _foodCache[f.id] = f;
      show($('#manual-selected'));
      $('#ms-name').textContent = f.name;
      $('#ms-info').textContent = f.category_label + ' · ' + f.state + ' · per 100 g: ' + nf(f.kcal) + ' kcal, P ' + nf(f.protein_g, 1) + ' g, C ' + nf(f.carbs_g, 1) + ' g, F ' + nf(f.fat_g, 1) + ' g, fibre ' + (f.fiber_g === null || f.fiber_g === undefined ? '—' : nf(f.fiber_g, 1)) + ' g · ' + (f.confidence === 'reference' ? 'curated reference' : 'estimated');
      const sel = $('#ms-unit');
      sel.innerHTML = unitList.map(u => '<option value="' + u[0] + '">' + u[1] + '</option>').join('');
      const preferred = (f.servings || []).find(s => ['katori', 'piece', 'roti', 'slice', 'glass', 'cup', 'serving', 'medium_bowl', 'small_bowl', 'tbsp', 'tsp'].includes(s.unit));
      sel.value = preferred ? preferred.unit : (f.state === 'as served' ? 'serving' : 'g');
      $('#ms-quantity').value = 1;
      $('#ms-grams').value = '';
      updateManualPreview();
    }
    $('#ms-quantity').addEventListener('input', () => { $('#ms-grams').value = ''; updateManualPreview(); });
    $('#ms-unit').addEventListener('change', () => { $('#ms-grams').value = ''; updateManualPreview(); });
    $('#ms-grams').addEventListener('input', updateManualPreview);
    $('#ms-clear').addEventListener('click', () => { selectedFood = null; hide($('#manual-selected')); manualSearch.focus(); });
    $('#ms-add').addEventListener('click', async () => {
      if (!selectedFood) return;
      const grams = parseFloat($('#ms-grams').value);
      const payload = {
        food_id: selectedFood.id, name: selectedFood.name,
        meal_type: $('#add-meal-type').value, log_date: $('#add-date').value || today, source: 'manual'
      };
      if (!isNaN(grams) && grams > 0) payload.grams = grams;
      else { payload.quantity = parseFloat($('#ms-quantity').value); payload.unit = $('#ms-unit').value; }
      if (!(payload.grams > 0) && !(payload.quantity > 0)) { toast('Enter a valid quantity.'); return; }
      try { await api('/api/meals/add', { method: 'POST', body: payload }); reloadDate(payload.log_date); }
      catch (err) { toast(err.message); }
    });

    /* custom food */
    $('#toggle-custom').addEventListener('click', () => $('#custom-food').classList.toggle('hidden'));
    $('#cf-add').addEventListener('click', async () => {
      const name = $('#cf-name').value.trim();
      const kcal = parseFloat($('#cf-kcal').value);
      if (!name) { toast('Enter the food name.'); return; }
      if (isNaN(kcal) || kcal < 0) { toast('Enter calories for the portion.'); return; }
      const payload = {
        name: name, grams: parseFloat($('#cf-grams').value) || null,
        meal_type: $('#add-meal-type').value, log_date: $('#add-date').value || today, source: 'manual', confidence: 'user_entered',
        nutrients: {
          kcal: kcal, protein_g: parseFloat($('#cf-protein').value) || 0, carbs_g: parseFloat($('#cf-carbs').value) || 0,
          fat_g: parseFloat($('#cf-fat').value) || 0, fiber_g: $('#cf-fiber').value === '' ? null : (parseFloat($('#cf-fiber').value) || 0)
        }
      };
      try { await api('/api/meals/add', { method: 'POST', body: payload }); reloadDate(payload.log_date); }
      catch (err) { toast(err.message); }
    });

    /* recent */
    async function loadQuick() {
      const box = $('#recent-list');
      try {
        const d = await api('/api/quick-items'); quickLoaded = true;
        const list = [];
        if (d.frequent && d.frequent.length) {
          list.push('<div class="hint" style="margin:6px 0 4px;font-weight:600">Frequently eaten</div>');
          list.push(d.frequent.map(q => quickRow(q, 'Frequent')).join(''));
        }
        if (d.recent && d.recent.length) {
          list.push('<div class="hint" style="margin:12px 0 4px;font-weight:600">Recently logged</div>');
          list.push(d.recent.map(q => quickRow(q, 'Recent')).join(''));
        }
        box.innerHTML = list.length ? list.join('') : '<div class="empty">No history yet — log your first meal and it will appear here.</div>';
      } catch (err) { box.innerHTML = '<div class="alert error">' + esc(err.message) + '</div>'; }
    }
    function quickRow(q, tag) {
      return '<button type="button" class="food-row" data-quick-item="' + esc(JSON.stringify(q)) + '" style="margin-bottom:6px">' +
        '<span><span class="fn">' + esc(q.name) + '</span><br><span class="fm">' + (q.grams ? nf(q.grams) + ' g · ' : '') + nf(q.kcal) + ' kcal · ' + esc(q.meal_type || '') + (q.count ? ' · logged ' + q.count + '×' : '') + '</span></span>' +
        '<span class="fk">+ Add</span></button>';
    }
    $('#recent-list').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-quick-item]');
      if (!btn) return;
      let q; try { q = JSON.parse(btn.dataset.quickItem); } catch (err) { return; }
      const meal = $('#add-meal-type').value, date = $('#add-date').value || today;
      const payload = { name: q.name, food_id: q.food_id || null, grams: q.grams, nutrients: q.nutrients || {}, meal_type: meal, log_date: date, source: 'quick_add', confidence: q.food_id ? 'reference' : 'estimated' };
      try { await api('/api/meals/add', { method: 'POST', body: payload }); reloadDate(date); }
      catch (err) { toast(err.message); }
    });
    loadQuick();
  }

  /* ---------------- edit / delete entry ---------------- */
  document.addEventListener('click', (e) => {
    const edit = e.target.closest('[data-edit-entry]');
    if (edit) {
      const m = $('#edit-modal'); if (!m) return;
      $('#edit-id').value = edit.dataset.id;
      $('#edit-name').value = edit.dataset.name || '';
      $('#edit-grams').value = edit.dataset.grams || '';
      $('#edit-meal').value = edit.dataset.meal || 'lunch';
      $('#edit-date').value = edit.dataset.date || today;
      openModal(m);
      return;
    }
    const del = e.target.closest('[data-delete-entry]');
    if (del) {
      if (!confirm('Delete "' + (del.dataset.name || 'this item') + '" from this day?')) return;
      api('/api/meals/' + del.dataset.deleteEntry, { method: 'DELETE' }).then(() => location.reload()).catch(err => toast(err.message));
      return;
    }
    const water = e.target.closest('[data-water]');
    if (water) {
      api('/api/water', { method: 'POST', body: { ml: Number(water.dataset.water) } }).then(() => location.reload()).catch(err => toast(err.message));
      return;
    }
    if (e.target.closest('[data-water-undo]')) {
      api('/api/water', { method: 'POST', body: { action: 'undo' } }).then(() => location.reload()).catch(err => toast(err.message));
      return;
    }
    const quick = e.target.closest('[data-quick-add]');
    if (quick) {
      const meal = quick.dataset.meal || inferMeal();
      let nutrients = {}; try { nutrients = JSON.parse(quick.dataset.nutrients || '{}'); } catch (err) { }
      const payload = { name: quick.dataset.name, food_id: quick.dataset.foodId || null, grams: parseFloat(quick.dataset.grams) || null, nutrients, meal_type: meal, log_date: CFG.date || today, source: 'quick_add', confidence: quick.dataset.foodId ? 'reference' : 'estimated' };
      api('/api/meals/add', { method: 'POST', body: payload }).then(() => location.reload()).catch(err => toast(err.message));
    }
  });

  const editSave = $('#edit-save');
  if (editSave) {
    editSave.addEventListener('click', async () => {
      const id = $('#edit-id').value;
      const grams = parseFloat($('#edit-grams').value);
      if (isNaN(grams) || grams <= 0 || grams > 5000) { toast('Enter grams between 1 and 5000.'); return; }
      const payload = { name: $('#edit-name').value.trim(), grams: grams, meal_type: $('#edit-meal').value, log_date: $('#edit-date').value };
      editSave.disabled = true;
      try { await api('/api/meals/' + id, { method: 'PATCH', body: payload }); reloadDate(payload.log_date); }
      catch (err) { toast(err.message); editSave.disabled = false; }
    });
  }

  /* ---------------- onboarding ---------------- */
  const obForm = $('#onboard-form');
  if (obForm) {
    const card = $('#onboard-card');
    const editMode = card.classList.contains('edit-mode');
    const steps = $$('.ob-step', card);
    let step = 1;
    const nextBtn = $('#ob-next'), backBtn = $('#ob-back'), submitBtn = $('#ob-submit'), progress = $('#ob-progress');

    function showStep(n) {
      step = Math.max(1, Math.min(steps.length, n));
      steps.forEach(s => s.classList.toggle('active', Number(s.dataset.step) === step));
      $$('span', progress).forEach((sp, i) => sp.classList.toggle('done', i < step));
      $('#ob-current').textContent = step;
      backBtn.disabled = step === 1;
      nextBtn.classList.toggle('hidden', step === steps.length);
      submitBtn.classList.toggle('hidden', step !== steps.length);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
    function validateStep() {
      const s = steps[step - 1];
      const req = $$('[required]', s).filter(el => el.type !== 'radio' && el.type !== 'checkbox');
      for (const el of req) {
        if (!el.value || !el.checkValidity()) { el.focus(); el.reportValidity && el.reportValidity(); toast('Please complete the required field.'); return false; }
      }
      if (step === 1) {
        if (!($('#ob-dob').value || $('#ob-age').value)) { toast('Enter your date of birth or age.'); $('#ob-dob').focus(); return false; }
        if (!($('#ob-height-cm').value || $('#ob-height-ft').value)) { toast('Enter your height.'); $('#ob-height-cm').focus(); return false; }
        if (!obForm.querySelector('input[name=sex]:checked')) { toast('Select biological sex.'); return false; }
        if (!$('#ob-weight').value) { toast('Enter your current weight.'); $('#ob-weight').focus(); return false; }
      }
      return true;
    }
    if (!editMode) {
      nextBtn.addEventListener('click', () => { if (validateStep()) showStep(step + 1); });
      backBtn.addEventListener('click', () => showStep(step - 1));
      showStep(1);
    }

    /* height toggle */
    const cmWrap = $('#height-cm-wrap'), ftWrap = $('#height-ft-wrap');
    function syncHeight() {
      const unit = (obForm.querySelector('input[name=height_unit]:checked') || {}).value || 'cm';
      cmWrap.classList.toggle('hidden', unit !== 'cm');
      ftWrap.classList.toggle('hidden', unit !== 'ft');
      if (unit === 'cm') { $('#ob-height-ft').value = ''; $('#ob-height-in').value = ''; }
      else $('#ob-height-cm').value = '';
    }
    $$('input[name=height_unit]', obForm).forEach(r => r.addEventListener('change', syncHeight));
    syncHeight();

    /* goal / rate */
    const rateField = $('#rate-field'), rateWarn = $('#rate-warning'), rateInput = $('#ob-rate');
    const pills = $$('#rate-pills .rate-pill');
    function currentGoal() { const g = obForm.querySelector('input[name=goal]:checked'); return g ? g.value : 'gain'; }
    function syncGoal(resetRate) {
      const g = currentGoal();
      const needsRate = ['lose', 'gain', 'muscle', 'recomp'].includes(g);
      rateField.classList.toggle('hidden', !needsRate);
      const pillGroup = (g === 'lose') ? 'lose' : 'gain';
      pills.forEach(p => {
        const show = needsRate && p.dataset.for === pillGroup;
        p.classList.toggle('hidden', !show);
        const inp = $('input', p);
        inp.checked = false;
        if (show && !resetRate) { /* set below */ }
      });
      if (needsRate) {
        let v = parseFloat(rateInput.value);
        const max = g === 'lose' ? 1.0 : 0.5;
        if (resetRate || isNaN(v) || v <= 0 || v > 1.5) { v = g === 'lose' ? 0.75 : 0.25; rateInput.value = v; }
        if (g === 'recomp' && resetRate) { rateInput.value = 0.25; }
        pills.forEach(p => { if (p.dataset.for === pillGroup && Number($('input', p).value) === Number(rateInput.value)) $('input', p).checked = true; });
      }
      updateRateWarning();
    }
    function updateRateWarning() {
      const g = currentGoal();
      if (!['lose', 'gain', 'muscle', 'recomp'].includes(g)) { rateWarn.classList.add('hidden'); return; }
      const rate = parseFloat(rateInput.value) || 0;
      const w = parseFloat($('#ob-weight').value) || 0;
      const age = parseFloat($('#ob-age').value) || 0;
      let msg = '';
      if (g === 'lose') {
        if (rate > 1.0 || (w && rate > w * 0.01)) msg = 'This rate is faster than the commonly recommended 0.5–1% of body weight per week. It may be hard to sustain and can cost lean muscle. We will cap your calories at a safe floor.';
        if (age && age < 18 && rate > 0.25) msg = 'For people under 18, weight-loss rates above 0.25 kg/week are not recommended. We will reduce the rate to 0.25 kg/week.';
      } else {
        if (rate > 0.5) msg = 'Gaining faster than 0.5 kg/week mostly adds fat. We will cap the surplus.';
      }
      rateWarn.textContent = msg;
      rateWarn.classList.toggle('hidden', !msg);
    }
    $$('input[name=goal]', obForm).forEach(r => r.addEventListener('change', () => syncGoal(true)));
    pills.forEach(p => {
      const inp = $('input', p);
      inp.addEventListener('change', () => { if (inp.checked) { rateInput.value = inp.value; updateRateWarning(); } });
    });
    rateInput.addEventListener('input', () => {
      const g = currentGoal(); const pillGroup = (g === 'lose') ? 'lose' : 'gain';
      pills.forEach(p => { if (p.dataset.for === pillGroup) $('input', p).checked = Number($('input', p).value) === Number(rateInput.value); });
      updateRateWarning();
    });
    $('#ob-weight').addEventListener('input', updateRateWarning);
    syncGoal(false);

    /* before submitting, ensure age is set if only dob given (server handles dob) */
    obForm.addEventListener('submit', (e) => {
      if (!editMode && step !== steps.length) { e.preventDefault(); return; }
      if (!obForm.querySelector('input[name=goal]:checked')) { /* default gain is pre-checked in template */ }
    });
  }

  /* ---------------- recipe builder ---------------- */
  const recipeForm = $('#recipe-form');
  if (recipeForm) {
    let foods = [];
    try { foods = JSON.parse($('#recipe-foods').textContent || '[]'); } catch (e) { foods = []; }
    const byName = {}; const byId = {};
    foods.forEach(f => { byName[f.name.toLowerCase()] = f; byId[f.id] = f; });
    const rows = $('#ing-rows');
    const keys = ['kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g'];

    function addRow(prefill) {
      prefill = prefill || {};
      const div = document.createElement('div');
      div.className = 'ing-row';
      div.innerHTML =
        '<div class="ing-name"><label class="sr-only">Ingredient</label><input type="text" name="ing_name[]" list="food-list" placeholder="Search food or type custom" autocomplete="off"></div>' +
        '<input type="hidden" name="ing_food_id[]" value="">' +
        '<div><label class="sr-only">Grams</label><input type="number" name="ing_grams[]" min="0.1" max="5000" step="0.1" placeholder="g" inputmode="decimal" value="' + esc(prefill.grams || '') + '"></div>' +
        '<div><label class="sr-only">State</label><select name="ing_state[]"><option value="raw">raw</option><option value="cooked">cooked</option></select></div>' +
        keys.map(k => '<div><label class="sr-only">' + k + ' per 100g</label><input type="number" name="ing_' + k + '100[]" min="0" step="0.1" placeholder="' + k.replace('_g', '') + ' /100g" inputmode="decimal"></div>').join('') +
        '<button type="button" class="icon-btn" data-ing-remove aria-label="Remove ingredient">✕</button>';
      rows.appendChild(div);
      const nameInput = $('input[name="ing_name[]"]', div);
      nameInput.addEventListener('change', () => applyFood(div, nameInput.value));
      $('[data-ing-remove]', div).addEventListener('click', () => { div.remove(); });
      return div;
    }
    function applyFood(div, rawName) {
      const f = byName[(rawName || '').trim().toLowerCase()];
      const fid = $('input[name="ing_food_id[]"]', div);
      const inputs = keys.map(k => $('input[name="ing_' + k + '100[]"]', div));
      if (f) {
        fid.value = f.id;
        inputs.forEach((inp, i) => {
          const v = f.nutrients[keys[i]];
          inp.value = v === null || v === undefined ? '' : v;
          inp.readOnly = true; inp.style.opacity = '.7';
        });
        const st = $('select[name="ing_state[]"]', div);
        st.value = (f.state === 'raw') ? 'raw' : 'cooked';
      } else {
        fid.value = '';
        inputs.forEach(inp => { inp.readOnly = false; inp.style.opacity = ''; });
      }
    }
    $('#ing-add').addEventListener('click', () => addRow());
    addRow(); addRow();
    recipeForm.addEventListener('submit', (e) => {
      // remove completely empty rows
      $$('.ing-row', rows).forEach(r => {
        const n = $('input[name="ing_name[]"]', r).value.trim();
        const g = $('input[name="ing_grams[]"]', r).value.trim();
        if (!n && !g) r.remove();
      });
      if (!$$('.ing-row', rows).length) { e.preventDefault(); toast('Add at least one ingredient.'); }
    });
  }

  /* ---------------- recipe log portion hint ---------------- */
  const rpG = $('#rp-grams'), rpS = $('#rp-serv');
  if (rpG && rpS) {
    $$('input[name=portion_mode]').forEach(r => r.addEventListener('change', () => {
      const byServ = $('input[name=portion_mode]:checked').value === 'servings';
      rpG.disabled = byServ; rpS.disabled = !byServ;
    }));
  }

  /* ---------------- coach ---------------- */
  const coachForm = $('#coach-form');
  if (coachForm) {
    const chat = $('#coach-chat'), qInput = $('#coach-q'), sendBtn = $('#coach-send'), resetBtn = $('#coach-reset');
    const WELCOME = 'Namaste! I am your nutrition coach and I can only help with food, diet, and your logged meals. I can look at your recent logs and targets. Ask me things like “Why was my lunch so high in calories?”, “How can I add more protein with Indian foods?”, or “What should I eat for dinner with what’s left today?” I use your logged data, and I won’t diagnose or prescribe — for medical conditions please see a registered dietitian or doctor.';
    function scrollChat() { chat.scrollTop = chat.scrollHeight; }
    function formatCoach(text) {
      let t = String(text === null || text === undefined ? '' : text).replace(/\r\n?/g, '\n');
      t = t.replace(/```[\s\S]*?```/g, '');
      t = t.replace(/`([^`]*)`/g, '$1');
      t = t.replace(/^[ \t]{0,3}#{1,6}[ \t]*/gm, '');
      t = t.replace(/(\*\*|__)(.+?)\1/g, '$2');
      t = t.replace(/(^|[^\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])/g, '$1$2');
      t = t.replace(/^[ \t]*[*+\u2022][ \t]+/gm, '\u2022 ');
      t = t.replace(/\*/g, '');
      t = t.replace(/[ \t]+\n/g, '\n');
      t = t.replace(/\n{3,}/g, '\n\n');
      return t.trim();
    }
    function addMsg(role, text) {
      const d = document.createElement('div'); d.className = 'msg ' + role; d.textContent = text; chat.appendChild(d);
      scrollChat(); return d;
    }
    scrollChat();
    let busy = false;
    async function ask(q) {
      q = (q || '').trim(); if (!q || busy) return;
      busy = true;
      if (resetBtn) resetBtn.disabled = false;
      addMsg('user', q);
      qInput.value = ''; sendBtn.disabled = true;
      const out = addMsg('assistant', '…');
      out.classList.add('streaming');
      let raw = '';
      try {
        const res = await fetch('/api/coach/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
          body: JSON.stringify({ question: q })
        });
        if (!res.ok) {
          let msg = 'Request failed (' + res.status + ')';
          try { const j = await res.json(); if (j && j.error) msg = j.error; } catch (e) { /* ignore */ }
          const err = new Error(msg); err.status = res.status; throw err;
        }
        const reader = res.body && res.body.getReader ? res.body.getReader() : null;
        if (!reader) {
          const j = await res.json();
          raw = j.answer || '';
          out.textContent = formatCoach(raw);
        } else {
          const dec = new TextDecoder();
          let buf = '';
          let done = false;
          while (!done) {
            const chunk = await reader.read();
            done = chunk.done;
            buf += dec.decode(chunk.value || new Uint8Array(), { stream: !chunk.done });
            let idx;
            while ((idx = buf.indexOf('\n\n')) !== -1) {
              const block = buf.slice(0, idx); buf = buf.slice(idx + 2);
              block.split('\n').forEach(line => {
                if (line.indexOf('data:') !== 0) return;
                let ev; try { ev = JSON.parse(line.slice(5).trim()); } catch (e) { return; }
                if (ev.type === 'delta') { raw += ev.text || ''; out.textContent = formatCoach(raw) || '…'; }
                else if (ev.type === 'done') { raw = ev.answer || raw; out.textContent = raw; }
                else if (ev.type === 'error') { throw new Error(ev.error || 'The coach could not reply right now.'); }
              });
              scrollChat();
            }
          }
          if (raw) out.textContent = formatCoach(raw);
        }
      } catch (err) {
        out.textContent = raw ? formatCoach(raw) : ('Sorry — ' + (err.message || 'something went wrong.'));
      } finally {
        out.classList.remove('streaming');
        if (!out.textContent || out.textContent === '…') out.textContent = 'Sorry — the coach could not reply right now.';
        busy = false; sendBtn.disabled = false; qInput.focus();
        scrollChat();
      }
    }
    if (resetBtn) resetBtn.addEventListener('click', async () => {
      if (busy) return;
      if (!confirm('Reset this chat? All saved coach messages will be removed.')) return;
      resetBtn.disabled = true;
      try {
        await api('/api/coach/reset', { method: 'POST' });
        chat.innerHTML = '';
        addMsg('assistant', WELCOME);
        qInput.focus();
      } catch (err) { toast(err.message); resetBtn.disabled = false; }
    });
    coachForm.addEventListener('submit', (e) => { e.preventDefault(); ask(qInput.value); });
    $$('#coach-chips .chip').forEach(c => c.addEventListener('click', () => { qInput.value = c.textContent.trim(); ask(qInput.value); }));
  }

  /* ---------------- charts ---------------- */
  function chartColors() {
    const cs = getComputedStyle(document.documentElement);
    return {
      text: cs.getPropertyValue('--muted').trim(), grid: 'rgba(128,140,133,.16)',
      brand: cs.getPropertyValue('--brand').trim(), accent: cs.getPropertyValue('--accent').trim(),
      protein: cs.getPropertyValue('--protein').trim()
    };
  }
  function initCharts() {
    if (!window.Chart) return;
    const col = chartColors();
    const wd = $('#weight-data'), wc = $('#weight-chart');
    if (wd && wc) {
      let pts = []; try { pts = JSON.parse(wd.textContent || '[]'); } catch (e) { pts = []; }
      const labels = pts.map(p => p.date.slice(5));
      new Chart(wc, {
        type: 'line',
        data: {
          labels: labels,
          datasets: [
            { label: 'Daily weight (kg)', data: pts.map(p => p.weight), borderColor: col.brand, backgroundColor: 'rgba(79,177,135,.14)', pointRadius: 3, pointHoverRadius: 5, tension: .25, spanGaps: true, fill: true },
            { label: '7-day trend', data: pts.map(p => p.trend), borderColor: col.accent, borderWidth: 3, pointRadius: 0, tension: .35, spanGaps: true, fill: false }
          ]
        },
        options: {
          responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
          plugins: { legend: { labels: { color: col.text, boxWidth: 12, usePointStyle: true } }, tooltip: { callbacks: { label: c => c.dataset.label + ': ' + Number(c.parsed.y).toFixed(2) + ' kg' } } },
          scales: { x: { ticks: { color: col.text, maxTicksLimit: 8, maxRotation: 0 }, grid: { display: false } }, y: { ticks: { color: col.text, callback: v => v + ' kg' }, grid: { color: col.grid }, suggestedMin: Math.min.apply(null, pts.map(p => p.weight).concat(pts.map(p => p.trend).filter(v => v !== null))) - 1, suggestedMax: Math.max.apply(null, pts.map(p => p.weight).concat(pts.map(p => p.trend).filter(v => v !== null))) + 1 } }
        }
      });
    }
    const rd = $('#report-data'), rc = $('#report-chart');
    if (rd && rc && wd === null) {
      // handled below (separate guard)
    }
    if (rd && rc) {
      let obj = {}; try { obj = JSON.parse(rd.textContent || '{}'); } catch (e) { obj = {}; }
      const days = obj.days || [];
      new Chart(rc, {
        type: 'bar',
        data: {
          labels: days.map(d => d.date.slice(5)),
          datasets: [
            { type: 'bar', label: 'Calories', data: days.map(d => d.logged ? d.kcal : null), backgroundColor: days.map(d => d.kcal > obj.target * 1.1 ? col.accent : col.brand), borderRadius: 6, maxBarThickness: 34 },
            { type: 'line', label: 'Target', data: days.map(() => obj.target), borderColor: col.text, borderDash: [5, 5], borderWidth: 1.5, pointRadius: 0, tension: 0 }
          ]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { labels: { color: col.text, boxWidth: 12, usePointStyle: true } }, tooltip: { callbacks: { label: c => c.dataset.label + ': ' + Math.round(c.parsed.y) + ' kcal' } } },
          scales: { x: { ticks: { color: col.text }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: col.text }, grid: { color: col.grid } } }
        }
      });
    }
  }
  function bootCharts() {
    if (window.Chart) { initCharts(); return; }
    // Chart.js is loaded with defer after app.js; wait briefly for it (or for network CDN).
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (window.Chart || tries > 60) { clearInterval(timer); initCharts(); }
    }, 100);
  }
  if (document.readyState === 'complete') bootCharts();
  else window.addEventListener('load', bootCharts);
})();
