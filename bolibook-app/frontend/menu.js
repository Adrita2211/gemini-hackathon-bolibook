// Trims the menu to the signed-in persona. The server enforces the limits; this only hides what would be refused.
(async () => {
  let me;
  try {
    const r = await fetch("/api/me");
    if (!r.ok) return;   // no sign-in configured (local use): show everything
    me = await r.json();
  } catch (e) { return; }
  window.canReply = me.can_reply;
  const hide = { munim: ['a[href="/owner"]', 'a[href="/farmer"]', "#reset"], arhtiya: ["#reset"],
                 farmer: ['a[href="/"]', 'a[href="/owner"]'] }[me.persona] || [];
  // all tabs share one sign-in: follow it when it ends or becomes someone else
  setInterval(async () => {
    try {
      const r = await fetch("/api/me");
      if (r.status === 401) location.href = "/login";
      else if (r.ok && (await r.json()).persona !== me.persona) location.reload();
    } catch (e) { /* offline: keep the page */ }
  }, 5000);
  hide.forEach((sel) => document.querySelectorAll("header nav " + sel).forEach((el) => el.remove()));
})();
