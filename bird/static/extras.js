// Everyday touches: morning briefing, memories, photo frame, kiosk mode, shortcuts,
// recording timeline, camera status, hover previews and picture-in-picture.
// Everything here reads data the journal already has, so it adds no work for the Pi.
const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* private window */ } }
};

const allVisits = () => [...state.visits, ...state.library.visits, ...(state.recap.highlights || [])];
const findVisit = id => allVisits().find(v => v.id === id);

/* ---------- Camera status (battery and connection, when Blink reports them) ---------- */
function cameraIndicators(info, demo) {
  if (demo) return '<p class="camera-indicators muted small">Sample camera · battery is not reported in demo mode</p>';
  if (!info) return '<p class="camera-indicators muted small">Battery and connection appear after Blink connects.</p>';
  const battery = String(info.battery || '').toLowerCase();
  const low = battery === 'low' || (/^\d+$/.test(battery) && Number(battery) <= 20);
  const batteryText = !battery ? 'Battery unknown' : /^\d+$/.test(battery) ? `Battery ${battery}%` : `Battery ${battery}`;
  const link = info.online === true ? ['Online', 'good'] : info.online === false ? ['Offline', 'bad'] : ['Connection unknown', 'unknown'];
  return `<p class="camera-indicators small"><span class="indicator ${link[1]}">${escape(link[0])}</span>
    <span class="indicator ${low ? 'bad' : battery ? 'good' : 'unknown'}">${escape(batteryText)}</span>
    ${info.checked ? `<span class="muted">Checked ${escape(time(info.checked * 1000))}</span>` : ''}</p>`;
}

/* ---------- Recording timeline ---------- */
function renderTimeline(visit) {
  const box = $('#sound-timeline');
  const detections = (visit.audio?.detections || []).filter(d => Number.isFinite(Number(d.start_seconds)));
  const total = Number(visit.duration) || Math.max(0, ...detections.map(d => Number(d.end_seconds) || Number(d.start_seconds) + 3));
  box.hidden = !detections.length || !total || !visit.clip_url;
  if (box.hidden) { box.innerHTML = ''; return; }
  const percent = seconds => Math.min(100, Math.max(0, (Number(seconds) / total) * 100));
  box.innerHTML = `<div class="timeline-track" role="group" aria-label="When birds were heard in this recording">
    <span class="timeline-playhead" aria-hidden="true"></span>
    ${detections.map(d => {
      const left = percent(d.start_seconds);
      const width = Math.max(1.5, percent(Number(d.end_seconds) || Number(d.start_seconds) + 3) - left);
      const label = `${common(d.species)} at ${Number(d.start_seconds).toFixed(1)} seconds`;
      return `<button type="button" class="timeline-mark" data-seek="${Number(d.start_seconds)}" data-left="${left}" data-width="${width}" title="${escape(label)}" aria-label="${escape(label)}"></button>`;
    }).join('')}</div>
    <div class="timeline-scale small muted"><span>0:00</span><span>${Math.floor(total / 60)}:${String(Math.round(total % 60)).padStart(2, '0')}</span></div>`;
  // CSP forbids inline style attributes, so position the marks through the CSSOM.
  for (const mark of box.querySelectorAll('.timeline-mark')) {
    mark.style.left = mark.dataset.left + '%';
    mark.style.width = mark.dataset.width + '%';
  }
}
$('#sound-timeline').addEventListener('click', event => {
  const mark = event.target.closest('[data-seek]');
  if (!mark) return;
  const player = $('#detail-video');
  player.currentTime = Number(mark.dataset.seek);
  player.play().catch(error => toast(error.message));
});
$('#detail-video').addEventListener('timeupdate', () => {
  const head = $('#sound-timeline .timeline-playhead');
  const player = $('#detail-video');
  if (head && player.duration) head.style.left = `${(player.currentTime / player.duration) * 100}%`;
});

/* ---------- Morning briefing and "on this day" ---------- */
let previousVisit = Number(store.get('blinkybird-last-open')) || 0;
function rememberVisit() { store.set('blinkybird-last-open', String(Date.now())); }
document.addEventListener('visibilitychange', () => { if (document.hidden) rememberVisit(); });
addEventListener('pagehide', rememberVisit);

