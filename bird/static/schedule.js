// Automatic backups panel (Settings → Storage). The drive itself is chosen on the Pi; see README.
(() => {
  const panel = $('#backup-schedule');
  if (!panel || isFamilyViewer) return;
  const field = id => $('#schedule-' + id);
  const hours = Array.from({length: 24}, (_, hour) => hour);
  field('hour').innerHTML = hours.map(hour =>
    `<option value="${hour}">${escape(new Date(2000, 0, 1, hour).toLocaleTimeString([], {hour: 'numeric'}))}</option>`).join('');
  const choose = (select, value, label) => {
    if (![...select.options].some(option => Number(option.value) === value)) select.add(new Option(label(value), value));
    select.value = String(value);
  };
  field('keep').innerHTML = [1, 3, 5, 7, 14, 30].map(count => `<option value="${count}">${count}</option>`).join('');

  let loaded = false, request = 0;
  function describe(status) {
    const stamp = value => date(value, {dateStyle: 'medium', timeStyle: 'short'});
    const parts = [];
    if (!status.configured) parts.push('No backup drive is set up on the Pi yet.');
    if (status.running) parts.push('A backup is running now.');
    if (status.last) parts.push(`Last backup ${stamp(status.last)}.`);
    if (status.error) parts.push(`Last attempt failed: ${status.error}`);
    return parts.join(' ');
  }
  function show(status) {
    const plan = status.plan;
    field('enabled').checked = plan.enabled;
    choose(field('interval'), plan.interval, days => `Every ${days} days`);
    choose(field('hour'), plan.hour, hour => `${hour}:00`);
    choose(field('keep'), plan.keep, count => String(count));
    field('media').checked = plan.media;
    field('status').textContent = describe(status);
    loaded = true;
  }
  async function load() {
    const mine = ++request;
    try {
      const status = await api('/api/backup-schedule');
      if (mine === request) show(status);
    } catch (error) {
      if (mine === request) field('status').textContent = error.message;
    }
  }
  field('save').addEventListener('click', event => action(event.currentTarget, async () => {
    const plan = {enabled: field('enabled').checked, hour: Number(field('hour').value),
      interval: Number(field('interval').value), keep: Number(field('keep').value), media: field('media').checked};
    try {
      ++request;
      show(await api('/api/backup-schedule', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(plan)}));
      toast(plan.enabled ? 'Automatic backups are on.' : 'Automatic backups are off.');
    } catch (error) {
      field('status').textContent = error.message;
      throw error;
    }
  }));
  // Refresh when the Storage tab opens, and keep the status current while it is visible.
  $('#settings-nav').addEventListener('click', () => setTimeout(load, 0));
  setInterval(() => { if (!document.hidden && !panel.closest('[hidden]')) load(); }, 15000);
  load();
})();
