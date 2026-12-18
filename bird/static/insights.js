/* Reuse the journal's active camera, date picker, profiles and clip viewer. */
const loadInsights = (() => {
  const dayLabel = day => date(day + 'T12:00:00', {month:'short', day:'numeric', year:'numeric'});
  const birdName = bird => escape(common(bird.name));
  const clip = (bird, label) => `<button type="button" data-visit="${escape(bird.id)}">${label}</button>`;
  const profile = bird => `<button type="button" data-profile="${escape(bird.name)}">${birdName(bird)}</button>`;
  const visits = n => `${n} ${n === 1 ? 'visit' : 'visits'}`;

  function lifeList(life) {
    const {birds, sightings, tenth, hundredth, monthly, returning} = life;
    const milestone = (title, value) => `<div><small>${title}</small><strong>${value}</strong></div>`;
    return `<section class="insight-box">
      <h2>Backyard life list</h2>
      <p class="small muted">${birds.length} species seen or heard · ${visits(sightings)} with identified birds</p>
      <div class="life-milestones">
        ${milestone('First 10 species', tenth ? clip(tenth, dayLabel(tenth.date)) : birds.length + ' / 10')}
        ${milestone('100th sighting', hundredth ? clip(hundredth, dayLabel(hundredth.date)) : sightings + ' / 100')}
        ${milestone('Most frequent this month', monthly ? profile(monthly) + ' · ' + visits(monthly.count) : 'No visits yet')}
        ${milestone('First return · Spring ' + life.spring_year, returning ?
          clip(returning, birdName(returning) + ' · ' + dayLabel(returning.date)) : 'No return recorded')}
      </div>
      ${birds.length ? `<details><summary>First encounters (${birds.length})</summary>
        <div class="first-birds">${birds.map(bird => clip(bird,
          `<strong>${birdName(bird)}</strong><span>${bird.source} · ${dayLabel(bird.date)}</span>`)).join('')}</div>
      </details>` : ''}
    </section>`;
  }

  function weekly({week, highlights}) {
    return `<section class="insight-box">
      <p class="eyebrow">${dayLabel(week.start)} – ${dayLabel(week.end)}</p>
      <h2>Weekly highlights</h2>
      <p class="small muted">${visits(week.sightings)} with identified birds · ${week.species} species · ${week.favorites} favorites</p>
      <div class="week-lists">
        <div><h3>New visitors</h3>${week.new.map(bird => clip(bird,
          `${birdName(bird)} <small>${dayLabel(bird.date)}</small>`)).join('') || 'No first encounters this week.'}</div>
        <div><h3>Regulars</h3>${week.regulars.map(bird =>
          `<div>${profile(bird)} · ${visits(bird.count)} over ${bird.days} days</div>`).join('') || 'Watch for birds on two or more days.'}</div>
      </div>
      ${highlights.length ? `<h3>${week.favorites ? 'Recent favorites' : 'Standout moments'}</h3>
        <div class="visit-grid">${highlights.map(visitCard).join('')}</div>` : ''}
    </section>`;
  }

  function heatmap(hours) {
    const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const max = Math.max(...hours.flat());
    const hourLabel = h => `${h % 12 || 12} ${h < 12 ? 'am' : 'pm'}`;
    let peak = '';
    const rows = hours.map((row, d) => `<tr><th scope="row">${days[d]}</th>${row.map((n, h) => {
      const label = `${days[d]} · ${hourLabel(h)} · ${visits(n)}`;
      if (n && n === max && !peak) peak = 'Busiest hour — ' + label;
      return `<td class="heat-${n ? Math.ceil(n * 4 / max) : 0}" title="${label}" aria-label="${label}"></td>`;
    }).join('')}</tr>`).join('');
    return `<section class="insight-box">
      <h2>When birds visit</h2>
      <p class="small muted">All identified bird visits by day and hour, in local time. Deeper colors mean more visits.</p>
      <table class="activity-map" aria-label="Visits by day of week and hour"><thead><tr><th></th>
        ${[0, 4, 8, 12, 16, 20].map(h => `<th colspan="4">${hourLabel(h)}</th>`).join('')}
      </tr></thead><tbody>${rows}</tbody></table>
      <p class="small activity-reading" aria-live="polite">${peak || 'No identified birds yet.'}</p>
    </section>`;
  }

  let request = 0;
  let last = '', journal = '';
  return async function loadInsights() {
    if (!['recap', 'collection'].includes(state.page)) {
      last = '';
      return;
    }
    const scope = scopeRevision;
    const day = $('#recap-date').value || localDay();
    const offset = new Date(day + 'T12:00:00').getTimezoneOffset();
    const path = scoped(`/api/insights?zone_name=${journalZone}&day=${day}&offset_minutes=${offset}`);
    // Refresh when the journal changes, without scanning the archive on every poll.
    const signature = JSON.stringify([path, localDay(), scope, state.summary, state.status?.demo_mode]);
    if (last === signature && journal === state.signature) return;
    const sequence = ++request;
    last = signature;
    journal = state.signature;
    try {
      const data = await api(path);
      if (sequence !== request || scope !== scopeRevision) return;
      const life = $('#life-list'), recap = $('#weekly-insights');
      const expanded = life.querySelector('details')?.open;
      life.innerHTML = lifeList(data.life);
      if (expanded && life.querySelector('details')) life.querySelector('details').open = true;
      recap.innerHTML = weekly(data) + heatmap(data.hours);
      for (const panel of [life, recap]) {
        wireVisits(panel);
        panel.querySelectorAll('[data-profile]').forEach(button => button.addEventListener('click',
          () => openProfile(button.dataset.profile).catch(error => toast(error.message))));
      }
      const showCell = event => {
        if (event.target.matches('td')) recap.querySelector('.activity-reading').textContent = event.target.title;
      };
      const map = recap.querySelector('.activity-map');
      map.addEventListener('pointerover', showCell);
      map.addEventListener('click', showCell);
      document.dispatchEvent(new CustomEvent('insight-days', {detail: data.days}));
    } catch (error) {
      if (sequence !== request) return;
      last = '';
      $('#life-list').textContent = $('#weekly-insights').textContent = 'Could not load highlights. ' + error.message;
    }
  };
})();
