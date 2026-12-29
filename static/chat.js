"use strict";
/* In-match chat: animated emoji stickers, quick texts and typed messages.
   All text is inserted with textContent, never as HTML. */
const LudoChat = (() => {
  const $ = (id) => document.getElementById(id);
  // How each sticker moves; which stickers exist is decided by the server.
  const MOTION = { laugh: "shake", cool: "bounce", cry: "sway", angry: "shake",
                   party: "spin", clap: "beat", fire: "beat", shock: "zoom" };
  let send = () => false, catalog = { stickers: {}, quick: [] }, me = null;
  let unread = 0, lastId = 0, room = null;

  function sticker(name) {
    const span = document.createElement("span");
    span.className = "sticker " + (MOTION[name] || "beat");
    span.textContent = catalog.stickers[name] || "🙂";
    return span;
  }

  function body(msg) {
    if (msg.kind === "sticker") return sticker(msg.value);
    const span = document.createElement("span");
    span.textContent = msg.value;
    return span;
  }

  function badge() {
    $("chatCount").textContent = unread > 9 ? "9+" : unread || "";
    $("chatCount").hidden = !unread;
  }

  function isOpen() { return !$("chatPanel").hidden; }
  function close() { $("chatPanel").hidden = true; }
  function open() {
    $("chatPanel").hidden = false;
    unread = 0; badge();
    $("chatLog").scrollTop = $("chatLog").scrollHeight;
  }

  function add(msg) {
    if (msg.id <= lastId) return false;
    lastId = msg.id;
    const li = document.createElement("li");
    li.className = "c-" + msg.color + (msg.playerId === me ? " mine" : "");
    const who = document.createElement("b");
    who.textContent = msg.playerId === me ? "You" : msg.name;
    li.append(who, body(msg));
    $("chatLog").append(li);
    while ($("chatLog").children.length > 50) $("chatLog").firstChild.remove();
    $("chatLog").scrollTop = $("chatLog").scrollHeight;
    return true;
  }

  /** A short-lived bubble beside the sender's court. */
  function bubble(msg) {
    const seat = document.querySelector(`.seat[data-color="${msg.color}"]`);
    if (!seat || $("game").hidden) return;
    seat.querySelector(".bubble")?.remove();
    const node = document.createElement("div");
    node.className = "bubble" + (msg.kind === "sticker" ? " big" : "");
    node.append(body(msg));
    seat.append(node);
    setTimeout(() => node.remove(), 3500);
  }

  function receive(msg) {
    if (!add(msg)) return;
    bubble(msg);
    if (msg.playerId === me) return;
    LudoSound.play("chat");
    if (!isOpen()) { unread++; badge(); }
  }

  /** Called on every (re)join with the server's catalogue and recent messages. */
  function welcome(msg) {
    me = msg.playerId;
    catalog = msg.chat;
    if (room !== msg.code) { reset(); room = msg.code; }
    msg.chat.history.forEach(add);
    $("stickers").replaceChildren(...Object.keys(catalog.stickers).map((name) => {
      const b = document.createElement("button");
      b.type = "button"; b.dataset.sticker = name; b.title = name;
      b.append(sticker(name));
      b.onclick = () => { if (send({ type: "chat", kind: "sticker", value: name })) close(); };
      return b;
    }));
    $("quick").replaceChildren(...catalog.quick.map((text) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = text;
      b.onclick = () => { if (send({ type: "chat", kind: "quick", value: text })) close(); };
      return b;
    }));
  }

  function reset() {
    unread = 0; lastId = 0; room = null;
    $("chatLog").replaceChildren();
    close(); badge();
  }

  function init(sender) {
    send = sender;
    $("chatBtn").onclick = () => (isOpen() ? close() : open());
    $("chatClose").onclick = close;
    $("chatForm").onsubmit = (e) => {
      e.preventDefault();
      const text = $("chatText").value.trim();
      if (text && send({ type: "chat", kind: "text", value: text })) $("chatText").value = "";
    };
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
