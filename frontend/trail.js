const byId = id => document.getElementById(id);
    const display = value => value == null || value === '' ? 'Not recorded' : String(value);
    const coordinate = (lat, lon) => lat == null || lon == null ? 'Not recorded' : `${lat}, ${lon}`;

    function addOverviewItem(label, value) {
      const wrapper = document.createElement('div');
      wrapper.className = 'overview-item';
      const term = document.createElement('dt');
      term.textContent = label;
      const description = document.createElement('dd');
      description.textContent = display(value);
      wrapper.append(term, description);
      byId('overview').appendChild(wrapper);
    }

    function addFeatureCard(feature, kind) {
      const card = document.createElement('article');
      card.className = 'feature-card';
      const heading = document.createElement('h3');
      heading.textContent = feature.feature_name || `${kind} ${feature.feature_id}`;
      card.appendChild(heading);

      const grid = document.createElement('dl');
      grid.className = 'feature-grid';
      const rows = kind === 'Trail segment' ? [
        ['Segment length', feature.segment_length],
        ['Difficulty', feature.difficulty],
        ['Accessibility', feature.accessibility],
        ['Surface', feature.surface_type],
        ['Status', feature.status],
        ['Coordinates', coordinate(feature.latitude, feature.longitude)]
      ] : [
        ['Coordinates', coordinate(feature.latitude, feature.longitude)],
        ['Status', feature.status],
        ['Accessibility', feature.accessibility],
        ['Surface', feature.surface_type],
        ['Difficulty', feature.difficulty]
      ];

      rows.forEach(([label, value]) => {
        const item = document.createElement('div');
        item.className = 'feature-item';
        const term = document.createElement('dt');
        term.textContent = label;
        const description = document.createElement('dd');
        description.textContent = display(value);
        item.append(term, description);
        grid.appendChild(item);
      });
      card.appendChild(grid);

      const source = document.createElement('p');
      source.className = 'source-id';
      source.textContent = `ODNR feature ${display(feature.odnr_objectid)} · Division ${display(feature.division_code)}`;
      card.appendChild(source);
      return card;
    }

    function showFeatures(containerId, features, kind) {
      const container = byId(containerId);
      if (!features.length) {
        const empty = document.createElement('p');
        empty.className = 'detail-message';
        empty.textContent = `No ${kind.toLowerCase()} information is recorded for this trail.`;
        container.appendChild(empty);
        return;
      }
      features.forEach(feature => container.appendChild(addFeatureCard(feature, kind)));
    }

    async function loadDetails() {
      const trailId = Number(location.pathname.split('/').filter(Boolean).pop());
      if (!Number.isInteger(trailId) || trailId < 1) throw new Error('This trail link is not valid.');
      const response = await fetch(`/api/trails/${trailId}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'The trail could not be found.');

      document.title = `${display(data.trail_name)} | TouchGrass Ohio`;
      byId('trailName').textContent = display(data.trail_name);
      byId('trailName').append(' ', TouchGrass.favoriteButton(trailId));
      if (data.image_url) byId('trailName').after(TouchGrass.element('img', null, {src: data.image_url, alt: '', class: 'social-image'}));
      TouchGrass.sessionInfo().then(({user}) => {
        if (user?.verified) return TouchGrass.json(TouchGrass.base + '/trail-views/' + trailId, 'PUT');
      }).catch(() => {});
      byId('parkName').textContent = display(data.park_name);
      byId('trailLength').textContent = data.length_miles == null ? 'Length not recorded' : `${Number(data.length_miles).toFixed(2)} miles`;
      data.activities.forEach(activity => {
        const badge = document.createElement('span');
        badge.className = 'activity-badge';
        badge.textContent = activity;
        byId('activities').appendChild(badge);
      });
      if (!data.activities.length) byId('activities').textContent = 'Activities not recorded';

      addOverviewItem('Park', data.park_name);
      addOverviewItem('Park code', data.park_code);
      addOverviewItem('Trail length', data.length_miles == null ? null : `${data.length_miles} miles`);
      addOverviewItem('Park address', data.park_address);
      addOverviewItem('Park coordinates', coordinate(data.park_latitude, data.park_longitude));
      addOverviewItem('Trail ID', data.trail_id);

      showFeatures('segments', data.segments || [], 'Trail segment');
      showFeatures('trailheads', data.trailheads || [], 'Trailhead');
      byId('loading').hidden = true;
      byId('detailPage').hidden = false;
    }

    loadDetails().catch(error => {
      console.error('Trail detail loading error:', error);
      byId('loading').hidden = true;
      byId('errorText').textContent = error.message || 'Check that the Flask server and database are running, then try again.';
      byId('errorState').hidden = false;
    });
