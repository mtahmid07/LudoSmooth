"use strict";
/* SVG Ludo board on a 15x15 grid. Drawing only - rules live on the server. */
const LudoBoard = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const FILL = { red: "#e5484d", green: "#26a269", yellow: "#eeb01f", blue: "#3478e5" };
  const START = { red: 0, green: 13, yellow: 26, blue: 39 };
  const YARD_ORIGIN = { red: [0, 0], green: [9, 0], yellow: [9, 9], blue: [0, 9] };
  const YARD_SPOTS = [[2, 2], [4, 2], [2, 4], [4, 4]];
  const HOME_CENTRE = { red: [6.55, 7.5], green: [7.5, 6.55], yellow: [8.45, 7.5], blue: [7.5, 8.45] };
  const STARS = [8, 21, 34, 47];
  const SAFE = [0, 8, 13, 21, 26, 34, 39, 47];

  // 52 shared squares, clockwise, index 0 = red's start square.
  const TRACK = [];
  const run = (x, y, dx, dy, n) => { for (let i = 0; i < n; i++) TRACK.push([x + dx * i, y + dy * i]); };
  run(1, 6, 1, 0, 5); run(6, 5, 0, -1, 6); run(7, 0, 1, 0, 1); run(8, 0, 0, 1, 6);
  run(9, 6, 1, 0, 6); run(14, 7, 0, 1, 1); run(14, 8, -1, 0, 6); run(8, 9, 0, 1, 6);
  run(7, 14, -1, 0, 1); run(6, 14, 0, -1, 6); run(5, 8, -1, 0, 6); run(0, 7, 0, -1, 1);
  run(0, 6, 1, 0, 1);

  const homeCell = (color, k) => ({
    red: [1 + k, 7], green: [7, 1 + k], yellow: [13 - k, 7], blue: [7, 13 - k],
  })[color];

  /** Centre point of a token at a given progress (-1 yard .. 56 home). */
  function point(color, index, progress) {
    if (progress < 0) {
      const [ox, oy] = YARD_ORIGIN[color], [sx, sy] = YARD_SPOTS[index];
      return [ox + sx, oy + sy];
    }
    if (progress >= 56) return HOME_CENTRE[color];
    const [x, y] = progress <= 50 ? TRACK[(START[color] + progress) % 52] : homeCell(color, progress - 51);
    return [x + 0.5, y + 0.5];
  }

  // Quarter turns (clockwise) that bring each colour's yard to the bottom left.
  const TURNS = { red: 3, green: 2, yellow: 1, blue: 0 };
  function rotate([x, y], turns) {
    for (let i = 0; i < turns; i++) [x, y] = [15 - y, x];
    return [x, y];
  }
  /** Screen corner (tl, tr, br, bl) of a colour's yard, as seen by `viewer`. */
  const corner = (color, viewer) =>
    ["tl", "tr", "br", "bl"][(Object.keys(TURNS).indexOf(color) + TURNS[viewer]) % 4];

  function el(parent, tag, attrs, text) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  function create(svg, onPick) {
    svg.textContent = "";
    let turns = 0;
    const base = el(svg, "g", {});          // the printed board; rotated per viewer
    const stars = [];
    const rect = (x, y, w, h, fill, extra = {}) =>
      el(base, "rect", { x, y, width: w, height: h, fill, stroke: "#39405f", "stroke-width": 0.035, ...extra });
    const star = (cx, cy, fill) => stars.push([cx, cy, el(base, "text", {
      x: cx, y: cy + 0.02, "font-size": 0.85, "text-anchor": "middle", "dominant-baseline": "central", fill,
    }, "★")]);

    TRACK.forEach(([x, y], i) => {
      const owner = Object.keys(START).find((c) => START[c] === i);
      rect(x, y, 1, 1, owner ? FILL[owner] : "#fff");
      if (owner) star(x + 0.5, y + 0.5, "#fff");
      if (STARS.includes(i)) star(x + 0.5, y + 0.5, "#8a91ad");
    });

    const names = {};
    for (const [color, [x, y]] of Object.entries(YARD_ORIGIN)) {
      for (let k = 0; k < 5; k++) { const [hx, hy] = homeCell(color, k); rect(hx, hy, 1, 1, FILL[color]); }
      rect(x, y, 6, 6, FILL[color]);
      rect(x + 0.8, y + 0.8, 4.4, 4.4, "#fff", { rx: 0.5 });
      for (const [sx, sy] of YARD_SPOTS) {
        el(base, "circle", { cx: x + sx, cy: y + sy, r: 0.62, fill: FILL[color], opacity: 0.25 });
      }
      names[color] = el(svg, "text", {          // not rotated, so it stays upright
        x: x + 3, y: y + (y ? 5.6 : 0.42), "font-size": 0.52, "font-weight": 700,
        "text-anchor": "middle", "dominant-baseline": "central", fill: color === "yellow" ? "#2b2100" : "#fff",
      });
    }
    const centre = { red: "6,6 7.5,7.5 6,9", green: "6,6 9,6 7.5,7.5", yellow: "9,6 9,9 7.5,7.5", blue: "6,9 7.5,7.5 9,9" };
    for (const [color, points] of Object.entries(centre)) {
      el(base, "polygon", { points, fill: FILL[color], stroke: "#fff", "stroke-width": 0.05 });
    }

    const blockLayer = el(base, "g", {});
    const layer = el(svg, "g", {});

    /** OG Mode: outline every square where one colour has two or more tokens. */
    function markBlocks(positions, on) {
      blockLayer.textContent = "";
      if (!on) return;
      for (const [color, list] of Object.entries(positions)) {
        const count = new Map();
        for (const p of list) {
          if (p < 0 || p > 50) continue;
          const square = (START[color] + p) % 52;
          if (!SAFE.includes(square)) count.set(square, (count.get(square) || 0) + 1);
        }
        for (const [square, n] of count) {
          if (n < 2) continue;
          const [x, y] = TRACK[square];
          el(blockLayer, "rect", { x: x + 0.06, y: y + 0.06, width: 0.88, height: 0.88, rx: 0.12,
            class: "block", fill: "none", stroke: FILL[color], "stroke-width": 0.14 });
        }
      }
    }
    const tokens = {};
    for (const color of Object.keys(FILL)) {
      tokens[color] = [0, 1, 2, 3].map((index) => {
        const g = el(layer, "g", { class: "token", "data-color": color, "data-index": index });
        const body = el(g, "g", {});
        el(body, "circle", { class: "hit", r: 0.6 });
        el(body, "ellipse", { cy: 0.2, rx: 0.37, ry: 0.2, fill: "#0004" });
        el(body, "circle", { r: 0.37, fill: FILL[color], stroke: "#fff", "stroke-width": 0.11 });
        el(body, "circle", { r: 0.43, fill: "none", stroke: "#222a", "stroke-width": 0.035 });
        el(body, "circle", { r: 0.14, fill: "#fff9" });
        el(body, "circle", { class: "halo", r: 0.52 });
        const pick = () => { if (g.classList.contains("movable")) onPick(index); };
        g.addEventListener("click", pick);
        g.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
        });
        return { g, body };
      });
    }

    /** positions: {color: [progress x4]}. Tokens sharing a square are fanned out. */
    function draw(positions, movable = { color: null, list: [] }, blocks = false) {
      markBlocks(positions, blocks);
      const stacks = new Map();
      for (const color of Object.keys(FILL)) {
        tokens[color].forEach((t, i) => {
          if (!positions[color]) { t.g.style.display = "none"; return; }
          t.g.style.display = "";
          const p = rotate(point(color, i, positions[color][i]), turns);
          t.g.dataset.progress = positions[color][i];
          const key = p.join(",");
          if (!stacks.has(key)) stacks.set(key, []);
          stacks.get(key).push({ t, color, i, p });
        });
      }
      const onTop = [];
      for (const stack of stacks.values()) {
        const n = stack.length;
        const cols = n <= 1 ? 1 : n <= 4 ? 2 : 3;
        const rows = Math.ceil(n / cols);
        const scale = n <= 1 ? 1 : n <= 4 ? 0.62 : 0.46;
        stack.forEach(({ t, color, i, p }, k) => {
          const x = p[0] + ((k % cols) - (cols - 1) / 2) * 0.42 * (n > 4 ? 0.8 : 1);
          const y = p[1] + (Math.floor(k / cols) - (rows - 1) / 2) * 0.42 * (n > 4 ? 0.8 : 1);
          t.g.style.transform = `translate(${x}px, ${y}px)`;
          t.body.setAttribute("transform", `scale(${scale})`);
          const can = movable.color === color && movable.list.includes(i);
          t.g.classList.toggle("movable", can);
          if (can) {
            onTop.push(t.g);
            t.g.setAttribute("tabindex", "0");
            t.g.setAttribute("role", "button");
            t.g.setAttribute("aria-label", `Move ${color} token ${i + 1}`);
          } else {
            for (const a of ["tabindex", "role", "aria-label"]) t.g.removeAttribute(a);
          }
        });
      }
      // Movable tokens go last so they receive the tap. Only re-append if needed.
      if (onTop.some((g) => Array.from(layer.children).indexOf(g) < layer.children.length - onTop.length)) {
        onTop.forEach((g) => layer.appendChild(g));
      }
    }

    /** Turn the board so this colour's yard is nearest the player. */
    function setView(viewer) {
      turns = TURNS[viewer];
      base.setAttribute("transform", `rotate(${turns * 90} 7.5 7.5)`);
      for (const [x, y, node] of stars) node.setAttribute("transform", `rotate(${-turns * 90} ${x} ${y})`);
      for (const [color, node] of Object.entries(names)) {
        const [ox, oy] = YARD_ORIGIN[color];
        const [cx, cy] = rotate([ox + 3, oy + 3], turns);
        node.setAttribute("x", cx);
        node.setAttribute("y", cy < 7.5 ? cy - 2.58 : cy + 2.6);
      }
    }

    function labels(byColor) {
      for (const [color, node] of Object.entries(names)) node.textContent = byColor[color] || "";
    }
    const setReturning = (color, i, on) => tokens[color][i].g.classList.toggle("back", on);
    /** A token reached home: rings and stars burst from its triangle. */
    function burst(color) {
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const [x, y] = rotate(HOME_CENTRE[color], turns);
      const g = el(svg, "g", { class: "fx-home", "pointer-events": "none", "aria-hidden": "true" });
      const play = (node, frames, options) => node.animate(frames, { fill: "both", ...options });
      const at = (dx = 0, dy = 0, scale = 1) => `translate(${x + dx}px, ${y + dy}px) scale(${scale})`;
      [FILL[color], "#fff", FILL[color]].forEach((stroke, k) => {
        const ring = el(g, "circle", { r: 1, fill: "none", stroke, "stroke-width": 0.16 });
        play(ring, [{ transform: at(0, 0, 0.2), opacity: 1 }, { transform: at(0, 0, 3), opacity: 0 }],
          { duration: 800, delay: k * 140, easing: "ease-out" });
      });
      const star = (size, fill) => el(g, "text", {
        "font-size": size, "text-anchor": "middle", "dominant-baseline": "central",
        fill, stroke: "#222a", "stroke-width": 0.04,
      }, "★");
      for (let i = 0; i < 12; i++) {
        const angle = (i / 12) * 2 * Math.PI, far = i % 2 ? 2 : 3;
        play(star(0.75, i % 2 ? "#ffd25a" : FILL[color]), [
          { transform: at(0, 0, 0.3), opacity: 1 },
          { transform: at(Math.cos(angle) * far, Math.sin(angle) * far, 1), opacity: 0 },
        ], { duration: 1000, easing: "cubic-bezier(.2,.7,.4,1)" });
      }
      play(star(2.4, "#ffd25a"), [
        { transform: at(0, 0, 0), opacity: 1 },
        { transform: at(0, 0, 1.3), opacity: 1, offset: 0.35 },
        { transform: at(0, 0, 1), opacity: 1, offset: 0.7 },
        { transform: at(0, -1, 1), opacity: 0 },
      ], { duration: 1200 });
      setTimeout(() => g.remove(), 1300);
    }

    return { draw, labels, setReturning, setView, burst };
  }

  return { create, point, corner, TRACK };
})();
