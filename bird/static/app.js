const $ = (selector) => document.querySelector(selector);
const state = { visits: [], species: [], summary: {}, status: null, updates: {}, filter: 'all', page: 'journal', selected: null, signature: '', library: {visits: [], total: 0, facets: {}}, offset: 0, recap: {}, discoveries: [] };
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
  if (visit.wildlife) return 'Other wildlife';
  if (visit.identification?.source === 'audio') return 'Named from bird sounds';
  if (visit.audio_reference) return 'Real recording · no camera footage';
  if (visit.identification?.source === 'manual') return 'Your identification is saved';
  if (needsReview(visit) && visit.predictions[0]) return `Possible ${common(visit.predictions[0].species)}`;
  return visit.demo ? 'Demo photo · scores are sample data' : ({ queued: 'Waiting to classify', processing: 'Processing clip…', needs_model: 'Model setup needed', error: 'Processing needs attention' }[visit.status] || '');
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
  loadInsights();
  document.body.dataset.page = page;
  window.scrollTo(0, 0);
  for (const element of document.querySelectorAll('.page')) element.hidden = element.id !== page;
  for (const element of document.querySelectorAll('[data-page]')) {
    element.classList.toggle('active', element.dataset.page === page);
    if (element.dataset.page === page) element.setAttribute('aria-current', 'page'); else element.removeAttribute('aria-current');
  }
  if (page === 'cameras') loadCaptureHealth().catch(error => toast(error.message));
  if (page === 'settings') {
    selectSettings('cameras');
    loadCaptureHealth().catch(error => toast(error.message));
    loadStorage().catch(error => toast(error.message));
    $('#settings-form').inert = true;
    $('#settings-form').setAttribute('aria-busy', 'true');
    loadBackups().catch(error => toast(error.message));
    renderNotifications();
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
  state.offset = 0; loadLibrary().catch(error => toast(error.message));
}));
const journalZone = encodeURIComponent(Intl.DateTimeFormat().resolvedOptions().timeZone || '');
const localDay = (value = new Date()) => `${value.getFullYear()}-${String(value.getMonth()+1).padStart(2,'0')}-${String(value.getDate()).padStart(2,'0')}`;
$('#recap-date').value = localDay();
let searchTimer, libraryRequest = 0;
function libraryPath() {
  const count = [
    $('#filter-modality').value !== 'all', $('#filter-species').value.trim(),
    state.filter !== 'today' && $('#filter-from').value,
    state.filter !== 'today' && $('#filter-to').value, $('#filter-favorites').checked,
    $('#filter-sort').value !== 'newest'
  ].filter(Boolean).length;
  $('#active-filter-count').hidden = count === 0;
  $('#active-filter-count').textContent = `${count} active`;
  const params = new URLSearchParams({search: $('#search').value, modality: $('#filter-modality').value,
    species: $('#filter-species').value, camera: $('#filter-camera').value,
    date_from: state.filter === 'today' ? localDay() : $('#filter-from').value,
    date_to: state.filter === 'today' ? localDay() : $('#filter-to').value,
    offset_minutes: new Date().getTimezoneOffset(), review: state.filter === 'review',
    favorite: $('#filter-favorites').checked, sort: $('#filter-sort').value, limit: 60, offset: state.offset});
  return `/api/library?${params}`;
}
async function loadLibrary() {
  const request = ++libraryRequest;
  const result = await api(libraryPath());
  if (request !== libraryRequest) return;
  if (state.offset && !result.visits.length) { state.offset = 0; return loadLibrary(); }
  state.library = result; renderVisits();
}
for (const id of ['search','filter-species']) $('#'+id).addEventListener('input', () => {
  clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.offset=0; loadLibrary().catch(error=>toast(error.message)); },250);
});
for (const id of ['filter-modality','filter-from','filter-to','filter-sort','filter-favorites']) $('#'+id).addEventListener('change', () => {
  state.offset=0; loadLibrary().catch(error=>toast(error.message));
});
function resetFilters() {
  for (const id of ['search','filter-species','filter-from','filter-to']) $('#'+id).value='';
  $('#filter-modality').value='all'; $('#filter-sort').value='newest'; $('#filter-favorites').checked=false; state.offset=0;
  document.querySelector('[data-filter="all"]').click();
}
$('#reset-filters').addEventListener('click', resetFilters);
$('#previous-page').addEventListener('click',()=>{state.offset=Math.max(0,state.offset-60);loadLibrary().catch(error=>toast(error.message));});
$('#next-page').addEventListener('click',()=>{state.offset+=60;loadLibrary().catch(error=>toast(error.message));});
function visitCard(v) {
  const first = (v.discoveries || []).map(d=>`<span class="discovery-pill">First ${escape(d.label.toLowerCase())}: ${escape(common(d.name))}</span>`).join('');
  const name = escape(common(v.display_species));
  return `<button class="visit-card" data-visit="${escape(v.id)}" aria-label="View ${name} at ${escape(time(v.seen_at))}">
    <span class="media-cover"><img class="card-image" src="${escape(v.thumb_url || '/static/branch.svg')}" alt="" loading="lazy">${durationBadge(v)}</span>
    <div class="card-body"><h3>${name}${v.favorite ? ' &#9733;' : ''}</h3>
    <div class="card-meta">${escape(date(v.seen_at, {month:'short',day:'numeric'}))}, ${escape(time(v.seen_at))} &middot; ${escape(v.camera)}</div>
    ${confidenceBadge(v)}${first}</div></button>`;
}

