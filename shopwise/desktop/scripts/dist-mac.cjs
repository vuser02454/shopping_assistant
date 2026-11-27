// Builds the macOS app and DMG signed with a local, self-signed certificate (.signing/, from scripts/make-signing-cert.sh).
//
// Why: macOS ties the Screen Recording permission to the app's signature. Ad-hoc signing pins it to a hash that changes on
// every build, so each rebuild needed the permission granted again. A certificate signature is pinned to
// "identifier com.shopwise.assistant + this certificate", which stays the same across rebuilds.
// electron-builder refuses untrusted self-signed identities, so it packages unsigned and codesign signs here, using a
// throwaway keychain (the login keychain is not touched). Without a certificate it falls back to ad-hoc signing.
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const root = path.join(__dirname, "..");
const dir = path.join(root, ".signing");
const p12 = path.join(dir, "signing.p12");
const IDENTITY = "ShopWise Local Signing";
const app = path.join(root, "dist", `mac-${process.arch}`, "ShopWise Assistant.app");
const run = (cmd, args, opts = {}) => execFileSync(cmd, args, { stdio: "inherit", cwd: root, ...opts });

run("npx", ["electron-builder", "--mac", "--dir", "-c.mac.identity=null"]);

if (fs.existsSync(p12)) {
  const pw = fs.readFileSync(path.join(dir, "password.txt"), "utf8").trim();
  const kc = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "shopwise-sign-")), "sign.keychain-db");
  try {
    run("security", ["create-keychain", "-p", pw, kc]);
    run("security", ["set-keychain-settings", kc]); // no auto-lock mid-build
    run("security", ["unlock-keychain", "-p", pw, kc]);
    run("security", ["import", p12, "-k", kc, "-P", pw, "-T", "/usr/bin/codesign"], { stdio: "ignore" });
    run("security", ["set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", pw, kc], { stdio: "ignore" });
    // --deep signs the helpers and frameworks inside-out, each with its own bundle identifier.
    run("codesign", ["--force", "--deep", "--sign", IDENTITY, "--keychain", kc, app]);
  } finally {
    try { run("security", ["delete-keychain", kc], { stdio: "ignore" }); } catch {}
  }
} else {
  console.warn("No .signing/signing.p12, so signing ad-hoc. Screen Recording must be re-granted after each rebuild.\n" +
               "Run scripts/make-signing-cert.sh once to keep it across rebuilds.");
  run("codesign", ["--force", "--deep", "--sign", "-", app]);
}
run("codesign", ["--verify", "--deep", "--strict", app]);
run("npx", ["electron-builder", "--mac", "dmg", "--prepackaged", app, "-c.mac.identity=null"]);
