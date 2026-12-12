/* Shared session, API, navigation, and toast utilities for OMACON LAN Hub v2 */
window.LAN = (() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = n => (Math.round(Number(n) || 0)).toLocaleString('en-US');

  let me = null;
  let isHostAdmin = false;
  let activeNavPath = '/';
  let colors = [];
  let emojis = ['🦊','🐸','🦖','🐙','👾','🤖','🐺','🦝','🐻','🦄','🐲','🦅','🐗','🦈'];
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
    ['/studio', 'studio', 'Studio', 'LLM Wallboard Studio & Immutable Bend Laws'],
  ];

  const NAV_FALLBACK = {
    hub: '🏠', tv: '📺', blob: '🫧', td: '🗼', farm: '🌾', vampire: '🧛', pets: '🥚', studio: '🔮', shield: '🛡️', coin: '🪙'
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
    document.querySelectorAll('.scene-picker button').forEach(b => {
      b.classList.toggle('on', b.dataset.sc === s);
    });
  }

  applyScene(getScene());

  function mountNav(activePath) {
    activeNavPath = activePath;
    const curScene = getScene();
    const nav = document.createElement('header');
    nav.className = 'lan-nav';
    const brandCrest = window.LANIcons ? window.LANIcons.crest(28) : '';
    const muted = window.LANSfx ? LANSfx.isMuted() : false;
    nav.innerHTML = `
      <div class="lan-nav-inner">
        <a class="lan-brand" href="/">${brandCrest}<span>OMACON LAN</span></a>
        <nav class="lan-links" id="lan-nav-links" aria-label="Primary">
          ${NAV_ITEMS.map(([href, ico, label, tip]) => `<a href="${href}" title="${esc(tip)}" class="${activePath === href ? 'active' : ''}">${navIcon(ico, 15)}<span>${label}</span></a>`).join('')}
        </nav>
        <div class="lan-right">
          <button type="button" class="sfx-btn${muted ? ' muted' : ''}" data-sfx-toggle title="${muted ? 'Sound FX muted' : 'Sound FX on'}">${muted ? '🔇' : '🔊'}</button>
          <div class="scene-picker" title="Switch your personal page scene">
            ${SCENES.map(([k, ico, lbl]) => `<button type="button" data-sc="${k}" class="${curScene === k ? 'on' : ''}" title="${lbl} scene"><span class="emo">${ico}</span><span class="sc-lbl"> ${lbl}</span></button>`).join('')}
          </div>
          <div class="lan-user" id="lan-nav-user"></div>
        </div>
      </div>
    `;
    document.body.prepend(nav);
    nav.querySelector('.scene-picker').onclick = e => {
      const b = e.target.closest('button[data-sc]');
      if (b) applyScene(b.dataset.sc);
    };
    const sfxBtn = nav.querySelector('[data-sfx-toggle]');
    if (sfxBtn && window.LANSfx) sfxBtn.onclick = () => LANSfx.toggle();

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
      box.innerHTML = `<button class="btn hot sm" id="lan-open-auth">🔑 Sign In</button>`;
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

    if (isProfile) {
      let pickedEmoji = me.emoji;
      let pickedColor = me.colorIdx || 0;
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
            ${emojis.map(e => `<button type="button" class="emo ${e === pickedEmoji ? 'on' : ''}">${e}</button>`).join('')}
          </div>
          <div class="lbl" style="margin-top:12px">Color</div>
          <div class="row" id="am-cols" style="gap:8px;margin-bottom:16px">
            ${(colors.length ? colors : ['#00d8ff','#ff2e63','#ffb020','#7dff6a','#b06bff','#ff7ad9']).map((c, i) =>
              `<button type="button" data-ci="${i}" style="width:28px;height:28px;border-radius:50%;background:${c};border:3px solid ${i===pickedColor?'#fff':'transparent'};cursor:pointer"></button>`
            ).join('')}
          </div>
          <div class="row">
            <button class="btn hot" id="am-save" style="flex:1">Save Profile</button>
            <button class="btn danger" id="am-out">Sign Out</button>
          </div>
        </div>
      `;
      document.body.appendChild(bg);
      bg.querySelector('#am-close').onclick = () => bg.remove();
      bg.querySelector('#am-emos').onclick = e => {
        const b = e.target.closest('button'); if (!b) return;
        pickedEmoji = b.textContent;
        bg.querySelectorAll('#am-emos button').forEach(x => x.classList.toggle('on', x === b));
      };
      bg.querySelector('#am-cols').onclick = e => {
        const b = e.target.closest('button'); if (!b) return;
        pickedColor = Number(b.dataset.ci);
        bg.querySelectorAll('#am-cols button').forEach(x => x.style.borderColor = x === b ? '#fff' : 'transparent');
      };
      bg.querySelector('#am-save').onclick = async () => {
        try {
          await api('/api/auth/profile', { emoji: pickedEmoji, colorIdx: pickedColor });
          toast('Profile updated!');
          bg.remove();
          await refreshMe();
        } catch (err) { toast(err.message, 'err'); }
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
                  ${emojis.map(e => `<button type="button" class="emo ${e === pickedEmoji ? 'on' : ''}">${e}</button>`).join('')}
                </div>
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
        bg.querySelector('#am-emos').onclick = e => {
          const b = e.target.closest('button'); if (!b) return;
          pickedEmoji = b.textContent;
          bg.querySelectorAll('#am-emos button').forEach(x => x.classList.toggle('on', x === b));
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
            await api('/api/auth/register', { tag, pin, emoji: pickedEmoji, adminPin });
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

  return { esc, fmt, api, toast, refreshMe, onAuth, mountNav, connectBoardWs, openAuthModal, renderNightRuleBanner, get me() { return me; } };
})();
