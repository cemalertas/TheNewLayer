// Spike tool: run in the page (shell.html). Lists every region that scrolls sideways or whose
// content runs past its edge, and every fact or title that is cut although it has room to show.
(() => {
  const issues = [];
  const doc = document.documentElement;
  if (doc.scrollWidth > innerWidth + 1) issues.push(`page scrolls sideways: ${doc.scrollWidth} > ${innerWidth}`);
  for (const sel of [".tnl-view", ".tnl-panel__scroll", ".tnl-header", ".tnl-sidebar__inner", ".tnl-palette__list", ".tnl-menu", ".tnl-live"]) {
    for (const el of document.querySelectorAll(sel)) {
      if (el.closest("[inert]")) continue;
      if (el.scrollWidth > el.clientWidth + 1) issues.push(`${sel} overflows: ${el.scrollWidth} > ${el.clientWidth}`);
    }
  }
  // A fact, a count or a key cap cut by an ellipsis.
  for (const el of document.querySelectorAll(".tnl-fact, .tnl-navlink__count, .tnl-kbd, .tnl-crumbs h1, .tnl-figure dd, .tnl-trend__delta")) {
    if (el.closest("[inert]") || !el.getClientRects().length) continue;
    if (el.scrollWidth > el.clientWidth + 1) issues.push(`cut: ${el.className} "${el.textContent.trim().slice(0, 30)}"`);
  }
  // Anything drawn outside the window on the right.
  for (const el of document.querySelectorAll(".tnl-header__end > *, .tnl-row__facts, .tnl-panel__actions > *")) {
    if (el.closest("[inert]") || !el.getClientRects().length) continue;
    const r = el.getBoundingClientRect();
    if (r.right > innerWidth + 1) issues.push(`outside the window: ${el.className || el.tagName} (${Math.round(r.right)} > ${innerWidth})`);
  }
  return issues;
})();
