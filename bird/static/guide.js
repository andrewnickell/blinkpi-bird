// The guide is read from this Pi. Reference websites open only on request.
const fieldGuide = (() => {
  const catalog = new Map();
  const key = name => common(name).trim().toLowerCase();
  let loading, active, generation = 0;
  function ready() {
    if (!loading) loading = api('/static/field-guide.json').then(rows => {
      for (const bird of rows) catalog.set(key(bird.name), bird);
    }).catch(error => { loading = null; throw error; });
    return loading;
  }
  const browse = document.createElement('section');
  browse.className = 'guide-index';
  browse.innerHTML = `
    <div id="guide-watched" hidden></div>
    <details><summary>Browse the field guide</summary>
      <p class="small muted">Explore birds before they visit. Only recorded encounters count toward your life list.</p>
      <input type="search" id="guide-search" placeholder="Find a bird by name or food" aria-label="Search the field guide">
      <div id="guide-catalog"></div>
    </details>`;
  $('#species-filters').before(browse);

  // Small, stylized field marks. Actual sightings always take precedence.
  function illustration(bird) {
    const [body, wing, cap] = bird.colors.split(' ').map(value => '#' + value);
    const crest = /Cardinal|Jay|Titmouse/.test(bird.name);
    const long = /Hummingbird|Woodpecker|Nuthatch/.test(bird.name);
    const mask = /Chickadee|Cardinal/.test(bird.name);
    const beak = /Cardinal/.test(bird.name) ? '#e67b3a' : '#443d33';
    return `<svg viewBox="0 0 160 112" class="guide-illustration" aria-hidden="true">
      <path d="M10 97Q68 87 153 100M105 94l21-14M47 92 29 81" fill="none" stroke="#827158" stroke-width="3" stroke-linecap="round"/>
      <path d="M70 90Q47 83 19 58Q60 61 70 90M123 83Q131 66 151 68Q142 81 123 83M130 95Q136 85 152 89Q143 100 130 95" fill="#839675"/>
      <g stroke="#524c3c" stroke-width="1.8" fill="none"><path d="M83 76l-3 16-7 2m7-2 7 2m8-18 2 17-6 2m6-2 7 3"/></g>
      <path d="M68 61 12 85l7 4 10-2-2 4 48-17Z" fill="${wing}"/>
      <path d="M49 61Q78 48 88 30C94 17 118 15 124 36L120 45C117 76 100 88 80 82Q55 76 49 61" fill="${body}"/>
      <path d="M90 30Q103 9 123 30L124 35Q102 28 87 36Z" fill="${cap}"/>
      ${crest ? `<path d="M88 34 78 12Q106 18 116 25Z" fill="${body}"/>` : ''}
      ${mask ? `<path d="M122 33Q113 31 107 35L116 42 111 53Q125 47 122 33" fill="${cap}"/>` : ''}
      <path d="M99 48Q76 39 60 55L36 71Q74 70 85 62Z" fill="${wing}"/>
      <path d="m51 67 27-8m-13 6 15-3" stroke="#fff7da" opacity=".6" stroke-width="2" stroke-linecap="round"/>
      <path d="M121 32  ${long ? '152 35' : '135 37'} 121 42Z" fill="${beak}"/>
      <circle cx="112" cy="32" r="3.4" stroke="#f0e4bd" fill="#171e18"/>
    </svg>`;
  }
  function showBird(name) {
    openProfile(name).catch(error => toast(error.message));
  }
  function listBirds() {
    const filter = $('#guide-search').value.trim().toLowerCase();
    const cards = [...catalog.values()].filter(b => [b.name,b.latin,b.food].some(v => v.toLowerCase().includes(filter)));
    $('#guide-catalog').innerHTML = cards.map(b => `
      <button type="button" data-guide="${escape(b.name)}">${illustration(b)}
        <span>${escape(b.name)}<em>${escape(b.latin)}</em></span>
      </button>`).join('') || '<p class="small muted">No matches in the local field guide.</p>';
  }
  $('#guide-search').oninput = listBirds;
  browse.onclick = event => {
    const button = event.target.closest('[data-guide]');
    if (button) showBird(button.dataset.guide);
  };
  async function loadIndex() {
    const revision = ++generation;
    if ($('#collection').hidden) return;
    try {
      const [{watched}] = await Promise.all([api('/api/guide'), ready()]);
      if (revision !== generation) return;
      listBirds();
      const labels = new Map([...state.species, ...(state.heard || [])].map(s => [key(s.name), common(s.name)]));
      const list = $('#guide-watched');
      list.hidden = !watched.length;
      list.innerHTML = '<strong>Watchlist</strong>' + watched.map(value => {
        const name = catalog.get(value)?.name || labels.get(value) || value;
        return `<button type="button" class="filter" data-guide="${escape(name)}">★ ${escape(name)}</button>`;
      }).join('');
    } catch (error) { toast(error.message); }
  }
  new MutationObserver(loadIndex).observe($('#collection'), {attributes:true, attributeFilter:['hidden']});
  new MutationObserver(loadIndex).observe($('#species-grid'), {childList:true});
  document.addEventListener('watchlist-changed', loadIndex);

  function starState(favorite) {
    $('#guide-star').setAttribute('aria-pressed', String(favorite));
    $('#guide-star').textContent = favorite ? '★ On watchlist' : '☆ Add to watchlist';
  }

  function render(name, profile, guide) {
    const bird = catalog.get(key(name));
    active = {name, bird, guide};
    $('#bird-name').textContent = bird?.name || common(name);
    $('#guide-latin').textContent = bird?.latin || name.match(/^(.+?)\s+\([^)]+\)$/)?.[1] || '';
    const day = stamp => date(stamp, {month:'short', day:'numeric', year:'numeric'});
    $('#bird-history').textContent = profile.visits
      ? `Seen ${profile.seen} · Heard ${profile.heard} · ${profile.visits} ${profile.visits === 1 ? 'visit' : 'visits'}`
      : 'No encounters recorded in this view yet.';
    $('#guide-camera').textContent = profile.visits ? `First ${day(profile.first)} · Latest ${day(profile.last)}` : '';
    $('#bird-visits').hidden = !profile.visits;
    const fact = $('#bird-fact');
    if (bird) {
      const source = bird.source.includes('wildlifetrusts.org') ? 'The Wildlife Trusts' : 'Cornell Lab · All About Birds';
      fact.innerHTML = `<div><h3>How to recognize it</h3><p>${escape(bird.marks)}</p>
        <p>${escape(bird.fact)}</p></div><div><h3>Food &amp; feeders</h3><p>${escape(bird.food)}</p>
        <a href="${escape(bird.source)}" target="_blank" rel="noreferrer">${source} ↗</a></div>`;
    } else {
      fact.innerHTML = '<div><h3>In your backyard</h3></div>';
    }
    const [camera,count] = Object.entries(profile.cameras).sort((a,b) => b[1]-a[1])[0] || [];
    if (camera) {
      const p = document.createElement('p');
      p.textContent = `${camera} recorded ${count} of ${profile.visits} visits.`;
      fact.firstElementChild.append(p);
    }
    fact.hidden = !bird && !camera;
    const peak = Math.max(...guide.monthly);
    const month = (i,format) => date(new Date(2000,i,1),{month:format});
    $('#guide-peak').textContent = peak ? 'Visits by month across all years' : 'Monthly visits will appear after the first encounter.';
    $('#guide-season').innerHTML = guide.monthly.map((count,i) => {
      const title = `${month(i,'long')} · ${count} ${count === 1 ? 'visit' : 'visits'}`;
      return `<div title="${escape(title)}"><small>${count || ''}</small>
        <meter min="0" max="${peak || 1}" value="${count}" aria-label="${escape(title)}"></meter>
        <span>${escape(month(i,'narrow'))}</span></div>`;
    }).join('');
    $('#guide-season').hidden = !peak;
    starState(guide.favorite);
    $('#guide-form').hidden = $('#guide-star').hidden = !('note' in guide);
    $('#guide-note').value = guide.note || '';
    $('#guide-message').textContent = '';
  }

  function portrait(visit) {
    const cover = $('#guide-portrait');
    if (visit) {
      cover.innerHTML = `<button aria-label="Open best photograph" data-visit="${escape(visit.id)}"><img src="${escape(visit.thumb_url)}" alt="${escape(common(active.name))}"></button>`;
      wireVisits(cover);
    } else {
      cover.innerHTML = active.bird ? illustration(active.bird) : '<img src="/static/branch.svg" alt="">';
    }
  }

  async function save(button, fields) {
    const current = active;
    button.disabled = true;
    try {
      await api('/api/guide', {method:'PUT', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({species:current.name,...fields})});
      if ('favorite' in fields) {
        document.dispatchEvent(new Event('watchlist-changed'));
        if (active === current) starState(fields.favorite);
      } else if (active === current) {
        $('#guide-message').textContent = fields.note === $('#guide-note').value ? 'Notes saved.' : 'New changes not saved yet.';
      }
    } catch (error) {
      if (active === current) $('#guide-message').textContent = error.message;
    } finally { button.disabled = false; }
  }
  $('#guide-star').onclick = event => save(event.currentTarget, {favorite:event.currentTarget.getAttribute('aria-pressed') !== 'true'});
  $('#guide-form').onsubmit = event => {
    event.preventDefault();
    save($('#guide-save'), {note:$('#guide-note').value});
  };
  $('#guide-note').oninput = () => { $('#guide-message').textContent = 'Unsaved changes'; };
  return {ready, render, portrait};
})();