let extrasKey = '', extrasAt = 0, extrasRequest = 0;
const joinNames = items => items.length < 2 ? items.join('') : items.length === 2 ? items.join(' and ') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`;
async function refreshExtras() {
  const key = `${scopeRevision}|${$('#filter-camera').value}`;
  if (key === extrasKey && Date.now() - extrasAt < 60000) return;
  extrasKey = key; extrasAt = Date.now();
  const request = ++extrasRequest, scope = scopeRevision;
  // Only count "since you were last here" after a real absence, not a page reload.
  const away = previousVisit && Date.now() - previousVisit > 2 * 3600 * 1000;
  const query = new URLSearchParams({offset_minutes: new Date().getTimezoneOffset(),
    zone_name: decodeURIComponent(journalZone), since: away ? new Date(previousVisit).toISOString() : ''});
  try {
    const brief = await api(scoped('/api/briefing?' + query));
    if (request !== extrasRequest || scope !== scopeRevision) return;
    renderBriefing(brief, away);
  } catch (error) {
    extrasKey = '';
    $('#briefing').textContent = '';
  }
}
function renderBriefing(brief, away) {
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  const when = away ? 'since you last visited' : 'today';
  let text;
  if (!brief.count) text = `No visitors yet ${away ? 'since you last visited' : 'today'}. The feeder is ready.`;
  else {
    const kinds = brief.species === 1 ? 'one kind of bird' : `${brief.species} kinds of birds`;
    text = `${brief.count} ${brief.count === 1 ? 'visit' : 'visits'} ${when}, ${kinds}.`;
    if (brief.leader && brief.species > 1) text += ` ${common(brief.leader)} stopped by most.`;
    if (brief.new.length) text += ` First seen: ${joinNames(brief.new.map(common))}.`;
  }
  $('#briefing').innerHTML = `<h2>${greeting}</h2><p>${escape(text)}</p>${brief.latest ? '<button type="button" class="text-button" data-latest>See the latest ↗</button>' : ''}`;
  $('#briefing [data-latest]')?.addEventListener('click', () => openVisit(brief.latest));
  const memories = $('#memories');
  memories.hidden = !brief.memories.length;
  memories.innerHTML = brief.memories.length
    ? `<strong>On this day</strong>${brief.memories.map(m => `<button type="button" class="memory" data-memory="${escape(m.id)}"><span>${m.year}</span>${escape(m.name)}</button>`).join('')}`
    : '';
}
$('#memories').addEventListener('click', event => {
  const button = event.target.closest('[data-memory]');
  if (button) openVisit(button.dataset.memory);
});

/* ---------- Photo frame ---------- */
const frame = {photos: [], index: 0, timer: null, paused: false, lock: null};
function frameShow(step = 0) {
  if (!frame.photos.length) return;
  frame.index = (frame.index + step + frame.photos.length) % frame.photos.length;
  const photo = frame.photos[frame.index];
  $('#frame-image').src = `/media/${encodeURIComponent(photo.id)}/thumb`;
  $('#frame-species').textContent = common(photo.display_species);
  $('#frame-date').textContent = `${date(photo.seen_at, {dateStyle: 'long'})} · ${photo.camera || ''}`;
}
function frameSchedule() {
  clearInterval(frame.timer);
  if (!frame.paused) frame.timer = setInterval(() => frameShow(1), 9000);
}
$('#start-frame').addEventListener('click', event => action(event.currentTarget, async () => {
  const result = await api(scoped('/api/frame-photos'));
  if (!result.photos.length) { toast('Photos will appear here after your cameras record a few visits.'); return; }
  frame.photos = result.photos; frame.index = Math.floor(Math.random() * frame.photos.length); frame.paused = false;
  $('#frame-toggle').textContent = 'Pause';
  frameShow();
  $('#frame-view').showModal();
  frameSchedule();
  try { frame.lock = await navigator.wakeLock?.request('screen'); } catch { frame.lock = null; }
  $('#frame-view').requestFullscreen?.().catch(() => {});
}));
$('#frame-prev').addEventListener('click', () => { frameShow(-1); frameSchedule(); });
$('#frame-next').addEventListener('click', () => { frameShow(1); frameSchedule(); });
$('#frame-toggle').addEventListener('click', () => {
  frame.paused = !frame.paused;
  $('#frame-toggle').textContent = frame.paused ? 'Play' : 'Pause';
  frameSchedule();
});
$('#frame-close').addEventListener('click', () => $('#frame-view').close());
$('#frame-view').addEventListener('close', () => {
  clearInterval(frame.timer);
  frame.lock?.release?.().catch(() => {}); frame.lock = null;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
});

/* ---------- Kiosk mode ---------- */
function setKiosk(on) {
  document.body.classList.toggle('kiosk', on);
  $('#kiosk').setAttribute('aria-pressed', String(on));
  $('#kiosk').textContent = on ? 'Exit kiosk mode' : 'Kiosk mode';
  store.set('blinkybird-kiosk', on ? '1' : '0');
  if (on) document.querySelector('.nav[data-page="journal"]')?.click();
}
$('#kiosk').addEventListener('click', () => setKiosk(!document.body.classList.contains('kiosk')));
setKiosk(store.get('blinkybird-kiosk') === '1');

/* ---------- Keyboard shortcuts ---------- */
$('#shortcuts').addEventListener('click', () => $('#keys-dialog').showModal());
$('#keys-close').addEventListener('click', () => $('#keys-dialog').close());
document.addEventListener('keydown', event => {
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (event.target.closest('input, textarea, select, [contenteditable]') || document.querySelector('dialog[open]')) return;
  if (event.key === '/') { event.preventDefault(); document.querySelector('.nav[data-page="journal"]')?.click(); $('#search').focus(); }
  else if (event.key === '?') $('#keys-dialog').showModal();
});

/* ---------- Annual report ---------- */
$('#annual-year').value = new Date().getFullYear();
$('#annual-download').addEventListener('click', event => action(event.currentTarget, async () => {
  const year = Number($('#annual-year').value);
  if (!Number.isInteger(year) || year < 1900 || year > 9999) { toast('Enter a four-digit year.'); return; }
  const query = new URLSearchParams({year, offset_minutes: new Date().getTimezoneOffset(), zone_name: decodeURIComponent(journalZone)});
  const response = await fetch(scoped('/api/annual.pdf?' + query), {headers: {'X-Bird-Client': 'journal'}});
  if (!response.ok) throw new Error(await response.text() || 'Could not create the report.');
  const link = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await response.blob()), download: `blinkybird-${year}.pdf`});
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}));

/* ---------- Hover previews (mouse only, one at a time, never during live view) ---------- */
let hoverTimer, hoverVideo;
function stopHover() {
  clearTimeout(hoverTimer);
  hoverVideo?.remove(); hoverVideo = null;
}
document.addEventListener('pointerover', event => {
  if (event.pointerType !== 'mouse' || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const card = event.target.closest('.visit-card');
  if (!card || card.contains(event.relatedTarget)) return;
  stopHover();
  const live = state.status?.live;
  if (['connecting', 'streaming'].includes(live?.state)) return;
  hoverTimer = setTimeout(() => {
    const visit = findVisit(card.dataset.visit);
    const cover = card.querySelector('.media-cover');
    if (!visit?.clip_url || !cover) return;
    hoverVideo = Object.assign(document.createElement('video'), {
      src: visit.clip_url, muted: true, loop: true, playsInline: true, preload: 'metadata',
      disablePictureInPicture: true, className: 'hover-preview'});
    hoverVideo.setAttribute('aria-hidden', 'true');
    cover.append(hoverVideo);
    hoverVideo.play().catch(stopHover);
  }, 450);
});
document.addEventListener('pointerout', event => {
  const card = event.target.closest('.visit-card');
  if (card && !card.contains(event.relatedTarget)) stopHover();
});

/* ---------- Picture in picture ---------- */
// Pop the live feed (or a demo clip) out so it stays visible while browsing recordings.
const pipButton = $('#pip');
let pipFeed;
function pipSource() {
  return $('#demo-video') || $('#live-frame');
}
function updatePip() {
  pipButton.hidden = !document.pictureInPictureEnabled || !pipSource() || document.pictureInPictureElement != null;
}
new MutationObserver(updatePip).observe($('#live-window'), {childList: true});
pipButton.addEventListener('click', async () => {
  const source = pipSource();
  try {
    if (source instanceof HTMLVideoElement) { await source.requestPictureInPicture(); return; }
    const canvas = document.createElement('canvas');
    canvas.width = source.naturalWidth || 640; canvas.height = source.naturalHeight || 360;
    const context = canvas.getContext('2d');
    const draw = () => { const image = $('#live-frame'); if (image?.naturalWidth) context.drawImage(image, 0, 0, canvas.width, canvas.height); };
    draw();
    pipFeed = Object.assign(document.createElement('video'), {muted: true, playsInline: true, srcObject: canvas.captureStream(5)});
    const timer = setInterval(draw, 200);
    pipFeed.addEventListener('leavepictureinpicture', () => { clearInterval(timer); pipFeed = null; updatePip(); }, {once: true});
    await pipFeed.play();
    await pipFeed.requestPictureInPicture();
  } catch (error) { toast(`Picture in picture is not available here. ${error.message}`); }
  updatePip();
});
document.addEventListener('enterpictureinpicture', updatePip, true);
document.addEventListener('leavepictureinpicture', updatePip, true);
$('#detail-video').addEventListener('dblclick', () => {
  if (document.pictureInPictureEnabled) $('#detail-video').requestPictureInPicture().catch(() => {});
});
updatePip();
