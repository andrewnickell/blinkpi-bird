const isFamilyViewer = document.body.dataset.role === 'viewer';

(() => {
  const role = document.body.dataset.role;
  async function account(path, method = 'GET', credentials) {
    const response = await fetch('/api/family/' + path, {
      method, headers: {'Content-Type':'application/json', 'X-Bird-Client':'journal'},
      body: credentials ? JSON.stringify(credentials) : undefined
    });
    if (response.status === 401 && role !== 'login') location.replace('/');
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check your account details.');
    return result;
  }

  function credentialsForm(form, path, method, onSuccess) {
    const button = form.querySelector('[type=submit]');
    form.onsubmit = async event => {
      event.preventDefault();
      button.disabled = true;
      const note = form.querySelector('[role=alert]');
      note.textContent = '';
      try {
        const result = await account(path, form.elements.username.readOnly ? 'PUT' : method, Object.fromEntries(new FormData(form)));
        form.reset();
        onSuccess(result);
      } catch (err) { note.textContent = err.message; }
      finally { button.disabled = false; }
    };
  }
  if (role === 'login') {
    credentialsForm(document.getElementById('family-login'), 'login', 'POST', () => location.replace('/'));
    return;
  }
  // Reload any page returned from back-forward cache after account changes.
  window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  if (role === 'owner' || isFamilyViewer) {
    const identity = document.createElement('div');
    identity.id = 'family-identity';
    identity.innerHTML = '<span></span><button class="text-button" type="button">Sign out</button>';
    identity.querySelector('span').textContent = isFamilyViewer ? 'Read-only viewer' : 'Owner';
    identity.querySelector('button').onclick = async () => {
      try { await account('logout', 'POST'); location.replace('/'); }
      catch (err) { identity.querySelector('span').textContent = err.message; }
    };
    document.querySelector('.rail').append(identity);
  }
  if (isFamilyViewer) return;
  const card = document.createElement('section');
  card.className = 'settings-card';
  card.id = 'family-access';
  document.querySelector('[data-panel=system]').append(card);
  card.innerHTML = '<h2>Family access</h2>';
  if (role !== 'owner') {
    card.insertAdjacentHTML('beforeend', `<p>Anyone who can reach this journal currently has full access.</p>
      <p>Set up private HTTPS first. On the Pi, run this in the project folder and choose a passphrase.</p>
      <code>.venv/bin/python -m bird.family</code>
      <p class="small muted">This enables sign-in immediately. Open your private HTTPS address or localhost, sign in as owner, then return here to add viewers.</p>`);
    return;
  }
  card.insertAdjacentHTML('beforeend', `<p>Viewers can browse and download recordings and watch a live feed you start. Only you can change the journal or control cameras.</p>
    <div id="family-viewers"></div>
    <button id="family-add" type="button" class="button secondary">Add viewer</button>
    <p class="small muted" id="family-note" role="status"></p>`);
  const dialog = document.createElement('dialog');
  dialog.id = 'family-edit';
  dialog.setAttribute('aria-labelledby', 'viewer-heading');
  dialog.innerHTML = `<form class="dialog-body">
    <h2 id="viewer-heading">Add viewer</h2>
    <label>Username<input name="username" maxlength="32" autocomplete="off" autocapitalize="none" required></label>
    <label>Passphrase<input name="password" type="password" minlength="15" maxlength="256" autocomplete="new-password" required></label>
    <p class="small muted">Use at least 15 characters. Share the passphrase privately.</p>
    <p role="alert" class="error-text"></p>
    <div class="dialog-actions"><button class="button primary" type="submit">Save viewer</button>
    <button class="button secondary" type="button">Cancel</button></div></form>`;
  document.body.append(dialog);
  const note = document.getElementById('family-note');
  const form = dialog.querySelector('form');
  function edit(name = '') {
    form.reset();
    form.querySelector('[role=alert]').textContent = '';
    form.elements.username.readOnly = !!name;
    form.elements.username.value = name;
    form.querySelector('h2').textContent = name ? 'Reset passphrase' : 'Add viewer';
    dialog.showModal();
  }
  function show(names) {
    const rows = document.getElementById('family-viewers');
    rows.replaceChildren();
    for (const name of names) {
      const row = document.createElement('div');
      row.innerHTML = '<strong></strong><button type="button" class="text-button">Reset passphrase</button><button type="button" class="text-button">Remove</button>';
      row.querySelector('strong').textContent = name;
      const [reset, remove] = row.querySelectorAll('button');
      reset.onclick = () => edit(name);
      remove.onclick = async () => {
        if (!confirm('Remove ' + name + ' and sign them out?')) return;
        try {
          show(await account('viewers/' + encodeURIComponent(name), 'DELETE'));
          note.textContent = 'Viewer removed.';
        } catch (err) { note.textContent = err.message; }
      };
      rows.append(row);
    }
  }
  document.getElementById('family-add').onclick = () => edit();
  dialog.querySelector('[type=button]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => form.reset());
  credentialsForm(form, 'viewers', 'POST', names => {
    show(names); dialog.close(); note.textContent = 'Viewer saved.';
  });
  document.querySelector('[data-section=system]').addEventListener('click', async () => {
    try { show(await account('viewers')); }
    catch (err) { note.textContent = err.message; }
  });
})();
