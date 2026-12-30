"use strict";
/* Short celebration effects. Purely decorative: they never block a tap. */
const LudoFx = (() => {
  const COLORS = { red: "#e5484d", green: "#26a269", yellow: "#eeb01f", blue: "#3478e5" };
  const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /** Confetti falling and bursting over the whole screen, in mostly the winners' colours. */
  function confetti(winners, duration = 3600) {
    document.querySelector(".confetti")?.remove();
    if (calm() || document.hidden) return;
    const canvas = document.createElement("canvas");
    canvas.className = "confetti";
    canvas.setAttribute("aria-hidden", "true");
    document.body.append(canvas);
    const width = window.innerWidth, height = window.innerHeight;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    const palette = [...winners.map((c) => COLORS[c]), ...winners.map((c) => COLORS[c]), "#ffd25a", "#ffffff"];
    const between = (a, b) => a + Math.random() * (b - a);
    // Two cannons from the bottom corners, then a shower from the top.
    const pieces = Array.from({ length: 220 }, (_, i) => {
      const side = i % 3;       // 0 left cannon, 1 right cannon, 2 shower
      return {
        x: side === 0 ? 0 : side === 1 ? width : between(0, width),
        y: side === 2 ? between(-height, 0) : height,
        vx: side === 0 ? between(1, width / 70) : side === 1 ? -between(1, width / 70) : between(-1, 1),
        vy: side === 2 ? between(2, 4) : -between(height / 70, height / 38),
        w: between(6, 11), h: between(8, 16), angle: between(0, 6.3), turn: between(-0.2, 0.2),
        color: palette[i % palette.length],
      };
    });
    const start = performance.now();
    let last = start;
    function frame(now) {
      const elapsed = now - start;
      const step = Math.min(3, (now - last) / 16.7);     // same speed on any screen
      last = now;
      if (elapsed > duration || !canvas.isConnected) return canvas.remove();
      ctx.clearRect(0, 0, width, height);
      ctx.globalAlpha = Math.min(1, (duration - elapsed) / 700);
      for (const p of pieces) {
        p.vy = Math.min(p.vy + 0.28 * step, 4.5);
        p.vx *= 0.99 ** step;
        p.x += p.vx * step;
        p.y += p.vy * step;
        p.angle += p.turn * step;
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.angle);
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.w / 2, -p.h / 2 * Math.abs(Math.cos(p.angle * 2)), p.w, p.h * Math.abs(Math.cos(p.angle * 2)));
        ctx.restore();
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  return { confetti };
})();
