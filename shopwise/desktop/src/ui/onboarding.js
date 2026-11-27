const $ = (id) => document.getElementById(id);
let current = null;

function button(label, cls, onClick) {
  const b = document.createElement("button");
  b.textContent = label;
  b.className = cls;
  b.addEventListener("click", onClick);
  return b;
}

function render(s) {
  current = s;
  const granted = s.permission === "granted";
  const actions = $("perm-actions");
  actions.replaceChildren();

  if (s.platform === "darwin") {
    $("perm-title").textContent = "Grant Screen Recording permission (macOS)";
    if (granted) {
      $("perm-text").innerHTML = '<span class="ok">✓ Screen Recording is allowed.</span>';
    } else {
      $("perm-text").innerHTML =
        `<span class="${s.permission === "denied" ? "no" : "wait"}">Status: ${s.permission.replace("-", " ")}.</span> ` +
        "macOS asks once. Click <b>Request permission</b>, then switch on <b>ShopWise Assistant</b> (shown as <b>Electron</b> when run from source) " +
        "under System Settings → Privacy &amp; Security → Screen Recording. macOS needs the app restarted after that.";
      actions.append(
        button("Request permission", "accent", async () => render({ ...current, permission: await window.shopwise.requestPermission() })),
        button("Open System Settings", "ghost", () => window.shopwise.openPermissionSettings()),
        button("I’ve allowed it: restart app", "ghost", () => window.shopwise.relaunch()),
      );
    }
  } else {
    $("perm-title").textContent = s.platform === "win32" ? "Screen access (Windows)" : "Screen access";
    $("perm-text").innerHTML = s.platform === "win32"
      ? 'Windows doesn’t have a separate screen-recording switch, so <b>your consent above is the permission</b>. ' +
        'If your organisation blocks screen capture, the panel will say so. <span class="ok">✓ Ready.</span>'
      : '<span class="ok">✓ Ready.</span> Your consent above is the permission on this system.';
  }

  $("start").disabled = !($("consent").checked && granted);
  $("api").textContent = s.apiOk ? `Connected to ShopWise (${s.apiBase})` : `ShopWise API not reachable at ${s.apiBase}. Start the backend first.`;
}

$("consent").addEventListener("change", () => current && render(current));
$("start").addEventListener("click", () => window.shopwise.finishOnboarding());
$("quit").addEventListener("click", () => window.shopwise.quit());
window.shopwise.onState(render);
window.shopwise.getState().then(render);
// Permission can change while this window is open (System Settings).
setInterval(() => window.shopwise.getState().then(render), 2000);
