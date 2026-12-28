/* Low-Poly Faceted Geometric Art, SVG Icon, Medal & Illustration Engine for OMACON LAN Hub v2 */
window.LANIcons = (() => {
  const S = (body, vb = '0 0 24 24', sz = 18, cls = '') =>
    `<svg class="svg-ico ${cls}" width="${sz}" height="${sz}" viewBox="${vb}" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;

  const PATHS = {
    hub: `<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1v-9.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><circle cx="12" cy="9.5" r="1.5" fill="currentColor"/>`,
    tv: `<rect x="2.5" y="4.5" width="19" height="12.5" rx="2" stroke="currentColor" stroke-width="1.8"/><path d="M8 20.5h8M12 17v3.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M6.5 9.5h4M6.5 13h7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity=".75"/>`,
    blob: `<polygon points="10.5,5.5 16.5,9 16.5,16 10.5,19.5 4.5,16 4.5,9" stroke="currentColor" stroke-width="1.7" fill="currentColor" fill-opacity=".18"/><polygon points="18.5,4.5 21.5,6.3 21.5,9.7 18.5,11.5 15.5,9.7 15.5,6.3" stroke="currentColor" stroke-width="1.5" fill="currentColor" fill-opacity=".24"/>`,
    td: `<path d="M6 20h12M7.5 20l1.2-9h6.6l1.2 9M7 11h10V6.5h-2.5V8.5h-1.8V6.5h-1.4V8.5H9.5V6.5H7V11Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M12 2.5v2.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`,
    farm: `<path d="M12 20V9M12 14L6 10.5L9 7L12 14Zm0-2L18 8.5L15 5L12 12Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".16"/><path d="M5 20h14" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`,
    vampire: `<polygon points="3,10 8,7.5 12,10.5 16,7.5 21,10 17.5,16.5 12,13.5 6.5,16.5" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".18"/>`,
    pets: `<polygon points="12,3 18.5,9 16.5,19.5 7.5,19.5 5.5,9" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".15"/><path d="M8.5 12.5l2.2-2.2 1.8 2 2-2.5 1.2 1.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>`,
    siege: `<path d="M4.5 19.5L15 9M15 9l4.5-4.5M12.5 6.5l5 5M19.5 19.5L9 9M9 9L4.5 4.5M11.5 6.5l-5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><polygon points="12,13.5 15.5,17 12,20.5 8.5,17" fill="currentColor" fill-opacity=".22" stroke="currentColor" stroke-width="1.4"/>`,
    studio: `<polygon points="12,2.5 20,7.5 20,16.5 12,21.5 4,16.5 4,7.5" stroke="currentColor" stroke-width="1.7" fill="currentColor" fill-opacity=".15"/><polygon points="12,2.5 16,12 12,21.5 8,12" stroke="currentColor" stroke-width="1.3" opacity=".7"/>`,
    shield: `<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6L12 3Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".14"/><path d="M9 12l2 2 4.2-4.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`,
    coin: `<polygon points="12,3 20,7.5 20,16.5 12,21 4,16.5 4,7.5" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".18"/><path d="M12 7.5v9M14.5 9.6c-.5-.7-1.4-1.1-2.5-1.1-1.4 0-2.3.7-2.3 1.7 0 2.1 5 1.2 5 3.6 0 1.1-1 1.8-2.6 1.8-1.2 0-2.2-.4-2.8-1.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>`,
    law: `<path d="M12 4v16M6 20h12M4.5 8.5h15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><polygon points="6.5,8.5 4,14 9,14" stroke="currentColor" stroke-width="1.5" fill="currentColor" fill-opacity=".16"/><polygon points="17.5,8.5 15,14 20,14" stroke="currentColor" stroke-width="1.5" fill="currentColor" fill-opacity=".16"/>`,
    trophy: `<polygon points="6.5,4 17.5,4 16,12 12,15 8,12" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".18"/><path d="M7 6H4.5v2.5L7.5 10M17 6h2.5v2.5L16.5 10M12 15v4.5M8.5 19.5h7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>`,
    bolt: `<polygon points="13,2.5 5,13.5 11,13.5 10,21.5 19,10 13,10" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".2"/>`,
    crown: `<polygon points="3.5,17.5 5,7.5 9.5,11.5 12,5.5 14.5,11.5 19,7.5 20.5,17.5" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" fill="currentColor" fill-opacity=".22"/>`,
    play: `<polygon points="7,5.5 19,12 7,18.5" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".24"/>`,
    vote: `<rect x="4" y="4" width="16" height="16" rx="2.5" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".1"/><path d="M8.5 12.2l2.3 2.3 4.8-5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>`,
    note: `<path d="M5 4h14v11l-5 5H5V4Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" fill-opacity=".14"/><path d="M14 20v-5h5" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>`,
    check: `<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" fill="currentColor" fill-opacity=".16"/><path d="M8.2 12.3l2.5 2.5 5.1-5.2" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>`,
  };

  function ico(name, size = 16, cls = '') {
    return S(PATHS[name] || PATHS.bolt, '0 0 24 24', size, cls);
  }

  /* Faceted low-poly OMACON LAN shield crest */
  function crest(size = 32) {
    return `<svg class="svg-ico omacon-crest-svg" width="${size}" height="${size}" viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <polygon points="32,4 56,14 32,26" fill="#25e8ff" fill-opacity=".9"/>
      <polygon points="32,4 8,14 32,26" fill="#7c3aed" fill-opacity=".95"/>
      <polygon points="56,14 54,38 32,26" fill="#0ea5c6"/>
      <polygon points="8,14 10,38 32,26" fill="#ff2bd6" fill-opacity=".85"/>
      <polygon points="54,38 32,60 32,26" fill="#0b3a59"/>
      <polygon points="10,38 32,60 32,26" fill="#3a1268"/>
      <polygon points="32,14 45,20 43,36 32,48 21,36 19,20" fill="#0b0820" fill-opacity=".88" stroke="#ffe36e" stroke-width="1.6"/>
      <polygon points="32,19 39,29 32,33 25,29" fill="#ffe36e"/>
      <polygon points="32,33 39,29 32,43" fill="#ff9f2e"/>
      <polygon points="32,33 25,29 32,43" fill="#25e8ff"/>
      <polygon points="32,4 56,14 54,38 32,60 10,38 8,14" fill="none" stroke="rgba(255,255,255,.55)" stroke-width="1.5" stroke-linejoin="round"/>
    </svg>`;
  }

  /* Faceted low-poly metallic rank medals (1st / 2nd / 3rd) */
  function medal(rank, size = 28) {
    const p = {
      1: { hi: '#fff2a6', mid: '#f5b82e', lo: '#b86812', txt: '#241100', glow: 'rgba(255,214,64,.55)' },
      2: { hi: '#f2f8ff', mid: '#a8c3de', lo: '#567294', txt: '#091524', glow: 'rgba(170,210,255,.45)' },
      3: { hi: '#ffd4b0', mid: '#e08d55', lo: '#8c441e', txt: '#260e02', glow: 'rgba(235,148,90,.45)' },
    }[rank];
    if (!p) return `<span class="rank-num">${rank}</span>`;
    return `<svg class="svg-ico rank-medal" width="${size}" height="${size}" viewBox="0 0 36 36" style="filter:drop-shadow(0 0 6px ${p.glow})" xmlns="http://www.w3.org/2000/svg" aria-label="Rank ${rank}">
      <polygon points="18,2 32,10 18,18" fill="${p.hi}"/>
      <polygon points="18,2 4,10 18,18" fill="${p.mid}"/>
      <polygon points="32,10 32,26 18,18" fill="${p.mid}"/>
      <polygon points="4,10 4,26 18,18" fill="${p.lo}"/>
      <polygon points="32,26 18,34 18,18" fill="${p.lo}"/>
      <polygon points="4,26 18,34 18,18" fill="${p.hi}" fill-opacity=".65"/>
      <polygon points="18,2 32,10 32,26 18,34 4,26 4,10" fill="none" stroke="rgba(255,255,255,.55)" stroke-width="1.2"/>
      <text x="18" y="22.5" text-anchor="middle" fill="${p.txt}" font-family="'Chakra Petch',sans-serif" font-weight="800" font-size="14">${rank}</text>
    </svg>`;
  }

  /* Crisp Low-Poly 16:9 Geometric Scene Banners (pure SVG triangles, zero raster/AI) */
  function lowPolyScene(kind) {
    const SCENES = {
      farm: `
        <rect width="320" height="128" fill="#0d1128"/>
        <polygon points="0,0 160,0 90,72 0,62" fill="#17163b"/>
        <polygon points="160,0 320,0 245,68 90,72" fill="#1e1545"/>
        <polygon points="320,0 320,76 245,68" fill="#141c3d"/>
        <polygon points="246,16 266,28 258,48 238,44 234,26" fill="#ffe88a"/>
        <polygon points="246,16 258,48 266,28" fill="#ffc94d"/>
        <polygon points="0,84 74,44 134,88" fill="#1b264f"/>
        <polygon points="74,44 134,88 188,52 126,38" fill="#233261"/>
        <polygon points="134,88 188,52 252,92" fill="#162347"/>
        <polygon points="210,88 278,42 320,86" fill="#1c2f57"/>
        <polygon points="0,84 115,78 160,128 0,128" fill="#123a32"/>
        <polygon points="115,78 235,84 160,128" fill="#185442"/>
        <polygon points="235,84 320,76 320,128 160,128" fill="#0f2e2c"/>
        <polygon points="76,102 92,70 104,104" fill="#34d399"/>
        <polygon points="92,70 112,96 104,104" fill="#10b981"/>
        <polygon points="154,96 174,54 192,98" fill="#5ef29a"/>
        <polygon points="174,54 202,90 192,98" fill="#22c55e"/>
        <polygon points="174,54 182,42 190,54 182,62" fill="#ffe36e"/>
        <polygon points="240,104 256,68 270,106" fill="#25e8ff"/>
        <polygon points="256,68 278,96 270,106" fill="#0ea5c6"/>`,
      vampire: `
        <rect width="320" height="128" fill="#120616"/>
        <polygon points="0,0 165,0 110,74 0,60" fill="#1e0821"/>
        <polygon points="165,0 320,0 320,72 110,74" fill="#2a0a24"/>
        <polygon points="205,14 238,24 246,56 220,76 186,64 182,32" fill="#ff2e63"/>
        <polygon points="205,14 238,24 214,46" fill="#ff7aa2"/>
        <polygon points="238,24 246,56 214,46" fill="#e11d48"/>
        <polygon points="182,32 214,46 186,64" fill="#be123c"/>
        <polygon points="220,76 246,56 214,46" fill="#9f1239"/>
        <polygon points="28,128 54,48 80,128" fill="#1d112b"/>
        <polygon points="54,48 80,128 96,128 74,64" fill="#2e1842"/>
        <polygon points="116,128 148,26 176,128" fill="#261338"/>
        <polygon points="148,26 176,128 194,128 168,54" fill="#3b1b54"/>
        <polygon points="148,54 156,74 148,92 140,74" fill="#ff2e63"/>
        <polygon points="236,128 264,44 294,128" fill="#190e26"/>
        <polygon points="264,44 294,128 314,128 282,68" fill="#2b1640"/>
        <polygon points="0,104 120,96 220,108 320,98 320,128 0,128" fill="#0d0514"/>`,
      blob: `
        <rect width="320" height="128" fill="#070b1a"/>
        <polygon points="0,0 180,0 120,128 0,128" fill="#0c132b"/>
        <polygon points="180,0 320,0 320,128 120,128" fill="#131033"/>
        <g stroke="rgba(37,232,255,.16)" stroke-width="1">
          <line x1="0" y1="32" x2="320" y2="32"/><line x1="0" y1="64" x2="320" y2="64"/><line x1="0" y1="96" x2="320" y2="96"/>
          <line x1="64" y1="0" x2="64" y2="128"/><line x1="128" y1="0" x2="128" y2="128"/><line x1="192" y1="0" x2="192" y2="128"/><line x1="256" y1="0" x2="256" y2="128"/>
        </g>
        <polygon points="118,22 156,36 164,74 132,102 90,88 84,48" fill="#0ea5c6"/>
        <polygon points="118,22 156,36 124,60" fill="#7cf7ff"/>
        <polygon points="118,22 84,48 124,60" fill="#25e8ff"/>
        <polygon points="156,36 164,74 124,60" fill="#0891b2"/>
        <polygon points="84,48 90,88 124,60" fill="#06b6d4"/>
        <polygon points="164,74 132,102 124,60" fill="#155e75"/>
        <polygon points="218,30 248,46 244,82 212,92 188,70 194,42" fill="#d91cb5"/>
        <polygon points="218,30 248,46 218,60" fill="#ff8ef0"/>
        <polygon points="218,30 194,42 218,60" fill="#ff2bd6"/>
        <polygon points="248,46 244,82 218,60" fill="#a21caf"/>
        <polygon points="268,78 286,86 280,104 260,96" fill="#ffe36e"/>
        <polygon points="48,74 62,80 56,94 42,88" fill="#5ef29a"/>`,
      td: `
        <rect width="320" height="128" fill="#140806"/>
        <polygon points="0,0 140,0 85,78 0,68" fill="#210b08"/>
        <polygon points="140,0 320,0 320,76 85,78" fill="#2b0f0a"/>
        <polygon points="0,86 68,36 138,94" fill="#2d1714"/>
        <polygon points="68,36 138,94 176,58 112,32" fill="#42211b"/>
        <polygon points="168,94 242,24 316,96" fill="#331915"/>
        <polygon points="242,24 316,96 320,72 266,22" fill="#4f261e"/>
        <polygon points="0,96 96,86 176,104 320,88 320,128 0,128" fill="#1c0d0c"/>
        <polygon points="122,128 176,82 232,128" fill="#ff5a1a"/>
        <polygon points="150,128 176,94 206,128" fill="#ffe14d"/>
        <polygon points="94,96 112,60 130,96" fill="#334155"/>
        <polygon points="112,60 130,96 142,90 124,62" fill="#475569"/>
        <polygon points="112,48 124,62 112,72 100,62" fill="#25e8ff"/>
        <line x1="120" y1="58" x2="246" y2="34" stroke="#25e8ff" stroke-width="3"/>
        <line x1="120" y1="58" x2="246" y2="34" stroke="#ffffff" stroke-width="1.2"/>
        <polygon points="236,24 256,34 244,48 228,38" fill="#ff8c1a"/>`,
      pets: `
        <rect width="320" height="128" fill="#0d0924"/>
        <polygon points="0,0 160,0 160,128 0,128" fill="#180d36"/>
        <polygon points="160,0 320,0 320,128 160,128" fill="#0d1738"/>
        <polygon points="28,112 160,84 292,112 160,126" fill="#1e1b4b" stroke="rgba(37,232,255,.35)" stroke-width="1"/>
        <polygon points="96,34 114,56 78,56" fill="#ff7a1a"/>
        <polygon points="78,56 114,56 122,94 70,94" fill="#ff9f2e"/>
        <polygon points="114,56 122,94 96,78" fill="#e65300"/>
        <polygon points="78,56 96,78 70,94" fill="#ffb84d"/>
        <polygon points="76,56 64,34 88,46" fill="#ff5a1a"/>
        <polygon points="116,56 128,34 104,46" fill="#ff5a1a"/>
        <polygon points="84,68 92,70 86,74" fill="#0b0818"/><polygon points="108,68 100,70 106,74" fill="#0b0818"/>
        <polygon points="224,28 248,54 236,96 212,96 200,54" fill="#25e8ff"/>
        <polygon points="224,28 248,54 224,68" fill="#a5f8ff"/>
        <polygon points="224,28 200,54 224,68" fill="#38bdf8"/>
        <polygon points="248,54 236,96 224,68" fill="#0284c7"/>
        <polygon points="200,54 212,96 224,68" fill="#0369a1"/>
        <polygon points="150,52 170,62 152,72 166,84 146,72 162,62" fill="#ffe36e"/>`,
      siege: `
        <rect width="320" height="128" fill="#120514"/>
        <polygon points="0,0 160,0 105,64 0,56" fill="#26091c"/>
        <polygon points="160,0 320,0 320,56 215,64" fill="#3a0d22"/>
        <polygon points="160,12 204,46 160,64 116,46" fill="#ff5a2b" fill-opacity=".55"/>
        <polygon points="0,68 48,22 96,68" fill="#1d0d24"/>
        <polygon points="224,68 272,20 320,68" fill="#1d0d24"/>
        <polygon points="0,68 122,60 66,128 0,128" fill="#6e1612"/>
        <polygon points="320,68 198,60 254,128 320,128" fill="#6e1612"/>
        <polygon points="122,60 198,60 264,128 56,128" fill="#2a2038"/>
        <polygon points="104,78 216,78 238,100 82,100" fill="#362848"/>
        <polygon points="94,40 156,40 156,88 94,88" fill="#22f09a" fill-opacity=".35" stroke="#5ef29a" stroke-width="2"/>
        <polygon points="164,40 226,40 226,88 164,88" fill="#ff2e5b" fill-opacity=".35" stroke="#ff5a7a" stroke-width="2"/>
        <text x="125" y="71" text-anchor="middle" fill="#ffffff" font-family="'Chakra Petch',sans-serif" font-weight="800" font-size="22">×2</text>
        <text x="195" y="71" text-anchor="middle" fill="#ffffff" font-family="'Chakra Petch',sans-serif" font-weight="800" font-size="20">-15</text>
        <polygon points="124,96 136,112 124,122 112,112" fill="#25e8ff"/>
        <polygon points="124,96 136,112 124,110" fill="#a5f8ff"/>
        <polygon points="102,106 112,118 92,118" fill="#38bdf8"/>
        <polygon points="146,106 156,118 136,118" fill="#38bdf8"/>
        <line x1="124" y1="96" x2="124" y2="52" stroke="#ffe36e" stroke-width="2.5"/>`,
      studio: `
        <rect width="320" height="128" fill="#0e0621"/>
        <polygon points="0,0 160,0 160,128 0,128" fill="#170933"/>
        <polygon points="160,0 320,0 320,128 160,128" fill="#101236"/>
        <polygon points="0,98 84,82 236,82 320,98 320,128 0,128" fill="#1b123d" stroke="rgba(255,43,214,.35)" stroke-width="1"/>
        <polygon points="94,96 226,96 244,122 76,122" fill="#0c0820" stroke="#25e8ff" stroke-width="1"/>
        <ellipse cx="160" cy="52" rx="68" ry="20" fill="none" stroke="rgba(37,232,255,.4)" stroke-width="1.2"/>
        <ellipse cx="160" cy="52" rx="48" ry="13" fill="none" stroke="rgba(255,227,110,.5)" stroke-width="1.2" transform="rotate(-14 160 52)"/>
        <polygon points="160,14 192,38 184,74 160,90 136,74 128,38" fill="#ff2bd6"/>
        <polygon points="160,14 192,38 160,52" fill="#ffe36e"/>
        <polygon points="160,14 128,38 160,52" fill="#25e8ff"/>
        <polygon points="192,38 184,74 160,52" fill="#ff7a59"/>
        <polygon points="128,38 136,74 160,52" fill="#8b5cf6"/>
        <polygon points="184,74 160,90 160,52" fill="#be185d"/>
        <polygon points="136,74 160,90 160,52" fill="#4c1d95"/>`,
    };
    return `<svg class="lp-scene" viewBox="0 0 320 128" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${SCENES[kind] || SCENES.studio}</svg>`;
  }

  /* Crisp Low-Poly geometric glyphs for LAN main-event Vote games */
  function gameGlyph(name, size = 34) {
    const n = String(name || '').toLowerCase();
    let body = '';
    if (n.includes('cs') || n.includes('counter') || n.includes('valorant') || n.includes('cod')) {
      body = `<polygon points="18,3 31,18 18,33 5,18" fill="#ff8c1a" fill-opacity=".22" stroke="#ffb020" stroke-width="1.8"/>
              <polygon points="18,9 25,18 18,27 11,18" fill="#ffe36e" fill-opacity=".4"/>
              <line x1="18" y1="3" x2="18" y2="12" stroke="#fff" stroke-width="1.8"/><line x1="18" y1="24" x2="18" y2="33" stroke="#fff" stroke-width="1.8"/>
              <line x1="5" y1="18" x2="12" y2="18" stroke="#fff" stroke-width="1.8"/><line x1="24" y1="18" x2="31" y2="18" stroke="#fff" stroke-width="1.8"/>`;
    } else if (n.includes('warcraft') || n.includes('dota') || n.includes('league') || n.includes('age')) {
      body = `<polygon points="18,3 30,9 28,23 18,33 8,23 6,9" fill="#8b5cf6" fill-opacity=".26" stroke="#c58cff" stroke-width="1.8"/>
              <polygon points="18,7 24,18 18,28 12,18" fill="#ffe36e"/>
              <polygon points="18,7 24,18 18,18" fill="#fff3b0"/>`;
    } else if (n.includes('halo') || n.includes('destiny') || n.includes('quake') || n.includes('doom')) {
      body = `<polygon points="9,10 18,4 27,10 30,22 23,31 13,31 6,22" fill="#22c55e" fill-opacity=".25" stroke="#5ef29a" stroke-width="1.8"/>
              <polygon points="10,14 26,14 24,22 18,24 12,22" fill="#ffb020"/>
              <polygon points="10,14 26,14 18,18" fill="#ffe985"/>`;
    } else if (n.includes('rocket') || n.includes('kart') || n.includes('mario') || n.includes('forza')) {
      body = `<polygon points="18,4 31,12 27,28 9,28 5,12" fill="#25e8ff" fill-opacity=".22" stroke="#25e8ff" stroke-width="1.8"/>
              <polygon points="18,9 26,18 18,26 10,18" fill="#ff2bd6" fill-opacity=".7"/>
              <polygon points="18,9 26,18 18,18" fill="#ffe36e"/>`;
    } else if (n.includes('zomboid') || n.includes('left 4') || n.includes('minecraft') || n.includes('valheim')) {
      body = `<polygon points="18,4 30,11 30,25 18,32 6,25 6,11" fill="#ef4444" fill-opacity=".24" stroke="#ff5a7a" stroke-width="1.8"/>
              <polygon points="18,10 24,21 12,21" fill="#5ef29a"/>
              <polygon points="18,10 24,21 18,18" fill="#c8ffb8"/>`;
    } else {
      body = `<polygon points="18,4 31,11 31,25 18,32 5,25 5,11" fill="#25e8ff" fill-opacity=".18" stroke="#25e8ff" stroke-width="1.8"/>
              <polygon points="13,15 23,15 18,24" fill="#ffe36e"/>`;
    }
    return `<svg class="svg-ico game-glyph" width="${size}" height="${size}" viewBox="0 0 36 36" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">${body}</svg>`;
  }

  /* Faceted Low-Poly Crop Growth Visuals for Night Farm */
  function cropVisual(cropKey, pct, isMutant, watered) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    const pal = {
      radish: ['#ff5a8a', '#ff99b8', '#4ade80'],
      corn: ['#ffe36e', '#fff4b0', '#4ade80'],
      pumpkin: ['#ff7a1a', '#ffb84d', '#34d399'],
      moonberry: ['#a855f7', '#e9d5ff', '#25e8ff'],
      starlight_truffle: ['#ffe36e', '#ff47d6', '#38bdf8'],
      crystal_melon: ['#25e8ff', '#b6fbff', '#5ef29a'],
    }[cropKey] || ['#5ef29a', '#c8ffb8', '#25e8ff'];
    const c1 = isMutant ? '#f59e0b' : pal[0];
    const cHi = isMutant ? '#fef08a' : pal[1];
    const leaf = pal[2];
    const soilA = watered ? '#18344a' : '#362317';
    const soilB = watered ? '#0f2334' : '#24160e';

    let plant = '';
    if (p < 25) {
      plant = `<polygon points="32,45 24,35 32,38" fill="${leaf}"/>
               <polygon points="32,45 40,35 32,38" fill="#16a34a"/>`;
    } else if (p < 70) {
      plant = `<polygon points="32,46 18,34 32,37" fill="${leaf}"/>
               <polygon points="32,46 46,34 32,37" fill="#15803d"/>
               <polygon points="32,20 39,30 32,37 25,30" fill="${c1}"/>
               <polygon points="32,20 39,30 32,29" fill="${cHi}"/>`;
    } else {
      plant = `<polygon points="32,46 14,34 32,38" fill="${leaf}"/>
               <polygon points="32,46 50,34 32,38" fill="#15803d"/>
               <polygon points="32,10 45,23 39,38 25,38 19,23" fill="${c1}"/>
               <polygon points="32,10 45,23 32,26" fill="${cHi}"/>
               <polygon points="32,10 19,23 32,26" fill="${c1}"/>
               <polygon points="45,23 39,38 32,26" fill="rgba(0,0,0,.22)"/>
               ${isMutant ? `<polygon points="12,12 16,16 12,20 8,16" fill="#fef08a"/><polygon points="52,12 56,16 52,20 48,16" fill="#fef08a"/>` : ''}`;
    }

    return `<svg class="crop-svg" viewBox="0 0 64 58" width="58" height="52" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <polygon points="8,47 32,41 56,47 32,54" fill="${soilA}"/>
      <polygon points="8,47 32,54 32,48" fill="${soilB}"/>
      ${plant}
    </svg>`;
  }

  return { ico, crest, medal, lowPolyScene, gameGlyph, cropVisual };
})();
