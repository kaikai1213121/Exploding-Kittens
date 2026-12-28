/* 炸弹猫 前端逻辑：卡牌渲染、WebSocket 交互、倒计时、音效。 */

/* ================= 卡牌定义（正面 SVG 自绘图标 + 统一纸色底） ================= */
const ICON = (body) =>
  `<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.4" ` +
  `stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;

const CARDS = {
  bomb: {
    name: "炸弹", desc: "抽到即爆，需拆除自救",
    accent: "#c62828",
    icon: ICON(`<circle cx="24" cy="28" r="14"/>
      <path d="M30 15c2.5-3 7-4.5 10-4.5"/>
      <path d="M40 5l-2.6 4.4 4.6-1-1-4.4z" fill="currentColor" stroke="none"/>`),
  },
  defuse: {
    name: "拆除", desc: "剪断引线，放回炸弹",
    accent: "#2e7d32",
    icon: ICON(`<circle cx="14" cy="38" r="5"/>
      <circle cx="32" cy="38" r="5"/>
      <path d="M18 33L32 15M30 33L16 15"/>`),
  },
  reverse: {
    name: "转向", desc: "颠倒行动方向",
    accent: "#f9a825",
    icon: ICON(`<path d="M18 7a17 17 0 1 1-8 27"/>
      <path d="M6 34l6-7 7 7"/>`),
  },
  swap: {
    name: "交换", desc: "与一人互换全部手牌",
    accent: "#5e35b1",
    icon: ICON(`<path d="M7 19h23"/><path d="M30 13l6 6-6 6"/>
      <path d="M41 29H18"/><path d="M18 23l-6 6 6 6"/>`),
  },
  demand: {
    name: "索要", desc: "指定一人赠你一张牌",
    accent: "#00838f",
    icon: ICON(`<path d="M15 37V25a3 3 0 0 1 6 0v-3a3 3 0 0 1 6 0v-2a3 3 0 0 1 6 0v-2a3 3 0 0 1 6 0v4c0 8-5 14-12 14h-3a8 8 0 0 1-8-8z"/>`),
  },
  deflect: {
    name: "甩锅", desc: "跳过本轮，指定他人行动一轮",
    accent: "#ef6c00",
    icon: ICON(`<path d="M7 36h18V24"/><path d="M25 24l6-6 6 6"/>`),
  },
  deflect_pro: {
    name: "甩锅Pro", desc: "跳过本轮，指定他人行动两轮",
    accent: "#d84315",
    icon: ICON(`<path d="M7 40h18v-12"/><path d="M25 28l6-6 6 6"/>
      <path d="M13 40h12v-6"/><path d="M25 34l4-4 4 4"/>`),
  },
  draw_bottom: {
    name: "抽底", desc: "抽取牌堆最底一张",
    accent: "#3949ab",
    icon: ICON(`<rect x="12" y="28" width="24" height="13" rx="3"/>
      <path d="M24 6v14"/><path d="M18 16l6 6 6-6"/>`),
  },
  predict: {
    name: "预言", desc: "查看最近炸弹的位置",
    accent: "#6a1b9a",
    icon: ICON(`<circle cx="24" cy="26" r="12"/>
      <path d="M17 40h14"/><path d="M20 26h2v2M26 26h2v2"/>`),
  },
  shuffle: {
    name: "洗牌", desc: "打乱牌堆顺序",
    accent: "#00897b",
    icon: ICON(`<path d="M8 20h32M8 28h32"/>
      <path d="M8 20l6-6 6 6M32 22l6 6 6-6"/>`),
  },
  peek: {
    name: "透视", desc: "查看牌堆前三张",
    accent: "#0277bd",
    icon: ICON(`<path d="M4 24s7-10 20-10 20 10 20 10-7 10-20 10S4 24 4 24z"/>
      <circle cx="24" cy="24" r="4"/>`),
  },
  skip: {
    name: "跳过", desc: "跳过本轮，下一位行动",
    accent: "#546e7a",
    icon: ICON(`<path d="M14 13l17 11-17 11z" fill="currentColor" stroke="none"/>
      <path d="M36 14v20"/>`),
  },
};

const CAT_EMBLEM = `<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.2"
  stroke-linecap="round" stroke-linejoin="round">
  <path d="M14 20l5-9 5 9 5-9 5 9"/>
  <path d="M9 34c0-10 6-15 15-15s15 5 15 15c0 7-4 11-6 13-2-2-4-4-9-4s-7 2-9 4c-2-2-6-6-6-13z"/>
  <circle cx="20" cy="31" r="1.6" fill="currentColor" stroke="none"/>
  <circle cx="28" cy="31" r="1.6" fill="currentColor" stroke="none"/>
