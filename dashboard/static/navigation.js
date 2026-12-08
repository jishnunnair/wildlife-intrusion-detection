const toggle = document.querySelector("#nav-toggle");
const smallScreen = window.matchMedia("(max-width: 780px)");
let compact = false;
try { compact = localStorage.getItem("wildguard.compact") === "1"; } catch {}
let mobileOpen = false;

function updateNavigation() {
  const expanded = smallScreen.matches ? mobileOpen : !compact;
  document.body.classList.toggle("rail", !smallScreen.matches && compact);
  document.body.classList.toggle("drawer-closed", smallScreen.matches && !mobileOpen);
  toggle.setAttribute("aria-expanded", String(expanded));
  toggle.setAttribute("aria-label", expanded ? "Collapse navigation" : "Expand navigation");
}

toggle.hidden = false;
toggle.addEventListener("click", () => {
  if (smallScreen.matches) mobileOpen = !mobileOpen;
  else {
    compact = !compact;
    try { localStorage.setItem("wildguard.compact", compact ? "1" : "0"); } catch {}
  }
  updateNavigation();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && smallScreen.matches && mobileOpen) {
    mobileOpen = false;
    updateNavigation();
    toggle.focus();
  }
});
smallScreen.addEventListener("change", updateNavigation);
updateNavigation();
