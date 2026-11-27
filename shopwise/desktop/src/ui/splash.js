// Welcome screen shown while the ShopWise website loads, and when it can't be reached.
const offline = new URLSearchParams(location.search).get("offline");
if (offline) {
  document.body.classList.add("is-offline");
  document.getElementById("url").textContent = offline;
  document.getElementById("retry").addEventListener("click", () => window.shopwise.retryWeb());
  document.getElementById("quit").addEventListener("click", () => window.shopwise.quit());
}
