"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const APP_VERSION = new URL(document.currentScript.src).searchParams.get("v");
  const COLORS = ["red", "green", "yellow", "blue"];
  const HEX = { red: "#e5484d", green: "#26a269", yellow: "#eeb01f", blue: "#3478e5" };
  const cap = (s) => s[0].toUpperCase() + s.slice(1);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Storage can throw in private modes, so every access is guarded.
  const store = (kind) => ({
    get(k) { try { return window[kind].getItem(k); } catch { return null; } },
    set(k, v) { try { window[kind].setItem(k, v); } catch { /* ignore */ } },
    del(k) { try { window[kind].removeItem(k); } catch { /* ignore */ } },
  });
  const local = store("localStorage"), tab = store("sessionStorage");

  let ws = null, retry = 0, pongTimer = null, stopped = false;
  let session = null;          // {code, token}
  let pendingRejoin = null;    // {code, token, soft}
  let state = null;            // latest state being shown
  let shown = null;            // token positions currently on screen
  let busy = false, pending = false, mode = "4", og = false, modalDismissed = false;
  let autoDeadline = null, idleSince = null;
  const queue = [];

  /* ---------- connection ---------- */
  function connect() {
    if (stopped || (ws && ws.readyState <= WebSocket.OPEN)) return;
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    const slow = setTimeout(() => banner("Waking up the server… this can take about a minute."), 3000);
    ws.onopen = () => {
      clearTimeout(slow); retry = 0; banner("");
      const r = session ? { ...session, soft: false } : pendingRejoin;
      if (r) send({ type: "rejoin", code: r.code, token: r.token, soft: r.soft });
    };
    ws.onmessage = (e) => receive(JSON.parse(e.data));
    ws.onclose = () => {
      clearTimeout(slow); clearTimeout(pongTimer); ws = null; pending = false;
      if (stopped) return;
      banner("Connection lost. Reconnecting…");
      setTimeout(connect, Math.min(5000, 400 * 2 ** retry++));
    };
  }

  function send(msg) {
    if (!ws || ws.readyState !== WebSocket.OPEN) { toast("Not connected yet."); connect(); return false; }
    ws.send(JSON.stringify(msg));
    return true;
  }

  function ping() {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    ws.send('{"type":"ping"}');
    clearTimeout(pongTimer);
    const socket = ws;
    pongTimer = setTimeout(() => {          // half-open connection: replace it
      if (socket !== ws) return;
      socket.onclose(); socket.onclose = socket.onmessage = socket.onopen = null; socket.close();
    }, 8000);
  }
  setInterval(ping, 25000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { connect(); ping(); } });
  window.addEventListener("online", () => { connect(); ping(); });

  function receive(msg) {
    if (msg.type === "pong") { clearTimeout(pongTimer); return; }
    if (msg.type === "chat") { LudoChat.receive(msg); return; }
    if (msg.type === "welcome") {
      LudoChat.welcome(msg);
      session = { code: msg.code, token: msg.token };
      pendingRejoin = null;
      tab.set("ludo:" + msg.code, msg.token);
      local.set("ludo:" + msg.code, msg.token);
      history.replaceState(null, "", "/?room=" + msg.code);
    } else if (msg.type === "state") {
      // A tab left open across an update would keep running old code: reload it once.
      if (msg.app !== APP_VERSION && tab.get("ludo:reloaded") !== msg.app) {
        tab.set("ludo:reloaded", msg.app);
        location.reload();
        return;
      }
      queue.push(msg); pump();
    } else if (msg.type === "error") {
      onError(msg);
    } else if (msg.type === "replaced") {
      stopped = true;
      banner("This seat was opened in another tab. Refresh to take it back.");
    } else if (msg.type === "kicked") {
      forget(); goHome("The host removed you from the room.");
    } else if (msg.type === "left") {
      forget(); goHome();
    }
  }

  function onError(msg) {
    if (msg.code === "chat") { toast(msg.message); return; }   // no effect on the game
    pending = false;
    const wasRejoin = pendingRejoin || (session && ["no_room", "bad_token"].includes(msg.code));
    if (wasRejoin && ["no_room", "bad_token", "seat_in_use"].includes(msg.code)) {
      const code = (pendingRejoin || session).code;
      if (msg.code !== "seat_in_use") forget(code);
      pendingRejoin = session = null;
      if (msg.code === "no_room") goHome(msg.message);
      else showHome(code);
      return;
    }
    toast(msg.message);
    if (state) render();
  }

  function forget(code = session && session.code) {
    if (code) { tab.del("ludo:" + code); local.del("ludo:" + code); }
  }

  function goHome(message) {
    session = pendingRejoin = state = shown = null;
    LudoChat.reset();
    queue.length = 0;
    history.replaceState(null, "", "/");
    showHome(null);
    if (message) toast(message, 6000);
  }

  /* ---------- screens ---------- */
  function show(id) {
    for (const s of ["home", "lobby", "game"]) $(s).hidden = s !== id;
    $("chooser").hidden = true;
    if (id !== "game") { $("modal").hidden = true; LudoChat.close(); }
  }

  function showHome(inviteCode) {
    show("home");
    $("inviteBox").hidden = !inviteCode;
    $("createBox").hidden = !!inviteCode;
    $("inviteCode").textContent = inviteCode || "";
    $("homeSub").textContent = inviteCode
      ? "You've been invited! Enter your name to join."
      : "Play online. No account, nothing to install.";
  }

  /* ---------- incoming state, with animation ---------- */
  async function pump() {
    if (busy) return;
    busy = true;
    while (queue.length) {
      const msg = queue.shift();
      try { await apply(msg); } catch (err) { console.error(err); }
    }
    busy = false;
  }

  async function apply(msg) {
    const prev = state;
    state = msg;
    pending = false;
    $("chooser").hidden = true;
    const room = msg.room, game = room.game;
    autoDeadline = room.autoIn == null ? null : Date.now() + room.autoIn * 1000;
    idleSince = Date.now() - room.idleFor * 1000;
    notifyPresence(prev, msg);

    if (!game) { shown = null; show("lobby"); renderLobby(); return; }
    const fresh = !shown || $("game").hidden || msg.events.some((e) => e.type === "start");
    show("game");
    if (fresh) { shown = copy(game.tokens); modalDismissed = false; }
    const animate = !document.hidden && queue.length < 3 && !fresh;

    renderPlayers();
    if (!$("die").closest(".seat")) placeDie(game.turn);
    for (const ev of msg.events) {
      if (ev.type === "roll") {
        placeDie(ev.color);
        $("die").classList.remove("ready");
        $("die").disabled = true;
        paint();
        if (animate) { LudoSound.play("roll"); await tumble(ev.value); } else face(ev.value);
        setText("turnText", `${nameOf(ev.color)} rolled ${ev.value}`);
      } else if (ev.type === "move") {
        const group = [ev.token];
        if (ev.pair) {
          const other = msg.events[msg.events.indexOf(ev) + 1];
          if (other && other.type === "move" && other.pair && other.color === ev.color) group.push(other.token);
          else if (msg.events[msg.events.indexOf(ev) - 1]?.type === "move") continue;   // already shown
        }
        const put = (p) => { for (const t of group) shown[ev.color][t] = p; };
        if (animate) {
          const steps = [];
          if (ev.from < 0) steps.push(0);
          else for (let p = ev.from + 1; p <= ev.to; p++) steps.push(p);
          for (const p of steps) { put(p); paint(); LudoSound.play("step"); await sleep(150); }
        } else put(ev.to);
      } else if (ev.type === "capture") {
        toast(`💥 ${nameOf(ev.by)} captured ${nameOf(ev.color)}'s token!`);
        if (animate) {
          LudoSound.play("capture");
          if (ev.color === me().color) LudoSound.buzz("captured");
          else if (ev.by === me().color) LudoSound.buzz("capture");
        }
        board.setReturning(ev.color, ev.token, true);
        shown[ev.color][ev.token] = -1;
        paint();
        if (animate) await sleep(600);
        board.setReturning(ev.color, ev.token, false);
      } else if (ev.type === "home") {
        // A pair arriving together is celebrated once.
        const before = msg.events[msg.events.indexOf(ev) - 1];
        if (before?.type === "home" && before.color === ev.color) continue;
        toast(`🏠 ${nameOf(ev.color)} got a token home`);
        if (animate) {
          LudoSound.play("home");
          LudoSound.buzz(ev.color === me().color ? "home" : "otherHome");
          board.burst(ev.color);
          await sleep(1100);          // let it finish before the game moves on
        }
      } else if (ev.type === "forfeit") {
        toast(`Three sixes in a row! ${nameOf(ev.color)} loses the turn.`);
        if (animate) { LudoSound.play("nope"); await sleep(700); }
      } else if (ev.type === "nomove") {
        toast(`${nameOf(ev.color)}: no move with ${ev.value}${ev.value === 6 ? ", so no extra roll" : ""}`);
        if (animate) { LudoSound.play("nope"); await sleep(700); }
      } else if (ev.type === "win") {
        modalDismissed = false;
        LudoSound.play("win");
        LudoFx.confetti(ev.colors);
        if (ev.colors.includes(me().color)) LudoSound.buzz("win");
      }
    }
    shown = copy(game.tokens);
    // Let everyone read the number before the dice travels to the next player.
    const roller = msg.events.find((e) => e.type === "roll" || e.type === "move");
    if (animate && roller && roller.color !== game.turn && game.phase === "roll" &&
        !msg.events.some((e) => e.type === "nomove" || e.type === "forfeit")) await sleep(500);
    render();
    // Tell the player when the dice has just arrived (not after their own bonus roll).
    const wasMine = !fresh && prev?.room.game && prev.room.game.turn === me().color;
    const isMine = game.phase === "roll" && game.turn === me().color;
    const started = msg.events.some((e) => e.type === "start");
    if (isMine && (started || (!wasMine && msg.events.length))) { LudoSound.play("turn"); LudoSound.buzz("turn"); }
    document.body.dataset.version = msg.version;   // lets tests wait for the screen
  }

  const paint = (movable) => board.draw(shown, movable, state.room.game.og);
  const copy = (tokens) => Object.fromEntries(Object.entries(tokens).map(([c, t]) => [c, [...t]]));
  const me = () => state.room.players.find((p) => p.id === state.you);
  const playerOf = (color) => state.room.players.find((p) => p.color === color);
  const nameOf = (color) => (playerOf(color) ? playerOf(color).name : cap(color));
  const isHost = () => state.room.hostId === state.you;
  const setText = (id, text) => { $(id).textContent = text; };

  function notifyPresence(prev, next) {
    if (!prev || prev.room.code !== next.room.code) return;
    for (const p of next.room.players) {
      if (p.id === next.you) continue;
      const old = prev.room.players.find((o) => o.id === p.id);
      if (!old) toast(`${p.name} joined`);
      else if (p.left && !old.left) toast(`${p.name} left. The server will play their turns.`);
      else if (!p.connected && old.connected && !p.left) toast(`${p.name} disconnected`);
      else if (p.connected && !old.connected) toast(`${p.name} is back`);
    }
  }

  function render() {
    if (!state.room.game) return renderLobby();
    renderGame();
  }

  /* ---------- lobby ---------- */
  function renderLobby() {
    const room = state.room, mine = me(), host = isHost();
    setText("lobbyCode", room.code);
    $("invite").value = `${location.origin}/?room=${room.code}`;
    const items = [];
    for (let i = 0; i < room.size; i++) {
      const p = room.players[i];
      const li = document.createElement("li");
      if (p) li.className = "c-" + p.color;
      const name = document.createElement("span");
      name.className = "pname";
      name.textContent = p ? p.name + (p.id === state.you ? " (you)" : "") : "Waiting for a friend…";
      const tag = document.createElement("span");
      tag.className = "tag";
      if (p) {
        const isH = p.id === room.hostId;
        tag.textContent = !p.connected ? "disconnected" : isH ? "host" : p.ready ? "ready ✓" : "not ready";
        tag.classList.add(!p.connected ? "bad" : p.ready || isH ? "ok" : "wait");
      }
      li.append(name, tag);
      if (p && host && p.id !== state.you) {
        const x = document.createElement("button");
        x.className = "btn small"; x.textContent = "✕"; x.title = "Remove " + p.name;
        x.onclick = () => send({ type: "kick", playerId: p.id });
        li.append(x);
      }
      items.push(li);
    }
    $("seats").replaceChildren(...items);

    $("colorPick").replaceChildren(...COLORS.map((c) => {
      const b = document.createElement("button");
      b.className = "c-" + c + (mine.color === c ? " on" : "");
      b.title = cap(c); b.setAttribute("aria-label", cap(c));
      b.disabled = room.players.some((p) => p.color === c && p.id !== mine.id);
      b.onclick = () => send({ type: "color", color: c });
      return b;
    }));
    setText("teamHint", room.mode === "team" ? "— teams: Red + Yellow vs Green + Blue" : "");

    for (const b of $("lobbyMode").children) {
      b.classList.toggle("on", b.dataset.mode === room.mode);
      const size = b.dataset.mode === "team" ? 4 : +b.dataset.mode;
      b.disabled = !host || size < room.players.length;
    }
    $("optBonus").checked = room.bonusRolls;
    $("optBonus").disabled = !host;
    for (const b of $("lobbyRules").children) {
      b.classList.toggle("on", (b.dataset.og === "1") === room.og);
      b.disabled = !host;
    }
    $("lobbyNote").hidden = !room.og;

    $("startBtn").hidden = !host;
    $("startBtn").disabled = !!room.startProblem;
    $("readyBtn").hidden = host;
    $("readyBtn").textContent = mine.ready ? "Ready ✓ (tap to undo)" : "I'm ready";
    setText("lobbyStatus", room.startProblem ||
      (host ? "Everyone is ready. Start when you like!" : "Waiting for the host to start…"));
  }

  /* ---------- game ---------- */
  const board = LudoBoard.create($("board"), (index) => {
    if (pending || busy) return;
    const game = state.room.game;
    const tokens = game.tokens[game.mover];
    // Either token of a stacked pair may be tapped.
    const solo = game.legal.includes(index);
    if (!game.pairs.includes(index)) {
      const stacked = game.og && tokens[index] >= 0 && tokens.filter((p) => p === tokens[index]).length > 1;
      if (stacked && game.dice % 2 === 0) toast("The pair can't move together this time, so one token moves.");
      return sendMove(index, false);
    }
    $("pickPair").textContent = `Move both together (${game.dice / 2} each)`;
    $("pickPair").onclick = () => sendMove(index, true);
    $("pickSolo").hidden = !solo;
    $("pickSolo").textContent = `Move one token (${game.dice})`;
    $("pickSolo").onclick = () => sendMove(index, false);
    $("chooser").hidden = false;
  });

  function sendMove(token, pair) {
    $("chooser").hidden = true;
    if (!pending && !busy) pending = send({ type: "move", token, pair });
  }

  function face(value) {
    const on = { 1: [4], 2: [2, 6], 3: [2, 4, 6], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8] }[value] || [];
    $("die").replaceChildren(...Array.from({ length: 9 }, (_, i) => {
      const cell = document.createElement(on.includes(i) ? "i" : "span");
      return cell;
    }));
    $("die").dataset.value = value || "";
  }

  async function tumble(value) {
    const die = $("die");
    die.classList.remove("rolling"); void die.offsetWidth; die.classList.add("rolling");
    for (let i = 0; i < 5; i++) { face(1 + Math.floor(Math.random() * 6)); await sleep(90); }  // cosmetic only
    face(value);
    die.classList.remove("rolling");
    await sleep(150);
  }

  const seats = {};            // one persistent panel per screen corner
  for (const corner of ["tl", "tr", "bl", "br"]) {
    const li = document.createElement("li");
    const who = document.createElement("div"), name = document.createElement("span");
    const tag = document.createElement("span"), dock = document.createElement("div");
    who.className = "who"; name.className = "pname"; tag.className = "tag"; dock.className = "dock";
    who.append(name, tag);
    li.append(dock, who);
    li.dataset.corner = corner;
    li.className = "seat empty";
    $("players").append(li);
    seats[corner] = { li, name, tag, dock };
  }

  function renderPlayers() {
    const room = state.room, game = room.game, viewer = me().color;
    setText("gameCode", room.code);
    $("ogBadge").hidden = !game.og;
    board.setView(viewer);
    const used = new Set();
    for (const color of game.colors) {
      const p = playerOf(color), corner = LudoBoard.corner(color, viewer), seat = seats[corner];
      used.add(corner);
      seat.li.className = `seat c-${color}` + (seat.dock.contains($("die")) && game.phase !== "over" ? " active" : "");
      seat.li.dataset.color = color;
      seat.name.textContent = nameOf(color) + (p && p.id === state.you ? " (you)" : "");
      seat.tag.className = "tag";
      const place = game.ranking.indexOf(color);
      if (p && p.left) { seat.tag.textContent = "left"; seat.tag.classList.add("bad"); }
      else if (p && !p.connected) { seat.tag.textContent = "offline"; seat.tag.classList.add("bad"); }
      else if (place >= 0) seat.tag.textContent = ["1st 🏆", "2nd", "3rd", "4th"][place];
      else seat.tag.textContent = `${game.tokens[color].filter((t) => t === 56).length}/4 home`;
    }
    for (const [corner, seat] of Object.entries(seats)) {
      if (!used.has(corner)) { seat.li.className = "seat empty"; delete seat.li.dataset.color; }
    }
    board.labels(Object.fromEntries(game.colors.map((c) => [c, nameOf(c)])));
  }

  /** Move the dice to this colour's seat and light that seat up. */
  function placeDie(color) {
    const die = $("die"), seat = seats[LudoBoard.corner(color, me().color)];
    if (die.parentNode !== seat.dock) seat.dock.append(die);
    die.classList.remove("c-red", "c-green", "c-yellow", "c-blue");
    die.classList.add("c-" + color);
    for (const s of Object.values(seats)) s.li.classList.toggle("active", s === seat && state.room.game.phase !== "over");
  }

  function renderGame() {
    const room = state.room, game = room.game, mine = me();
    renderPlayers();
    const over = game.phase === "over";
    const myTurn = !over && game.turn === mine.color;
    paint(myTurn && game.phase === "move"
      ? { color: game.mover, list: [...new Set([...game.legal, ...game.pairs])] } : undefined);
    face(game.dice);
    const die = $("die");
    die.disabled = !(myTurn && game.phase === "roll");
    die.classList.toggle("ready", !die.disabled);
    $("controls").className = "controls c-" + game.turn;
    placeDie(game.turn);

    const who = nameOf(game.turn);
    setText("turnText", over ? "Game over" : myTurn ? `Your turn (${cap(mine.color)})` : `${who}'s turn`);
    let hint = "";
    if (myTurn && game.phase === "roll") hint = "Tap the dice to roll.";
    else if (myTurn) hint = `You rolled ${game.dice}. Tap a highlighted token.` +
      (game.pairs.length ? " Tap your stacked pair to move both." : "");
    else if (!over) hint = game.phase === "move" ? `Rolled ${game.dice}, choosing a token…` : "Waiting for them to roll…";
    if (myTurn && game.mover !== game.turn) hint += " (You're moving your partner's tokens.)";
    $("hint").dataset.base = hint;
    tickHint();

    $("results").hidden = !game.winners.length;
    renderModal();
  }

  function tickHint() {
    if (!state || !state.room.game) return;
    const room = state.room, game = room.game;
    const over = game.phase === "over";
    let hint = $("hint").dataset.base || "";
    const current = over ? null : playerOf(game.turn);
    if (current && !current.connected && autoDeadline) {
      const s = Math.max(0, Math.ceil((autoDeadline - Date.now()) / 1000));
      hint = `${current.name} is ${current.left ? "gone" : "offline"}. Playing for them in ${s}s.`;
    }
    setText("hint", hint);
    $("nudge").hidden = !(current && current.connected && current.id !== state.you && isHost() &&
      Date.now() - idleSince > room.nudgeAfter * 1000);
  }
  setInterval(tickHint, 1000);

  function renderModal() {
    const game = state.room.game;
    if (!game.winners.length) { $("modal").hidden = true; return; }
    const team = game.teamMode;
    setText("winTitle", team
      ? `${game.winners.map(nameOf).join(" & ")} win!`
      : game.winners.includes(me().color) ? "You win! 🎉" : `${nameOf(game.winners[0])} wins!`);
    $("ranking").replaceChildren(...game.ranking.map((c) => {
      const li = document.createElement("li");
      li.textContent = `${nameOf(c)} (${cap(c)})`;
      li.style.color = HEX[c];
      return li;
    }));
    const host = isHost();
    $("again").hidden = $("toLobby").hidden = !host;
    $("again").disabled = state.room.players.some((p) => p.left);
    setText("winNote", [
      game.phase !== "over" ? "The others can keep playing for the next places." : "",
      host ? "" : "The host can start a rematch.",
    ].join(" ").trim());
    $("modal").hidden = modalDismissed;
  }

  /* ---------- helpers ---------- */
  function toast(text, ms = 2600) {
    const t = document.createElement("div");
    t.className = "toast";
    t.textContent = text;
    $("toasts").append(t);
    while ($("toasts").children.length > 3) $("toasts").firstChild.remove();
    setTimeout(() => t.remove(), ms);
  }

  function banner(text) { $("banner").textContent = text; $("banner").hidden = !text; }

  async function copyLink() {
    const link = `${location.origin}/?room=${state.room.code}`;
    try {
      await navigator.clipboard.writeText(link);
    } catch {
      const area = document.createElement("textarea");
      area.value = link; document.body.append(area); area.select();
      const ok = document.execCommand("copy");
      area.remove();
      if (!ok) { window.prompt("Copy this link:", link); return; }
    }
    toast("Invitation link copied");
  }

  function playerName() {
    const name = $("name").value.trim();
    if (!name) { toast("Please enter your name first."); $("name").focus(); return null; }
    local.set("ludo:name", name);
    return name;
  }

  function join(code) {
    const name = playerName();
    if (name) send({ type: "join", code, name });
  }

  /* ---------- wiring ---------- */
  $("modeSeg").onclick = (e) => {
    if (!e.target.dataset.mode) return;
    mode = e.target.dataset.mode;
    for (const b of $("modeSeg").children) b.classList.toggle("on", b === e.target);
  };
  $("ruleSeg").onclick = (e) => {
    if (!e.target.dataset.og) return;
    og = e.target.dataset.og === "1";
    for (const b of $("ruleSeg").children) b.classList.toggle("on", b === e.target);
    $("ogNote").hidden = !og;
    listRules();
  };
  $("lobbyRules").onclick = (e) => { if (e.target.dataset.og) send({ type: "settings", og: e.target.dataset.og === "1" }); };
  $("pickCancel").onclick = () => { $("chooser").hidden = true; };
  $("create").onclick = () => { const name = playerName(); if (name) send({ type: "create", mode, og, name }); };
  $("joinForm").onsubmit = (e) => {
    e.preventDefault();
    const code = $("code").value.trim().toUpperCase();
    if (code.length !== 6) return toast("Room codes have 6 characters.");
    join(code);
  };
  $("joinInvite").onclick = () => join($("inviteCode").textContent);
  $("notThis").onclick = () => goHome();
  $("name").onkeydown = (e) => {
    if (e.key === "Enter") ($("inviteBox").hidden ? $("create") : $("joinInvite")).click();
  };
  function showToggle(id, kind, icons, label) {
    const button = $(id), on = LudoSound.isOn(kind);
    button.textContent = icons[on ? 0 : 1];
    button.title = `${label} ${on ? "on" : "off"}`;
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", on);
  }
  const showSound = () => showToggle("soundBtn", "sound", ["🔊", "🔇"], "Sound");
  const showVibrate = () => showToggle("vibrateBtn", "vibrate", ["📳", "📴"], "Vibration");
  showSound(); showVibrate();
  // Only offer vibration on touch devices whose browser supports it.
  $("vibrateBtn").hidden = !(LudoSound.canVibrate && matchMedia("(pointer: coarse)").matches);
  $("soundBtn").onclick = () => { LudoSound.toggle("sound"); showSound(); };
  $("vibrateBtn").onclick = () => { LudoSound.toggle("vibrate"); showVibrate(); };
  $("copy").onclick = $("gameCopy").onclick = copyLink;
  $("invite").onfocus = (e) => e.target.select();
  if (navigator.share) {
    $("share").hidden = false;
    $("share").onclick = () => navigator.share({ title: "Play Ludo with me", url: $("invite").value }).catch(() => {});
  }
  $("lobbyMode").onclick = (e) => { if (e.target.dataset.mode) send({ type: "settings", mode: e.target.dataset.mode }); };
  $("optBonus").onchange = (e) => send({ type: "settings", bonusRolls: e.target.checked });
  $("readyBtn").onclick = () => send({ type: "ready", ready: !me().ready });
  $("startBtn").onclick = () => send({ type: "start" });
  $("leaveLobby").onclick = () => send({ type: "leave" });
  $("leaveGame").onclick = () => {
    if (confirm("Leave this game? Your seat will be played automatically.")) send({ type: "leave" });
  };
  $("die").onclick = () => {
    if (pending || busy) return;
    pending = send({ type: "roll" });
    if (pending) { $("die").disabled = true; $("die").classList.remove("ready"); }
  };
  $("nudge").onclick = () => send({ type: "nudge" });
  $("again").onclick = () => send({ type: "rematch" });
  $("toLobby").onclick = () => send({ type: "lobby" });
  $("closeModal").onclick = () => { modalDismissed = true; $("modal").hidden = true; };
  $("results").onclick = () => { modalDismissed = false; renderModal(); };

  const RULES = [
    "Roll a 6 to bring a token out. A 6 gives another roll.",
    "Three 6s in a row: the third is cancelled and your turn ends.",
    "Land on an opponent to send it back to its yard. Star and start squares are safe.",
    "A capture or reaching home earns a bonus roll (optional).",
    "You need the exact number to finish. You must move if you can.",
    "2 vs 2: partners sit opposite and never capture each other. When you finish, you roll for your partner.",
  ];
  const OG_RULES = [
    "OG Mode: two of your tokens on a square that is not a star or start square form a block.",
    "OG Mode: opponents can't jump a block. They must land exactly on it, then may pass later.",
    "OG Mode: with an even roll, two stacked tokens may move together, half the roll each.",
    "OG Mode: a block is captured only by two opposing tokens.",
  ];
  function listRules() {
    const rules = og ? [...RULES, ...OG_RULES] : RULES;
    $("rulesList").replaceChildren(...rules.map((r) => Object.assign(document.createElement("li"), { textContent: r })));
  }
  listRules();

  LudoChat.init(send, toast);

  /* ---------- start ---------- */
  $("name").value = local.get("ludo:name") || "";
  const invite = (new URLSearchParams(location.search).get("room") || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 6);
  if (invite) {
    const mineTab = tab.get("ludo:" + invite), saved = mineTab || local.get("ludo:" + invite);
    if (saved) pendingRejoin = { code: invite, token: saved, soft: !mineTab };
  }
  showHome(invite || null);
  connect();
  fetch("/healthz").then((r) => r.json())
    .then((info) => setText("version", "Version " + info.version))
    .catch(() => {});
})();
