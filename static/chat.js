"use strict";
/* In-match chat. Two separate things:
   - emoji pop-ups (bottom left) that appear beside the sender's court;
   - the chat (bottom right): quick texts, typing, voice messages and replies.
   All text is inserted with textContent, never as HTML. */
const LudoChat = (() => {
  const $ = (id) => document.getElementById(id);
  // How each emoji moves; which ones exist is decided by the server.
  const MOTION = { laugh: "shake", cool: "bounce", cry: "sway", angry: "shake",
                   party: "spin", clap: "beat", fire: "beat", shock: "zoom" };
  const MAX_SECONDS = 15, SWIPE = 48;
  let send = () => false, toast = () => {}, catalog = { stickers: {}, quick: [] };
  let me = null, room = null, token = null;
  let unread = 0, lastId = 0, replyTo = null, recording = null, asking = false, playing = null;
  const clips = new Map();               // voice clip id -> Promise of an object URL

  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const sticker = (name) =>
    make("span", "sticker " + (MOTION[name] || "beat"), catalog.stickers[name] || "🙂");
  const preview = (msg) => (msg.kind === "voice" ? "🎤 Voice message" : msg.value.slice(0, 60));

  /* ---------- opening and closing ---------- */
  function badge() {
    $("chatCount").textContent = unread > 9 ? "9+" : unread || "";
    $("chatCount").hidden = !unread;
  }
  const isOpen = () => !$("chatPanel").hidden;
  function closeEmoji() { $("emojiPanel").hidden = true; }
  function close() {
    $("chatPanel").hidden = true;
    closeEmoji();
    stopRecording(false);
    setReply(null);
  }
  function open() {
    closeEmoji();
    $("chatPanel").hidden = false;
    unread = 0; badge();
    scrollToEnd();
  }
  const scrollToEnd = () => { $("chatLog").scrollTop = $("chatLog").scrollHeight; };

  /* ---------- replying ---------- */
  function setReply(msg) {
    replyTo = msg;
    $("replyBar").hidden = !msg;
    if (!msg) return;
    $("replyName").textContent = "Replying to " + (msg.playerId === me ? "yourself" : msg.name);
    $("replyText").textContent = preview(msg);
  }

  /** Drag a message to the right (finger or mouse) to reply to it. */
  function swipeable(row, msg) {
    let start = null, dx = 0;
    const settle = () => { start = null; dx = 0; row.style.transform = ""; row.classList.remove("armed"); };
    row.addEventListener("pointerdown", (e) => {
      if (!e.target.closest("button")) start = { x: e.clientX, y: e.clientY, id: e.pointerId };
    });
    row.addEventListener("pointermove", (e) => {
      if (!start || e.pointerId !== start.id) return;
      const x = e.clientX - start.x, y = e.clientY - start.y;
      if (!dx && (Math.abs(y) > 10 && Math.abs(y) > x)) return settle();    // scrolling
      if (x < 8 && !dx) return;
      if (!dx) row.setPointerCapture(e.pointerId);
      dx = Math.max(0.1, Math.min(x, 80));
      row.style.transform = `translateX(${dx}px)`;
      row.classList.toggle("armed", dx >= SWIPE);
    });
    row.addEventListener("pointerup", () => {
      if (dx >= SWIPE) { setReply(msg); LudoSound.buzz("turn"); $("chatText").focus({ preventScroll: true }); }
      settle();
    });
    row.addEventListener("pointercancel", settle);
  }

  /* ---------- voice playback ---------- */
  function loadClip(clip) {
    if (!clips.has(clip)) {
      const request = fetch(`/voice/${room}/${clip}`, { headers: { "X-Seat-Token": token } })
        .then((r) => { if (!r.ok) throw new Error(r.status); return r.blob(); })
        .then((blob) => URL.createObjectURL(blob));
      request.catch(() => clips.delete(clip));
      clips.set(clip, request);
    }
    return clips.get(clip);
  }

  function voiceButton(msg) {
    const button = make("button", "voice");
    button.type = "button";
    const icon = make("span", "voice-icon", "▶"), wave = make("span", "wave");
    for (let i = 0; i < 14; i++) {
      const bar = make("i");
      bar.style.height = 5 + ((msg.id * 7 + i * 5) % 13) + "px";      // decorative
      wave.append(bar);
    }
    button.append(icon, wave, make("span", "secs", `0:${String(msg.seconds).padStart(2, "0")}`));
    button.setAttribute("aria-label", `Play voice message, ${msg.seconds} seconds`);
    const idle = () => { icon.textContent = "▶"; button.classList.remove("playing"); };
    button.onclick = async () => {
      const mine = playing && playing.button === button;
      if (playing) { playing.audio.pause(); playing.idle(); playing = null; }
      if (mine) return;
      const audio = new Audio();
      playing = { audio, button, idle };
      icon.textContent = "■"; button.classList.add("playing");
      audio.onended = () => { idle(); playing = null; };
      try {
        audio.src = await loadClip(msg.value);
        await audio.play();
      } catch {
        idle(); playing = null;
        toast("This voice message can't be played here.");
      }
    };
    return button;
  }

  /* ---------- voice recording ---------- */
  function recorderType() {
    // AAC plays on the widest range of phones, so prefer it where it can be recorded.
    return ["audio/mp4;codecs=mp4a.40.2", "audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"]
      .find((type) => window.MediaRecorder && MediaRecorder.isTypeSupported(type));
  }

  async function startRecording() {
    if (recording || asking) return;
    const type = recorderType();
    if (!type || !navigator.mediaDevices?.getUserMedia) return toast("Voice messages aren't supported in this browser.");
    let stream;
    asking = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      return toast("Allow microphone access to send voice messages.");
    } finally {
      asking = false;
    }
    const stop = () => stream.getTracks().forEach((t) => t.stop());
    if (!isOpen()) return stop();            // closed while the browser was asking
    let recorder;
    try {
      recorder = new MediaRecorder(stream, { mimeType: type, audioBitsPerSecond: 32000 });
    } catch {
      stop();
      return toast("Couldn't start recording.");
    }
    const parts = [], began = Date.now(), reply = replyTo, code = room, seat = token;
    const current = recording = { recorder, keep: false };
    recorder.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
    recorder.onstop = () => {
      stop();
      clearInterval(current.timer);
      LudoSound.quiet(false);
      if (recording === current) recording = null;
      showRecording(false);
      if (!current.keep || !parts.length) return;
      const seconds = Math.max(1, Math.round((Date.now() - began) / 1000));
      upload(new Blob(parts, { type: type.split(";")[0] }), seconds, reply, code, seat);
    };
    const tick = () => {
      const seconds = Math.floor((Date.now() - began) / 1000);
      $("recTime").textContent = `0:${String(Math.min(seconds, MAX_SECONDS)).padStart(2, "0")}`;
      if (seconds >= MAX_SECONDS) stopRecording(true);
    };
    LudoSound.quiet(true);                   // keep game sounds out of the recording
    if (playing) { playing.audio.pause(); playing.idle(); playing = null; }
    recorder.start();
    current.timer = setInterval(tick, 200);
    showRecording(true);
    tick();
  }

  function stopRecording(keep) {
    if (!recording || recording.recorder.state === "inactive") return;
    recording.keep = keep;
    recording.recorder.stop();
  }

  function showRecording(on) {
    $("recBar").hidden = !on;
    $("chatForm").hidden = on;
  }

  async function upload(blob, seconds, reply, code, seat) {
    const headers = { "X-Seat-Token": seat, "Content-Type": blob.type, "X-Duration": seconds };
    if (reply) headers["X-Reply-To"] = reply.id;
    try {
      const response = await fetch(`/voice/${code}`, { method: "POST", headers, body: blob });
      if (!response.ok) {
        const info = await response.json().catch(() => ({}));
        return toast(info.detail || "The voice message wasn't sent.");
      }
      setReply(null);
    } catch {
      toast("The voice message wasn't sent. Check your connection.");
    }
  }

  /* ---------- messages ---------- */
  function add(msg) {
    if (msg.id <= lastId) return false;
    lastId = msg.id;
    if (msg.kind === "sticker") return true;          // pop-up only
    const row = make("li", "c-" + msg.color + (msg.playerId === me ? " mine" : ""));
    row.dataset.id = msg.id;
    const card = make("div", "msg");
    if (msg.playerId !== me) card.append(make("b", "", msg.name));
    if (msg.reply) {
      const quote = make("button", "quote c-" + msg.reply.color);
      quote.type = "button";
      quote.append(make("b", "", msg.reply.playerId === me ? "You" : msg.reply.name),
                   make("span", "", msg.reply.text));
      quote.onclick = () => {
        const original = $("chatLog").querySelector(`li[data-id="${msg.reply.id}"]`);
        if (!original) return;
        original.scrollIntoView({ block: "nearest" });
        original.classList.remove("flash"); void original.offsetWidth; original.classList.add("flash");
      };
      card.append(quote);
    }
    card.append(msg.kind === "voice" ? voiceButton(msg) : make("span", "text", msg.value));
    const replyButton = make("button", "reply-btn", "↩");     // for mouse and keyboard users
    replyButton.type = "button"; replyButton.title = "Reply";
    replyButton.setAttribute("aria-label", "Reply to " + msg.name);
    replyButton.onclick = () => { setReply(msg); $("chatText").focus({ preventScroll: true }); };
    row.append(card, replyButton);
    swipeable(row, msg);
    $("chatLog").append(row);
    while ($("chatLog").children.length > 30) $("chatLog").firstChild.remove();
    scrollToEnd();
    if (msg.kind === "voice") loadClip(msg.value).catch(() => {});
    return true;
  }

  /** A short-lived bubble beside the sender's court. */
  function bubble(msg) {
    const seat = document.querySelector(`.seat[data-color="${msg.color}"]`);
    if (!seat || $("game").hidden) return;
    seat.querySelector(".bubble")?.remove();
    const big = msg.kind === "sticker";
    const node = make("div", "bubble" + (big ? " big" : ""));
    node.append(big ? sticker(msg.value) : make("span", "", preview(msg)));
    seat.append(node);
    setTimeout(() => node.remove(), 3500);
  }

  function receive(msg) {
    if (!add(msg)) return;
    bubble(msg);
    if (msg.playerId === me) return;
    LudoSound.play("chat");
    if (msg.kind !== "sticker" && !isOpen()) { unread++; badge(); }
  }

  function post(kind, value) {
    const msg = { type: "chat", kind, value };
    if (replyTo && kind !== "sticker") msg.replyTo = replyTo.id;
    if (!send(msg)) return false;
    if (kind !== "sticker") setReply(null);
    return true;
  }

  /** Called on every (re)join with the server's catalogue and recent messages. */
  function welcome(msg) {
    if (room !== msg.code) reset();
    room = msg.code; token = msg.token; me = msg.playerId;
    catalog = msg.chat;
    msg.chat.history.forEach(add);
    $("stickers").replaceChildren(...Object.keys(catalog.stickers).map((name) => {
      const b = make("button");
      b.type = "button"; b.dataset.sticker = name; b.title = name;
      b.append(sticker(name));
      b.onclick = () => { if (post("sticker", name)) closeEmoji(); };
      return b;
    }));
    $("quick").replaceChildren(...catalog.quick.map((text) => {
      const b = make("button", "", text);
      b.type = "button";
      b.onclick = () => post("quick", text);
      return b;
    }));
  }

  function reset() {
    unread = 0; lastId = 0; room = token = null;
    for (const url of clips.values()) url.then(URL.revokeObjectURL, () => {});
    clips.clear();
    $("chatLog").replaceChildren();
    close(); badge();
  }

  function init(sender, notify) {
    send = sender; toast = notify;
    $("chatBtn").onclick = () => (isOpen() ? close() : open());
    $("chatClose").onclick = close;
    $("emojiBtn").onclick = () => {
      const show = $("emojiPanel").hidden;
      close();
      $("emojiPanel").hidden = !show;
      if (show) {
        // Sit just above the button, wherever the layout has put it.
        const top = $("emojiBtn").getBoundingClientRect().top;
        $("emojiPanel").style.bottom = `${Math.max(8, window.innerHeight - top + 8)}px`;
      }
    };
    document.addEventListener("pointerdown", (e) => {
      if (!e.target.closest("#emojiPanel, #emojiBtn")) closeEmoji();
    });
    $("chatForm").onsubmit = (e) => {
      e.preventDefault();
      const text = $("chatText").value.trim();
      if (text && post("text", text)) $("chatText").value = "";
    };
    $("micBtn").onclick = startRecording;
    $("recSend").onclick = () => stopRecording(true);
    $("recCancel").onclick = () => stopRecording(false);
    $("replyCancel").onclick = () => setReply(null);
    // Keep the panel above the on-screen keyboard (iOS does not resize the page).
    const view = window.visualViewport;
    if (view) {
      const lift = () => {
        const hidden = Math.max(0, window.innerHeight - view.height - view.offsetTop);
        document.documentElement.style.setProperty("--keyboard", hidden + "px");
      };
      view.addEventListener("resize", lift);
      view.addEventListener("scroll", lift);
    }
  }

  return { init, welcome, receive, reset, close };
})();
