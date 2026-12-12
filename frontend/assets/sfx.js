/* Procedural Web Audio Synth SFX Engine for OMACON LAN Hub (zero external files) */
window.LANSfx = (() => {
  let ctx = null;
  const KEY = 'omacon-sfx';

  function isMuted() {
    try { return localStorage.getItem(KEY) === 'off'; } catch (_) { return false; }
  }
  function setMuted(m) {
    try { localStorage.setItem(KEY, m ? 'off' : 'on'); } catch (_) {}
    document.querySelectorAll('[data-sfx-toggle]').forEach(el => {
      el.classList.toggle('muted', m);
      el.textContent = el.dataset.sfxToggle === 'text' ? (m ? 'Muted' : 'On') : (m ? '🔇' : '🔊');
      el.title = m ? 'Sound FX muted (click to enable)' : 'Sound FX on (click to mute)';
    });
  }
  function toggle() { setMuted(!isMuted()); if (!isMuted()) play('click'); }

  function ac() {
    if (isMuted()) return null;
    try {
      if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
      if (ctx.state === 'suspended') ctx.resume();
      return ctx;
    } catch (_) { return null; }
  }

  function tone(freq, dur = 0.08, type = 'triangle', vol = 0.08, delay = 0, slideTo = null) {
    const c = ac(); if (!c) return;
    const t0 = c.currentTime + delay;
    const osc = c.createOscillator();
    const g = c.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t0);
    if (slideTo) osc.frequency.exponentialRampToValueAtTime(Math.max(40, slideTo), t0 + dur);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.linearRampToValueAtTime(vol, t0 + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(g); g.connect(c.destination);
    osc.start(t0); osc.stop(t0 + dur + 0.02);
  }

  function play(name) {
    if (isMuted()) return;
    switch (name) {
      case 'click':
        tone(540, 0.045, 'triangle', 0.05, 0, 720);
        break;
      case 'vote':
        tone(440, 0.07, 'triangle', 0.07, 0);
        tone(660, 0.11, 'triangle', 0.08, 0.055);
        break;
      case 'ready':
        tone(523.25, 0.08, 'triangle', 0.08, 0);
        tone(659.25, 0.08, 'triangle', 0.08, 0.06);
        tone(783.99, 0.14, 'sine', 0.09, 0.12);
        break;
      case 'coin':
        tone(987.77, 0.07, 'square', 0.04, 0);
        tone(1318.5, 0.16, 'triangle', 0.07, 0.06);
        break;
      case 'harvest':
        tone(587.3, 0.06, 'triangle', 0.07, 0);
        tone(880, 0.09, 'triangle', 0.08, 0.05);
        tone(1174.6, 0.14, 'sine', 0.07, 0.1);
        break;
      case 'hit':
        tone(190, 0.08, 'sawtooth', 0.07, 0, 68);
        break;
      case 'laser':
        tone(880, 0.07, 'sawtooth', 0.035, 0, 260);
        break;
      case 'explosion':
        tone(140, 0.18, 'sawtooth', 0.09, 0, 38);
        tone(95, 0.22, 'triangle', 0.08, 0.02, 32);
        break;
      case 'split':
        tone(320, 0.08, 'sine', 0.08, 0, 760);
        break;
      case 'eat':
        tone(420, 0.05, 'sine', 0.05, 0, 640);
        break;
      case 'levelUp':
      case 'fanfare':
        tone(523.25, 0.1, 'triangle', 0.09, 0);
        tone(659.25, 0.1, 'triangle', 0.09, 0.09);
        tone(783.99, 0.11, 'triangle', 0.1, 0.18);
        tone(1046.5, 0.26, 'sine', 0.11, 0.27);
        break;
      case 'oracle':
        tone(392, 0.22, 'sine', 0.07, 0);
        tone(587.3, 0.24, 'triangle', 0.07, 0.07);
        tone(783.99, 0.3, 'sine', 0.08, 0.14);
        tone(1174.6, 0.36, 'sine', 0.07, 0.22);
        break;
    }
  }

  return { play, isMuted, setMuted, toggle };
})();
