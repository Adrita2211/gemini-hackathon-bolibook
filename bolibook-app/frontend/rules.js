// Owner page: view and change the rule numbers. Loaded once, so typing is never overwritten.
(() => {
  const form = document.getElementById("rform"), msg = document.getElementById("rmsg"),
        btn = document.getElementById("rsave"), ver = document.getElementById("rver");
  const LABELS = { commission_pct: "Commission %", market_fee_pct: "Market fee %", labour_per_quintal: "Labour per quintal (₹)",
                   advance_pct: "Advance %", overdue_days_limit: "Overdue days limit" };
  let shown = {};

  function say(text, bad) { msg.textContent = text; msg.style.color = bad ? "var(--red)" : "var(--green)"; }
  function render(d) {
    shown = d.values;
    ver.textContent = d.version ? "version " + d.version : "built-in";
    form.innerHTML = Object.keys(LABELS).map((k) =>
      `<div class="row"><label for="r_${k}">${LABELS[k]}</label>
       <input type="number" step="any" id="r_${k}" min="${d.bounds[k][0]}" max="${d.bounds[k][1]}" value="${Number(d.values[k])}"
         style="width:110px;padding:7px;border:1px solid #c8cfda;border-radius:8px;font-size:15px" ${d.editable ? "" : "disabled"}></div>`).join("");
    btn.disabled = !d.editable;
    if (d.error) say("Could not read the rules store; showing the last good values.", true);
  }
  async function load() {
    const r = await fetch("/api/rules");
    if (r.ok) render(await r.json()); else say("Rules are not available.", true);
  }
  btn.onclick = async () => {
    const changes = {};
    for (const k of Object.keys(LABELS)) {
      const v = document.getElementById("r_" + k).value.trim();
      if (v === "") return say(LABELS[k] + " is empty.", true);
      if (Number(v) !== Number(shown[k])) changes[k] = Number(v);
    }
    if (!Object.keys(changes).length) return say("Nothing changed.", false);
    const text = Object.entries(changes).map(([k, v]) => `${LABELS[k]}: ${shown[k]} → ${v}`).join("\n");
    if (!confirm("Apply these to all new sales?\n\n" + text)) return;
    btn.disabled = true; say("Saving…");
    try {
      const r = await fetch("/api/rules", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) });
      const d = await r.json();
      if (r.ok) { render(d); say("Saved. New sales use these values now; earlier sales keep their own.", false); }
      else say(d.detail, true);
    } catch (e) { say("Not saved: " + e.message, true); }
    btn.disabled = false;
  };
  load();
})();
