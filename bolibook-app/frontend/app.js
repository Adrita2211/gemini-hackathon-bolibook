const $ = (id) => document.getElementById(id);
const inr = (n) => "₹" + Math.round(n).toString().replace(/(\d)(?=(\d\d)+\d$)/g, "$1,");

let ws, ctx, micStream, capture, playCtx, nextT = 0, sources = [], talking = false, ready = false;
let lastWho = null, lastP = null;

function showErr(m) { const e = $("err"); e.textContent = m; e.style.display = "block"; }
function setConn(t, cls) { const c = $("conn"); c.textContent = t; c.className = "badge " + (cls || ""); }

function connect() {
  ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  ws.binaryType = "arraybuffer";
  ws.onopen = () => setConn("connecting model…", "warn");
  ws.onclose = () => { ready = false; setConn("disconnected", "bad"); $("ptt").disabled = true; $("ptt").textContent = "Disconnected - reload"; };
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return playPCM(ev.data);
    const m = JSON.parse(ev.data);
    switch (m.type) {
      case "ready": ready = true; setConn("live: " + m.model); $("ptt").disabled = false; $("ptt").textContent = "Hold to talk"; break;
      case "error": showErr(m.message); break;
      case "transcript": addTranscript(m.who, m.text); break;
      case "latency": { const l = $("lat"); l.textContent = "latency " + m.ms + " ms"; l.className = "badge" + (m.ms > 2000 ? " warn" : ""); break; }
      case "interrupted": stopPlayback(); break;
      case "turn_complete": lastWho = null; break;
      case "tool_start": addTool(m, null); break;
      case "tool_end": addTool(m, m.result); break;
      case "state": renderState(m); break;
      case "approval_pending": addNote("Approval requested - waiting for the owner (open /owner)"); break;
    }
  };
}

function addTranscript(who, text) {
  const tr = $("tr");
  if (lastWho !== who) { lastP = document.createElement("p"); lastP.className = who; lastP.textContent = ""; tr.appendChild(lastP); lastWho = who; }
  lastP.textContent += text;
  tr.scrollTop = tr.scrollHeight;
}
function addNote(t) { const d = document.createElement("div"); d.textContent = t; $("tl").prepend(d); }
const STEP = { lookup_lot: "Lot", check_rules: "Rule check", check_buyer_credit: "Credit check",
  request_approval: "Owner approval", book_sale: "Booking", update_ledger: "Ledger", notify_farmer: "Farmer message",
  undo_entry: "Undo", get_overdue_buyers: "Overdue buyers", get_buyer_credit: "Buyer account",
  get_todays_summary: "Today", get_recent_sales: "Recent sales" };
