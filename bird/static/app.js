const $ = (selector) => document.querySelector(selector);
const state = { visits: [], species: [], summary: {}, status: null, updates: {}, filter: 'all', page: 'journal', selected: null, signature: '' };
const escape = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const common = (name) => name?.match(/\(([^)]+)\)$/)?.[1] || name || 'Unidentified visitor';
const date = (value, opts = {}) => new Date(value).toLocaleString(undefined, opts);
const time = (value) => date(value, { hour: 'numeric', minute: '2-digit' });
const isToday = (value) => new Date(value).toDateString() === new Date().toDateString();
const needsReview = (visit) => visit.identification?.needs_review ?? (!visit.reviewed && visit.status !== 'no_bird' && (!visit.species || visit.status !== 'ready'));
function confidenceBadge(visit) {
  const id = visit.identification || { grade: 'review', source: 'unidentified', confidence: null, label: 'Needs review' };
  const grade = ['manual', 'high', 'likely', 'review', 'reference'].includes(id.grade) ? id.grade : 'review';
  const source = id.source === 'audio' ? 'Heard · ' : id.source === 'visual' ? 'Seen · ' : '';
  const score = Number.isFinite(id.confidence) ? ` · ${Math.round(id.confidence * 100)}%` : '';
  const demo = visit.demo && !visit.audio_reference ? 'Demo · ' : '';
  const label = `${demo}${source}${id.label}${score}`;
  return `<span class="confidence-badge confidence-${grade}" data-confidence-grade="${grade}" aria-label="${escape(label)}"><span class="confidence-dot" aria-hidden="true"></span>${escape(label)}</span>`;
}
function identificationNote(visit) {
  if (visit.identification?.source === 'audio') return 'Named from bird sounds';
  if (visit.audio_reference) return 'Real recording · no camera footage';
  if (visit.identification?.source === 'manual') return 'Your identification is saved';
  if (needsReview(visit) && visit.predictions[0]) return `Possible ${common(visit.predictions[0].species)}`;
  return visit.demo ? 'Illustrated example · scores are sample data' : ({ queued: 'Waiting to classify', processing: 'Processing clip…', needs_model: 'Model setup needed', error: 'Processing needs attention' }[visit.status] || '');
}
let toastTimer;
function toast(message) { $('#toast').textContent = message; $('#toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').hidden = true, 6500); }
async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { 'X-Bird-Client': 'journal', ...options.headers } });
  if (!response.ok) {
    let detail;
    try { detail = (await response.json()).detail; } catch { detail = response.statusText; }
    throw new Error(typeof detail === 'string' ? detail : 'Check the entered values and try again.');
  }
  return response.json();
}
async function action(button, callback) {
  button.disabled = true;
  try { await callback(); } catch (error) { toast(error.message); } finally { button.disabled = false; }
}
function go(page) {
  state.page = page;
  for (const element of document.querySelectorAll('.page')) element.hidden = element.id !== page;
  for (const element of document.querySelectorAll('[data-page]')) {
    element.classList.toggle('active', element.dataset.page === page);
    if (element.dataset.page === page) element.setAttribute('aria-current', 'page'); else element.removeAttribute('aria-current');
  }
  if (page === 'settings') {
    $('#settings-form').inert = true;
    $('#settings-form').setAttribute('aria-busy', 'true');
    loadSettings().catch(error => toast(error.message)).finally(() => {
      $('#settings-form').inert = false;
      $('#settings-form').removeAttribute('aria-busy');
    });
  }
}
document.querySelectorAll('[data-page]').forEach(button => button.addEventListener('click', () => go(button.dataset.page)));
document.querySelectorAll('[data-goto]').forEach(button => button.addEventListener('click', () => go(button.dataset.goto)));
document.querySelectorAll('[data-filter]').forEach(button => button.addEventListener('click', () => {
  state.filter = button.dataset.filter;
  document.querySelectorAll('[data-filter]').forEach(item => { item.classList.toggle('active', item === button); item.setAttribute('aria-pressed', String(item === button)); });
  renderVisits();
}));
$('#search').addEventListener('input', renderVisits);
function renderVisits() {
  const search = $('#search').value.toLowerCase();
  const visits = state.visits.filter(v => (state.filter !== 'today' || isToday(v.seen_at)) && (state.filter !== 'review' || needsReview(v)) && `${v.display_species} ${v.camera}`.toLowerCase().includes(search));
  $('#visit-count').textContent = state.visits.length;
  $('#visits').innerHTML = visits.length ? visits.map(v => `<button class="visit-card" data-visit="${v.id}" aria-label="View ${escape(common(v.display_species))} at ${escape(time(v.seen_at))}"><img class="card-image" src="${v.thumb_url || '/static/branch.svg'}" alt="${v.thumb_url ? escape(common(v.display_species)) + ' at the feeder' : 'Thumbnail not available yet'}" loading="lazy"><div class="card-body"><div class="card-meta"><span>${escape(date(v.seen_at, { month: 'short', day: 'numeric' }))} · ${escape(time(v.seen_at))}</span><span>${escape(v.camera)}</span></div><h3>${escape(common(v.display_species))}</h3>${confidenceBadge(v)}<span class="identification-note">${escape(identificationNote(v))}</span></div></button>`).join('') : `<div class="empty-state"><h3>${state.visits.length ? 'A quiet corner of the visitor book.' : 'The visitor book starts here.'}</h3><p>${state.visits.length ? 'Try another filter or search.' : 'Set up built-in capture or import a feeder clip. We’ll save each visit, ready for a closer look.'}</p>${state.visits.length ? '' : '<button class="text-button" data-open-setup>Connect your feeder ↗</button>'}</div>`;
  $('#visits').querySelectorAll('[data-visit]').forEach(button => button.addEventListener('click', () => openVisit(button.dataset.visit)));
  $('#visits').querySelector('[data-open-setup]')?.addEventListener('click', () => go('settings'));
  $('#library-note').textContent = state.visits.length >= 200 ? 'Showing the 200 most recent visits. The species collection includes the whole journal.' : 'One clip is counted as one visit. Open any clip to change its bird identification.';
}
function renderLatest() {
  const visit = state.visits[0];
  $('#latest-time').textContent = visit ? date(visit.seen_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : 'Your front-row seat';
  $('#latest-content').innerHTML = visit ? `<img class="latest-image" src="${visit.thumb_url || '/static/branch.svg'}" alt="${escape(common(visit.display_species))}"><div class="latest-caption"><div><h3>${escape(common(visit.display_species))}</h3><p>${escape(visit.camera)}</p>${confidenceBadge(visit)}<span class="identification-note">${escape(identificationNote(visit))}</span></div><button class="button primary" id="latest-play">▷ Watch visit</button></div>` : '<div class="empty-latest"><img src="/static/branch.svg" alt="A bird waiting on a branch"><h3>Good things come to those who watch.</h3><p>Your newest visitor will appear here. Start with a clip, or connect your feeder to collect visits automatically.</p><button class="text-button" id="empty-import">Import your first clip ↗</button></div>';
  $('#latest-play')?.addEventListener('click', () => openVisit(visit.id));
  $('#empty-import')?.addEventListener('click', () => $('#upload').click());
}
function renderCollection() {
  $('#species-grid').innerHTML = state.species.length ? state.species.map(s => {
    const visit = state.visits.find(v => v.display_species === s.name && v.thumb_url);
    return `<button class="species-card" data-species="${escape(s.name)}"><img src="${visit?.thumb_url || '/static/branch.svg'}" alt="${escape(common(s.name))}"><h3>${escape(common(s.name))}</h3><p>${escape(s.name)}</p><span class="species-number">${s.visits}</span> <span class="small muted">${s.visits === 1 ? 'visit' : 'visits'}</span><p>First seen ${escape(date(s.first_seen, { month: 'long', day: 'numeric', year: 'numeric' }))}</p></button>`;
  }).join('') : '<div class="empty-state"><h3>A collection waiting to take flight.</h3><p>Identified birds appear here as clips are classified. You can name a visitor yourself, too.</p></div>';
  document.querySelectorAll('[data-species]').forEach(button => button.addEventListener('click', () => {
    $('#search').value = button.dataset.species;
    document.querySelector('[data-filter="all"]').click();
    go('journal');
    $('.visits-section').scrollIntoView({ behavior: 'instant' });
  }));
}
function renderStatus() {
  const s = state.status;
  $('#demo-banner').hidden = !s.demo_mode;
  $('#toggle-demo').textContent = s.demo_mode ? 'Exit demo mode' : 'Enter demo mode';
  $('#reset-demo').hidden = !s.demo_mode;
  $('.upload-label').hidden = s.demo_mode;
  $('#try-demo').hidden = s.demo_mode;
  $('#reclassify').disabled = s.demo_mode;
  $('#garden-name').textContent = s.name;
  $('#today-label').textContent = date(Date.now(), { weekday: 'long', month: 'long', day: 'numeric' }).toUpperCase();
  $('#stat-today').textContent = state.summary.today || 0;
  $('#stat-species').textContent = state.species.length;
  $('#stat-review').textContent = state.summary.review || 0;
  const messages = [];
  if (!s.ffmpeg_available) messages.push('Install FFmpeg to prepare and play live video.');
  if (!s.model_installed || !s.runtime_available) messages.push('Set up local identification to start naming your visitors.');
  if (s.capture.error) messages.push('USB capture needs attention in Settings.');
  if (!s.capture.enabled && !state.visits.length) messages.push('Set up built-in capture or import your first feeder clip.');
  $('#setup-banner').hidden = s.demo_mode || !messages.length;
  $('#setup-message').textContent = messages.join(' ');
  const captureLabels = { unsupported: 'Capture runs on your Pi', not_installed: 'Set up USB capture', paused: 'Collection paused', syncing: 'Looking for new visits…', ready: 'Automatic collection active', error: 'Capture needs attention', waiting: 'Waiting for first capture' };
  const capture = s.capture;
  $('#capture-header').textContent = captureLabels[capture.state];
  $('#capture-title').textContent = captureLabels[capture.state];
  const details = { unsupported: 'You can import, watch, and classify clips on this computer. Install this same app on your Pi to connect the USB camera buffer.', not_installed: 'On the Pi, run bash scripts/install-pi.sh --capture, then reboot and let Blink format local USB storage.', paused: 'Turn on automatic collection below to add camera clips to your bird journal.', syncing: 'BlinkPi is reading the USB buffer. New visits go straight into local identification.', ready: `Last checked ${capture.last_sync ? time(capture.last_sync) : 'just now'}. Captured clips are archived before classification.`, waiting: 'Connect Sync Module 2 to the Pi’s gadget port and let Blink format the USB storage.' };
  $('#capture-detail').textContent = capture.error || details[capture.state] || '';
  $('#capture-sync').disabled = s.demo_mode || !capture.enabled || !capture.installed || !capture.platform_supported || capture.state === 'syncing';
  if (s.demo_mode) {
    $('#capture-header').textContent = 'Demo mode';
    $('#capture-title').textContent = 'A camera-free practice run';
    $('#capture-detail').textContent = 'Demo visits stay in a separate journal. USB capture and real clip processing are paused until you exit demo mode.';
  }
  const checks = [[capture.installed, 'BlinkPi USB capture', captureLabels[capture.state]], [s.ffmpeg_available, 'Video processing', s.ffmpeg_available ? 'FFmpeg ready' : 'Install FFmpeg'], [s.model_installed, 'Bird model', s.model_installed ? 'Downloaded' : 'Download the model'], [s.runtime_available, 'Local inference', s.runtime_available ? 'Runtime installed' : 'Install the Pi runtime'], [s.live.configured, 'Blink live view', s.live.configured ? 'Account file found' : 'Sign in on your Pi']];
  $('#checklist').innerHTML = checks.map(([ok, title, detail]) => `<li><span class="${ok ? 'check' : 'pending'}">${ok ? '✓' : '○'}</span><div><strong>${title}</strong><br><span class="muted">${detail}</span></div></li>`).join('');
  $('#inbox-path').textContent = s.inbox;
  $('#sync-detail').textContent = capture.error || s.import_error || 'Built-in capture sends clips directly to your journal. No separate BlinkPi server is needed.';
  renderLive(s.live);
  renderAudioStatus(s.audio);
}
const audioLabels = { queued: 'Waiting for a quiet moment on the Pi', processing: 'Listening to this clip…', ready: 'Audio analysis complete', no_audio: 'This clip has no audio track', too_short: 'Not enough audio to analyze', needs_model: 'Audio model setup needed', queue_full: 'Not queued: audio backlog is full', video_error: 'Audio skipped because the video could not be read', error: 'Audio analysis needs attention' };
function renderAudioStatus(audio) {
  const reasons = { disabled: 'Clip audio identification is off.', demo_mode: 'Real clip processing is paused in demo mode.', not_demo_mode: 'Demo audio is paused outside demo mode.', live_view: 'Paused while feeder playback is open.', capturing: 'Waiting for USB capture to finish.', video_priority: 'Video jobs are being processed first.', measuring_load: 'Measuring the current CPU load…', cpu_busy: 'Waiting for CPU usage to fall.', low_memory: 'Waiting for more available memory.', too_warm: 'Waiting for the Pi to cool down.', idle: audio.is_demo ? 'Ready to analyze the real birdsong demo.' : 'Ready for captured clips.', analyzing: 'Listening to a three-second window.', stopping: 'Stopping audio work.' };
  const queued = (audio.counts.queued || 0) + (audio.counts.processing || 0);
  $('#audio-status').textContent = `${reasons[audio.reason] || 'Waiting for the next clip.'} ${queued} audio clips pending.`;
  const r = audio.resources;
  $('#audio-resources').textContent = r.cpu_percent == null ? '' : `Last health check: ${r.cpu_percent}% CPU · ${r.available_mb} MB available${r.temperature_c == null ? ' · temperature unavailable on this computer' : ` · ${r.temperature_c.toFixed(1)}°C`}.`;
  $('#audio-setup').hidden = audio.model_installed;
  $('#queue-audio').disabled = !audio.enabled || state.status.demo_mode;
}
let liveTimer;
function renderLive(live) {
  const active = ['connecting', 'streaming'].includes(live.state);
  $('#start-live').hidden = active;
  $('#stop-live').hidden = !active;
  $('#start-live').textContent = live.is_demo ? 'Play demo feeder ▷' : 'Open live view ↗';
  $('#live-note').textContent = live.is_demo ? 'Illustrated sample playback. No camera, Blink login, or inference required.' : 'Requires Blink sign-in and internet. Sessions last up to 90 seconds.';
  if (live.is_demo) {
    if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
    $('#live-badge').textContent = 'DEMO PLAYBACK';
    $('#live-description').textContent = 'Explore the feeder with an illustrated sample. This is recorded demo playback, not a live camera.';
    if (active && live.clip_url && !$('#demo-video')) $('#live-window').innerHTML = `<video id="demo-video" class="live-frame" src="${live.clip_url}" autoplay muted loop playsinline aria-label="Illustrated demo feeder playback"></video>`;
    if (!active) $('#live-window').innerHTML = '<img src="/static/branch.svg" alt="A bird perched on a branch" class="branch-art">';
    return;
  }
  if ($('#demo-video')) $('#live-window').innerHTML = '<img src="/static/branch.svg" alt="A bird perched on a branch" class="branch-art">';
  $('#live-badge').textContent = live.state === 'streaming' ? '● LIVE' : live.state === 'connecting' ? 'CONNECTING' : 'ON DEMAND';
  $('#live-description').textContent = live.error || (live.state === 'connecting' ? 'Waking up your camera. This can take a moment…' : live.state === 'streaming' ? 'A live moment from your feeder. Stop watching when you’re done.' : 'Start a short live session through Blink. Your bird journal keeps collecting clips separately.');
  if (live.state === 'streaming' && !liveTimer) {
    $('#live-window').innerHTML = '<img class="live-frame" id="live-frame" alt="Live view from your Blink camera">';
    const tick = () => { const img = $('#live-frame'); if (img) img.src = `/api/live/frame?t=${Date.now()}`; };
    tick(); liveTimer = setInterval(tick, 500);
  } else if (live.state !== 'streaming' && liveTimer) {
    clearInterval(liveTimer); liveTimer = null;
    $('#live-window').innerHTML = '<img src="/static/branch.svg" alt="A bird perched on a branch" class="branch-art">';
  }
}
$('#start-live').addEventListener('click', () => action($('#start-live'), async () => { const live = await api('/api/live/start', { method: 'POST' }); renderLive(live); }));
$('#stop-live').addEventListener('click', () => action($('#stop-live'), async () => renderLive(await api('/api/live/stop', { method: 'POST' }))));
function openVisit(id) {
  const visit = state.visits.find(v => v.id === id);
  if (!visit) return;
  state.selected = id;
  $('#detail-video').src = visit.clip_url;
  $('#detail-time').textContent = `${date(visit.seen_at, { dateStyle: 'full', timeStyle: 'short' })} · ${visit.camera}`;
  renderDetailIdentification(visit);
  $('#detail-error').textContent = visit.error || '';
  $('#correction-form').hidden = false;
  $('#retry-clip').hidden = !!visit.demo;
  $('#predictions').innerHTML = visit.predictions.map(p => `<div class="prediction"><span>${escape(common(p.species))}</span><span>${Math.round(p.confidence * 100)}%</span></div>`).join('');
  $('#correction').value = visit.name_override || visit.correction || (visit.identification?.source !== 'unidentified' ? visit.display_species : '');
  $('#species-options').innerHTML = [...new Set([...visit.predictions.map(p => p.species), ...state.species.map(s => s.name)])].map(name => `<option value="${escape(name)}"></option>`).join('');
  renderAudioEvidence(visit);
  $('#visit-dialog').showModal();
}
function renderDetailIdentification(visit) {
  $('#detail-title').textContent = common(visit.display_species);
  $('#detail-confidence').innerHTML = `${confidenceBadge(visit)}<span class="identification-note">${escape(identificationNote(visit))}${visit.duration ? ` · ${visit.duration.toFixed(1)} seconds` : ''}</span>`;
}
function renderAudioEvidence(visit) {
  const audio = visit.audio;
  $('#detail-audio-status').textContent = visit.demo && !visit.audio_reference ? 'Illustrated demo clips contain no sound.' : audio ? `${audioLabels[audio.status] || audio.status}${audio.analyzed_seconds ? ` · ${audio.analyzed_seconds.toFixed(1)} seconds analyzed` : ''}${audio.error ? ` · ${audio.error}` : ''}${audio.status === 'ready' && !audio.detections.length ? ' · No bird sounds above your confidence threshold.' : ''}` : visit.audio_reference ? 'Real reference audio, with a waveform cover. Play it, then run BirdNET below to calculate a fresh identification.' : 'Audio has not been queued. Enable clip audio identification in Settings.';
  $('#audio-detections').innerHTML = (audio?.detections || []).map(d => `<button class="heard-detection" data-seek="${Number(d.start_seconds)}"><span>${escape(common(d.species))}<small>${Number(d.start_seconds).toFixed(1)}–${Number(d.end_seconds).toFixed(1)} seconds · play this moment</small></span><span>${Math.round(d.confidence * 100)}%</span></button>`).join('');
  $('#audio-detections').querySelectorAll('[data-seek]').forEach(button => button.addEventListener('click', () => { $('#detail-video').currentTime = Number(button.dataset.seek); $('#detail-video').play().catch(error => toast(error.message)); }));
  $('#retry-audio').hidden = visit.demo ? !visit.audio_reference : !state.status.audio.enabled;
  $('#retry-audio').textContent = visit.audio_reference ? 'Run BirdNET on this clip' : 'Analyze clip audio again';
  $('#retry-audio').disabled = ['queued', 'processing'].includes(audio?.status);
  let credit = $('#reference-credit');
  if (!credit) { credit = document.createElement('p'); credit.id = 'reference-credit'; credit.className = 'small muted'; $('.audio-evidence').append(credit); }
  credit.hidden = !visit.audio_reference;
  if (visit.audio_reference) credit.innerHTML = `Audio: <a href="${escape(visit.reference.source_url)}" target="_blank" rel="noreferrer">BirdNET-Pi reference recording</a> · <a href="${escape(visit.reference.license_url)}" target="_blank" rel="noreferrer">CC BY-NC-SA 4.0</a>. Converted to AAC with an original waveform cover; no camera footage.`;
}
$('#close-dialog').addEventListener('click', () => $('#visit-dialog').close());
$('#visit-dialog').addEventListener('close', () => { $('#detail-video').pause(); $('#detail-video').removeAttribute('src'); $('#detail-video').load(); state.selected = null; });
$('#correction-form').addEventListener('submit', event => { event.preventDefault(); const name = $('#correction').value.trim(); if (!name) { toast('Enter a species name, or choose “Use model result”.'); return; } saveCorrection(name); });
async function saveCorrection(species) { await action($('#correction-form button[type=submit]'), async () => { await api(`/api/visits/${state.selected}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ species }) }); $('#visit-dialog').close(); toast(species ? 'Identification saved in your visitor book.' : 'Using the model’s identification again.'); await refresh(); }); }
$('#clear-correction').addEventListener('click', () => saveCorrection(null));
$('#retry-clip').addEventListener('click', () => action($('#retry-clip'), async () => { await api(`/api/visits/${state.selected}/retry`, { method: 'POST' }); $('#visit-dialog').close(); toast('Clip queued for another look.'); await refresh(); }));
$('#retry-audio').addEventListener('click', () => action($('#retry-audio'), async () => { const result = await api(`/api/visits/${state.selected}/audio/retry`, { method: 'POST' }); toast(result.queued ? 'Audio queued. Results will appear here as BirdNET listens.' : 'Audio is already queued, or the queue is full.'); await refresh(); }));
$('#queue-audio').addEventListener('click', () => action($('#queue-audio'), async () => { const result = await api('/api/audio/queue', { method: 'POST' }); toast(`${result.queued} audio clips queued for idle-time analysis.`); await refresh(); }));
$('#upload').addEventListener('change', async event => {
  const file = event.target.files[0]; if (!file) return;
  if (file.size > 200 * 1024 * 1024) { toast('Choose a clip smaller than 200 MB.'); event.target.value = ''; return; }
  const form = new FormData(); form.append('file', file);
  $('.upload-label').setAttribute('aria-busy', 'true');
  toast('Adding your clip to the visitor book…');
  try { await api('/api/import', { method: 'POST', body: form }); toast('Clip imported. We’ll prepare it in the background.'); await refresh(); } catch (error) { toast(error.message); } finally { event.target.value = ''; $('.upload-label').removeAttribute('aria-busy'); }
});
async function loadSettings() {
  const settings = await api('/api/settings');
  const form = $('#settings-form');
  for (const [key, value] of Object.entries(settings)) { if (key === 'crop') value.forEach((n, i) => form.elements[`crop${i}`].value = n); else if (['capture_enabled', 'auto_update_check', 'audio_enabled'].includes(key)) form.elements[key].checked = value; else if (form.elements[key]) form.elements[key].value = value; }
}
$('#settings-form').addEventListener('submit', event => {
  event.preventDefault();
  action($('#settings-form button[type=submit]'), async () => {
    const values = Object.fromEntries(new FormData(event.target));
    const crop = [0, 1, 2, 3].map(i => Number(values[`crop${i}`]));
    [0, 1, 2, 3].forEach(i => delete values[`crop${i}`]);
    values.crop = crop; values.poll_seconds = Number(values.poll_seconds); values.confidence_threshold = Number(values.confidence_threshold);
    values.capture_enabled = event.target.elements.capture_enabled.checked;
    values.auto_update_check = event.target.elements.auto_update_check.checked;
    values.audio_enabled = event.target.elements.audio_enabled.checked;
    for (const key of ['audio_confidence_threshold', 'audio_max_seconds', 'audio_max_cpu_percent', 'audio_min_free_mb', 'audio_max_temperature', 'audio_queue_limit']) values[key] = Number(values[key]);
    values.usb_retention_days = Number(values.usb_retention_days);
    await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) });
    toast('Settings saved. Your feeder is ready for its next visitor.'); await refresh();
  });
});
$('#reclassify').addEventListener('click', () => action($('#reclassify'), async () => { const result = await api('/api/reclassify', { method: 'POST' }); toast(`${result.queued} clips queued. Your identifications are preserved.`); await refresh(); }));
$('#capture-sync').addEventListener('click', () => action($('#capture-sync'), async () => { await api('/api/capture/sync', { method: 'POST' }); toast('Checking the camera buffer for new visits.'); }));
async function setDemo(enabled, reset = false) {
  await api('/api/demo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled, reset }) });
  if ($('#visit-dialog').open) $('#visit-dialog').close();
  state.signature = ''; $('#search').value = ''; document.querySelector('[data-filter="all"]').click();
  toast(enabled ? 'Welcome to your practice backyard. All sightings are demo examples.' : 'Back to your real bird journal.');
  await refresh();
}
$('#try-demo').addEventListener('click', () => action($('#try-demo'), async () => { await setDemo(true); go('journal'); }));
$('#toggle-demo').addEventListener('click', () => action($('#toggle-demo'), () => setDemo(!state.status.demo_mode)));
$('#exit-demo').addEventListener('click', () => action($('#exit-demo'), () => setDemo(false)));
$('#reset-demo').addEventListener('click', () => action($('#reset-demo'), () => setDemo(true, true)));
$('#try-audio-demo').addEventListener('click', () => action($('#try-audio-demo'), async () => {
  const button = $('#try-audio-demo'); const label = button.textContent;
  button.textContent = 'Preparing real audio…';
  try {
    const sample = await api('/api/demo/audio/sample', { method: 'POST' });
    state.signature = ''; await refresh(); go('journal');
    if ($('#visit-dialog').open) $('#visit-dialog').close();
    openVisit(sample.id);
  } finally { button.textContent = label; }
}));
function renderUpdates() {
  const u = state.updates;
  const labels = { unchecked: 'Not checked yet.', checking: 'Checking Git for updates…', current: 'You’re up to date.', available: 'A new update is available.', diverged: 'Local Git history needs a manual update.', unconfigured: 'Connect this Git checkout to an origin remote to receive updates.', error: 'The update check could not finish.', installing: 'Installing the approved update. The app will restart shortly.' };
  $('#update-status').textContent = `${labels[u.state] || ''} ${u.error || ''}${u.dirty ? ' Local code changes must be committed before installation.' : ''}${u.current ? ` Current: ${u.current.slice(0, 7)} (${u.branch || 'branch unavailable'}).` : ''}`;
  $('#update-commits').innerHTML = (u.commits || []).map(c => `<p><code>${escape(c.sha)}</code> ${escape(c.subject)}</p>`).join('');
  $('#check-updates').disabled = ['checking', 'installing'].includes(u.state);
  $('#review-update').hidden = u.state !== 'available';
  $('#review-update').disabled = !u.can_install;
  $('#update-banner').hidden = u.state !== 'available';
  if (u.state === 'available' && !u.supervised) $('#update-status').textContent += ' Restart using blinkpi-bird serve to enable the installer.';
  const last = u.last_install;
  $('#last-install').textContent = last ? `Last installation: ${last.state}. ${last.error || ''}` : 'Automatic checks run every six hours when enabled. Installation always asks first.';
}
$('#check-updates').addEventListener('click', () => action($('#check-updates'), async () => { state.updates = await api('/api/updates/check', { method: 'POST' }); renderUpdates(); }));
let updateApproval;
async function reviewUpdate() {
  updateApproval = await api('/api/updates/review');
  $('#approved-target').textContent = `Reviewed commit: ${updateApproval.target}`;
  $('#approved-commits').innerHTML = updateApproval.commits.map(c => `<li>${escape(c.sha)} · ${escape(c.subject)}</li>`).join('');
  $('#update-dialog').showModal();
}
for (const id of ['#review-update', '#review-update-banner']) $(id).addEventListener('click', () => action($(id), reviewUpdate));
for (const id of ['#close-update', '#cancel-update']) $(id).addEventListener('click', () => $('#update-dialog').close());
$('#confirm-update').addEventListener('click', () => action($('#confirm-update'), async () => {
  await api('/api/updates/install', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...updateApproval, commits: undefined, confirmed: true }) });
  $('#update-dialog').close(); toast('Update approved. Installing and restarting your journal…');
}));
let refreshing = false;
let connectionFailed = false;
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const [status, visits, species, summary, updates] = await Promise.all([api('/api/status'), api('/api/visits'), api('/api/species'), api(`/api/summary?offset_minutes=${new Date().getTimezoneOffset()}`), api('/api/updates')]);
    state.status = status; state.visits = visits.visits; state.species = species.species; state.summary = summary; state.updates = updates;
    const signature = JSON.stringify([state.visits, state.species]);
    if (signature !== state.signature) { state.signature = signature; renderLatest(); renderVisits(); renderCollection(); }
    renderStatus();
    renderUpdates();
    if (state.selected) {
      const visit = state.visits.find(item => item.id === state.selected);
      if (visit) { renderAudioEvidence(visit); renderDetailIdentification(visit); }
    }
    if (connectionFailed) toast('Your journal is connected again.');
    connectionFailed = false;
  } catch (error) { if (!connectionFailed) toast(`Can’t reach your journal. ${error.message}`); connectionFailed = true; } finally { refreshing = false; }
}
refresh();
setInterval(refresh, 2500);