function durationBadge(visit) {
  if (!visit.duration || !visit.clip_url) return '';
  const seconds = Math.round(visit.duration);
  return `<span class="duration">&#9656; ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}</span>`;

}
function wireVisits(container) { container.querySelectorAll('[data-visit]').forEach(button=>button.addEventListener('click',()=>openVisit(button.dataset.visit))); }
function renderVisits() {
  const result=state.library, visits=result.visits;
  $('#visit-count').textContent=result.total;
  const markup=visits.length?visits.map(visitCard).join(''):'<div class="empty-state"><h3>No visits found here yet.</h3><p>Try another species, date, or evidence filter.</p></div>';
  if ($('#visits').innerHTML!==markup) { $('#visits').innerHTML=markup; wireVisits($('#visits')); }
  $('#page-info').textContent=result.total?`${state.offset+1} to ${state.offset+visits.length} of ${result.total} visits`:'0 visits';
  $('#previous-page').disabled=!state.offset; $('#next-page').disabled=!result.has_more;
  $('#library-note').textContent=result.modality_help || 'Search every visit in your journal.';
  $('#filter-bird-options').innerHTML=(result.facets.species||[]).map(name=>`<option value="${escape(name)}"></option>`).join('');
  const camera=$('#filter-camera'), selected=camera.value;
  const live = state.status?.live;
  const feeds = [...(live?.cameras || []), live?.default_camera].filter(Boolean);
  const options='<option value="">All cameras</option>'+[...new Set([...(result.facets.cameras||[]),...feeds,...(selected?[selected]:[])])].map(name=>`<option value="${escape(name)}">${escape(name)}</option>`).join('');
  if(camera.innerHTML!==options) {camera.innerHTML=options;camera.value=selected;}
}
function renderLatest() {
  const visit = state.visits[0];
  $('#latest-time').textContent = visit ? date(visit.seen_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : 'Your front-row seat';
  $('#latest-content').innerHTML = visit ? `<img class="latest-image" src="${visit.thumb_url || '/static/branch.svg'}" alt="${escape(common(visit.display_species))}"><div class="latest-caption"><div><h3>${escape(common(visit.display_species))}</h3><p>${escape(visit.camera)}</p>${confidenceBadge(visit)}<span class="identification-note">${escape(identificationNote(visit))}</span></div><button class="button primary" id="latest-play">${visit.clip_url ? 'Watch visit' : 'View visit'}</button></div>` : '<div class="empty-latest"><img src="/static/branch.svg" alt="A bird waiting on a branch"><h3>Good things come to those who watch.</h3><p>Your newest visitor will appear here. Start with a clip, or connect your feeder to collect visits automatically.</p><button class="text-button" id="empty-import">Import your first clip ↗</button></div>';
  if (visit) {
    const cover = document.createElement('button');
    cover.className = 'media-cover latest-cover';
    cover.setAttribute('aria-label', 'Open latest visit');
    const image = $('.latest-image');
    image.replaceWith(cover);
    cover.append(image);
    cover.insertAdjacentHTML('beforeend', durationBadge(visit));
    cover.addEventListener('click', () => openVisit(visit.id));
    if (!visit.clip_url) cover.classList.add('still-only');
  } else if ($('#filter-camera').value) {
    $('#latest-content').innerHTML = '<div class="empty-latest"><h3>No visits from this camera yet.</h3></div>';
  }
  $('#latest-play')?.addEventListener('click', () => openVisit(visit.id));
  $('#empty-import')?.addEventListener('click', () => $('#upload').click());
}
let speciesSource = 'visual';
function renderCollection() {
  const collection = speciesSource === 'visual' ? state.species : state.heard || [];
  $('#species-grid').innerHTML = collection.length ? collection.map(s => {
    const visit = state.visits.find(v => v.id === s.visit_id);
    return `<button class="species-card" data-species="${escape(s.name)}"><img src="${visit?.thumb_url || '/static/branch.svg'}" alt="${escape(common(s.name))}"><h3>${escape(common(s.name))}</h3><p>${escape(s.name)}</p><span class="species-number">${s.visits}</span> <span class="small muted">${s.visits === 1 ? 'visit' : 'visits'}</span><p>First ${s.label.toLowerCase()} ${escape(date(s.first_seen, { month: 'long', day: 'numeric', year: 'numeric' }))}</p></button>`;
  }).join('') : '<div class="empty-state"><h3>A collection waiting to take flight.</h3><p>Identified birds appear here as clips are classified. You can name a visitor yourself, too.</p></div>';
  document.querySelectorAll('[data-species]').forEach(button => button.addEventListener('click', () => {
    openProfile(button.dataset.species).catch(error => toast(error.message));
  }));
}
function renderStatus() {
  const s = state.status;
  $('#wildlife-setup').textContent = s.wildlife_installed ? 'Local model ready. Checks up to three frames per video.' : 'Run python scripts/download_wildlife_model.py on the journal host.';
  $('#demo-banner').hidden = !s.demo_mode;
  $('#toggle-demo').textContent = s.demo_mode ? 'Exit demo mode' : 'Enter demo mode';
  $('#reset-demo').hidden = !s.demo_mode;
  $('.upload-label').hidden = s.demo_mode;
  $('#try-demo').hidden = s.demo_mode;
  $('#reclassify').disabled = s.demo_mode;
  $('#garden-name').textContent = s.name;
  $('#today-label').textContent = date(Date.now(), { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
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
  window.offerSetup?.(s);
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
let selectedCamera = '';
let scopeRevision = 0;
function scoped(path) {
  const camera = $('#filter-camera').value;
  if (!camera) return path;
  return path + (path.includes('?') ? '&' : '?') + new URLSearchParams({camera});
}

$('#filter-camera').addEventListener('change', event => {
  const name = event.target.value;
  const live = state.status.live;
  const compact = text => text.replaceAll(' ', '').toLowerCase();
  selectedCamera = live.cameras?.find(camera => compact(camera) === compact(name)) || name;
  if (live.is_demo && !live.cameras.includes(selectedCamera)) selectedCamera = '';
  state.offset = 0;
  state.signature = '';
  scopeRevision++;
  libraryRequest++;
  refresh();
});
let cameraRequest = false;

function renderCameraOptions(live) {
  const active = ['connecting', 'streaming'].includes(live.state);
  const picker = $('#live-camera');
  const cameras = new Set(live.cameras || []);
  if (live.camera) cameras.add(live.camera);
  if (live.default_camera) cameras.add(live.default_camera);
  if (selectedCamera) cameras.add(selectedCamera);
  const options = [...cameras].map(name => `<option value="${escape(name)}">${escape(name)}</option>`).join('');
  const defaultLabel = live.default_camera ? `Default (${live.default_camera})` : 'First available camera';
  const markup = `<option value="">${escape(defaultLabel)}</option>${options}`;
  if (picker.innerHTML !== markup) picker.innerHTML = markup;
  picker.value = active ? (live.camera || '') : selectedCamera;
  picker.disabled = active || cameraRequest;
  $('#live-camera-controls').hidden = !!live.is_demo || !live.configured;
  const refresh = $('#refresh-cameras');
  refresh.disabled = active || cameraRequest;
  refresh.textContent = live.cameras?.length ? 'Refresh cameras' : 'Load Blink cameras';
  $('#refresh-settings-cameras').disabled = !!live.is_demo || !live.configured || active || cameraRequest;
  $('#blink-camera-options').innerHTML = (live.cameras || []).map(name => `<option value="${escape(name)}"></option>`).join('');
}

$('#live-camera').addEventListener('change', event => { selectedCamera = event.target.value; });
for (const id of ['refresh-cameras', 'refresh-settings-cameras', 'discover-dashboard']) {
  $('#' + id).addEventListener('click', async () => {
    cameraRequest = true;
    renderCameraOptions(state.status.live);
    try {
      const result = await api('/api/live/cameras', { method: 'POST' });
      if (!state.status.live.is_demo) {
        state.status.live.cameras = result.cameras;
        if (!result.cameras.includes(selectedCamera)) selectedCamera = '';
        renderVisits();
        if (state.page === 'cameras') await loadCaptureHealth();
        if (!result.cameras.length) toast('No cameras found on your Blink account.');
      }
    } catch (error) {
      toast(error.message);
    } finally {
      cameraRequest = false;
      renderLive(state.status.live);
    }
  });
}

function renderLive(live) {
  const active = ['connecting', 'streaming'].includes(live.state);
  $('.live-panel').classList.toggle('watching', active);
  renderCameraOptions(live);
  $('#start-live').hidden = active;
  $('#start-live').disabled = cameraRequest;
  $('#stop-live').hidden = !active;
  $('#start-live').textContent = live.is_demo ? 'Play demo feeder ▷' : 'Open live view ↗';
  $('#live-note').textContent = live.is_demo ? 'Sample playback from still photographs.' : 'Requires Blink sign-in and internet. Sessions last up to 90 seconds.';
  if (live.is_demo) {
    if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
    $('#live-badge').textContent = 'DEMO PLAYBACK';
    const feed = active ? live.camera : selectedCamera || live.cameras[0];
    $('#live-description').textContent = feed + ' camera';
    $('#live-note').hidden = true;
    if (active && live.clip_url && !$('#demo-video')) $('#live-window').innerHTML = `<video id="demo-video" class="live-frame" src="${live.clip_url}" autoplay muted loop playsinline aria-label="Demo feeder playback"></video>`;
    if (!active) {
      const preview = state.visits.find(v => v.camera === feed && v.thumb_url && v !== state.visits[0]);
      const url = preview?.thumb_url || (feed === 'Garden' ? '/static/demo-1.jpg' : '/static/demo-0.jpg');
      if ($('#live-window img')?.getAttribute('src') !== url) {
        $('#live-window').innerHTML = `<img class="demo-cover" src="${escape(url)}" alt="Demo camera preview">`;
      }
    }
    return;
  }
  $('#live-note').hidden = false;
  if ($('#demo-video') || $('.demo-cover')) $('#live-window').innerHTML = '<img src="/static/branch.svg" alt="A bird perched on a branch" class="branch-art">';
  $('#live-badge').textContent = live.state === 'streaming' ? '● LIVE' : live.state === 'connecting' ? 'CONNECTING' : 'ON DEMAND';
  $('#live-description').textContent = live.error || (live.state === 'connecting'
    ? `Connecting to ${live.camera || 'your Blink camera'}…`
    : live.state === 'streaming' ? `Watching ${live.camera || 'your Blink camera'}.`
    : 'Start a short live session through Blink.');
  if (live.state === 'streaming' && !liveTimer) {
    $('#live-window').innerHTML = '<img class="live-frame" id="live-frame" alt="Live view from your Blink camera">';
    const tick = () => { const img = $('#live-frame'); if (img) img.src = `/api/live/frame?t=${Date.now()}`; };
    tick(); liveTimer = setInterval(tick, 500);
  } else if (live.state !== 'streaming' && liveTimer) {
    clearInterval(liveTimer); liveTimer = null;
    $('#live-window').innerHTML = '<img src="/static/branch.svg" alt="A bird perched on a branch" class="branch-art">';
  }
}
$('#start-live').addEventListener('click', () => action($('#start-live'), async () => {
  state.status.live = await api('/api/live/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ camera: selectedCamera })
  });
  renderLive(state.status.live);
}));
$('#stop-live').addEventListener('click', () => action($('#stop-live'), async () => {
  state.status.live = await api('/api/live/stop', { method: 'POST' });
  renderLive(state.status.live);
}));
async function openVisit(id) {
  let visit = [...state.visits,...state.library.visits,...(state.recap.highlights||[])].find(v=>v.id===id);
  try { if(!visit) visit=await api(`/api/visits/${id}`); } catch(error) { toast(error.message); return; }
  state.selectedVisit=visit;
  state.selected = id;
  const player = $('#detail-video');
  player.pause();
  if (visit.clip_url) player.src = visit.clip_url;
  else { player.removeAttribute('src'); player.load(); }
  prepareViewer(visit);
  $('#detail-time').textContent = date(visit.seen_at, { dateStyle: 'medium', timeStyle: 'short' });
  $('#detail-camera').textContent = visit.camera;
  player.poster = visit.thumb_url || '';
  player.classList.toggle('photo-demo', Boolean(visit.demo && !visit.audio_reference));
  renderDetailIdentification(visit);
  $('#detail-error').textContent = visit.error || '';
  $('#correction-form').hidden = false;
  $('#correction').value = visit.name_override || visit.correction || (visit.identification?.source !== 'unidentified' ? visit.display_species : '');
  $('#species-options').innerHTML = [...new Set([...visit.predictions.map(p => p.species), ...state.species.map(s => s.name)])].map(name => `<option value="${escape(name)}"></option>`).join('');
  renderAudioEvidence(visit);
  if (!$('#visit-dialog').open) $('#visit-dialog').showModal();
  try {
    const detail = await api(`/api/visits/${id}`);
    if (state.selected === id) renderDetailIdentification(detail);
  } catch (error) { toast(error.message); }
}
function renderDetailIdentification(visit) {
  state.selectedVisit=visit;
  const unusual = visit.regional?.unusual || [];
  const message = $('#regional-result');
  message.hidden = !unusual.length && !visit.regional?.unavailable;
  message.textContent = visit.regional?.unavailable ? 'Regional model unavailable. Check Identification settings.'
    : `Unusual here this time of year: ${unusual.map(common).join(', ')}. Check the recording before confirming.`;
  const reviewing = unusual.length > 0 || needsReview(visit) || !!visit.identification?.disagreement;
  const still = $('#detail-still');
  still.hidden = !visit.thumb_url || !!visit.clip_url;
  $('#expand-visit').hidden = !visit.thumb_url && !visit.clip_url;
  $('#clear-correction').hidden = !(visit.correction || visit.name_override || visit.dismissed);
  if (visit.thumb_url && still.getAttribute('src') !== visit.thumb_url) still.src = visit.thumb_url;
  $('#detail-video').hidden = !visit.clip_url;
  if (!visit.clip_url && !$('#detail-video').paused) $('#detail-video').pause();
  $('#pruned-notice').hidden = !visit.media_pruned;
  $('#retry-clip').hidden = !visit.clip_url || !visit.image_analysis;
  const guesses = visit.predictions.filter(p => !['background', '__background__', 'unknown'].includes(p.species.toLowerCase()));
  const predictions = guesses.slice(0, 3).map(p =>
    `<div class="prediction"><span>${escape(common(p.species))}</span><span>${Math.round(p.confidence * 100)}%</span>
      <progress aria-label="${escape(common(p.species))} confidence" value="${Number(p.confidence)}" max="1"></progress></div>`
  ).join('');
  if ($('#predictions').innerHTML !== predictions) $('#predictions').innerHTML = predictions;
  const heard = [...(visit.audio?.detections || [])].sort((a, b) => b.confidence - a.confidence)[0];
  const guess = guesses[0] || heard;
  const confirm = $('#confirm-guess');
  confirm.hidden = !reviewing || !guess;
  if (guess) {
    confirm.dataset.species = guess.species;
    confirm.dataset.heard = String(guess === heard);
    confirm.textContent = `Confirm ${common(guess.species)}${guess === heard ? ' (heard)' : ''}`;
  }
  $('#mark-no-bird').hidden = !!visit.dismissed;
  const evidence=visit.identification?.evidence;
  $('#evidence-detail').textContent=!evidence?'Your identification takes priority.':evidence.legacy?'This result predates agreement tracking. Analyze again to collect supporting evidence.':evidence.reason || (evidence.single_window?'One very strong audio window (at least 95%).':`${evidence.support} agreeing ${evidence.source==='audio'?'audio windows':'frames'} out of ${evidence.total} analyzed.`);
  const disagreement=visit.identification?.disagreement;
  $('#model-disagreement').hidden=!disagreement;
  $('#model-disagreement').textContent=disagreement?`Seen: ${common(disagreement.visual_species)}. Heard: ${common(disagreement.audio_species)}. ${disagreement.message}`:'';
  $('#toggle-favorite span').textContent = visit.favorite ? 'Saved to favorites' : 'Save to favorites';
  $('#toggle-favorite').setAttribute('aria-pressed',String(visit.favorite));
  $('#detail-title').textContent = common(visit.display_species);
  const scientific = visit.display_species?.match(/^(.+?)\s+\([^)]+\)$/)?.[1];
  $('#scientific-name').textContent = scientific || '';
  $('#detail-confidence').innerHTML = confidenceBadge(visit);
  if (!predictions) $('#predictions').textContent = identificationNote(visit) || 'No visual match';
  if (evidence?.legacy) $('#evidence-detail').textContent = visit.demo ? 'Sample scores from the demo.' : 'No supporting frame data saved.';
  if (!evidence && !visit.correction && !visit.name_override) $('#evidence-detail').textContent = '';
}
function renderAudioEvidence(visit) {
  const audio = visit.audio;
  $('#sound-note').hidden = !audio?.detections?.length;
  $('#detail-audio-status').textContent = visit.demo && !visit.audio_reference ? 'Demo photo clips contain no sound.' : audio ? `${audioLabels[audio.status] || audio.status}${audio.analyzed_seconds ? ` · ${audio.analyzed_seconds.toFixed(1)} seconds analyzed` : ''}${audio.error ? ` · ${audio.error}` : ''}${audio.status === 'ready' && !audio.detections.length ? ' · No bird sounds above your confidence threshold.' : ''}` : visit.audio_reference ? 'Real reference audio, with a waveform cover. Play it, then run BirdNET below to calculate a fresh identification.' : 'Audio has not been queued. Enable clip audio identification in Settings.';
  $('#audio-detections').innerHTML = (audio?.detections || []).map(d => `<button class="heard-detection" data-seek="${Number(d.start_seconds)}"><span>${escape(common(d.species))}<small>${Number(d.start_seconds).toFixed(1)}–${Number(d.end_seconds).toFixed(1)} seconds${visit.clip_url ? ' · play this moment' : ''}</small></span><span>${Math.round(d.confidence * 100)}%</span></button>`).join('');
  $('#audio-detections').querySelectorAll('[data-seek]').forEach(button => button.addEventListener('click', () => { $('#detail-video').currentTime = Number(button.dataset.seek); $('#detail-video').play().catch(error => toast(error.message)); }));
  if (!visit.clip_url) $('#audio-detections').querySelectorAll('[data-seek]').forEach(button => { button.disabled = true; });
  $('#retry-audio').hidden = !visit.clip_url || !visit.sound_analysis;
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
async function saveCorrection(species, { noBird = false, heard = false, button = $('#correction-form button[type=submit]') } = {}) {
  await action(button, async () => {
    await api(`/api/visits/${state.selected}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ species, no_bird: noBird, heard })
    });
    $('#visit-dialog').close();
    toast(noBird ? 'Visit marked as no bird.' : species ? 'Identification saved.' : 'Using the model result again.');
    await refresh();
  });
}
$('#confirm-guess').addEventListener('click', event => {
  const button = event.currentTarget;
  saveCorrection(button.dataset.species, { heard: button.dataset.heard === 'true', button });
});
$('#mark-no-bird').addEventListener('click', event => saveCorrection(null, { noBird: true, button: event.currentTarget }));
$('#change-guess').addEventListener('click', () => { $('#correction').focus(); $('#correction').select(); });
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
let cameraProfiles = new Map();
const cropInputs = ['left', 'top', 'right', 'bottom'].map(edge => $('#profile-' + edge));

function showCameraProfile() {
  const name = $('#profile-camera').value.trim();
  const profile = cameraProfiles.get(name);
  $('#profile-role').value = profile?.role || '';
  $('#profile-mode').value = profile?.mode || 'inherit';
  $('#profile-custom-crop').checked = !!profile?.crop;
  $('#profile-crop').hidden = !profile?.crop;
  cropInputs.forEach((input, index) => { input.value = (profile?.crop || [0, 0, 1, 1])[index]; });
  $('#remove-profile').disabled = !profile;
  updateCropImage();
}

function renderProfileList() {
  const list = $('#profile-list');
  list.replaceChildren();
  for (const [name, profile] of cameraProfiles) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'button secondary';
    button.textContent = profile.role ? `${name} · ${profile.role}` : name;
    button.addEventListener('click', () => {
      $('#profile-camera').value = name;
      showCameraProfile();
    });
    list.append(button);
  }
}

$('#profile-camera').addEventListener('change', showCameraProfile);
$('#profile-custom-crop').addEventListener('change', event => { $('#profile-crop').hidden = !event.target.checked; updateCropImage(); });
$('#stage-profile').addEventListener('click', () => {
  const name = $('#profile-camera').value.trim();
  if (!name) { $('#profile-camera').focus(); toast('Enter a camera name first.'); return; }
  let crop = null;
  if ($('#profile-custom-crop').checked) {
    crop = cropInputs.map(input => input.valueAsNumber);
    const [left, top, right, bottom] = crop;
    if (!crop.every(value => value >= 0 && value <= 1) || left >= right || top >= bottom) {
      toast('Use crop coordinates between 0 and 1 with left before right and top before bottom.');
      return;
    }
  }
  cameraProfiles.set(name, { role: $('#profile-role').value.trim(), mode: $('#profile-mode').value, crop });
  showCameraProfile();
  renderProfileList();
  $('#profile-status').textContent = 'Profile applied to this form. Save settings to use it.';
});
$('#remove-profile').addEventListener('click', () => {
  cameraProfiles.delete($('#profile-camera').value.trim());
  showCameraProfile();
  renderProfileList();
  $('#profile-status').textContent = 'Profile removed from this form. Save settings to use the global defaults.';
});

async function loadCaptureHealth() {
  const health = await api('/api/capture/health');
  cameraRows = health.cameras;
  renderCameraGrid(health);
  updateCropImage();
  const capture = health.capture;
  let status = health.demo ? 'Sample camera activity' : $('#capture-title').textContent;
  if (!health.demo && capture.last_sync) {
    status += ` · Last successful USB check ${date(capture.last_sync)}`;
  }
  if (!health.demo && capture.error) status += ` · ${capture.error}`;
  $('#health-status').textContent = status;
  $('#health-cameras').innerHTML = health.cameras.length ? health.cameras.map(camera => {
    const latest = camera.last_clip ? `Last clip ${date(camera.last_clip)}` : 'Waiting for first clip';
    return `<div class="health-camera"><strong>${escape(camera.camera)}${camera.role ? ` · ${escape(camera.role)}` : ''}</strong>
      <span>${escape(latest)}</span><span>${camera.video_pending} video · ${camera.audio_pending} audio pending</span></div>`;
  }).join('') : '<p class="small muted">Cameras appear here after their first clip arrives.</p>';
  $('#journal-camera-options').innerHTML = health.cameras.map(camera =>
    `<option value="${escape(camera.camera)}"></option>`
  ).join('');
}

const storageSize = bytes => bytes < 1e9 ? `${(bytes / 1e6).toFixed(1)} MB` : `${(bytes / 1e9).toFixed(2)} GB`;
async function loadStorage() {
  const disabled = !!state.status?.demo_mode;
  $('#preview-cleanup').disabled = disabled;
  if (disabled) {
    $('#storage-status').textContent = 'Exit demo mode to view real clip storage.';
    return;
  }
  const storage = await api('/api/storage');
  $('#storage-status').textContent = `${storageSize(storage.bytes)} of ${storageSize(storage.budget_bytes)} used · ${storageSize(storage.protected_bytes)} protected · ${storageSize(storage.free_bytes)} free on disk`;
  return storage;
}

let cleanupPreview;
$('#preview-cleanup').addEventListener('click', () => action($('#preview-cleanup'), async () => {
  cleanupPreview = await loadStorage();
  if (!cleanupPreview) return;
  const { count, reclaim_bytes, over_after_bytes, examples } = cleanupPreview;
  const remaining = over_after_bytes ? ` Protected videos will leave the journal ${storageSize(over_after_bytes)} over budget.` : '';
  $('#cleanup-summary').textContent = count
    ? `Remove ${count} oldest eligible videos and reclaim ${storageSize(reclaim_bytes)}.${remaining}`
    : `There are no eligible videos to remove at the saved budget.${remaining}`;
  $('#cleanup-list').innerHTML = examples.map(clip => `<li>${escape(clip.camera)} · ${escape(date(clip.seen_at))} · ${storageSize(clip.bytes)}</li>`).join('');
  const extra = count - examples.length;
  if (extra > 0) {
    const item = document.createElement('li');
    item.textContent = `And ${extra} more`;
    $('#cleanup-list').append(item);
  }
  $('#confirm-cleanup').disabled = !count;
  $('#cleanup-dialog').showModal();
}));
$('#cancel-cleanup').addEventListener('click', () => $('#cleanup-dialog').close());
$('#confirm-cleanup').addEventListener('click', () => action($('#confirm-cleanup'), async () => {
  const result = await api('/api/storage/cleanup', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed: true, fingerprint: cleanupPreview.fingerprint })
  });
  $('#cleanup-dialog').close();
  toast(`Removed ${result.removed} videos.${result.skipped ? ` Skipped ${result.skipped} unavailable files.` : ''}`);
  await loadStorage();
  await refresh();
}));

async function loadSettings() {
  const settings = await api('/api/settings');
  $('#range-status').textContent = state.status?.regional_installed
    ? 'BirdNET range model installed. Checks run locally when you open clips.'
    : 'Install the range model on the Pi with python scripts/download_audio_model.py.';
  const form = $('#settings-form');
  for (const [key, value] of Object.entries(settings)) { if (key === 'crop') value.forEach((n, i) => form.elements[`crop${i}`].value = n); else if (['capture_enabled', 'auto_update_check', 'audio_enabled', 'wildlife_enabled', 'auto_cleanup'].includes(key)) form.elements[key].checked = value; else if (form.elements[key]) form.elements[key].value = value; }
  cameraProfiles = new Map(Object.entries(settings.camera_profiles));
  showCameraProfile();
  renderProfileList();
  $('#profile-status').textContent = '';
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
    values.wildlife_enabled = event.target.elements.wildlife_enabled.checked;
    values.audio_enabled = event.target.elements.audio_enabled.checked;
    values.auto_cleanup = event.target.elements.auto_cleanup.checked;
    values.storage_budget_gb = Number(values.storage_budget_gb);
    values.camera_profiles = Object.fromEntries(cameraProfiles);
    for (const key of ['latitude', 'longitude']) values[key] = values[key] === '' ? null : Number(values[key]);
    for (const key of ['audio_confidence_threshold', 'audio_max_seconds', 'audio_max_cpu_percent', 'audio_min_free_mb', 'audio_max_temperature', 'audio_queue_limit']) values[key] = Number(values[key]);
    values.usb_retention_days = Number(values.usb_retention_days);
    await api('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) });
    $('#profile-status').textContent = '';
    toast('Settings saved.');
    await refresh();
    await Promise.all([loadCaptureHealth(), loadStorage()]);
  });
});
$('#reclassify').addEventListener('click', () => action($('#reclassify'), async () => { const result = await api('/api/reclassify', { method: 'POST' }); toast(`${result.queued} clips queued. Your identifications are preserved.`); await refresh(); }));
$('#capture-sync').addEventListener('click', () => action($('#capture-sync'), async () => { await api('/api/capture/sync', { method: 'POST' }); toast('Checking the camera buffer for new visits.'); }));
async function setDemo(enabled, reset = false) {
  await api('/api/demo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled, reset }) });
  if ($('#visit-dialog').open) $('#visit-dialog').close();
  $('#advanced-filters').open = false;
  $('#filter-camera').value = '';
  selectedCamera = '';
  scopeRevision++;
  state.signature = ''; resetFilters();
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
  if (u.state === 'available' && !u.supervised) $('#update-status').textContent += ' Restart using blinkybird serve to enable the installer.';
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
let lastHealthRefresh = 0;
let connectionFailed = false;
$('#toggle-favorite').addEventListener('click',()=>action($('#toggle-favorite'),async()=>{
  const visit=state.selectedVisit;
  await api(`/api/visits/${visit.id}/favorite`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({favorite:!visit.favorite})});
  visit.favorite = !visit.favorite;
  if (state.selected === visit.id) renderDetailIdentification(visit);
  await refresh();
}));
async function loadRecap() {
  const day=$('#recap-date').value || localDay();
  const revision = scopeRevision;
  const recap=await api(scoped(`/api/recap?zone_name=${journalZone}&day=${day}&offset_minutes=${new Date(day + "T12:00").getTimezoneOffset()}`));
  if (revision !== scopeRevision) return;
  if(day!==($('#recap-date').value||localDay())) return;
  state.recap=recap;
  loadInsights();
  $('#recap-overview').innerHTML=[[recap.visits,'visits'],[recap.seen_species_count,'species seen'],[recap.heard_species_count,'species heard'],[recap.new_species.length,'first discoveries']].map(([n,label])=>`<div><strong>${n}</strong><span>${label}</span></div>`).join('');
  $('#recap-discoveries').innerHTML=recap.new_species.length?recap.new_species.map(d=>`<button class="discovery-entry" data-visit="${escape(d.visit_id)}"><span class="discovery-pill">First ${escape(d.label.toLowerCase())}</span><strong>${escape(common(d.name))}</strong><span>${escape(time(d.first_seen))}</span></button>`).join(''):'<p class="muted small">No first discoveries this day. Familiar visitors count, too.</p>';
  wireVisits($('#recap-discoveries'));
  const cards=recap.highlights.map(visitCard).join('')||'<p class="muted small">The journal was quiet this day.</p>';
  if($('#recap-highlights').innerHTML!==cards){$('#recap-highlights').innerHTML=cards;wireVisits($('#recap-highlights'));}
  $('#recap-species').innerHTML=recap.species.map(s=>`<div class="recap-species-row"><span>${escape(common(s.name))} <small>${escape(s.label)}</small></span><span>${s.count} ${s.count===1?'visit':'visits'}</span></div>`).join('')||'<p class="muted small">No identified birds recorded.</p>';
}
$('#recap-date').addEventListener('change',()=>loadRecap().catch(error=>toast(error.message)));
$('#view-discoveries').addEventListener('click',()=>{ $('#recap-date').value=localDay();loadRecap().catch(error=>toast(error.message));go('recap'); });
function renderNotifications(){
  const available='Notification' in window && window.isSecureContext;
  const enabled=localStorage.getItem('bird-notifications')==='true';
  $('#notification-toggle').disabled=!available;
  $('#notification-toggle').textContent=enabled?'Turn off notifications':'Enable notifications';
  $('#notification-status').textContent=!available?'Notifications require a supported browser on HTTPS or localhost.':enabled?'New species notifications are enabled while this page is open.':'Optional browser notifications for new species, while this page is open.';
}
$('#notification-toggle').addEventListener('click',()=>action($('#notification-toggle'),async()=>{
  const enabled=localStorage.getItem('bird-notifications')==='true';
  const permission=enabled?Notification.permission:await Notification.requestPermission();
  localStorage.setItem('bird-notifications',String(!enabled&&permission==='granted'));
  renderNotifications();
  if(!enabled&&permission!=='granted') toast('Notifications are blocked. You can change this in your browser site settings.');
}));
async function loadDiscoveries(){
  const result=await api('/api/discoveries'); state.discoveries=result.discoveries;
  const camera = $('#filter-camera').value;
  const todays=result.discoveries.filter(d=>isToday(d.first_seen) && (!camera || d.camera === camera));
  $('#discovery-banner').hidden=!todays.length;
  $('#discovery-message').textContent=todays.map(d=>`${common(d.name)} (${d.label.toLowerCase()})`).join(' · ');
  const key=`bird-discoveries-${state.status.demo_mode?'demo':'real'}`;
  let previous;try{previous=JSON.parse(localStorage.getItem(key)||'null');}catch{previous=null;}
  const added=Array.isArray(previous)?result.discoveries.filter(d=>!previous.includes(d.id)):[];
  if(added.length){
    const text=added.map(d=>`${common(d.name)} (${d.label.toLowerCase()})`).join(', ');
    toast(`New to your backyard: ${text}`);
    if('Notification' in window && Notification.permission==='granted' && localStorage.getItem('bird-notifications')==='true') {
      try {new Notification(state.status.demo_mode?'Demo discovery':'New to your backyard',{body:text,tag:'bird-discoveries'});}catch{/* In-app discovery remains visible. */}
    }
  }
  localStorage.setItem(key,JSON.stringify(result.discoveries.map(d=>d.id)));
}
async function loadBackups(){
  const result=await api('/api/backups');
  $('#backup-scope').textContent=`Back up your ${state.status.demo_mode?'demo':'real'} journal. Demo and real backups stay separate.`;
  $('#backup-list').innerHTML=result.backups.filter(b=>b.scope===(state.status.demo_mode?'demo':'real')).map(b=>`<div class="backup-row"><div><strong>${escape(date(b.created_at))}</strong><span>${b.counts.visits} visits · ${(b.bytes/1024/1024).toFixed(1)} MB · ${b.include_media?'with media':'records only'}</span></div><a class="button secondary" href="/api/backups/${escape(b.id)}/download" download>Download ZIP</a></div>`).join('')||'<p class="small muted">No backups yet. Download a copy to another device for safekeeping.</p>';
}
$('#create-backup').addEventListener('click',()=>action($('#create-backup'),async()=>{
  $('#backup-status').textContent='Preparing your backup…';
  try{await api(`/api/backups?include_media=${$('#backup-media').checked}`,{method:'POST'});await loadBackups();$('#backup-status').textContent='Backup ready. Download it below to keep a copy elsewhere.';}catch(error){$('#backup-status').textContent=error.message;throw error;}
}));
let restoreApproval;
$('#restore-file').addEventListener('change',async event=>{
  const file=event.target.files[0];if(!file)return;
  const form=new FormData();form.append('file',file);
  $('#backup-status').textContent='Checking your backup before making changes…';
  try{
    restoreApproval=await api('/api/backups/preview',{method:'POST',body:form});
    const p=restoreApproval.preview, matching=p.scope===(state.status.demo_mode?'demo':'real');
    $('#restore-preview').innerHTML=`<p><strong>${escape(p.scope)} journal</strong> · ${p.counts.visits} visits · ${p.media_files} media files</p><p class="small muted">Created ${escape(date(p.created_at))}. ${p.counts.audio_jobs||0} audio results; ${p.counts.clip_labels||0} clip labels.</p>${(p.warnings||[]).map(w=>`<p class="small muted">${escape(w)}</p>`).join('')}${matching?'':'<p class="error-text">Switch to the matching journal before restoring this backup.</p>'}`;
    $('#confirm-restore').disabled=!matching;
    $('#restore-dialog').showModal();$('#backup-status').textContent='Backup checked. Review before restoring.';
  }catch(error){$('#backup-status').textContent=error.message;toast(error.message);}finally{event.target.value='';}
});
for(const id of ['close-restore','cancel-restore']) $('#'+id).addEventListener('click',()=>$('#restore-dialog').close());
$('#restore-dialog').addEventListener('close',()=>{
  if(restoreApproval){const id=restoreApproval.upload_id;restoreApproval=null;api(`/api/backups/uploads/${id}`,{method:'DELETE'}).catch(error=>toast(error.message));}
});
$('#confirm-restore').addEventListener('click',()=>action($('#confirm-restore'),async()=>{
  const result=await api('/api/backups/restore',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({upload_id:restoreApproval.upload_id,fingerprint:restoreApproval.fingerprint,confirmed:true})});
  $('#restore-dialog').close();$('#backup-status').textContent=`Restored ${result.visits} missing visits and ${result.media_restored} media files. Existing records were kept.${result.media_conflicts?' Some existing media differed; your local files were preserved.':''}`;
  await refresh();await loadBackups();
}));
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  const revision = scopeRevision;
  try {
    const [status, visits, species, summary, updates, heard] = await Promise.all([api('/api/status'), api(scoped('/api/visits')), api(scoped('/api/species')), api(scoped(`/api/summary?offset_minutes=${new Date().getTimezoneOffset()}`)), api('/api/updates'), api(scoped('/api/species?source=audio'))]);
    if (revision !== scopeRevision) return;
    state.heard = heard.species;
    state.status = status; state.visits = visits.visits; state.species = species.species; state.summary = summary; state.updates = updates;
    const signature = JSON.stringify([state.visits, state.species, state.heard]);
    if (signature !== state.signature) { state.signature = signature; renderLatest(); renderVisits(); renderCollection(); }
    await Promise.all([loadLibrary(), loadRecap(), loadDiscoveries()]);
    renderStatus();
    if (['settings','cameras'].includes(state.page) && Date.now() - lastHealthRefresh > 10000) {
      lastHealthRefresh = Date.now();
      loadCaptureHealth().catch(error => { $('#health-status').textContent = error.message; });
    }
    renderUpdates();
    if (state.selected) {
      const visit = await api(`/api/visits/${state.selected}`);
      if (visit && visit.id === state.selected) { renderAudioEvidence(visit); renderDetailIdentification(visit); }
    }
    if (connectionFailed) toast('Your journal is connected again.');
    connectionFailed = false;
  } catch (error) { if (!connectionFailed) toast(`Can’t reach your journal. ${error.message}`); connectionFailed = true; } finally { refreshing = false; if (revision !== scopeRevision) refresh(); }
}


function selectSettings(section) {
  if (section === 'system') checkTailscale();
  for (const panel of document.querySelectorAll('[data-panel]')) panel.hidden = panel.dataset.panel !== section;
  for (const button of document.querySelectorAll('[data-section]')) {
    button.setAttribute('aria-pressed', String(button.dataset.section === section));
  }
  $('.settings-save').hidden = section === 'notifications';
}

async function checkTailscale() {
  const button = $('#tail-refresh');
  if (button.disabled) return;
  button.disabled = true;
  $('#tail-address').hidden = true;
  $('#tail-status').textContent = 'Checking Tailscale on this device…';
  try {
    const info = await api('/api/tailscale', {cache: 'no-store'});
    const messages = {
      missing: 'Install Tailscale on the device running blinkybird.',
      unavailable: 'The Tailscale service did not respond. Check that it is running.',
      login: 'Sign in to Tailscale on this device.',
      approval: 'A network administrator needs to approve this device.',
      stopped: 'Tailscale is disconnected. Reconnect on this device.',
      offline: 'Tailscale is offline or starting up. Connect and check again.',
      local_only: 'Tailscale is connected. A journal address could not be verified. Check the listener or set up private HTTPS below.',
      direct: 'Connected through Tailscale. Test the link on your other device.',
      https: 'Private HTTPS is configured through Tailscale Serve.'
    };
    $('#tail-status').textContent = messages[info.state];
    $('#tail-setup').open = !info.url;
    const linux = info.platform === 'Linux';
    const needsSetup = !info.url && !['local_only', 'approval'].includes(info.state);
    $('#tail-instructions').hidden = !needsSetup;
    $('#tail-instructions').textContent = linux
      ? 'Run the following on your Pi and follow the sign-in link. Then check the connection again.'
      : 'Open the Tailscale app on the computer running blinkybird, sign in, and connect. Then check again.';
    const command = $('#tail-command');
    command.hidden = !linux || !needsSetup;
    command.textContent = (info.state === 'missing' ? 'curl -fsSL https://tailscale.com/install.sh | sh\n' : '') + 'sudo tailscale up';
    $('#tail-serve').textContent = `${linux ? 'sudo ' : ''}tailscale serve --bg http://127.0.0.1:${info.port}`;
    if (info.url) {
      $('#tail-url').value = info.url;
      $('#tail-open').href = info.url;
      $('#tail-address').hidden = false;
    }
  } catch (error) {
    $('#tail-status').textContent = error.message;
  } finally {
    button.disabled = false;
  }
}
$('#tail-refresh').addEventListener('click', checkTailscale);
$('#tail-copy').addEventListener('click', async () => {
  const input = $('#tail-url');
  try {
    await navigator.clipboard.writeText(input.value);
    toast('Journal link copied.');
  } catch {
    input.focus();
    input.select();
    toast(document.execCommand('copy') ? 'Journal link copied.' : 'Copy the selected link.');
  }
});
for (const button of document.querySelectorAll('[data-section]')) {
  button.addEventListener('click', () => selectSettings(button.dataset.section));
}
$('#settings-form').addEventListener('invalid', event => {
  const panel = event.target.closest('[data-panel]');
  if (panel) selectSettings(panel.dataset.panel);
}, true);

for (const button of document.querySelectorAll('[data-source]')) {
  button.addEventListener('click', () => {
    speciesSource = button.dataset.source;
    for (const item of document.querySelectorAll('[data-source]')) item.classList.toggle('active', item === button);
    renderCollection();
  });
}
$('#close-bird').onclick = () => $('#bird-profile').close();
const fieldNotes = new Map([
  ['Northern Cardinal', 'Female cardinals sometimes sing while tending their nests.'],
  ['Blue Jay', 'Look for Blue Jays near oak trees. Acorns are one of their favorite foods.'],
  ['American Goldfinch', 'Goldfinches often wait until summer to nest, when they can gather soft thistle and milkweed fibers.']
]);
async function openProfile(name) {
  const profile = await api(scoped('/api/bird-profile?' + new URLSearchParams({species: name})));
  if (!profile.visits) { toast('This species has no visits in the selected view.'); return; }
  $('#bird-name').textContent = common(name);
  const day = value => date(value, {month:'short', day:'numeric', year:'numeric'});
  $('#bird-history').textContent = `${profile.visits} visits from ${day(profile.first)} to ${day(profile.last)}. Seen ${profile.seen} times and heard ${profile.heard} times.`;
  const [camera, count] = Object.entries(profile.cameras).sort((a,b) => b[1] - a[1])[0];
  const fact = $('#bird-fact');
  fact.textContent = `${camera} recorded ${count} of these visits.`;
  const note = fieldNotes.get(common(name));
  if (note) {
    const guide = document.createElement('a');
    guide.href = 'https://www.allaboutbirds.org/guide/' + common(name).replaceAll(' ', '_');
    guide.textContent = 'Cornell Lab field guide';
    guide.target = '_blank';
    guide.rel = 'noreferrer';
    fact.append(' ' + note + ' ', guide);
  }
  const gallery = $('#bird-highlights');
  gallery.innerHTML = profile.highlights.filter(v => v.observations.some(o =>
    o.source === 'visual' && common(o.name).toLowerCase() === common(name).toLowerCase())).map(visitCard).join('');
  wireVisits(gallery);
  const calls = $('#bird-calls');
  calls.replaceChildren();
  for (const visit of profile.highlights) {
    const call = visit.audio?.detections.find(d => common(d.species).toLowerCase() === common(name).toLowerCase());
    if (!call || !visit.clip_url || !visit.observations.some(o => o.source === 'audio' && o.name === call.species)) continue;
    const button = document.createElement('button');
    button.className = 'heard-detection';
    button.textContent = `Play call from ${day(visit.seen_at)} at ${call.start_seconds} seconds`;
    button.onclick = () => {
      const audio = $('#profile-player');
      audio.src = visit.clip_url;
      audio.currentTime = call.start_seconds;
      audio.hidden = false;
      audio.play().catch(error => toast(error.message));
    };
    calls.append(button);
  }
  const audio = document.createElement('audio');
  audio.id = 'profile-player';
  audio.controls = true;
  audio.hidden = true;
  calls.append(audio);
  $('#bird-profile').onclose = () => {
    audio.pause();
    calls.replaceChildren();
  };
  gallery.onclick = () => audio.pause();
  $('#bird-visits').onclick = () => {
    $('#bird-profile').close();
    resetFilters();
    $('#filter-species').value = name;
    $('#advanced-filters').open = true;
    go('journal');
    loadLibrary().catch(error => toast(error.message));
    $('.visits-section').scrollIntoView();
  };
  $('#bird-profile').showModal();
}

let cameraRows = [];
function renderCameraGrid(health) {
  const live = state.status?.live;
  if (!live) return;
  $('#discover-dashboard').hidden = health.demo;
  $('#discover-dashboard').disabled = !live.configured || cameraRequest;
  $('#camera-summary').textContent = health.demo ? 'Sample cameras' :
    health.capture.error || (health.capture.last_sync ? 'Last USB check ' + date(health.capture.last_sync) : 'Waiting for a successful USB check');
  const compact = name => name.replaceAll(' ', '').toLowerCase();
  const cameras = cameraRows.filter(row => row.camera !== 'BirdNET-Pi audio reference');
  const feeds = new Set([...(live.cameras || []), live.default_camera].filter(Boolean));
  for (const feed of feeds) {
    if (!cameras.some(row => compact(row.camera) === compact(feed))) cameras.push({camera:feed});
  }
  const grid = $('#camera-grid');
  const markup = cameras.map(row => {
    const name = escape(row.camera);
    const feed = [...feeds].find(f => compact(row.camera) === compact(f)) || row.camera;
    const pending = (row.video_pending || 0) + (row.audio_pending || 0);
    const healthLabel = row.errors ? `${row.errors} processing errors` :
      pending ? `${pending} pending` : row.clips ? 'Queue clear' : 'No clips yet';
    const status = row.last_clip ? 'Last clip ' + date(row.last_clip) : 'Waiting for first clip';
    const active = ['connecting','streaming'].includes(live.state);
    const available = live.configured && (!active || feed === live.camera);
    return `<article class="camera-tile settings-card">
      <img src="${escape(row.thumbnail || '/static/branch.svg')}" alt="">
      <h2>${name}</h2><p class="small">${escape(row.role || '')} ${escape(status)}</p>
      <p class="small"><span class="confidence-badge ${row.errors ? 'confidence-likely' : row.clips ? 'confidence-high' : 'confidence-review'}">${healthLabel}</span> &middot; ${row.clips || 0} visits</p>
      <div class="dialog-actions"><button class="button secondary" data-browse="${name}">Visits</button>
      <button class="button primary" data-feed="${escape(feed)}" ${available ? '' : 'disabled'}>${active && feed === live.camera ? 'Watching' : health.demo ? 'Play demo' : 'Live view'}</button></div>
    </article>`;
  }).join('') || '<p>Connect Blink or import a clip to see your cameras.</p>';
  if (grid.dataset.signature === markup) return;
  grid.dataset.signature = markup;
  grid.innerHTML = markup;
}
$('#camera-grid').addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  const picker = $('#filter-camera');
  const name = button.closest('article').querySelector('[data-browse]').dataset.browse;
  if (![...picker.options].some(option => option.value === name)) picker.add(new Option(name, name));
  picker.value = name;
  picker.dispatchEvent(new Event('change'));
  go('journal');
  if (button.dataset.feed) {
    selectedCamera = button.dataset.feed;
    $('#start-live').click();
    $('.live-panel').scrollIntoView({block:'center'});
  } else {
    resetFilters();
    $('.visits-section').scrollIntoView();
  }
});

const cropCanvas = $('#crop-canvas');
const cropContext = cropCanvas.getContext('2d');
let cropImage;
let cropStart;
function drawCrop() {
  if (!cropImage?.naturalWidth) return;
  const {width, height} = cropCanvas;
  const [left, top, right, bottom] = cropInputs.map(input => input.valueAsNumber);
  cropContext.drawImage(cropImage, 0, 0, width, height);
  if (!(left < right && top < bottom)) return;
  const box = [left*width, top*height, (right-left)*width, (bottom-top)*height];
  cropContext.fillStyle = 'rgba(10,28,14,.53)';
  cropContext.fillRect(0, 0, width, height);
  cropContext.drawImage(cropImage, ...box, ...box);
  cropContext.strokeStyle = '#fbf8df';
  cropContext.lineWidth = 4;
  cropContext.strokeRect(...box);
}
function updateCropImage() {
  const name = $('#profile-camera').value.trim();
  const url = cameraRows.find(row => row.camera === name)?.thumbnail;
  $('#crop-editor').hidden = !url || !$('#profile-custom-crop').checked;
  if ($('#crop-editor').hidden) return;
  if (cropImage?.getAttribute('src') === url) { drawCrop(); return; }
  const image = new Image();
  cropImage = image;
  image.onload = () => {
    if (image !== cropImage) return;
    cropCanvas.width = image.naturalWidth;
    cropCanvas.height = image.naturalHeight;
    drawCrop();
  };
  image.onerror = () => { if (image === cropImage) $('#crop-editor').hidden = true; };
  image.src = url;
}
function cropPoint(event) {
  const rect = cropCanvas.getBoundingClientRect();
  const bound = value => Math.max(0, Math.min(1, value));
  return [bound((event.clientX - rect.left)/rect.width), bound((event.clientY - rect.top)/rect.height)];
}
cropCanvas.onpointerdown = event => {
  if (!event.isPrimary || event.button !== 0) return;
  cropCanvas.setPointerCapture(event.pointerId);
  cropStart = cropPoint(event);
};
cropCanvas.onpointermove = event => {
  if (!cropStart || !cropCanvas.hasPointerCapture(event.pointerId)) return;
  const [x, y] = cropPoint(event);
  const [a, b] = cropStart;
  if (Math.abs(x-a) < .01 || Math.abs(y-b) < .01) return;
  const values = [Math.min(a,x), Math.min(b,y), Math.max(a,x), Math.max(b,y)];
  cropInputs.forEach((input,i) => { input.value = values[i].toFixed(3); });
  drawCrop();
};
cropCanvas.onlostpointercapture = () => { cropStart = null; };
cropInputs.forEach(input => input.addEventListener('input', drawCrop));
$('#reset-crop').onclick = () => {
  cropInputs.forEach((input,i) => { input.value = i < 2 ? 0 : 1; });
  drawCrop();
};

document.addEventListener('DOMContentLoaded', () => {
  refresh();
  setInterval(refresh, 2500);
});
