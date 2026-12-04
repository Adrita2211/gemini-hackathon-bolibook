// Today's booked sales on the munim page.
(() => {
  const box = document.getElementById("sales"), count = document.getElementById("count");
  const money = (n) => "₹" + Math.round(n).toString().replace(/(\d)(?=(\d\d)+\d$)/g, "$1,");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const STATUS = { confirmed: ["Farmer confirmed", ""], disputed: ["Disputed", "bad"], "owner confirmed": ["Owner checked", ""], awaiting: ["Awaiting farmer", "warn"] };
  let last = "";

  async function load() {
    let rows;
    try {
      const r = await fetch("/api/today");
      if (!r.ok) return;
      rows = await r.json();
    } catch (e) { return; }   // keep what is shown if the network drops
    const state = JSON.stringify(rows);
    if (state === last) return;
    last = state;
    count.textContent = rows.length;
    box.innerHTML = rows.length ? rows.map((s) => {
      const [label, cls] = STATUS[s.farmer_status] || STATUS.awaiting;
      return `<div class="sale">
        <div><b>Lot ${esc(s.lot)} &middot; ${esc(s.buyer)}</b>
          <small>${esc(s.time)} &middot; ${esc(s.farmer)} &middot; ${esc(s.qty)} qtl @ ${money(s.rate)}</small></div>
        <div class="amt"><b>${money(s.amount)}</b><br><span class="badge ${cls}">${label}</span></div>
      </div>`;
    }).join("") : '<span class="empty">No sales yet today.</span>';
  }
  load();
  setInterval(load, 3000);
})();