function addTool(m, result) {
  const tl = $("tl"), key = "t-" + m.name, title = "<code>" + esc(STEP[m.name] || m.name) + "</code>";
  if (!result) {
    const d = document.createElement("div"); d.id = key; d.className = "pending";
    d.innerHTML = title + " \u2026 " + (m.name === "request_approval" ? "waiting for the owner" : "checking");
    tl.prepend(d);
    return;
  }
  let d = tl.querySelector("#" + key + ".pending");
  if (!d) { d = document.createElement("div"); tl.prepend(d); }
  d.removeAttribute("id"); d.className = "";
  const good = result.ok_for_user !== false && !result.error;
  d.innerHTML = title + " <span class='" + (good ? "ok" : "no") + "'>" + (good ? "\u2713" : "\u26A0") + "</span> " +
    "<small style='color:var(--muted)'>" + m.ms + " ms</small><br>" + esc(result.message || "Done.");
}
const esc = (s) => String(s ?? "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

function chip(t, cls) { return "<span class='badge " + (cls || "") + "'>" + t + "</span>"; }
function renderState(s) {
  const d = s.draft, e = $("entry");
  if (!d) { e.innerHTML = "<div class='row'><span>Waiting for a sale…</span></div>"; $("chips").innerHTML = ""; return; }
  e.innerHTML =
    "<div class='row'><span>Lot</span><b>" + esc(d.lot) + " &middot; " + esc(d.crop) + "</b></div>" +
    "<div class='row'><span>Farmer</span><b>" + esc(d.farmer) + "</b></div>" +
    "<div class='row'><span>Buyer</span><b>" + esc(d.buyer) + "</b></div>" +
    "<div class='row'><span>Rate</span><b>" + inr(d.rate) + " / qtl</b></div>" +
    "<div class='row'><span>Quantity</span><b>" + d.qty + " qtl</b></div>" +
    "<div class='row'><span>Amount</span><b>" + inr(d.amount) + "</b></div>";
  let c = "";
  c += s.rules_ok ? chip("Rules OK") : chip("Rules not passed", "bad");
  if (s.credit) c += s.credit.needs_approval ? chip("Credit " + s.credit.utilisation_pct + "% - approval needed", "bad") : chip("Credit " + s.credit.utilisation_pct + "% used");
  if (s.approval) c += chip("Approval: " + s.approval, s.approval.startsWith("approved") ? "" : "bad");
  if (s.slip) c += chip("Booked " + s.slip.id) + chip("Farmer payable " + inr(s.slip.farmer_payable));
  $("chips").innerHTML = c;
}

// ------------- audio out (24 kHz PCM16 mono)
function playPCM(buf) {
  if (!playCtx) { playCtx = new AudioContext({ sampleRate: 24000 }); nextT = 0; }
  const i16 = new Int16Array(buf), f32 = new Float32Array(i16.length);
  for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 32768;
  const ab = playCtx.createBuffer(1, f32.length, 24000);
  ab.copyToChannel(f32, 0);
  const src = playCtx.createBufferSource();
  src.buffer = ab; src.connect(playCtx.destination);
  nextT = Math.max(nextT, playCtx.currentTime + 0.02);
  src.start(nextT); nextT += ab.duration;
  sources.push(src); src.onended = () => { sources = sources.filter((x) => x !== src); };
}
function stopPlayback() { sources.forEach((s) => { try { s.stop(); } catch (e) {} }); sources = []; nextT = 0; }

// ------------- mic in (16 kHz PCM16 mono)
async function initMic() {
  micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  ctx = new AudioContext();
  await ctx.audioWorklet.addModule("/static/pcm-worklet.js");
  const src = ctx.createMediaStreamSource(micStream);
  capture = new AudioWorkletNode(ctx, "pcm-capture");
  capture.port.onmessage = (e) => { if (talking && ws.readyState === 1) ws.send(e.data); };
  src.connect(capture);
}
async function startTalk() {
  if (!ready || talking) return;
  try { if (!ctx) await initMic(); } catch (e) { return showErr("Microphone blocked: " + e.message); }
  if (ctx.state === "suspended") await ctx.resume();
  if (playCtx && playCtx.state === "suspended") await playCtx.resume();
  stopPlayback(); talking = true; $("ptt").classList.add("live"); $("ptt").textContent = "Listening… release to send";
  lastWho = null;
}
function endTalk() {
  if (!talking) return;
  talking = false; $("ptt").classList.remove("live"); $("ptt").textContent = "Hold to talk";
  ws.send(JSON.stringify({ type: "end" }));
}
const ptt = $("ptt");
ptt.addEventListener("pointerdown", (e) => { e.preventDefault(); startTalk(); });
["pointerup", "pointerleave", "pointercancel"].forEach((ev) => ptt.addEventListener(ev, endTalk));
let spaceDown = false;
addEventListener("keydown", (e) => { if (e.code === "Space" && e.target.tagName !== "INPUT" && !spaceDown) { spaceDown = true; e.preventDefault(); startTalk(); } });
addEventListener("keyup", (e) => { if (e.code === "Space" && spaceDown) { spaceDown = false; endTalk(); } });

function sendText() {
  const t = $("txt").value.trim(); if (!t || !ready) return;
  if (playCtx && playCtx.state === "suspended") playCtx.resume();
  addTranscript("clerk", t); lastWho = null;
  ws.send(JSON.stringify({ type: "text", text: t })); $("txt").value = "";
}
$("send").onclick = sendText;
$("txt").addEventListener("keydown", (e) => { if (e.key === "Enter") sendText(); });
$("reset").onclick = async (e) => {
  e.preventDefault();
  const done = await fetch("/api/reset", { method: "POST" });
  if (!done.ok) return showErr("Reset demo is not available for this login.");
  location.reload();   // a fresh voice session, with no memory of the cleared sales
};
connect();
