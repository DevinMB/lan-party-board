/* Shared session, API, navigation, and toast utilities for OMACON LAN Hub v2 */
window.LAN = (() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = n => (Math.round(Number(n) || 0)).toLocaleString('en-US');

  let me = null;
  let isHostAdmin = false;
  let activeNavPath = '/';
  let colors = [];
  let emojis = ['🦊','🐸','🦖','🐙','👾','🤖','🐺','🦝','🐻','🦄','🐲','🦅','🐗','🦈'];
  let restrictedEmojis = ['🐝'];
  const listeners = [];

  function toast(msg, kind = '') {
    let box = document.getElementById('lan-toasts');
    if (!box) {
      box = document.createElement('div');
      box.id = 'lan-toasts';
      document.body.appendChild(box);
    }
    const el = document.createElement('div');
    el.className = 'lan-toast ' + kind;
    el.textContent = msg;
    box.appendChild(el);
    while (box.children.length > 4) box.firstChild.remove();
    setTimeout(() => el.remove(), 3800);
  }

  async function api(path, body = undefined, method = undefined) {
    const opts = {
      method: method || (body !== undefined ? 'POST' : 'GET'),
      headers: {},
      credentials: 'same-origin',
      cache: 'no-store',
    };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(path, opts);
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) {
      const msg = data.detail || data.error || `Request failed (${res.status})`;
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
    return data;
  }

  async function refreshMe() {
    try {
      const d = await api('/api/auth/me');
      me = d.user;
      isHostAdmin = !!d.isHostAdmin;
      if (d.colors) colors = d.colors;
      if (d.emojis) emojis = d.emojis;
      if (d.restrictedEmojis) restrictedEmojis = d.restrictedEmojis;
    } catch (_) {
      me = null;
      isHostAdmin = false;
    }
    renderNavUser();
    listeners.forEach(fn => { try { fn(me); } catch (_) {} });
    return me;
  }

  function onAuth(fn) {
    listeners.push(fn);
    if (me !== null) fn(me);
  }

  const NAV_ITEMS = [
    ['/', 'hub', 'Hub', 'Player Hub'],
    ['/board', 'tv', 'Board', 'TV Wallboard Editor'],
    ['/game', 'blob', 'Blob', 'Blob Arena Classic'],
    ['/td', 'td', 'TD', 'Tower Defense'],
    ['/farm', 'farm', 'Farm', 'Night Farm'],
    ['/vampire', 'vampire', 'Vampire', 'Vampire Wars'],
    ['/pets', 'pets', 'Pets', 'Pet Battle Arena'],
    ['/siege', 'siege', 'Siege', 'Gate Siege — 3D Bridge Runner'],
    ['/studio', 'studio', 'Studio', 'LLM Wallboard Studio & Immutable Bend Laws'],
  ];

  const NAV_FALLBACK = {
    hub: '🏠', tv: '📺', blob: '🫧', td: '🗼', farm: '🌾', vampire: '🧛', pets: '🥚', siege: '⚔️', studio: '🔮', shield: '🛡️', coin: '🪙'
  };
  const navIcon = (k, sz = 15) => (window.LANIcons ? window.LANIcons.ico(k, sz) : `<span class="emo">${NAV_FALLBACK[k] || '•'}</span>`);

  const SCENES = [
    ['synth', '🌆', 'Synth'],
    ['vector', '◆', 'Vector'],
    ['terminal', '📟', 'Term'],
  ];

  function getScene() {
    try {
      const s = localStorage.getItem('omacon-scene');
      if (SCENES.some(([k]) => k === s)) return s;
    } catch (_) {}
    return 'synth';
  }

  function applyScene(scene) {
    const s = SCENES.some(([k]) => k === scene) ? scene : 'synth';
    document.documentElement.dataset.scene = s;
    try { localStorage.setItem('omacon-scene', s); } catch (_) {}
    document.querySelectorAll('.pref-seg button[data-sc], .scene-picker button[data-sc]').forEach(b => {
      b.classList.toggle('on', b.dataset.sc === s);
    });
  }

  applyScene(getScene());

  function mountNav(activePath) {
    activeNavPath = activePath;
    const curScene = getScene();
    const nav = document.createElement('header');
    nav.className = 'lan-nav';
    const brandCrest = window.LANIcons ? window.LANIcons.crest(26) : '';
    const muted = window.LANSfx ? LANSfx.isMuted() : false;
    const gearSvg = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/></svg>`;
    nav.innerHTML = `
      <div class="lan-nav-inner">
        <a class="lan-brand" href="/">${brandCrest}<span>OMACON LAN</span></a>
        <nav class="lan-links" id="lan-nav-links" aria-label="Primary">
          ${NAV_ITEMS.map(([href, ico, label, tip]) => `<a href="${href}" title="${esc(tip)}" class="${activePath === href ? 'active' : ''}">${navIcon(ico, 14)}<span>${label}</span></a>`).join('')}
        </nav>
        <div class="lan-right">
          <button type="button" class="cmd-trigger" id="lan-cmd-open" title="Quick jump & actions (Ctrl/Cmd + K)"><span>Jump</span><kbd>⌘K</kbd></button>
          <div class="pref-wrap">
            <button type="button" class="pref-btn" id="lan-pref-btn" aria-label="Display and audio preferences" title="Scene & Sound">${gearSvg}</button>
            <div class="pref-pop" id="lan-pref-pop" hidden>
              <div class="p-lbl">Display scene</div>
              <div class="pref-seg">
                ${SCENES.map(([k, , lbl]) => `<button type="button" data-sc="${k}" class="${curScene === k ? 'on' : ''}">${lbl}</button>`).join('')}
              </div>
              <div class="pref-row">
                <span>Sound effects</span>
                <button type="button" class="btn sm" id="lan-sfx-pop" data-sfx-toggle="text">${muted ? 'Muted' : 'On'}</button>
              </div>
            </div>
          </div>
          <div class="lan-user" id="lan-nav-user"></div>
        </div>
      </div>
    `;
    document.body.prepend(nav);

    const prefBtn = nav.querySelector('#lan-pref-btn');
    const prefPop = nav.querySelector('#lan-pref-pop');
    prefBtn.onclick = e => {
      e.stopPropagation();
      const open = prefPop.hidden;
      prefPop.hidden = !open;
      prefBtn.classList.toggle('open', open);
    };
    document.addEventListener('click', e => {
      if (!prefPop.hidden && !nav.querySelector('.pref-wrap').contains(e.target)) {
        prefPop.hidden = true;
        prefBtn.classList.remove('open');
      }
    });
    prefPop.querySelector('.pref-seg').onclick = e => {
      const b = e.target.closest('button[data-sc]');
      if (b) applyScene(b.dataset.sc);
    };
    const sfxBtn = prefPop.querySelector('#lan-sfx-pop');
    if (sfxBtn && window.LANSfx) {
      sfxBtn.onclick = () => {
        LANSfx.toggle();
        sfxBtn.textContent = LANSfx.isMuted() ? 'Muted' : 'On';
      };
    }
    const cmdBtn = nav.querySelector('#lan-cmd-open');
    if (cmdBtn) cmdBtn.onclick = () => openCommandPalette();

    /* Mobile thumb-friendly bottom navigation bar */
    if (!document.getElementById('lan-mob-nav')) {
      const mob = document.createElement('nav');
      mob.id = 'lan-mob-nav';
      mob.className = 'mob-nav';
      mob.setAttribute('aria-label', 'Mobile navigation');
      const mobItems = [
        ['/', 'hub', 'Hub'],
        ['/farm', 'farm', 'Farm'],
        ['/td', 'td', 'TD'],
        ['/studio', 'studio', 'Studio'],
        ['/board', 'tv', 'Board'],
      ];
      mob.innerHTML = mobItems.map(([href, ico, lbl]) =>
        `<a href="${href}" class="${activePath === href ? 'active' : ''}">${navIcon(ico, 18)}<span>${lbl}</span></a>`
      ).join('');
      document.body.appendChild(mob);
    }
    renderNavUser();
  }

  /* Fey-style Cmd/Ctrl + K Command Palette */
  function openCommandPalette() {
    let bg = document.getElementById('lan-cmd-palette');
    if (bg) { bg.remove(); return; }
    const cmds = [
      { label: 'Player Hub', sub: '/', ico: 'hub', run: () => location.href = '/' },
      { label: 'TV Wallboard (Full Screen)', sub: '/tv', ico: 'tv', run: () => window.open('/tv', '_blank') },
      { label: 'Wallboard Layout Editor', sub: '/board', ico: 'tv', run: () => location.href = '/board' },
      { label: 'Reshape the Night Studio', sub: '/studio', ico: 'studio', run: () => location.href = '/studio' },
      { label: 'Tower Defense: FIRE', sub: '/td', ico: 'td', run: () => location.href = '/td' },
      { label: 'Blob Arena Classic', sub: '/game', ico: 'blob', run: () => location.href = '/game' },
      { label: 'Night Farm', sub: '/farm', ico: 'farm', run: () => location.href = '/farm' },
      { label: 'Vampire Wars', sub: '/vampire', ico: 'vampire', run: () => location.href = '/vampire' },
      { label: 'Pet Battle Arena', sub: '/pets', ico: 'pets', run: () => location.href = '/pets' },
      { label: 'Toggle Lobby Ready-Up', sub: 'Action', ico: 'check', run: async () => {
        if (!me) { openAuthModal('login'); return; }
        await api('/api/action', { type: 'toggleReady' });
        if (window.LANSfx) LANSfx.play('ready');
        toast('Updated lobby ready status');
      }},
      { label: 'Toggle Sound Effects', sub: window.LANSfx && LANSfx.isMuted() ? 'Off -> On' : 'On -> Off', ico: 'bolt', run: () => {
        if (window.LANSfx) { LANSfx.toggle(); toast(LANSfx.isMuted() ? 'Sound muted' : 'Sound enabled'); }
      }},
      { label: 'Scene: Obsidian Night', sub: 'Theme', ico: 'studio', run: () => applyScene('synth') },
      { label: 'Scene: Vector Slate', sub: 'Theme', ico: 'studio', run: () => applyScene('vector') },
      { label: 'Scene: CRT Terminal', sub: 'Theme', ico: 'studio', run: () => applyScene('terminal') },
      { label: me ? 'Edit Profile / Sign Out' : 'Sign In / Join LAN', sub: 'Account', ico: 'shield', run: () => openAuthModal(me ? 'profile' : 'login') },
    ];
    if (isHostAdmin) cmds.splice(4, 0, { label: 'Host Moderation & Checkpoints', sub: '/admin', ico: 'shield', run: () => location.href = '/admin' });

    bg = document.createElement('div');
    bg.id = 'lan-cmd-palette';
    bg.className = 'cmd-bg';
    bg.innerHTML = `
      <div class="cmd-box" role="dialog" aria-label="Quick command palette">
        <div class="cmd-in-wrap">
          ${navIcon('studio', 16)}
          <input class="cmd-in" id="lan-cmd-in" placeholder="Jump to a game, page, or LAN action..." autocomplete="off">
          <span class="small muted">ESC</span>
        </div>
        <div class="cmd-list" id="lan-cmd-list"></div>
        <div class="cmd-foot"><span>↑↓ navigate · Enter to run</span><span>OMACON LAN</span></div>
      </div>
    `;
    document.body.appendChild(bg);
    const inp = bg.querySelector('#lan-cmd-in');
    const listEl = bg.querySelector('#lan-cmd-list');
    let sel = 0;
    let filtered = cmds;

    function draw() {
      const q = inp.value.trim().toLowerCase();
      filtered = q ? cmds.filter(c => (c.label + ' ' + c.sub).toLowerCase().includes(q)) : cmds;
      if (sel >= filtered.length) sel = Math.max(0, filtered.length - 1);
      listEl.innerHTML = filtered.length ? filtered.map((c, i) => `
        <button type="button" class="cmd-item${i === sel ? ' sel' : ''}" data-i="${i}">
          ${navIcon(c.ico, 15)}<span>${esc(c.label)}</span><span class="cmd-sub">${esc(c.sub)}</span>
        </button>
      `).join('') : '<div class="small muted" style="padding:14px;text-align:center">No matching commands</div>';
    }
    function exec(i) {
      const item = filtered[i];
      bg.remove();
      if (item) item.run();
    }
    bg.onclick = e => { if (e.target === bg) bg.remove(); };
    listEl.onclick = e => {
      const b = e.target.closest('.cmd-item');
      if (b) exec(Number(b.dataset.i));
    };
    inp.oninput = () => { sel = 0; draw(); };
    inp.onkeydown = e => {
      if (e.key === 'Escape') { bg.remove(); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); sel = (sel + 1) % Math.max(1, filtered.length); draw(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); sel = (sel - 1 + Math.max(1, filtered.length)) % Math.max(1, filtered.length); draw(); }
      else if (e.key === 'Enter' && filtered.length) { e.preventDefault(); exec(sel); }
    };
    draw();
    setTimeout(() => inp.focus(), 10);
  }

  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openCommandPalette();
    }
  });

  function connectBoardWs(onUpdate) {
    let ws = null;
    function open() {
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      ws = new WebSocket(`${proto}//${location.host}/ws/board`);
      ws.onmessage = (ev) => {
        try {
          const m = JSON.parse(ev.data || '{}');
          if (m.t === 'reload') { location.reload(); return; }
        } catch (_) {}
        if (onUpdate) onUpdate();
      };
      ws.onclose = () => setTimeout(open, 3500);
    }
    open();
  }

  function renderNavUser() {
    const linksBox = document.getElementById('lan-nav-links');
    if (linksBox) {
      const existingMod = document.getElementById('lan-mod-link');
      if (isHostAdmin && !existingMod) {
        const a = document.createElement('a');
        a.id = 'lan-mod-link';
        a.href = '/admin';
        a.title = 'Host Moderation & Checkpoints (Admin Only)';
        if (activeNavPath === '/admin') a.className = 'active';
        a.innerHTML = `${navIcon('shield', 15)}<span>Mod</span>`;
        linksBox.appendChild(a);
      } else if (!isHostAdmin && existingMod) {
        existingMod.remove();
      }
    }
    const box = document.getElementById('lan-nav-user');
    if (!box) return;
    if (!me) {
      box.innerHTML = `<button class="btn hot sm" id="lan-open-auth">Sign In</button>`;
      document.getElementById('lan-open-auth').onclick = () => openAuthModal('login');
    } else {
      const roleBadge = me.role !== 'player' ? `<span class="badge purple">${esc(me.role)}</span>` : '';
      box.innerHTML = `
        <a class="pts-pill" href="/studio" title="Spend points on LLM Wallboard prompts">${navIcon('coin', 14)} <span id="lan-nav-pts">${fmt(me.points)}</span> PTS</a>
        <button class="user-chip" id="lan-profile-btn" title="Edit profile or sign out"><span class="emo">${esc(me.emoji)}</span> ${esc(me.tag)} ${roleBadge}</button>
      `;
      document.getElementById('lan-profile-btn').onclick = () => openAuthModal('profile');
    }
  }

  function openAuthModal(mode = 'login') {
    let bg = document.getElementById('lan-auth-modal');
    if (bg) bg.remove();
    bg = document.createElement('div');
    bg.id = 'lan-auth-modal';
    bg.className = 'modal-bg';
    const isProfile = mode === 'profile' && me;

    const allEmojis = () => [...emojis, ...restrictedEmojis.filter(e => !emojis.includes(e))];
    const isRestricted = e => restrictedEmojis.includes(e);
    const renderEmojiButtons = (picked, unlockedEmoji = '') => allEmojis().map(e => {
      const vip = isRestricted(e);
      const alreadyHas = vip && unlockedEmoji === e;
      const tip = vip ? (alreadyHas ? 'Secret Bee Icon (unlocked)' : 'Secret Bee Icon — requires special password') : '';
      return `<button type="button" data-emo="${esc(e)}" title="${esc(tip)}" class="emo ${e === picked ? 'on' : ''}${vip ? ' vip-emo' : ''}">${e}${vip ? `<span class="vip-badge">${alreadyHas ? '👑' : '🔒'}</span>` : ''}</button>`;
    }).join('');

    if (isProfile) {
      let pickedEmoji = me.emoji;
      let pickedColor = me.colorIdx || 0;
      const needsBeePw = () => isRestricted(pickedEmoji) && me.emoji !== pickedEmoji;
      bg.innerHTML = `
        <div class="modal">
          <div class="row" style="margin-bottom:12px">
            <h2 style="margin:0"><span class="emo">${esc(me.emoji)}</span> ${esc(me.tag)}</h2>
            <span class="spacer"></span>
            <button class="btn ghost sm" id="am-close">✕</button>
          </div>
          <div class="row" style="margin-bottom:14px">
            <span class="badge gold">🪙 ${fmt(me.points)} PTS</span>
            <span class="badge">Lifetime: ${fmt(me.lifetimePoints)}</span>
            <span class="badge purple">Role: ${esc(me.role)}</span>
          </div>
          <div class="lbl">Avatar</div>
          <div class="emoji-grid" id="am-emos">
            ${renderEmojiButtons(pickedEmoji, me.emoji)}
          </div>
          <div id="am-bee-wrap" style="margin-top:10px" hidden>
            <label class="lbl" style="color:var(--accent2)">🐝 Special Password for Bee Icon</label>
            <input class="inp" id="am-bee-pw" type="password" placeholder="Enter special password to unlock 🐝">
          </div>
          <div class="lbl" style="margin-top:12px">Color</div>
          <div class="row" id="am-cols" style="gap:8px;margin-bottom:12px">
            ${(colors.length ? colors : ['#00d8ff','#ff2e63','#ffb020','#7dff6a','#b06bff','#ff7ad9']).map((c, i) =>
              `<button type="button" data-ci="${i}" style="width:28px;height:28px;border-radius:50%;background:${c};border:3px solid ${i===pickedColor?'#fff':'transparent'};cursor:pointer"></button>`
            ).join('')}
          </div>
          <div id="am-err" style="color:#ff6b8b;font-size:13px;min-height:18px;margin-bottom:8px"></div>
          <div class="row">
            <button class="btn hot" id="am-save" style="flex:1">Save Profile</button>
            <button class="btn danger" id="am-out">Sign Out</button>
          </div>
        </div>
      `;
      document.body.appendChild(bg);
      const beeWrap = bg.querySelector('#am-bee-wrap');
      const beePw = bg.querySelector('#am-bee-pw');
      const errEl = bg.querySelector('#am-err');
      const syncBee = () => {
        beeWrap.hidden = !needsBeePw();
        if (!beeWrap.hidden) setTimeout(() => beePw.focus(), 10);
      };
      syncBee();
      bg.querySelector('#am-close').onclick = () => bg.remove();
      bg.querySelector('#am-emos').onclick = e => {
        const b = e.target.closest('button'); if (!b) return;
        pickedEmoji = b.dataset.emo;
        errEl.textContent = '';
        bg.querySelectorAll('#am-emos button').forEach(x => x.classList.toggle('on', x === b));
        syncBee();
      };
      bg.querySelector('#am-cols').onclick = e => {
        const b = e.target.closest('button'); if (!b) return;
        pickedColor = Number(b.dataset.ci);
        bg.querySelectorAll('#am-cols button').forEach(x => x.style.borderColor = x === b ? '#fff' : 'transparent');
      };
      bg.querySelector('#am-save').onclick = async () => {
        errEl.textContent = '';
        try {
          const iconPassword = needsBeePw() ? beePw.value.trim() : '';
          await api('/api/auth/profile', { emoji: pickedEmoji, colorIdx: pickedColor, iconPassword });
          toast(pickedEmoji === '🐝' ? '🐝 Bee icon unlocked!' : 'Profile updated!', pickedEmoji === '🐝' ? 'gold' : '');
          bg.remove();
          await refreshMe();
        } catch (err) {
          errEl.textContent = err.message;
          toast(err.message, 'err');
        }
      };
      bg.querySelector('#am-out').onclick = async () => {
        await api('/api/auth/logout', {});
        bg.remove();
        await refreshMe();
      };
      return;
    }

    let tab = mode === 'register' ? 'register' : 'login';
    let pickedEmoji = emojis[Math.floor(Math.random() * emojis.length)];

    function draw() {
      bg.innerHTML = `
        <div class="modal">
          <div class="row" style="margin-bottom:10px">
            <h2 style="margin:0">🎮 OMACON LAN SESSION</h2>
            <span class="spacer"></span>
            <button class="btn ghost sm" id="am-close">✕</button>
          </div>
          <p class="small muted" style="margin:0 0 12px">Your unique session tracks your Points, Night Farm, Vampire Coven, Pet, and Blob/TD scores across every device.</p>
          <div class="tabs">
            <button class="tab ${tab === 'login' ? 'on' : ''}" id="t-login">Sign In</button>
            <button class="tab ${tab === 'register' ? 'on' : ''}" id="t-reg">New Player</button>
          </div>
          <form id="am-form">
            <div style="margin-bottom:10px">
              <label class="lbl">Gamer Tag</label>
              <input class="inp" id="am-tag" maxlength="22" placeholder="e.g. PlayerOne" required>
            </div>
            <div style="margin-bottom:12px">
              <label class="lbl">4+ Character PIN / Password</label>
              <input class="inp" id="am-pin" type="password" minlength="4" maxlength="32" placeholder="e.g. 4242" required>
            </div>
            ${tab === 'register' ? `
              <div style="margin-bottom:12px">
                <label class="lbl">Pick Avatar</label>
                <div class="emoji-grid" id="am-emos">
                  ${renderEmojiButtons(pickedEmoji)}
                </div>
              </div>
              <div id="am-bee-wrap" style="margin-bottom:12px" ${isRestricted(pickedEmoji) ? '' : 'hidden'}>
                <label class="lbl" style="color:var(--accent2)">🐝 Special Password for Bee Icon</label>
                <input class="inp" id="am-bee-pw" type="password" placeholder="Enter special password to unlock 🐝">
              </div>
              <div style="margin-bottom:12px">
                <label class="lbl">Host Admin PIN (optional)</label>
                <input class="inp" id="am-admin" type="password" placeholder="Leave blank for normal player">
              </div>
            ` : ''}
            <div id="am-err" style="color:#ff6b8b;font-size:13px;min-height:18px;margin-bottom:8px"></div>
            <button class="btn hot" style="width:100%" type="submit">${tab === 'register' ? 'Create Account (+25 Starter PTS)' : 'Sign In'}</button>
          </form>
        </div>
      `;
      bg.querySelector('#am-close').onclick = () => bg.remove();
      bg.querySelector('#t-login').onclick = () => { tab = 'login'; draw(); };
      bg.querySelector('#t-reg').onclick = () => { tab = 'register'; draw(); };
      if (tab === 'register') {
        const beeWrap = bg.querySelector('#am-bee-wrap');
        const beePw = bg.querySelector('#am-bee-pw');
        bg.querySelector('#am-emos').onclick = e => {
          const b = e.target.closest('button'); if (!b) return;
          pickedEmoji = b.dataset.emo;
          bg.querySelectorAll('#am-emos button').forEach(x => x.classList.toggle('on', x === b));
          beeWrap.hidden = !isRestricted(pickedEmoji);
          if (!beeWrap.hidden) setTimeout(() => beePw.focus(), 10);
        };
      }
      bg.querySelector('#am-form').onsubmit = async e => {
        e.preventDefault();
        const tag = bg.querySelector('#am-tag').value.trim();
        const pin = bg.querySelector('#am-pin').value;
        const errEl = bg.querySelector('#am-err');
        errEl.textContent = '';
        try {
          if (tab === 'register') {
            const adminPin = bg.querySelector('#am-admin').value.trim();
            const iconPassword = isRestricted(pickedEmoji) ? (bg.querySelector('#am-bee-pw')?.value.trim() || '') : '';
            await api('/api/auth/register', { tag, pin, emoji: pickedEmoji, adminPin, iconPassword });
            toast(`Welcome ${tag}! +25 starter points!`, 'gold');
          } else {
            await api('/api/auth/login', { tag, pin });
            toast(`Signed in as ${tag}!`);
          }
          bg.remove();
          await refreshMe();
        } catch (err) {
          errEl.textContent = err.message;
        }
      };
      setTimeout(() => bg.querySelector('#am-tag')?.focus(), 20);
    }

    document.body.appendChild(bg);
    draw();
  }

  function renderNightRuleBanner(el, nr, gameKey) {
    if (!el) return;
    const layers = (nr && (nr.stack || nr.layers)) || [];
    const badges = (nr && nr.badges) || [];
    if (!layers.length) {
      el.hidden = true;
      el.innerHTML = '';
      return;
    }
    el.hidden = false;
    const chips = layers.map((l, i) =>
      `<span class="nr-chip" style="border-color:${esc(l.accent || '#ffe36e')}">L${i + 1}: ${esc(l.title || 'Rule')} <span class="muted">(${esc(l.userTag || '')})</span></span>`
    ).join('');
    const effTxt = badges.length ? `<span class="nr-eff">${badges.map(esc).join(' · ')}</span>` : '';
    el.innerHTML = `
      <span class="nr-title">⚡ ACTIVE NIGHT RULES (${layers.length}/${nr.maxDepth || 6})</span>
      <div class="nr-chips">${chips}${effTxt}</div>
      <a class="btn gold sm" href="/studio?target=${encodeURIComponent(gameKey || '')}">🔮 Stack / Purge</a>
    `;
  }

  return { esc, fmt, api, toast, refreshMe, onAuth, mountNav, connectBoardWs, openCommandPalette, openAuthModal, renderNightRuleBanner, get me() { return me; } };
})();
