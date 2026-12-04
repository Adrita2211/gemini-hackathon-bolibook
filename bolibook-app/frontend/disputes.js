// Owner page: farmer disputes. Redraws only when the data changes, so typed corrections are not lost.
(() => {
  const box = document.getElementById("disputes");
  const money = (n) => "₹" + Math.round(n).toString().replace(/(\d)(?=(\d\d)+\d$)/g, "$1,");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let last = "";

  async function load() {
    const list = await fetch("/api/disputes").then((r) => r.json());
    const state = JSON.stringify(list);
    if (state === last) return;
    last = state;
    box.innerHTML = list.length ? '<h2 style="color:var(--red)">Farmer disputes</h2>' + list.map((d) => `
      <div class="appr ${d.status === "open" ? "" : "done"}" data-id="${esc(d.id)}">
        <b style="color:var(--red)">${d.status === "open" ? esc(d.reason_text) : esc(d.status)}</b>
        <div class="row"><span>${esc(d.farmer)} &middot; Lot ${d.lot} &middot; ${esc(d.buyer)}</span><b>${d.qty} qtl @ ${money(d.rate)}</b></div>
        <div class="row"><span>Amount booked</span><b>${money(d.amount)}</b></div>
        ${d.status === "corrected" ? `<div class="row"><span>Corrected to</span><b>${d.new_qty} qtl @ ${money(d.new_rate)} = ${money(d.new_amount)}</b></div>` : ""}
        ${d.status === "open" ? `
          <div style="display:flex;gap:6px;margin-top:8px">
            <input type="text" inputmode="decimal" class="r" placeholder="correct rate" style="min-width:0">
            <input type="text" inputmode="decimal" class="q" placeholder="correct quintal" style="min-width:0">
          </div>
          <div class="btns">
            <button class="b-adv" data-a="keep">Sale is correct</button>
            <button class="b-ok" data-a="correct">Correct it</button>
            <button class="b-no" data-a="reverse">Reverse sale</button>
          </div><div class="e" style="color:var(--red);font-size:13px"></div>` : ""}
      </div>`).join("") : "";
  }

  box.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("button[data-a]");
    if (!btn) return;
    const card = btn.closest("[data-id]"), action = btn.dataset.a;
    if (action === "reverse" && !confirm("Reverse this sale? The slip and ledger entry will be removed.")) return;
    const r = await fetch(`/api/disputes/${card.dataset.id}/${action}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rate: card.querySelector(".r").value.trim(), qty: card.querySelector(".q").value.trim() }),
    });
    if (!r.ok) { card.querySelector(".e").textContent = (await r.json()).detail; return; }
    last = ""; load();
  });
  load(); setInterval(load, 2000);
})();
