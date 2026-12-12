/* Crisp SVG Icon, Emblem, Medal & Illustration System for OMACON LAN Hub v2 */
window.LANIcons = (() => {
  const S = (body, vb = '0 0 24 24', sz = 18, cls = '') =>
    `<svg class="svg-ico ${cls}" width="${sz}" height="${sz}" viewBox="${vb}" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;

  const PATHS = {
    hub: `<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1v-9.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="12" cy="9.5" r="1.5" fill="currentColor"/>`,
    tv: `<rect x="2.5" y="4.5" width="19" height="12.5" rx="2" stroke="currentColor" stroke-width="1.8"/><path d="M8 20.5h8M12 17v3.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M6.5 9.5h4M6.5 13h7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity=".75"/>`,
    blob: `<circle cx="10.5" cy="13" r="6.5" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".18"/><circle cx="8.5" cy="11" r="1.5" fill="currentColor" opacity=".8"/><circle cx="18.5" cy="7.5" r="3" stroke="currentColor" stroke-width="1.7" fill="currentColor" fill-opacity=".22"/><circle cx="19" cy="17.5" r="1.4" fill="currentColor"/>`,
    td: `<path d="M6 20h12M7.5 20l1.2-9h6.6l1.2 9M7 11h10V6.5h-2.5V8.5h-1.8V6.5h-1.4V8.5H9.5V6.5H7V11Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M12 2.5v2.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`,
    farm: `<path d="M12 20V9M12 14c-3.5 0-6-2.2-6-5.5 3.2 0 5.5 1.8 6 5.5Zm0-2c3.5 0 6-2.2 6-5.5-3.2 0-5.5 1.8-6 5.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M5 20h14" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`,
    vampire: `<path d="M3 10c2.5-2.5 5-2 7 0l2-2 2 2c2-2 4.5-2.5 7 0-2 1.5-3.2 3.5-3.5 6-2-1.8-3.8-1.8-5.5 0-1.7-1.8-3.5-1.8-5.5 0-.3-2.5-1.5-4.5-3.5-6Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".16"/><circle cx="10.2" cy="11.5" r=".9" fill="currentColor"/><circle cx="13.8" cy="11.5" r=".9" fill="currentColor"/>`,
    pets: `<path d="M12 3.5c-4 0-7 5-7 10a7 7 0 0 0 14 0c0-5-3-10-7-10Z" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".14"/><path d="M8.5 12.5l2.2-2.2 1.8 2 2-2.5 1.2 1.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>`,
    studio: `<circle cx="12" cy="12" r="5.5" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".16"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M18.7 5.3l-1.8 1.8M7.1 16.9l-1.8 1.8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>`,
    shield: `<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6L12 3Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".14"/><path d="M9 12l2 2 4.2-4.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`,
    coin: `<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".18"/><path d="M12 7.5v9M14.5 9.6c-.5-.7-1.4-1.1-2.5-1.1-1.4 0-2.3.7-2.3 1.7 0 2.1 5 1.2 5 3.6 0 1.1-1 1.8-2.6 1.8-1.2 0-2.2-.4-2.8-1.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>`,
    law: `<path d="M12 4v16M6 20h12M4.5 8.5h15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M6.5 8.5L4 14h5l-2.5-5.5Zm11 0L15 14h5l-2.5-5.5Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" fill="currentColor" fill-opacity=".14"/>`,
    trophy: `<path d="M7 4h10v5a5 5 0 0 1-10 0V4Z" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".16"/><path d="M7 6H4.5v2a3 3 0 0 0 2.5 3M17 6h2.5v2a3 3 0 0 1-2.5 3M12 14v5M8.5 19h7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`,
    bolt: `<path d="M13 2.5L5 13.5h6l-1 8 9-11.5h-6l0-7.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".2"/>`,
    flame: `<path d="M12.5 2.5c.8 3.2 4.5 4.8 4.5 9.2a5.5 5.5 0 0 1-11 0c0-2.3 1.2-4.4 2.5-5.7-.2 1.8.8 2.8 1.8 3 .3-2.5 1-4.8 2.2-6.5Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".2"/>`,
    crown: `<path d="M3.5 17.5L5 7.5l4.5 4L12 5.5l2.5 6 4.5-4 1.5 10h-17Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".22"/>`,
    sword: `<path d="M19.5 4.5l-9.5 9.5M14.5 4.5h5v5M7.5 12.5l4 4M5 19l3.5-3.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`,
    moon: `<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".18"/>`,
    drop: `<path d="M12 3.5S6.5 10 6.5 14a5.5 5.5 0 0 0 11 0c0-4-5.5-10.5-5.5-10.5Z" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".22"/>`,
    play: `<path d="M7 5.5l12 6.5-12 6.5v-13Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".24"/>`,
  };

  function ico(name, size = 16, cls = '') {
    return S(PATHS[name] || PATHS.bolt, '0 0 24 24', size, cls);
  }

  function crest(size = 28) {
    return `<svg class="svg-ico omacon-crest-svg" width="${size}" height="${size}" viewBox="0 0 40 40" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <defs>
        <linearGradient id="oc-grad" x1="4" y1="4" x2="36" y2="36" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#ff2bd6"/>
          <stop offset="52%" stop-color="#25e8ff"/>
          <stop offset="100%" stop-color="#ffe36e"/>
        </linearGradient>
      </defs>
      <path d="M20 3L34 8.5V19.5C34 27.6 28.2 34 20 37C11.8 34 6 27.6 6 19.5V8.5L20 3Z" fill="rgba(16,6,34,0.88)" stroke="url(#oc-grad)" stroke-width="2.4" stroke-linejoin="round"/>
      <path d="M20 8L29.5 11.8V19.2C29.5 24.8 25.5 29.4 20 31.6C14.5 29.4 10.5 24.8 10.5 19.2V11.8L20 8Z" fill="url(#oc-grad)" fill-opacity="0.14"/>
      <path d="M13 17.5L16.5 13L20 16.2L23.5 13L27 17.5L25.5 23.5H14.5L13 17.5Z" stroke="#ffe36e" stroke-width="1.8" stroke-linejoin="round" fill="rgba(255,227,110,0.22)"/>
      <path d="M20 19.5V27.5M17 26.5L20 29L23 26.5" stroke="#25e8ff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
  }

  function medal(rank, size = 28) {
    const palettes = {
      1: { fill: '#ffe36e', rim: '#ff9d2e', text: '#241200', glow: 'rgba(255,215,70,0.65)' },
      2: { fill: '#e6f2ff', rim: '#7ea6cc', text: '#0b1826', glow: 'rgba(180,220,255,0.45)' },
      3: { fill: '#f2a672', rim: '#a85a2b', text: '#240f04', glow: 'rgba(242,166,114,0.45)' },
    };
    const p = palettes[rank];
    if (!p) return `<span class="rank-num">${rank}</span>`;
    return `<svg class="svg-ico rank-medal" width="${size}" height="${size}" viewBox="0 0 32 32" style="filter:drop-shadow(0 0 6px ${p.glow})" xmlns="http://www.w3.org/2000/svg" aria-label="Rank ${rank}">
      <polygon points="16,2 27,8.5 27,23.5 16,30 5,23.5 5,8.5" fill="${p.fill}" stroke="${p.rim}" stroke-width="2.2"/>
      ${rank === 1 ? `<path d="M10.5 12.5L13 9.5L16 11.8L19 9.5L21.5 12.5L20.5 15H11.5L10.5 12.5Z" fill="${p.text}"/>` : ''}
      <text x="16" y="${rank === 1 ? 24 : 21}" text-anchor="middle" fill="${p.text}" font-family="'Chakra Petch',sans-serif" font-weight="800" font-size="${rank === 1 ? 11 : 14}">${rank}</text>
    </svg>`;
  }

  function cropVisual(cropKey, pct, isMutant, watered) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    const palette = {
      radish: ['#ff5a8a', '#7dff9a'],
      corn: ['#ffe36e', '#6ee86b'],
      pumpkin: ['#ff8828', '#5cd669'],
      moonberry: ['#c07aff', '#48e6ff'],
      starlight_truffle: ['#ffe36e', '#ff47d6'],
      crystal_melon: ['#25e8ff', '#92ffcf'],
    }[cropKey] || ['#7dff9a', '#25e8ff'];
    const c1 = isMutant ? '#ffe36e' : palette[0];
    const c2 = isMutant ? '#ff9b26' : palette[1];
    const soil = watered ? '#182b3a' : '#2a1d14';
    const soilHi = watered ? '#2a4a63' : '#402c1e';

    let plant = '';
    if (p < 25) {
      plant = `<path d="M32 45V36M32 39c-4-1-6-4-6-6 3 0 5 2 6 6Zm0-1c4-1 6-4 6-6-3 0-5 2-6 6Z" stroke="${c2}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" fill="${c2}" fill-opacity=".28"/>`;
    } else if (p < 70) {
      plant = `
        <path d="M32 46V27" stroke="${c2}" stroke-width="3" stroke-linecap="round"/>
        <path d="M32 38c-8-1-12-6-12-10 6 0 10 3 12 10Zm0-4c8-1 12-6 12-10-6 0-10 3-12 10Z" fill="${c2}" fill-opacity=".72" stroke="${c2}" stroke-width="1.6"/>
        <circle cx="32" cy="24" r="4.5" fill="${c1}" opacity=".85"/>`;
    } else {
      plant = `
        <path d="M32 46V24" stroke="${c2}" stroke-width="3.2" stroke-linecap="round"/>
        <path d="M32 40c-10-1-15-7-15-12 7 0 12 4 15 12Zm0-4c10-1 15-7 15-12-7 0-12 4-15 12Z" fill="${c2}" fill-opacity=".75"/>
        <circle cx="32" cy="21" r="9.5" fill="${c1}" stroke="#fff" stroke-opacity=".45" stroke-width="1.5"/>
        <circle cx="24" cy="27" r="5" fill="${c1}" opacity=".9"/>
        <circle cx="40" cy="27" r="5" fill="${c1}" opacity=".9"/>
        <circle cx="29" cy="18" r="2.6" fill="#fff" opacity=".6"/>
        ${isMutant ? `<path d="M14 14l2 4 4 2-4 2-2 4-2-4-4-2 4-2 2-4Zm36-2l1.5 3 3 1.5-3 1.5-1.5 3-1.5-3-3-1.5 3-1.5 1.5-3Z" fill="#ffe36e"/>` : ''}`;
    }

    return `<svg class="crop-svg" viewBox="0 0 64 58" width="58" height="52" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <ellipse cx="32" cy="48" rx="24" ry="7" fill="${soil}" stroke="${soilHi}" stroke-width="1.5"/>
      <ellipse cx="32" cy="46.5" rx="16" ry="3.6" fill="${soilHi}" opacity=".55"/>
      ${plant}
    </svg>`;
  }

  /* Deterministic isometric voxel SVG builder (pure math, zero raster images) */
  function voxelBadge(kind, size = 56) {
    const shade = (hex, f) => {
      const n = parseInt(hex.slice(1), 16);
      const r = Math.max(0, Math.min(255, Math.round(((n >> 16) & 255) * f)));
      const g = Math.max(0, Math.min(255, Math.round(((n >> 8) & 255) * f)));
      const b = Math.max(0, Math.min(255, Math.round((n & 255) * f)));
      return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
    };
    const MODELS = {
      farm: [
        [0,0,0,'#4c3322'],[1,0,0,'#4c3322'],[2,0,0,'#4c3322'],
        [0,1,0,'#4c3322'],[1,1,0,'#392519'],[2,1,0,'#4c3322'],
        [0,2,0,'#4c3322'],[1,2,0,'#4c3322'],[2,2,0,'#4c3322'],
        [0,0,1,'#49d878'],[2,0,1,'#49d878'],[0,2,1,'#49d878'],
        [1,1,1,'#49d878'],[1,1,2,'#ffe36e'],[2,2,1,'#25e8ff'],
      ],
      vampire: [
        [0,0,0,'#271936'],[1,0,0,'#271936'],[2,0,0,'#271936'],
        [0,1,0,'#271936'],[1,1,0,'#1c1129'],[2,1,0,'#271936'],
        [0,2,0,'#271936'],[1,2,0,'#271936'],[2,2,0,'#271936'],
        [0,0,1,'#3a234f'],[2,0,1,'#3a234f'],[1,1,1,'#ff2e63'],
        [1,1,2,'#ff2e63'],[0,0,2,'#4e2e66'],[2,0,2,'#4e2e66'],[1,1,3,'#ff7aa2'],
      ],
      blob: [
        [0,1,0,'#25e8ff'],[1,1,0,'#25e8ff'],[0,2,0,'#25e8ff'],[1,2,0,'#25e8ff'],
        [0,1,1,'#6ff3ff'],[1,1,1,'#25e8ff'],
        [2,0,1,'#ff2bd6'],[2,0,2,'#ff77e6'],
        [2,2,0,'#ffe36e'],[0,0,1,'#5ef29a'],
      ],
      td: [
        [0,0,0,'#ff4d1a'],[1,0,0,'#ff8c1a'],[2,0,0,'#ff4d1a'],
        [0,1,0,'#2c2224'],[1,1,0,'#3b2e33'],[2,1,0,'#2c2224'],
        [0,2,0,'#2c2224'],[1,2,0,'#2c2224'],[2,2,0,'#ff4d1a'],
        [1,1,1,'#45566e'],[1,1,2,'#25e8ff'],[1,0,2,'#ffe36e'],
      ],
      pets: [
        [0,1,0,'#ff7a2e'],[1,1,0,'#ff7a2e'],[2,1,0,'#ff7a2e'],
        [0,1,1,'#ff9b42'],[1,1,1,'#ffe36e'],[2,1,1,'#ff9b42'],
        [0,1,2,'#ff5a2e'],[2,1,2,'#ff5a2e'],
        [0,2,1,'#181024'],[2,2,1,'#181024'],[1,2,0,'#ffbe76'],
      ],
      studio: [
        [0,0,0,'#1f1538'],[1,0,0,'#2a1c4a'],[2,0,0,'#1f1538'],
        [0,1,0,'#2a1c4a'],[1,1,0,'#ff2bd6'],[2,1,0,'#2a1c4a'],
        [0,2,0,'#1f1538'],[1,2,0,'#25e8ff'],[2,2,0,'#1f1538'],
        [1,1,2,'#ffe36e'],[1,1,3,'#25e8ff'],[0,1,2,'#c58cff'],[2,1,2,'#c58cff'],
      ],
    };
    const cubes = (MODELS[kind] || MODELS.studio).slice().sort((a, b) => (a[0] + a[1] + a[2] * 1.1) - (b[0] + b[1] + b[2] * 1.1));
    const dx = 9.2, dy = 5.2, dz = 9.4, ox = 32, oy = 31;
    const polys = cubes.map(([x, y, z, col]) => {
      const cx = ox + (x - y) * dx;
      const cy = oy + (x + y) * dy - z * dz;
      const top = `${cx},${cy - dy} ${cx + dx},${cy} ${cx},${cy + dy} ${cx - dx},${cy}`;
      const left = `${cx - dx},${cy} ${cx},${cy + dy} ${cx},${cy + dy + dz} ${cx - dx},${cy + dz}`;
      const right = `${cx + dx},${cy} ${cx},${cy + dy} ${cx},${cy + dy + dz} ${cx + dx},${cy + dz}`;
      return `<polygon points="${left}" fill="${shade(col, 0.72)}" stroke="rgba(0,0,0,.35)" stroke-width=".6"/>
        <polygon points="${right}" fill="${shade(col, 0.54)}" stroke="rgba(0,0,0,.35)" stroke-width=".6"/>
        <polygon points="${top}" fill="${col}" stroke="rgba(255,255,255,.28)" stroke-width=".6"/>`;
    }).join('');
    return `<svg class="svg-ico voxel-badge" width="${size}" height="${size}" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${polys}</svg>`;
  }

  return { ico, crest, medal, cropVisual, voxelBadge };
})();
