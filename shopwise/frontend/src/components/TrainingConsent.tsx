"use client";

// "Help improve detection": the customer's opt-in for sharing shopping moments from screen recording as training
// samples. Off by default. The desktop assistant sends a sample only for a saved shopping action (add to cart,
// remove, wishlist, checkout, purchase, payment, subscription), never for views or payment / sign-in screens.

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

type Level = "off" | "text" | "text_and_screenshot";
type Samples = { total: number; level: Level; samples: { label_status: string; has_screenshot: boolean }[] };

const OPTIONS: { level: Level; title: string; detail: string }[] = [
  { level: "off", title: "Off", detail: "Nothing is shared. Turning this off deletes everything shared before." },
  { level: "text", title: "Text only", detail: "The words read from the screen at that moment, with emails, phone numbers and long numbers removed." },
  { level: "text_and_screenshot", title: "Text and a small screenshot", detail: "Also a reduced-size picture of the screen at that moment, which helps the visual model most." },
];

export default function TrainingConsent() {
  const [data, setData] = useState<Samples | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Samples>("/screen/ml-samples?limit=200").then(setData).catch((e) => setNote(`Couldn’t load: ${e.message}`));
  }, []);
  useEffect(() => { load(); }, [load]);

  async function choose(level: Level) {
    if (!data || level === data.level || busy) return;
    if (level === "off" && data.total && !confirm(`Turn off and delete the ${data.total} shared moments?`)) return;
    if (level === "text" && data.samples.some((s) => s.has_screenshot) && !confirm("Switch to text only and delete the shared screenshots?")) return;
    setBusy(true);
    try {
      const r = await api<{ deleted_samples: number }>("/screen/ml-consent", { method: "PUT", json: { level } });
      setNote(level === "off" ? `Turned off${r.deleted_samples ? `; ${r.deleted_samples} shared moments deleted` : ""}.` : "Saved. Applies to the next shopping actions the assistant saves.");
      load();
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteAll() {
    if (!data?.total || !confirm(`Delete all ${data.total} shared moments?`)) return;
    const r = await api<{ deleted: number }>("/screen/ml-samples", { method: "DELETE" });
    setNote(`${r.deleted} shared moments deleted.`);
    load();
  }

  const verified = data?.samples.filter((s) => s.label_status === "verified").length ?? 0;
  return (
    <div className="card mt-6 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">Help improve detection</h3>
        {data && <span className="text-xs text-muted">{data.total} moments shared{data.total ? ` · ${verified} confirmed by you` : ""}</span>}
      </div>
      <p className="mt-2 max-w-3xl text-xs leading-relaxed text-muted">
        When the assistant saves a shopping action (added to cart, removed, wishlisted, checkout, bought, payment or subscription), it can
        share that moment so ShopWise can train a better detector. Your answer when you confirm or correct a detection becomes its label.
        Product views and payment, OTP or sign-in screens are never shared. Off unless you choose otherwise.
      </p>
      <fieldset className="mt-4 grid gap-2 md:grid-cols-3" disabled={!data || busy}>
        <legend className="sr-only">Share shopping moments for training</legend>
        {OPTIONS.map((o) => (
          <label key={o.level} className={`cursor-pointer rounded-2xl border p-3 text-xs ${data?.level === o.level ? "border-accent" : "border-line hover:border-accent/50"}`}>
            <span className="flex items-center gap-2 text-sm font-medium">
              <input type="radio" name="ml-consent" checked={data?.level === o.level} onChange={() => choose(o.level)} />
              {o.title}
            </span>
            <span className="mt-1 block text-muted">{o.detail}</span>
          </label>
        ))}
      </fieldset>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {!!data?.total && <button className="text-xs underline-offset-2 hover:underline" onClick={deleteAll}>Delete everything shared</button>}
        {note && <p className="text-xs text-muted" role="status">{note}</p>}
      </div>
    </div>
  );
}
