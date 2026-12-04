// Hold-to-ask on the owner page: a read-only voice session (/ws?mode=ask).
// The session opens on first use, so an idle owner page costs nothing.
(() => {
  const mic = document.getElementById("mic"), stat = document.getElementById("vstat"), tr = document.getElementById("vtr");
  let ws = null, ready = null, ctx = null, playCtx = null, nextT = 0, sources = [];
  let holding = false, talking = false, lastWho = null, lastP = null;

  function connect() {
    if (ready) return ready;
    ready = new Promise((resolve, reject) => {
      ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws?mode=ask");
      ws.binaryType = "arraybuffer";
      ws.onclose = () => { ready = null; talking = false; stat.textContent = "Voice session ended. Hold to start again."; reject(new Error("closed")); };
      ws.onmessage = (ev) => {
        if (typeof ev.data !== "string") return play(ev.data);
        const m = JSON.parse(ev.data);
        if (m.type === "ready") { stat.textContent = ""; resolve(); }
        else if (m.type === "error") stat.textContent = m.message;
        else if (m.type === "transcript") add(m.who, m.text);
        else if (m.type === "interrupted") stop();
        else if (m.type === "turn_complete") lastWho = null;
      };
    });
    return ready;
  }
  function add(who, text) {
    if (lastWho !== who) { lastP = document.createElement("p"); lastP.className = who; tr.appendChild(lastP); lastWho = who; }
    lastP.textContent += text;   // textContent: never render speech as HTML
    tr.scrollTop = tr.scrollHeight;
  }
  function play(buf) {
    const i16 = new Int16Array(buf), f32 = Float32Array.from(i16, (v) => v / 32768);
    const ab = playCtx.createBuffer(1, f32.length, 24000);
    ab.copyToChannel(f32, 0);
    const src = playCtx.createBufferSource();
    src.buffer = ab; src.connect(playCtx.destination);
    nextT = Math.max(nextT, playCtx.currentTime + 0.02);
    src.start(nextT); nextT += ab.duration;
    sources.push(src); src.onended = () => { sources = sources.filter((x) => x !== src); };
  }
  function stop() { sources.forEach((s) => { try { s.stop(); } catch (e) {} }); sources = []; nextT = 0; }

  async function initMic() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    ctx = new AudioContext();
    await ctx.audioWorklet.addModule("/static/pcm-worklet.js");
    const node = new AudioWorkletNode(ctx, "pcm-capture");
    node.port.onmessage = (e) => { if (talking && ws && ws.readyState === 1) ws.send(e.data); };
    ctx.createMediaStreamSource(stream).connect(node);
  }
  async function start() {
    if (holding) return;
    holding = true;
    if (!playCtx) playCtx = new AudioContext({ sampleRate: 24000 });
    playCtx.resume(); stop();
    stat.textContent = "Connecting… keep holding";
    try { if (!ctx) await initMic(); await connect(); await ctx.resume(); }
    catch (e) { stat.textContent = "Could not start voice: " + e.message; return; }
    if (!holding) { stat.textContent = "Ready. Hold the button while you speak."; return; }
    talking = true; lastWho = null; stat.textContent = "";
    mic.classList.add("live"); mic.textContent = "Listening… release to send";
  }
  function end() {
    holding = false;
    if (!talking) return;
    talking = false; mic.classList.remove("live"); mic.textContent = "\u{1F3A4} Hold to ask";
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: "end" }));
  }
  mic.addEventListener("pointerdown", (e) => { e.preventDefault(); start(); });
  ["pointerup", "pointerleave", "pointercancel"].forEach((n) => mic.addEventListener(n, end));
})();
