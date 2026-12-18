(() => {
  const panel = $('#pi-health');
  panel.innerHTML = `
    <div class="setup-row"><h2>Pi health</h2><button type="button" class="text-button" id="setup-reopen">Setup guide ↗</button></div>
    <dl id="pi-readings"></dl>
    <p id="pi-health-status" class="small" role="status">Checking this device…</p>
    <button type="button" class="button secondary" id="pi-refresh">Refresh health</button>`;

  function remaining(seconds) {
    if (seconds === null) return 'Learning processing speed';
    if (!seconds) return 'Queue clear';
    if (seconds < 60) return 'About ' + seconds + ' sec left';
    return 'About ' + Math.ceil(seconds / 60) + ' min left';
  }

  async function health() {
    const button = $('#pi-refresh');
    if (button.disabled || state.page !== 'settings' || panel.parentElement.hidden || document.hidden) return;
    button.disabled = true;
    const note = $('#pi-health-status');
    try {
      const h = await api('/api/system/health', {cache:'no-store'});
      const gb = n => (n / 1024 ** 3).toFixed(1) + ' GiB';
      const stats = [
        ['CPU temperature', h.temperature_c == null ? 'Unavailable' : h.temperature_c.toFixed(1) + ' °C'],
        ['Available memory', h.available_mb + ' / ' + h.total_mb + ' MiB'],
        ['Free storage', gb(h.free_bytes) + ' / ' + gb(h.total_bytes)],
        [h.demo ? 'Demo backlog' : 'Processing backlog', h.video_pending + ' video · ' + h.audio_pending + ' audio']
      ];
      $('#pi-readings').innerHTML = stats.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join('');
      const notes = [];
      if (h.temperature_c >= h.temperature_limit) notes.push('Above the audio temperature limit.');
      if (h.free_bytes < h.total_bytes * .05) notes.push('Less than 5% of the drive is free.');
      if (h.paused) notes.push((h.paused === 'maintenance' ? 'Worker' : 'Audio') + ' paused · ' + h.paused.replaceAll('_', ' '));
      else notes.push(remaining(h.seconds_remaining) + (h.seconds_remaining ? ' based on recent jobs, excluding pauses.' : ''));
      note.textContent = notes.join(' ');
    } catch (error) {
      $('#pi-readings').replaceChildren();
      note.textContent = error.message;
    } finally { button.disabled = false; }
  }
  $('#pi-refresh').addEventListener('click', health);
  $('[data-section="system"]').addEventListener('click', health);
  setInterval(health, 15000);

  const dialog = document.createElement('dialog');
  dialog.id = 'setup-guide';
  dialog.setAttribute('aria-labelledby', 'setup-title');
  dialog.innerHTML = `
    <div class="setup-row"><span class="eyebrow" id="setup-progress"></span><button class="text-button" id="setup-close">Close</button></div>
    <h2 id="setup-title" tabindex="-1"></h2>
    <div id="setup-pi">
      <p id="setup-install-note">For automatic clips, run these commands in the Fieldnotes project folder on a supported Pi with 64-bit Raspberry Pi OS. Skip this step for manual imports.</p>
      <pre id="setup-install">bash scripts/install-pi.sh --capture
sudo reboot</pre>
      <div id="setup-connect">
        <p>With the Pi powered separately, connect its gadget port to a Blink Sync Module 2 over USB. In Blink, format only the new Pi USB storage. Formatting erases its contents.</p>
        <p class="small">Use a compatible camera without an active subscription or trial. Reopen this journal after a reboot.</p>
      </div>
      <p id="setup-models" class="small"></p>
    </div>
    <div id="setup-blink" hidden>
      <p>Live view is optional. For live feeds, run this in the project folder on the journal host.</p>
      <pre>.venv/bin/blinkpi-bird login</pre>
      <p>Enter your Blink details and verification code in that terminal. Then check the sign-in here. USB clips work independently.</p>
    </div>
    <div id="setup-cameras" hidden>
      <p>Find the cameras on your Blink account or enter the exact name of your preferred camera. Leave this blank to use the first available feed.</p>
      <button class="button secondary" id="setup-discover">Find cameras</button>
      <label>Default live camera<input id="setup-camera" maxlength="100" list="setup-options" placeholder="First available camera"></label>
      <datalist id="setup-options"></datalist>
      <p class="small">Use Settings → Cameras to adjust automatic collection, identification and the feeder crop for each camera.</p>
    </div>
    <div class="setup-check"><p id="setup-result" role="status"></p><button class="text-button" id="setup-check">Check again</button></div>
    <div class="setup-row"><button class="button secondary" id="setup-back">Back</button>
      <button class="button primary" id="setup-next">Next</button>
      <button class="button primary" id="setup-finish" hidden>Finish setup</button></div>`;
  document.body.append(dialog);
  let step = 0, initialCamera = '', generation = 0;
  const result = $('#setup-result');
  const camera = $('#setup-camera');
  const start = $('#setup-start');
  let finished = false;
  try { finished = localStorage.getItem('fieldnotes-setup') === 'done'; } catch {}
  window.offerSetup = status => {
    if (status.demo_mode) return;
    if (!finished && !Object.keys(status.counts).length && $('#setup-banner').hidden) {
      $('#setup-banner').hidden = false;
      $('#setup-message').textContent = 'Check your Pi, connect Blink and choose a camera.';
    }
    start.textContent = finished ? 'Setup guide ↗' : 'Start setup ↗';
  };

  function options(names) {
    $('#setup-options').replaceChildren(...names.map(name => new Option(name, name)));
  }
  async function check() {
    const request = ++generation;
    result.textContent = 'Checking the journal host…';
    $('#setup-discover').disabled = true;
    try {
      const s = await api('/api/status', {cache:'no-store'});
      if (request !== generation) return;
      if (step === 0) {
        const c = s.capture;
        $('#setup-install').hidden = c.installed;
        $('#setup-install-note').hidden = c.installed;
        $('#setup-connect').hidden = Boolean(c.last_sync);
        $('#setup-models').textContent = [
          s.ffmpeg_available ? 'Video tools ready' : 'FFmpeg required',
          s.model_installed && s.runtime_available ? 'Bird identification ready' : 'Bird model or runtime missing'
        ].join(' · ');
        result.textContent = c.error || ({
          unsupported:'This host supports manual imports. Use a Pi for USB capture.',
          not_installed:'USB capture has not been installed yet.',
          paused:'Capture installed. Enable collection in Settings → Cameras.',
          waiting:'Waiting for the first successful USB check.',
          syncing:'Checking USB storage…', ready:'USB collection is running.'
        })[c.state] || 'Check capture settings.';
      } else if (s.demo_mode) {
        result.textContent = 'Exit demo mode before connecting real cameras.';
        camera.disabled = true;
      } else {
        camera.disabled = false;
        options(s.live.cameras);
        $('#setup-discover').disabled = !s.live.configured;
        result.textContent = !s.live.configured ? 'No saved Blink sign-in yet.' : step === 1 ?
          'Sign-in file found. Find cameras next to verify access.' :
          s.live.cameras.length ? s.live.cameras.length + ' cameras available.' : 'Ready to look for cameras.';
      }
    } catch (error) { if (request === generation) result.textContent = error.message; }
  }
  function show(index) {
    step = index;
    $('#setup-title').textContent = ['Connect your Pi', 'Sign in to Blink', 'Choose your camera'][step];
    $('#setup-progress').textContent = 'Feeder setup · ' + (step + 1) + ' of 3';
    ['pi', 'blink', 'cameras'].forEach((key, i) => { $('#setup-' + key).hidden = i !== step; });
    $('#setup-back').disabled = step === 0;
    $('#setup-next').hidden = step === 2;
    $('#setup-finish').hidden = step !== 2;
    $('#setup-title').focus();
    dialog.scrollTop = 0;
    check();
  }
  function open() {
    initialCamera = state.status?.demo_mode ? '' : state.status?.live.default_camera || '';
    camera.value = initialCamera;
    camera.disabled = Boolean(state.status?.demo_mode);
    options([]);
    dialog.showModal();
    show(0);
  }
  start.addEventListener('click', open);
  $('#setup-reopen').addEventListener('click', open);
  $('#setup-check').addEventListener('click', check);
  $('#setup-close').addEventListener('click', () => dialog.close());
  $('#setup-next').addEventListener('click', () => show(step + 1));
  $('#setup-back').addEventListener('click', () => show(step - 1));
  $('#setup-discover').addEventListener('click', async event => {
    const request = ++generation;
    event.target.disabled = true;
    result.textContent = 'Looking for cameras…';
    try {
      const {cameras} = await api('/api/live/cameras', {method:'POST'});
      if (request !== generation) return;
      options(cameras);
      result.textContent = cameras.length ? cameras.join(' · ') : 'No cameras found on this account.';
      if (cameras.length) camera.focus();
    } catch (error) { if (request === generation) result.textContent = error.message; }
    finally { if (request === generation) event.target.disabled = false; }
  });
  $('#setup-finish').addEventListener('click', async event => {
    event.target.disabled = true;
    try {
      const name = camera.value.trim();
      if (!camera.disabled && name !== initialCamera) {
        const settings = await api('/api/settings');
        settings.live_camera = name;
        await api('/api/settings', {method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(settings)});
        $('#settings-form').elements.live_camera.value = name;
        toast('Default camera saved.');
      }
      finished = true;
      try { localStorage.setItem('fieldnotes-setup', 'done'); } catch {}
      dialog.close();
      await refresh();
    } catch (error) { result.textContent = error.message; }
    finally { event.target.disabled = false; }
  });
})();
