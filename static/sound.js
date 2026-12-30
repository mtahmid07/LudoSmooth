"use strict";
/* Short synthesised sound effects (no audio files) and phone vibration.
   Each can be switched off; the choice is remembered on this device. */
const LudoSound = (() => {
  const read = (key) => { try { return localStorage.getItem(key) !== "off"; } catch { return true; } };
  const write = (key, on) => { try { localStorage.setItem(key, on ? "on" : "off"); } catch { /* ignore */ } };
  const on = { sound: read("ludo:sound"), vibrate: read("ludo:vibrate") };
  const canVibrate = typeof navigator.vibrate === "function";
  let ctx = null, silenced = false;

  // Browsers only allow audio after the person has touched the page.
  function unlock() {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) return;
    try {
      ctx = ctx || new Audio();
      if (ctx.state !== "running") ctx.resume().catch(() => {});
    } catch { /* sound is optional */ }
  }
  for (const type of ["pointerdown", "keydown", "touchend"]) {
    document.addEventListener(type, unlock, { capture: true, passive: true });
  }

  // tone(frequency, start, length, volume, wave, slide-to frequency)
  function tone(freq, at, length, volume = 0.12, wave = "triangle", to = freq) {
    const t = ctx.currentTime + at;
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.type = wave;
    osc.frequency.setValueAtTime(freq, t);
    osc.frequency.exponentialRampToValueAtTime(to, t + length);
    gain.gain.setValueAtTime(volume, t);
    gain.gain.exponentialRampToValueAtTime(0.001, t + length);
    osc.connect(gain).connect(ctx.destination);
    osc.start(t);
    osc.stop(t + length);
  }

  const EFFECTS = {
    roll: () => { for (let i = 0; i < 6; i++) tone(220 + Math.random() * 260, i * 0.07, 0.045, 0.09, "square"); },
    step: () => tone(520, 0, 0.06, 0.1),
    capture: () => { tone(620, 0, 0.3, 0.14, "sawtooth", 110); tone(90, 0.24, 0.18, 0.2, "sine", 60); },
    home: () => [660, 880, 1175].forEach((f, i) => tone(f, i * 0.09, 0.16)),
    turn: () => { tone(784, 0, 0.11); tone(1047, 0.12, 0.18); },
    chat: () => tone(880, 0, 0.09, 0.07, "sine", 1320),
    nope: () => tone(220, 0, 0.22, 0.09, "sine", 150),
    win: () => [523, 659, 784, 1047, 784, 1047].forEach((f, i) => tone(f, i * 0.13, i === 5 ? 0.5 : 0.16, 0.15)),
  };
  const BUZZ = { turn: 60, capture: [90, 60, 90], captured: [200, 80, 200], home: [80, 50, 80, 50, 160], otherHome: 70, win: [100, 60, 100, 60, 250] };

  function play(name) {
    if (silenced || !on.sound || !ctx || ctx.state !== "running" || document.hidden) return;
    try { EFFECTS[name](); } catch { /* sound is optional */ }
  }
  function buzz(name) {
    if (!on.vibrate || !canVibrate || document.hidden) return;
    try { navigator.vibrate(BUZZ[name]); } catch { /* optional */ }
  }
  function toggle(kind) {
    on[kind] = !on[kind];
    write("ludo:" + kind, on[kind]);
    if (kind === "sound") { unlock(); if (on.sound) setTimeout(() => play("step"), 60); }
    else if (on.vibrate) buzz("turn");
    return on[kind];
  }

  const quiet = (value) => { silenced = value; };

  return { play, buzz, quiet, toggle, canVibrate, isOn: (kind) => on[kind] };
})();
