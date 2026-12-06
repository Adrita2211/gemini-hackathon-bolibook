// Munim page: sales sent to the owner and not booked yet. Saved on the server, so they survive a sign-out.
(() => {
  const card = document.getElementById("waitcard"), box = document.getElementById("waiting");
  const money = (n) => "₹" + Math.round(n).toString().replace(/(\d)(?=(\d\d)+\d$)/g, "$1,");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const LABEL = { pending: ["Waiting for the owner", "warn"], approved: ["Approved: please confirm", ""],
                  approved_advance: ["Approved with advance: please confirm", ""], rejected: ["Rejected by the owner", "bad"] };
  let last = "";

  async function load() {
    let rows;
    try {
      const r = await fetch("/api/waiting");
      if (!r.ok) return;
      rows = await r.json();
    } catch (e) { return; }
    const state = JSON.stringify(rows);
    if (state === last) return;
    last = state;
    card.style.display = rows.length ? "" : "none";
    box.innerHTML = rows.map((s) => {
      const [text, cls] = LABEL[s.status], ok = s.status.startsWith("approved");
      return `<div class="appr ${ok ? "" : "done"}" data-id="${esc(s.id)}">
        <b>Lot ${esc(s.lot)} &middot; ${esc(s.buyer)}</b> <span class="badge ${cls}">${text}</span>
        <div class="row"><span>${esc(s.crop)} &middot; ${esc(s.qty)} qtl @ ${money(s.rate)}</span><b>${money(s.amount)}</b></div>
        <div class="btns">${ok ? '<button class="b-ok" data-a="confirm">Confirm booking</button>' : ""}
          <button class="b-no" data-a="cancel">${s.status === "rejected" ? "Dismiss" : "Cancel sale"}</button></div>
        <div class="e" style="color:var(--red);font-size:14px"></div></div>`;
    }).join("");
  }
  box.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("button[data-a]");
    if (!btn) return;
    const row = btn.closest("[data-id]"), action = btn.dataset.a;
    const what = row.querySelector("b").textContent + ", " + row.querySelector(".row").textContent.trim().replace(/\s+/g, " ");
    if (!confirm((action === "confirm" ? "Book this sale?\n\n" : "Drop this sale?\n\n") + what)) return;
    btn.disabled = true;
    const r = await fetch(`/api/waiting/${row.dataset.id}/${action}`, { method: "POST" });
    if (!r.ok) { row.querySelector(".e").textContent = (await r.json()).detail; btn.disabled = false; return; }
    last = ""; load();
  });
  load();
  setInterval(load, 3000);
})();
