// Calendar follows the same camera scope and day as the daily recap.
const recapDate = $('#recap-date');
let month = new Date(), sightingDays = {};
function drawMonth() {
  const year = month.getFullYear(), index = month.getMonth();
  $('#month-name').textContent = date(month, {month:'long', year:'numeric'});
  const grid = $('#days');
  grid.replaceChildren();
  for (let d = 0; d < 7; d++) {
    const label = document.createElement('span');
    label.textContent = date(new Date(2024, 0, 7 + d), {weekday:'short'});
    grid.append(label);
  }
  for (let d = 0; d < new Date(year, index, 1).getDay(); d++) grid.append(document.createElement('span'));
  for (let d = 1; d <= new Date(year, index + 1, 0).getDate(); d++) {
    const day = new Date(year, index, d);
    const key = localDay(day), count = sightingDays[key] || 0;
    const cell = document.createElement('button');
    cell.textContent = d;
    cell.title = date(day, {dateStyle:'long'}) + ' · ' + count + (count === 1 ? ' visit' : ' visits');
    cell.setAttribute('aria-label', cell.title);
    cell.setAttribute('aria-pressed', String(recapDate.value === key));
    if (count) cell.className = 'visited';
    cell.onclick = () => {
      recapDate.value = key;
      recapDate.dispatchEvent(new Event('change'));
      $('#calendar').open = false;
    };
    grid.append(cell);
  }
}
function alignMonth() {
  month = new Date((recapDate.value || localDay()) + 'T12:00');
  drawMonth();
}
$('#calendar').ontoggle = () => { if ($('#calendar').open) alignMonth(); };
recapDate.addEventListener('change', alignMonth);
document.addEventListener('insight-days', event => {
  sightingDays = event.detail;
  if ($('#calendar').open) drawMonth();
});
for (const direction of [-1, 1]) {
  $(direction < 0 ? '#prev-month' : '#next-month').onclick = () => {
    month = new Date(month.getFullYear(), month.getMonth() + direction, 1);
    drawMonth();
  };
}

const viewer = $('#visit-dialog');
let playlist = [], startTouch, ownsScreen = false;
function prepareViewer(visit) {
  if (!viewer.open || !playlist.includes(visit.id)) {
    const lists = state.page === 'recap' ? [state.recap.highlights || [], state.visits] : [state.library.visits, state.visits];
    const group = state.page === 'journal' && state.library.visits.find(v => v.id === visit.id)?.recordings;
    playlist = group?.length > 1 ? [...group].reverse() : (lists.find(list => list.some(v => v.id === visit.id)) || [visit]).map(v => v.id);
  }
  const index = playlist.indexOf(visit.id);
  $('#recording-count').textContent = `Recording ${index + 1} of ${playlist.length}`;
  $('#older-visit').disabled = index <= 0;
  $('#next-visit').disabled = index === playlist.length - 1;
  $('#share-photo').hidden = !visit.thumb_url;
  viewer.scrollTop = 0;
}
function moveVisit(delta) {
  const id = playlist[playlist.indexOf(state.selected) + delta];
  if (id) openVisit(id);
}
$('#back-to-visits').onclick = () => viewer.close();
$('#older-visit').onclick = () => moveVisit(-1);
$('#next-visit').onclick = () => moveVisit(1);
viewer.addEventListener('keydown', event => {
  if (event.target.closest('input,video,textarea,select')) return;
  if (event.key === 'ArrowRight') moveVisit(1);
  if (event.key === 'ArrowLeft') moveVisit(-1);
});
viewer.addEventListener('touchstart', event => {
  startTouch = event.touches.length === 1 && !event.target.closest('input,button,select') ? event.touches[0] : null;
}, {passive:true});
viewer.addEventListener('touchcancel', () => { startTouch = null; });
viewer.addEventListener('touchend', event => {
  if (!startTouch) return;
  const end = event.changedTouches[0], dx = end.clientX - startTouch.clientX;
  if (Math.abs(dx) > Math.max(65, 2 * Math.abs(end.clientY - startTouch.clientY))) moveVisit(dx < 0 ? 1 : -1);
  startTouch = null;
}, {passive:true});
function expandViewer(on) {
  viewer.classList.toggle('expanded', on);
  const label = on ? 'Exit full screen' : 'Full screen';
  $('#expand-visit').setAttribute('aria-label', label);
  $('#expand-visit').title = label;
  $('#expand-visit path').setAttribute('d', on ? 'M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6' : 'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6');
  $('#expand-visit').setAttribute('aria-pressed', String(on));
  viewer.scrollTop = 0;
  if (!on && ownsScreen && document.fullscreenElement === document.documentElement) {
    document.exitFullscreen().catch(() => {});
  }
}
$('#expand-visit').onclick = async () => {
  const on = !viewer.classList.contains('expanded');
  expandViewer(on);
  if (on && !document.fullscreenElement && document.documentElement.requestFullscreen) {
    try {
      await document.documentElement.requestFullscreen();
      ownsScreen = true;
      if (!viewer.open) expandViewer(false);
    } catch { /* The dialog still fills the viewport on mobile browsers. */ }
  }
};
document.addEventListener('fullscreenchange', () => {
  if (ownsScreen && !document.fullscreenElement) { ownsScreen = false; expandViewer(false); }
});
viewer.addEventListener('close', () => { playlist = []; expandViewer(false); });

$('#share-photo').onclick = async () => {
  const visit = state.selectedVisit;
  const photo = new Image();
  photo.src = visit.thumb_url;
  try {
    await photo.decode();
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(800, Math.min(1920, photo.naturalWidth));
    const width = canvas.width, height = Math.round(width * photo.naturalHeight / photo.naturalWidth);
    canvas.height = height + Math.round(width * .15);
    const pen = canvas.getContext('2d');
    pen.drawImage(photo, 0, 0, width, height);
    pen.scale(width / 1000, width / 1000);
    pen.translate(0, height * 1000 / width);
    pen.fillStyle = '#f8f7f1';
    pen.fillRect(0, 0, 1000, 151);
    pen.fillStyle = '#193c29';
    pen.font = 'bold 44px Georgia, serif';
    pen.fillText(common(visit.display_species), 36, 65, 920);
    pen.font = '25px sans-serif';
    pen.fillText(date(visit.seen_at, {dateStyle:'long',timeStyle:'short'}), 36, 114, 680);
    pen.font = 'italic 32px Georgia, serif';
    pen.textAlign = 'right';
    pen.fillText('blinkybird', 964, 114);
    const file = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', .94));
    const link = document.createElement('a');
    link.href = URL.createObjectURL(file);
    link.download = 'blinkybird-' + localDay(new Date(visit.seen_at)) + '-' + visit.id.slice(0, 8) + '.jpg';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch { $('#detail-error').textContent = 'Could not prepare this photo. Check that the still is available.'; }
};

const installButton = $('#install-app');
if (!window.isSecureContext) {
  $('#install-guide').textContent = 'For installation, open blinkybird over HTTPS on your phone using Tailscale Serve below. Then choose Install app or Add to Home Screen from the browser menu.';
} else {
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installButton.hidden = false;
    installButton.onclick = async () => {
      installButton.hidden = true;
      await event.prompt();
    };
  });
  const installed = () => {
    installButton.hidden = true;
    $('#install-guide').textContent = 'blinkybird is installed. Keep your Pi connected to view the journal.';
  };
  if (matchMedia('(display-mode: standalone)').matches || navigator.standalone) installed();
  window.addEventListener('appinstalled', installed);
}