</svg>`;

/* ================= 全局状态 ================= */
const state = {
  me: null, roomId: null, status: "waiting",
  players: [], hand: [], currentPlayerId: null,
  direction: 1, remainingRounds: 0, discardTop: null,
  drawPileCount: 0, canStart: false, winnerId: null,
};
let ws = null;
let wsBound = false;      // 当前 WS 连接是否已绑定玩家
let deadline = null;      // 秒级绝对时间戳
let pendingTargetCard = null; // 本地：待选目标的卡牌类型
let timerTick = null;

/* ================= 工具 ================= */
const $ = (id) => document.getElementById(id);

function toast(msg, ms = 2400) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), ms);
}

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      // 继续走降级方案
    }
  }
  // 降级：非安全上下文（HTTP/局域网 IP）下的 execCommand 复制
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  ta.style.top = "0";
  ta.setAttribute("readonly", "");
  document.body.appendChild(ta);
  ta.select();
  ta.setSelectionRange(0, ta.value.length);
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (e) {
    ok = false;
  }
  document.body.removeChild(ta);
  return ok;
}

function closeModal(id) { $(id).style.display = "none"; }
function openModal(id) { $(id).style.display = "flex"; }

function cardName(type) { return (CARDS[type] && CARDS[type].name) || type; }

/* ================= 卡牌 DOM ================= */
function cardFace(type) {
  const def = CARDS[type] || { name: type, desc: "", accent: "#555", icon: "" };
  const el = document.createElement("div");
  el.className = "card card-front";
  el.style.setProperty("--accent", def.accent);
  el.innerHTML =
    `<div class="card-head"><span class="head-bar"></span><span class="head-name">${def.name}</span></div>` +
    `<div class="card-icon">${def.icon}</div>` +
    `<div class="card-desc">${def.desc}</div>` +
    `<span class="corner">${def.name}</span>`;
  return el;
}

function cardBack(extra = "") {
  const el = document.createElement("div");
  el.className = "card card-back " + extra;
  el.innerHTML = `<svg class="back-emblem" viewBox="0 0 48 48">${CAT_EMBLEM}</svg>` +
    `<span class="back-title">炸弹猫</span>`;
  return el;
}

/* ================= 音效 ================= */
const SOUND_FILES = {
  bg: "/music/background-music.m4a",
  fuse: "/music/burning-fuse-voice.mp3",
  bomb: "/music/bomb-voice.mp3",
  shuffle: "/music/cards-shuffle-voice.mp3",
  demand: "/music/ding-voice.mp3",
  deflect: "/music/pan-hitting-voice.mp3",
};
const _audios = {};
function audio(name) {
  if (!_audios[name]) {
    const a = new Audio(SOUND_FILES[name]);
    if (name === "bg") a.loop = true;
    _audios[name] = a;
  }
  return _audios[name];
}
function playSound(name) { audio(name).currentTime = 0; audio(name).play().catch(() => {}); }
function stopSound(name) { const a = _audios[name]; if (a) { a.pause(); a.currentTime = 0; } }

/* 首次用户手势时预热所有 Audio，规避浏览器自动播放限制 */
let _audioReady = false;
function unlockAudio() {
  if (_audioReady) return;
  _audioReady = true;
  Object.keys(SOUND_FILES).forEach((name) => {
    const a = audio(name);
    a.muted = true;
    a.play()
      .then(() => { a.pause(); a.currentTime = 0; })
      .catch(() => {})
      .finally(() => { a.muted = false; });
  });
  document.removeEventListener("pointerdown", unlockAudio);
  document.removeEventListener("touchstart", unlockAudio);
  document.removeEventListener("keydown", unlockAudio);
}
document.addEventListener("pointerdown", unlockAudio);
document.addEventListener("touchstart", unlockAudio);
document.addEventListener("keydown", unlockAudio);

/* ================= WebSocket ================= */
function connect() {
  wsBound = false;                       // 新连接尚未绑定玩家
  const proto = location.protocol === "https:" ? "wss://" : "ws://";
  ws = new WebSocket(proto + location.host + "/ws");
  ws.onopen = () => {
    setConn(true);
    if (!wsBound) {
      const pid = localStorage.getItem("ek_player_id");
      const rid = localStorage.getItem("ek_room_id");
      if (pid && rid) send("reconnect", { player_id: pid, room_id: rid });
    }
  };
  ws.onclose = () => setConn(false);
  ws.onmessage = (e) => {
    try { onMessage(JSON.parse(e.data)); } catch (err) { console.error(err); }
  };
}
function setConn(on) {
  const b = $("conn-badge");
  b.textContent = on ? "已连接" : "已断开，重连中…";
  b.className = "conn-badge " + (on ? "on" : "off");
  if (!on) setTimeout(connect, 1500);
}
function send(type, data = {}) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type, data }));
}

/* ================= 消息处理 ================= */
function onMessage(msg) {
  const d = msg.data || {};
  switch (msg.type) {
    case "joined":
      wsBound = true;
      state.me = d.player_id; state.roomId = d.room_id;
      localStorage.setItem("ek_player_id", d.player_id);
      localStorage.setItem("ek_room_id", d.room_id);
      break;
    case "room_state": applyRoomState(d); break;
    case "your_hand": state.hand = d.hand || []; renderHand(); break;
    case "turn_start": onTurnStart(d); break;
    case "game_start": onGameStart(d); break;
    case "draw_result": toast(`你抽到了「${cardName(d.card.type)}」`); break;
    case "bomb_alert": playSound("fuse"); break;
    case "bomb_drawn": playSound("fuse"); break;
    case "defuse_required": openModal("modal-defuse"); break;
    case "target_required":
      deadline = d.deadline || null;
      pendingTargetCard = d.card_type;
      openTargetModal(d.card_type);
      break;
    case "player_out":
      stopSound("fuse"); playSound("bomb");
      toast(`${d.name} 出局！`); break;
    case "card_played": onCardPlayed(d); break;
    case "discard_update": state.discardTop = d.discard_top || null; renderDiscard(); break;
    case "peek_result": showResult(`牌堆前三张`, d.cards || []); break;
    case "predict_result": showTextResult("预言", `从顶部起最近的炸弹在第 ${d.position} 张`); break;
    case "deck_shuffled": playSound("shuffle"); toast("牌堆已洗牌"); break;
    case "gift_prompt": openGiftModal(d); break;
    case "gift_result": onGiftResult(d); break;
    case "game_over": onGameOver(d); break;
    case "error":
      toast(d.message || "错误", 3200);
      if ((d.message || "").includes("重连失败")) {
        localStorage.removeItem("ek_player_id");
        localStorage.removeItem("ek_room_id");
        wsBound = false;
        state.me = null; state.roomId = null;
        renderLobby();
      }
      break;
  }
}

function applyRoomState(d) {
  state.status = d.status;
  state.players = d.players || [];
  state.currentPlayerId = d.current_player_id;
  state.direction = d.direction;
  state.remainingRounds = d.remaining_rounds || 0;
  state.discardTop = d.discard_top || null;
  state.drawPileCount = d.draw_pile_count || 0;
  state.canStart = !!d.can_start;
  state.winnerId = d.winner_id || null;

  if (state.status === "waiting" && !state.roomId) {}
  renderLobby();
  renderGameShell();
  renderPlayers();
  renderDiscard();
  renderDrawCount();
  renderTurn();
}

function onGameStart(d) {
  playSound("bg");
  state.status = "playing";
  state.drawPileCount = d.draw_pile_count;
  state.discardTop = d.discard_top || null;
  toast("游戏开始！");
  renderLobby(); renderGameShell();
}

function onTurnStart(d) {
  state.currentPlayerId = d.player_id;
  state.remainingRounds = d.rounds || 0;
  deadline = d.deadline || null;
  pendingTargetCard = null;
  closeModal("modal-target");
  renderTurn(); renderPlayers(); renderHand();
}

function onCardPlayed(d) {
  const t = d.card && d.card.type;
  if (t === "defuse") stopSound("fuse");
  else if (t === "shuffle") playSound("shuffle");
  else if (t === "demand") playSound("demand");
  else if (t === "deflect" || t === "deflect_pro") playSound("deflect");
}

function onGiftResult(d) {
  if (d.to_id === state.me) toast(`你从 ${nameOf(d.from_id)} 收到了「${cardName(d.card.type)}」`, 3000);
  else if (d.from_id === state.me) toast(`你赠出了「${cardName(d.card.type)}」`, 3000);
}

function onGameOver(d) {
  stopSound("fuse");
  state.status = "finished"; state.winnerId = d.winner_id;
  openModal("modal-over");
  const name = nameOf(d.winner_id);
  $("winner-text").textContent = (d.winner_id === state.me ? "你赢了！🎉" : `${name} 获胜`);
  renderLobby(); renderGameShell();
}

function nameOf(pid) {
  const p = state.players.find((x) => x.id === pid);
  return p ? p.name : "玩家";
}

/* ================= 渲染 ================= */
function renderLobby() {
  const inRoom = !!state.roomId && state.status === "waiting";
  $("lobby-entry").style.display = state.roomId ? "none" : "grid";
  $("room-info").style.display = inRoom ? "block" : "none";
  $("game-screen").style.display = state.status === "playing" || state.status === "finished" ? "flex" : "none";
  $("lobby-screen").style.display = (state.status === "playing" || state.status === "finished") ? "none" : "flex";

  if (state.roomId) {
    $("room-code-label").textContent = state.roomId;
    const list = $("lobby-members");
    list.innerHTML = "";
    (state.players || []).forEach((p) => {
      const li = document.createElement("li");
      li.innerHTML = `<span>${esc(p.name)}</span><span class="hint">${p.hand_count} 手牌${p.is_connected ? "" : " · 离线"}</span>`;
      list.appendChild(li);
    });
    $("btn-start").style.display = state.canStart ? "block" : "none";
    $("lobby-hint").textContent = state.canStart
      ? ""
      : `等待其他玩家加入（当前 ${state.players.length} 人，至少 2 人）…`;
  }
}

function renderGameShell() {
  $("gb-room").textContent = state.roomId || "------";
  $("gb-direction").textContent = state.direction === 1 ? "方向 →" : "方向 ←";
}

function renderPlayers() {
  const box = $("players-panel");
  box.innerHTML = "";
  (state.players || []).forEach((p) => {
    const chip = document.createElement("div");
    chip.className = "player-chip";
    if (p.id === state.me) chip.classList.add("me");
    if (p.id === state.currentPlayerId && state.status === "playing") chip.classList.add("current");
    if (p.is_out) chip.classList.add("out");
    if (!p.is_connected) chip.classList.add("offline");
    const status = p.is_out ? "出局" : `${p.hand_count} 张`;
    chip.innerHTML =
      `<span>${esc(p.name)}</span>` +
      `<span class="pc-status">${status}<span class="pc-dot"></span></span>`;
    box.appendChild(chip);
  });
}

function renderDiscard() {
  const slot = $("discard-slot");
  slot.innerHTML = "";
  if (state.discardTop) slot.appendChild(cardFace(state.discardTop.type));
  else slot.appendChild(cardBack());
}

function renderDrawCount() { $("draw-count").textContent = state.drawPileCount; }

function renderTurn() {
  const isMyTurn = state.status === "playing" && state.currentPlayerId === state.me;
  const turnEl = $("gb-turn");
  if (state.status !== "playing") { turnEl.textContent = "等待开局"; }
  else if (isMyTurn) turnEl.textContent = "轮到你行动";
  else turnEl.textContent = `等待 ${nameOf(state.currentPlayerId)}`;

  $("gb-rounds").textContent = state.remainingRounds > 1 ? `连续 ${state.remainingRounds} 回合` : "";
  $("btn-draw").style.display = isMyTurn ? "inline-block" : "none";
}

function renderHand() {
  const isMyTurn = state.status === "playing" && state.currentPlayerId === state.me;
  const hand = $("hand");
  hand.innerHTML = "";
  state.hand.forEach((c) => {
    const el = cardFace(c.type);
    if (isMyTurn) {
      el.classList.add("playable");
      el.onclick = () => onPlayCard(c);
    } else {
      el.classList.add("disabled");
    }
    hand.appendChild(el);
  });
}

function showResult(title, cards) {
  $("result-title").textContent = title;
  const body = $("result-body");
  body.innerHTML = "";
  (cards || []).forEach((c) => body.appendChild(cardFace(c.type)));
  openModal("modal-result");
}
function showTextResult(title, text) {
  $("result-title").textContent = title;
  const body = $("result-body");
  body.innerHTML = "";
  const p = document.createElement("p");
  p.textContent = text; p.style.fontSize = "18px";
  body.appendChild(p);
  openModal("modal-result");
}

/* ================= 交互 ================= */
function onPlayCard(card) {
  const t = card.type;
  if (t === "defuse") return; // 拆除仅拆弹时可用
  send("play_card", { card_id: card.id });
  if (["swap", "demand", "deflect", "deflect_pro"].includes(t)) {
    pendingTargetCard = t;
    openTargetModal(t);
  }
}

function openTargetModal(type) {
  const selfOnly = !(type === "swap" || type === "demand");
  $("target-title").textContent = CARDS[type].name + " — 选择目标";
  const list = $("target-list");
  list.innerHTML = "";
  const candidates = state.players.filter((p) => !p.is_out && (selfOnly || p.id !== state.me));
  candidates.forEach((p) => {
    const b = document.createElement("button");
    b.textContent = (p.id === state.me ? "自己" : p.name);
    b.onclick = () => {
      send("choose_target", { target_id: p.id });
      closeModal("modal-target");
    };
    list.appendChild(b);
  });
  openModal("modal-target");
}

function openGiftModal(d) {
  const box = $("modal-gift").querySelector(".modal-box");
  const list = $("gift-list");
  list.innerHTML = "";
  state.hand.forEach((c) => {
    const b = document.createElement("button");
    b.innerHTML = `<span class="mini"><span>${cardName(c.type)}</span></span>`;
    const face = cardFace(c.type); face.style.width = "58px";
    b.prepend(face);
    b.onclick = () => { send("give_card", { card_id: c.id }); closeModal("modal-gift"); };
    list.appendChild(b);
  });
  openModal("modal-gift");
}

/* ================= 倒计时 ================= */
function startTimerLoop() {
  if (timerTick) return;
  timerTick = setInterval(() => {
    const el = $("gb-timer");
    if (!deadline || state.status !== "playing") { el.textContent = "--"; el.classList.remove("danger"); return; }
    const remain = Math.max(0, Math.ceil(deadline - Date.now() / 1000));
    el.textContent = remain + "s";
    el.classList.toggle("danger", remain <= 3);
  }, 200);
}

/* ================= 事件绑定 ================= */
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

function bindEvents() {
  $("btn-create").onclick = () => { const n = name(); if (n) send("create_room", { name: n }); };
  $("btn-join").onclick = () => {
    const n = name(); const code = $("code-input").value.trim();
    if (n && code) send("join_room", { room_id: code, name: n });
  };
  $("btn-start").onclick = () => {
    const offline = (state.players || []).filter((p) => !p.is_connected);
    if (offline.length) {
      $("offline-names").textContent = offline.map((p) => p.name).join("、");
      openModal("modal-offline");
      return;
    }
    send("start_game", {});
  };
  $("btn-draw").onclick = () => send("draw", {});
  $("btn-copy").onclick = async () => {
    if (!state.roomId) { toast("房间号尚未生成"); return; }
    const ok = await copyText(state.roomId);
    toast(ok ? "已复制房间号" : "复制失败，请手动复制");
  };

  document.querySelectorAll(".pos-btn").forEach((b) => {
    b.onclick = () => { send("defuse_place", { position: b.dataset.pos }); closeModal("modal-defuse"); };
  });

  document.querySelectorAll(".offline-act").forEach((b) => {
    b.onclick = () => {
      if (b.dataset.act === "start") send("start_game", {});
      closeModal("modal-offline");
    };
  });
}
function name() {
  const v = $("name-input").value.trim();
  if (!v) { toast("请先输入昵称"); return ""; }
  return v.slice(0, 12);
}

connect();
startTimerLoop();
bindEvents();