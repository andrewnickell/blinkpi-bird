(() => {
  const panel = $('#push-settings');
  panel.innerHTML = `
    <p class="eyebrow">THIS DEVICE</p><h2>Background bird alerts</h2>
    <p class="small muted">Receive alerts for real sightings even when the journal is closed. The Pi and your device need internet access. Your browser's push service receives encrypted alerts and your contact email. No recordings are sent.</p>
    <p id="push-status" role="status" class="small"></p>
    <div id="push-options" hidden>
      <label>Push service contact email<input id="push-email" type="text" inputmode="email" autocomplete="email" maxlength="254" placeholder="you@example.com"></label>
      <label class="checkbox-row"><input id="push-discoveries" type="checkbox" checked>New species</label>
      <label class="checkbox-row"><input id="push-watching" type="checkbox">Birds on my watchlist</label>
      <label class="checkbox-row"><input id="push-unusual" type="checkbox"><span>Unusual this season<small>Requires regional identification and location settings.</small></span></label>
      <label class="checkbox-row"><input id="push-quiet" type="checkbox">Skip alerts during quiet hours</label>
      <div class="form-row" id="push-times" hidden>
        <label>From<input type="time" id="push-start" value="21:00"></label>
        <label>Until<input type="time" id="push-end" value="07:00"></label>
      </div>
      <p id="push-zone" class="small muted" hidden></p>
      <div class="dialog-actions">
        <button type="button" class="button primary" id="push-enable">Enable background alerts</button>
        <button type="button" class="button secondary" id="push-test" hidden>Send test alert</button>
        <button type="button" class="text-button" id="push-disable" hidden>Turn off</button>
      </div>
    </div>`;
  const message = $('#push-status');
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const flags = ['discoveries', 'watching', 'unusual', 'quiet'];
  const payload = (path, data) => api('/api/push/' + path, {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
  });
  const times = () => { $('#push-zone').hidden = $('#push-times').hidden = !$('#push-quiet').checked; };
  $('#push-quiet').onchange = times;
  $('#push-zone').textContent = 'Times use ' + zone + ' when you save.';
  let registration, publicKey, subscription;
  function show(enabled) {
    $('#push-options').hidden = false;
    $('#push-disable').hidden = $('#push-test').hidden = !enabled;
    $('#push-enable').textContent = enabled ? 'Save alert choices' : 'Enable background alerts';
    if (enabled) localStorage.setItem('bird-notifications', 'false');
    renderNotifications();
    $('#notification-toggle').closest('section').hidden = enabled;
    times();
  }
  async function load() {
    if (!window.isSecureContext || !('PushManager' in window) || !('Notification' in window) || !navigator.serviceWorker) {
      message.textContent = 'Open the journal over HTTPS in a supported browser. On iPhone or iPad, add it to your Home Screen first.';
      return;
    }
    const result = await api('/api/push/key', {cache:'no-store'});
    if (result.owner_required) {
      message.textContent = 'Set up family access on the Pi and sign in as owner to enable background alerts.';
      return;
    }
    publicKey = result.public_key;
    registration = await navigator.serviceWorker.register('/sw.js');
    subscription = await registration.pushManager.getSubscription();
    const status = subscription ? await payload('status', {endpoint:subscription.endpoint}) : {};
    if (status.prefs) {
      const prefs = status.prefs;
      flags.forEach(flag => { $('#push-' + flag).checked = prefs[flag]; });
      for (const key of ['email','start','end']) $('#push-' + key).value = prefs[key];
      message.textContent = status.failed ? 'Last delivery failed. Try sending a test alert.' :
        'Enabled for this device.' + (prefs.quiet ? ' Quiet hours follow ' + prefs.zone + '.' : '');
    } else message.textContent = 'Off. Choose the alerts you want to receive.';
    show(!!status.prefs);
  }
  $('[data-section="notifications"]').addEventListener('click', () => {
    if (!$('#push-options').hidden) return;
    load().catch(error => { message.textContent = error.message; });
  });
  function run(task) {
    return async () => {
      panel.querySelectorAll('button').forEach(button => { button.disabled = true; });
      try { await task(); } catch (error) {
        message.textContent = error.name === 'NotAllowedError' ? 'Allow notifications for this site in your device settings.' : error.message;
      } finally { panel.querySelectorAll('button').forEach(button => { button.disabled = false; }); }
    };
  }
  $('#push-enable').onclick = run(async () => {
    const prefs = {email:$('#push-email').value.trim(), start:$('#push-start').value, end:$('#push-end').value, zone};
    for (const key of flags) prefs[key] = $('#push-' + key).checked;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(prefs.email)) throw Error('Enter a contact email for the push provider.');
    if (!(prefs.discoveries || prefs.watching || prefs.unusual)) throw Error('Choose at least one alert type.');
    if (!prefs.start || !prefs.end || (prefs.quiet && prefs.start === prefs.end)) throw Error('Enter a start time and a different end time.');
    subscription = subscription || await registration.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:publicKey});
    const {endpoint, keys} = subscription.toJSON();
    await payload('subscribe', {endpoint, ...keys, ...prefs});
    show(true);
    message.textContent = 'Saved. Alerts begin with the next real sighting.';
  });
  $('#push-disable').onclick = run(async () => {
    await payload('unsubscribe', {endpoint:subscription.endpoint});
    show(false);
    message.textContent = 'Background alerts turned off on this device.';
    await subscription.unsubscribe();
    subscription = null;
  });
  $('#push-test').onclick = run(async () => {
    await payload('test', {endpoint:subscription.endpoint});
    message.textContent = 'The push provider accepted your test alert.';
  });

  // A notification always opens the same journal origin. Authentication remains in effect.
  const visit = location.hash.match(/^#sighting-([0-9a-f]{64})$/);
  if (visit) window.addEventListener('load', () => {
    history.replaceState(null, '', '/');
    openVisit(visit[1]);
  });
})();
