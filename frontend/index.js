const $ = id => document.getElementById(id);
    const searchInput = $('searchInput');
    const activityFilter = $('activityFilter');
    const parkFilter = $('parkFilter');
    const difficultyFilter = $('difficultyFilter');
    const lengthFilter = $('lengthFilter');
    const sortFilter = $('sortFilter');
    const trailGrid = $('trailGrid');
    let allTrails = [];

    const text = value => value == null ? '' : String(value);
    const activityList = trail => text(trail.activities).split(',').map(s => s.trim()).filter(Boolean);
    const difficultyList = trail => text(trail.difficulty).split(',').map(s => s.trim()).filter(Boolean);
    const lengthOf = trail => trail.length_miles == null || trail.length_miles === '' ? null : Number(trail.length_miles);

    function populateSelect(select, values) {
      const previous = select.value;
      select.replaceChildren(select.options[0]);
      [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b)).forEach(value => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        select.appendChild(option);
      });
      if ([...select.options].some(o => o.value === previous)) select.value = previous;
    }

    function matchesLength(trail, filter) {
      if (!filter) return true;
      const n = lengthOf(trail);
      if (n === null || !Number.isFinite(n)) return false;
      if (filter === '0-2') return n < 2;
      if (filter === '2-5') return n >= 2 && n <= 5;
      if (filter === '5-10') return n > 5 && n <= 10;
      if (filter === '10+') return n > 10;
      return true;
    }

    function createCard(trail) {
      const card = document.createElement('article');
      card.className = 'trail-card';
      const top = document.createElement('div');
      top.className = 'card-top';
      const park = document.createElement('span');
      park.className = 'park-label';
      park.textContent = text(trail.park_name) || 'Park not specified';
      const distance = document.createElement('span');
      distance.className = 'distance-label';
      const n = lengthOf(trail);
      distance.textContent = n !== null && Number.isFinite(n) ? `${n.toFixed(2)} mi` : 'Length unknown';
      top.append(park, distance, TouchGrass.favoriteButton(trail.trail_id));
      const title = document.createElement('h3');
      const titleLink = document.createElement('a');
      titleLink.className = 'trail-title-link';
      titleLink.href = `/trail/${encodeURIComponent(trail.trail_id)}`;
      titleLink.textContent = text(trail.trail_name) || 'Unnamed trail';
      title.appendChild(titleLink);
      const badges = document.createElement('div');
      badges.className = 'activity-badges';
      activityList(trail).forEach(activity => {
        const badge = document.createElement('span');
        badge.className = 'activity-badge';
        badge.textContent = activity;
        badges.appendChild(badge);
      });
      const details = document.createElement('div');
      details.className = 'card-details';
      const items = [
        ['Difficulty', text(trail.difficulty) || 'Not rated'],
        ['Accessibility', text(trail.accessibility) || 'Not available'],
        ['Status', text(trail.status) || 'Not available']
      ];
      items.forEach(([label, value]) => {
        const row = document.createElement('div');
        row.className = 'detail-row';
        const key = document.createElement('span');
        key.textContent = label;
        const val = document.createElement('span');
        val.textContent = value;
        row.append(key, val);
        details.appendChild(row);
      });
      const viewLink = document.createElement('a');
      viewLink.className = 'view-details-link';
      viewLink.href = `/trail/${encodeURIComponent(trail.trail_id)}`;
      viewLink.textContent = 'View full trail details →';
      if (trail.image_url) card.append(TouchGrass.element('img', null, {src: trail.image_url, loading: 'lazy', alt: '', class: 'social-image'}));
      card.append(top, title, badges, details, viewLink);
      return card;
    }

    function renderTrails() {
      const query = searchInput.value.trim().toLocaleLowerCase();
      const activity = activityFilter.value;
      const park = parkFilter.value;
      const difficulty = difficultyFilter.value;
      const length = lengthFilter.value;
      const filtered = allTrails.filter(trail => {
        const nameAndPark = `${text(trail.trail_name)} ${text(trail.park_name)}`.toLocaleLowerCase();
        return (!query || nameAndPark.includes(query)) &&
          (!activity || activityList(trail).includes(activity)) &&
          (!park || text(trail.park_name) === park) &&
          (!difficulty || difficultyList(trail).includes(difficulty)) &&
          matchesLength(trail, length);
      });
      const sort = sortFilter.value;
      filtered.sort((a, b) => {
        if (sort.startsWith('length')) {
          const x = lengthOf(a), y = lengthOf(b);
          if (x === null || !Number.isFinite(x)) return y === null || !Number.isFinite(y) ? 0 : 1;
          if (y === null || !Number.isFinite(y)) return -1;
          return sort === 'length-asc' ? x - y : y - x;
        }
        const comparison = text(a.trail_name).localeCompare(text(b.trail_name));
        return sort === 'name-desc' ? -comparison : comparison;
      });
      $('resultCount').textContent = `${filtered.length.toLocaleString()} of ${allTrails.length.toLocaleString()} trails`;
      trailGrid.replaceChildren(...filtered.map(createCard));
      $('noResults').hidden = filtered.length !== 0;
    }

    function resetFilters() {
      searchInput.value = '';
      activityFilter.value = '';
      parkFilter.value = '';
      difficultyFilter.value = '';
      lengthFilter.value = '';
      // Intentionally leave sortFilter unchanged.
      renderTrails();
    }

    [searchInput, activityFilter, parkFilter, difficultyFilter, lengthFilter, sortFilter]
      .forEach(element => element.addEventListener(element === searchInput ? 'input' : 'change', renderTrails));
    $('resetFilters').addEventListener('click', resetFilters);
    $('clearEmpty').addEventListener('click', resetFilters);

    async function loadTrails() {
      try {
        const response = await fetch('/api/trails');
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (!Array.isArray(data.trails)) throw new Error('Invalid API response');
        allTrails = data.trails;
        const featured = allTrails.filter(trail => trail.featured).slice(0, 6);
        if (featured.length) {
          $('featuredGrid').append(...featured.map(createCard));
          $('featured').hidden = false;
        }
        populateSelect(parkFilter, allTrails.map(t => text(t.park_name)));
        populateSelect(difficultyFilter, allTrails.flatMap(difficultyList));
        renderTrails();
      } catch (error) {
        console.error('Trail loading error:', error);
        trailGrid.replaceChildren();
        $('resultCount').textContent = 'Trails unavailable';
        $('errorMessage').hidden = false;
      }
    }
    loadTrails();
