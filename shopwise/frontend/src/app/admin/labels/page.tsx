"use client";

// Admin → Label recordings. A person marks the frame where each shopping action happens in the public Quick Commerce
// screen recordings. These human labels are the ground truth for training and testing the screen-activity model and
// for comparing it with the existing detector. Nothing here is written by a model. No customer screen is shown.

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { API, api, sessionId } from "@/lib/api";

type Video = { video_id: string; frames: number; duration_s: number; events: number; reviewed: boolean; split: string | null };
type Frame = { frame_id: number; timestamp: number; transition: boolean; redundant: boolean };
type LabelEvent = {
  id: string; frame_id: number; timestamp: number; activity: string; product_name: string | null; brand: string | null;
  price: number | null; currency: string | null; quantity: number | null; merchant: string | null; notes: string;
  verification_status: "human_verified" | "needs_review";
};
type Draft = {
  draft_id: string; frame_number: number; timestamp_seconds: number; action_window_start_seconds: number | null; activity: string;
  product: { name: string | null; brand: string | null; price: number | null; currency: string | null; quantity: number | null };
  search_query?: string; evidence: string; confidence: string; review: { status: string; by: string; label_id: string | null } | null;
};
type Doc = { video_id: string; reviewed: boolean; annotator: string | null; updated_at: string | null; events: LabelEvent[] };
type Overview = {
  available: boolean; message?: string; videos: Video[]; activities: string[];
  progress?: { by_split: Record<string, { recordings: number; reviewed: number; events: number }>; activity_counts: Record<string, number> };
  quality?: { training_ready: boolean; not_ready_because: string[]; unsure_events_counted_as_unknown: number;
    missing_annotations: Record<string, string[]>; conflicting_annotations: Record<string, string[]>; invalid_annotations: Record<string, string[]> };
};

const EMPTY_FORM = { product_name: "", brand: "", price: "", quantity: "", merchant: "", notes: "", verification_status: "human_verified" as const };
const nice = (a: string) => a.replaceAll("_", " ").toLowerCase();
const SPLIT_ORDER: Record<string, number> = { test: 0, val: 1, train: 2 };

export default function LabelsPage() {
  const [token, setToken] = useState("");
  const [annotator, setAnnotator] = useState("");
  const [ov, setOv] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [video, setVideo] = useState<string | null>(null);
  const [frames, setFrames] = useState<Frame[]>([]);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [fromDraft, setFromDraft] = useState<string | null>(null);
  const [i, setI] = useState(0);
  const [act, setAct] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [form, setForm] = useState<{ product_name: string; brand: string; price: string; quantity: string; merchant: string; notes: string; verification_status: "human_verified" | "needs_review" }>(EMPTY_FORM);
  const [img, setImg] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const cache = useRef(new Map<string, string>());


  const headers = useCallback(() => ({ "X-Annotator": annotator || "admin" }), [annotator]);

  // Loads only on "Open" or with a token restored from this browser session (not on every keystroke).
  const loadOverview = useCallback(async (tok: string = token) => {
    if (!tok) return;
    try {
      setOv(await api<Overview>("/admin/labels", { admin: tok }));
      setError(null);
      try { sessionStorage.setItem("sw.admin", tok); } catch {}
    } catch (e) {
      setError((e as Error).message);
      setOv(null);
    }
  }, [token]);

  useEffect(() => {
    // Restore from browser storage after mount (not available during prerender).
    let saved = "", name = "";
    try { saved = sessionStorage.getItem("sw.admin") ?? ""; name = localStorage.getItem("sw.annotator") ?? ""; } catch {}
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setAnnotator(name);
    if (saved) { setToken(saved); loadOverview(saved); }
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on mount
  }, []);

  async function openVideo(v: string) {
    const r = await api<{ frames: Frame[]; doc: Doc; drafts: Draft[] }>(`/admin/labels/videos/${v}`, { admin: token });
    setDrafts(r.drafts ?? []);
    cache.current.forEach((u) => URL.revokeObjectURL(u));
    cache.current.clear();
    setVideo(v); setFrames(r.frames); setDoc(r.doc); setI(0); clearForm();
  }

  // Frames need the admin header, so they are fetched as blobs; the next few are prefetched for smooth stepping.
  const frameUrl = useCallback(async (v: string, fid: number) => {
    const key = `${v}/${fid}`;
    const hit = cache.current.get(key);
    if (hit) return hit;
    const res = await fetch(`${API}/admin/labels/videos/${v}/frames/${fid}`, { headers: { "X-Admin-Token": token, "X-Session-Id": sessionId() } });
    if (!res.ok) throw new Error(`frame ${fid}: ${res.status}`);
    const url = URL.createObjectURL(await res.blob());
    cache.current.set(key, url);
    return url;
  }, [token]);

  useEffect(() => {
    if (!video || !frames.length) return;
    let live = true;
    frameUrl(video, frames[i].frame_id).then((u) => live && setImg(u)).catch((e) => live && setError(e.message));
    for (let k = 1; k <= 4 && i + k < frames.length; k++) frameUrl(video, frames[i + k].frame_id).catch(() => {});
    return () => { live = false; };
  }, [video, frames, i, frameUrl]);

  useEffect(() => () => cache.current.forEach((u) => URL.revokeObjectURL(u)), []);

  function clearForm() { setEditing(null); setAct(null); setForm(EMPTY_FORM); setError(null); setFromDraft(null); }

  // An AI suggestion only fills the form and moves to its frame; the person checks it and saves (or doesn't).
  function applyDraft(d: Draft) {
    setI(Math.max(0, frames.findIndex((f) => f.frame_id === d.frame_number)));
    setEditing(null); setAct(d.activity); setFromDraft(d.draft_id);
    setForm({ ...EMPTY_FORM, product_name: d.product.name ?? d.search_query ?? "", brand: d.product.brand ?? "",
      price: d.product.price?.toString() ?? "", quantity: d.product.quantity?.toString() ?? "",
      notes: `From AI suggestion ${d.draft_id}; checked by me.` });
  }

  // N: open the next pending suggestion (from the open one, else from the current frame); wraps around.
  function nextPending(after?: string | null) {
    const pending = drafts.filter((d) => !d.review && d.draft_id !== after);
    if (!pending.length) { setError("No pending suggestions left in this recording."); return; }
    const fromFrame = after ? (drafts.find((d) => d.draft_id === after)?.frame_number ?? 0) : (frames[i]?.frame_id ?? 0);
    applyDraft(pending.find((d) => d.frame_number > fromFrame) ?? pending[0]);
  }

  async function reviewDraft(d: Draft, status: "accepted" | "rejected" | "pending", labelId?: string) {
    if (!video) return;
    const r = await api<{ draft: Draft }>(`/admin/labels/videos/${video}/drafts/${d.draft_id}/review`,
      { method: "POST", json: { status, label_id: labelId ?? null }, admin: token, headers: headers() });
    setDrafts((ds) => ds.map((x) => (x.draft_id === d.draft_id ? r.draft : x)));
  }

  function editEvent(e: LabelEvent) {
    setI(Math.max(0, frames.findIndex((f) => f.frame_id === e.frame_id)));
    setEditing(e.id); setAct(e.activity);
    setForm({ product_name: e.product_name ?? "", brand: e.brand ?? "", price: e.price?.toString() ?? "", quantity: e.quantity?.toString() ?? "",
      merchant: e.merchant ?? "", notes: e.notes ?? "", verification_status: e.verification_status });
  }

  const save = useCallback(async () => {
    if (!video || !frames.length || saving) return;
    if (!act) { setError("Pick an activity first."); return; }
    setSaving(true);
    try {
      const body = {
        id: editing, frame_id: frames[i].frame_id, activity: act, verification_status: form.verification_status,
        product_name: form.product_name || null, brand: form.brand || null, merchant: form.merchant || null, notes: form.notes || null,
        price: form.price.trim() ? Number(form.price.replace(/,/g, "")) : null, quantity: form.quantity.trim() ? Number(form.quantity) : null,
        from_ai_draft: fromDraft,
      };
      if (body.price !== null && Number.isNaN(body.price)) throw new Error("Price must be a number");
      const r = await api<{ doc: Doc }>(`/admin/labels/videos/${video}/events`, { method: "POST", json: body, admin: token, headers: headers() });
      setDoc(r.doc);
      const draft = drafts.find((d) => d.draft_id === fromDraft);
      const saved = r.doc.events.find((e) => (e as LabelEvent & { from_ai_draft?: string }).from_ai_draft === fromDraft);
      if (draft && saved) await reviewDraft(draft, "accepted", saved.id);
      clearForm(); loadOverview(token);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps -- reviewDraft only uses state captured here
  }, [video, frames, i, act, editing, form, token, headers, saving, loadOverview, fromDraft, drafts]);

  async function remove(id: string) {
    if (!video || !confirm("Delete this label?")) return;
    const r = await api<{ doc: Doc }>(`/admin/labels/videos/${video}/events/${id}`, { method: "DELETE", admin: token, headers: headers() });
    setDoc(r.doc); if (editing === id) clearForm(); loadOverview(token);
  }

  async function toggleReviewed() {
    if (!video || !doc) return;
    const r = await api<{ doc: Doc }>(`/admin/labels/videos/${video}/reviewed`, { method: "POST", json: { reviewed: !doc.reviewed }, admin: token, headers: headers() });
    setDoc(r.doc); loadOverview(token);
  }

  const step = useCallback((d: number) => setI((k) => Math.max(0, Math.min(frames.length - 1, k + d))), [frames.length]);
  const jump = useCallback((d: number) => setI((k) => {
    let n = k + d;
    while (n > 0 && n < frames.length - 1 && !frames[n].transition) n += d;
    return Math.max(0, Math.min(frames.length - 1, n));
  }), [frames]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (document.activeElement?.tagName ?? "").toUpperCase();
      if (["INPUT", "TEXTAREA", "SELECT"].includes(tag)) {
        if (e.key === "Enter" && tag !== "TEXTAREA") { e.preventDefault(); save(); }
        return;
      }
      if (!video) return;
      if (e.key === "ArrowRight") { e.preventDefault(); if (e.shiftKey) jump(1); else step(1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); if (e.shiftKey) jump(-1); else step(-1); }
      else if (/^[0-9]$/.test(e.key) && ov) setAct(ov.activities[(Number(e.key) + 9) % 10] ?? null);
      else if (e.key === "Enter") { e.preventDefault(); save(); }
      else if (e.key === "n" || e.key === "N") { e.preventDefault(); nextPending(fromDraft); }
      else if ((e.key === "x" || e.key === "X") && fromDraft) {
        e.preventDefault();
        const d = drafts.find((x) => x.draft_id === fromDraft);
        if (d) reviewDraft(d, "rejected").then(() => { clearForm(); nextPending(d.draft_id); });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- helpers read the state listed here
  }, [video, ov, save, step, jump, drafts, fromDraft, frames, i]);

  if (!ov) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 sm:px-6">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-muted">Admin</p>
        <h1 className="display mt-3 text-5xl leading-[0.95]">Label <em>recordings.</em></h1>
        <p className="mt-4 text-sm text-muted">Enter the ADMIN_TOKEN from backend/.env.local.</p>
        <form className="mt-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); loadOverview(); }}>
          <input type="password" className="field flex-1" value={token} onChange={(e) => setToken(e.target.value)} aria-label="Admin token" />
          <button className="btn btn-primary">Open</button>
        </form>
        {error && <p className="mt-3 text-sm text-bad" role="alert">{error}</p>}
      </main>
    );
  }

  const videos = [...ov.videos].sort((a, b) => (SPLIT_ORDER[a.split ?? ""] ?? 3) - (SPLIT_ORDER[b.split ?? ""] ?? 3) || Number(a.video_id.split("_")[1]) - Number(b.video_id.split("_")[1]));
  const f = frames[i];

  return (
    <main className="mx-auto max-w-[96rem] px-4 pb-16 pt-8 sm:px-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href="/admin" className="text-xs text-muted underline-offset-2 hover:underline">← Admin analytics</Link>
          <h1 className="display mt-2 text-4xl leading-none sm:text-5xl">Label <em>recordings.</em></h1>
          <p className="mt-2 max-w-2xl text-sm text-muted">
            Mark the frame where each shopping action happens. These human labels train and test the screen-activity model and
            measure the existing detector. Public Quick Commerce dataset (CC BY 4.0); no customer screens.
          </p>
        </div>
        <label className="text-sm">
          <span className="mb-1 block text-xs text-muted">Your name (saved with each label)</span>
          <input className="field w-56" value={annotator} maxLength={80}
            onChange={(e) => { setAnnotator(e.target.value); try { localStorage.setItem("sw.annotator", e.target.value); } catch {} }} />
        </label>
      </div>

      {!ov.available ? (
        <p className="mt-8 rounded-2xl bg-surface-2 px-4 py-3 text-sm">{ov.message}</p>
      ) : (
        <>
          {ov.progress && (
            <div className="mt-6 flex flex-wrap gap-2 text-xs">
              {Object.entries(ov.progress.by_split).sort(([a], [b]) => (SPLIT_ORDER[a] ?? 3) - (SPLIT_ORDER[b] ?? 3)).map(([k, v]) => (
                <span key={k} className="chip !px-3 !py-1.5">{k}: {v.reviewed}/{v.recordings} reviewed · {v.events} labels</span>
              ))}
              {Object.entries(ov.progress.activity_counts).map(([k, v]) => <span key={k} className="chip !px-3 !py-1.5">{nice(k)} {v}</span>)}
            </div>
          )}

          {ov.quality && (
            <details className="mt-4 rounded-2xl bg-surface-2 px-4 py-3 text-xs">
              <summary className="cursor-pointer font-medium">
                Activity-model training: {ov.quality.training_ready ? "ready" : "not ready yet"}
                {(() => {
                  const n = (o: Record<string, string[]>) => Object.values(o).reduce((a, b) => a + b.length, 0);
                  const issues = n(ov.quality.missing_annotations) + n(ov.quality.conflicting_annotations) + n(ov.quality.invalid_annotations);
                  return issues ? ` · ${issues} label issues to check` : "";
                })()}
              </summary>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-muted">
                {ov.quality.not_ready_because.map((g) => <li key={g}>{g}</li>)}
                {Object.entries({ ...ov.quality.invalid_annotations, ...ov.quality.conflicting_annotations }).flatMap(([v, items]) => items.map((it) => <li key={v + it}>{v}: {it}</li>))}
                {Object.entries(ov.quality.missing_annotations).flatMap(([v, items]) => items.map((it) => <li key={v + it}>{v}: {it}</li>))}
              </ul>
              <p className="mt-2 text-muted">Events marked “Unsure” count as UNKNOWN ({ov.quality.unsure_events_counted_as_unknown} so far). Full report: <code>python -m ml.annotation.quality</code>.</p>
            </details>
          )}

          <div className="mt-6 grid gap-6 lg:grid-cols-[200px_minmax(0,1fr)_360px]">
            <nav aria-label="Recordings" className="max-h-[70vh] space-y-1 overflow-y-auto">
              <p className="mb-2 text-xs text-muted">Test recordings first: they are needed to compare the detectors.</p>
              {videos.map((v) => (
                <button key={v.video_id} onClick={() => openVideo(v.video_id)} aria-current={v.video_id === video}
                  className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-sm ${v.video_id === video ? "bg-primary text-on-primary" : "hover:bg-surface-2"}`}>
                  <span>{v.video_id}</span>
                  <span className={`text-xs ${v.video_id === video ? "text-on-primary" : "text-muted"}`}>{v.events} · {v.split}{v.reviewed ? " ✓" : ""}</span>
                </button>
              ))}
            </nav>

            <section className="flex flex-col items-center gap-3">
              {!video ? <p className="mt-20 text-sm text-muted">Choose a recording.</p> : (
                <>
                  <p className="text-xs text-muted" aria-live="polite">
                    {video} · frame {f?.frame_id}/{frames.length} · {f?.timestamp.toFixed(1)} s{f?.transition ? " · screen change" : ""}
                  </p>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  {img && <img src={img} alt={`${video} frame ${f?.frame_id}`} className="max-h-[68vh] max-w-full rounded-2xl border border-line bg-surface-2" />}
                  <div className="relative h-2 w-full max-w-xl" aria-hidden>
                    {drafts.filter((d) => !d.review).map((d) => (
                      <span key={d.draft_id} title={`suggestion: ${nice(d.activity)}`}
                        className={`absolute top-0 h-2 w-0.5 ${d.draft_id === fromDraft ? "bg-ink" : "bg-ink/25"}`}
                        style={{ left: `${(100 * (d.frame_number - 1)) / Math.max(1, frames.length - 1)}%` }} />
                    ))}
                    {doc?.events.map((e) => (
                      <span key={e.id} title={nice(e.activity)} className="absolute top-0 h-2 w-0.5 bg-bad"
                        style={{ left: `${(100 * (e.frame_id - 1)) / Math.max(1, frames.length - 1)}%` }} />
                    ))}
                  </div>
                  <input type="range" min={1} max={frames.length} value={i + 1} onChange={(e) => setI(Number(e.target.value) - 1)}
                    className="w-full max-w-xl" aria-label="Frame" />
                  <div className="flex flex-wrap justify-center gap-2">
                    <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => jump(-1)}>⇤ prev change</button>
                    <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => step(-1)}>← frame</button>
                    <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => step(1)}>frame →</button>
                    <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={() => jump(1)}>next change ⇥</button>
                  </div>
                  <p className="text-[11px] text-muted">Keys: ←/→ frame · Shift+←/→ screen change · 1–0 activity · Enter save · N next suggestion · X reject it</p>
                </>
              )}
            </section>

            <aside className="space-y-4">
              <div className="card p-4">
                <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted">{editing ? "Edit label" : "New label at this frame"}</p>
                {fromDraft && <p className="mt-1 text-[11px] text-muted">Filled from AI suggestion {fromDraft}. Check the frame, fix anything, then save.</p>}
                <div className="mt-3 grid grid-cols-2 gap-1.5">
                  {ov.activities.map((a, k) => (
                    <button key={a} onClick={() => setAct(a)} aria-pressed={act === a}
                      className={`rounded-xl border px-2 py-1.5 text-left text-xs ${act === a ? "border-primary bg-primary text-on-primary" : "border-line hover:border-accent"}`}>
                      <span className="text-muted">{(k + 1) % 10}</span> {nice(a)}
                    </button>
                  ))}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                  {([["product_name", "Product name (as shown)"], ["brand", "Brand"], ["price", "Price (₹)"], ["quantity", "Quantity"], ["merchant", "App / merchant"]] as const).map(([k, label]) => (
                    <label key={k} className={k === "product_name" ? "col-span-2" : ""}>
                      <span className="mb-1 block text-muted">{label}</span>
                      <input className="field w-full" value={form[k]} inputMode={k === "price" ? "decimal" : k === "quantity" ? "numeric" : undefined}
                        onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
                    </label>
                  ))}
                  <label>
                    <span className="mb-1 block text-muted">Certainty</span>
                    <select className="field w-full" value={form.verification_status}
                      onChange={(e) => setForm({ ...form, verification_status: e.target.value as "human_verified" | "needs_review" })}>
                      <option value="human_verified">Sure</option>
                      <option value="needs_review">Unsure: counts as unknown</option>
                    </select>
                  </label>
                  <label className="col-span-2">
                    <span className="mb-1 block text-muted">Notes</span>
                    <textarea className="field w-full" rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
                  </label>
                </div>
                <div className="mt-3 flex gap-2">
                  <button className="btn btn-primary !px-4 !py-2 text-xs" onClick={save} disabled={!video || saving}>{editing ? "Save changes" : "Save label"} (Enter)</button>
                  <button className="btn btn-ghost !px-4 !py-2 text-xs" onClick={clearForm}>Clear</button>
                </div>
                {error && <p className="mt-2 text-xs text-bad" role="alert">{error}</p>}
              </div>

              {doc && (
                <div className="card p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-sm font-medium">{doc.events.length} labels</p>
                    <button className="btn btn-ghost !px-3 !py-1.5 text-xs" onClick={toggleReviewed} aria-pressed={doc.reviewed}>
                      {doc.reviewed ? "✓ Fully reviewed" : "Mark fully reviewed"}
                    </button>
                  </div>
                  <p className="mt-1 text-[11px] text-muted">Fully reviewed = you watched all of it; unlabelled time counts as “no action”.</p>
                  <ul className="mt-3 max-h-[40vh] space-y-2 overflow-y-auto">
                    {doc.events.map((e) => (
                      <li key={e.id} className="rounded-xl border border-line p-2.5 text-xs">
                        <button className="w-full text-left" onClick={() => editEvent(e)}>
                          <span className="font-medium">{nice(e.activity)}</span> · {e.timestamp.toFixed(1)} s
                          {e.verification_status === "needs_review" && <span className="ml-1 text-muted">(unsure)</span>}
                          <span className="block truncate text-muted">
                            {[e.product_name, e.price != null ? `${e.currency ?? ""} ${e.price}` : null, e.quantity ? `×${e.quantity}` : null].filter(Boolean).join(" · ") || "—"}
                          </span>
                        </button>
                        <button className="mt-1 text-[11px] text-muted underline-offset-2 hover:underline" onClick={() => remove(e.id)}>Delete</button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {video && !!drafts.length && (
                <div className="card p-4">
                  <p className="text-sm font-medium">AI suggestions <span className="font-normal text-muted">(not labels)</span></p>
                  <p className="mt-1 text-[11px] text-muted">
                    Drafted from screen text by rules (AI-generated). Nothing here counts until you check the frame and save a label.
                    {" "}{drafts.filter((d) => d.review).length}/{drafts.length} reviewed.
                  </p>
                  <ul className="mt-3 max-h-[40vh] space-y-2 overflow-y-auto">
                    {drafts.map((d) => (
                      <li key={d.draft_id} ref={(el) => { if (el && d.draft_id === fromDraft) el.scrollIntoView({ block: "nearest" }); }}
                        className={`rounded-xl border p-2.5 text-xs ${d.review ? "border-line opacity-60" : d.draft_id === fromDraft ? "border-accent ring-1 ring-accent" : "border-dashed border-line-strong"}`}>
                        <p>
                          <span className="font-medium">{nice(d.activity)}</span> · {d.timestamp_seconds.toFixed(1)} s
                          {d.action_window_start_seconds != null && <span className="text-muted"> (between {d.action_window_start_seconds.toFixed(1)}–{d.timestamp_seconds.toFixed(1)} s)</span>}
                          <span className="ml-1 text-muted">· {d.confidence.toLowerCase()} confidence</span>
                        </p>
                        {(d.product.name || d.search_query) && <p className="truncate text-muted">{d.product.name ?? `“${d.search_query}”`}</p>}
                        <details className="mt-1 text-[11px] text-muted"><summary className="cursor-pointer">Evidence</summary>{d.evidence}</details>
                        <div className="mt-1.5 flex flex-wrap items-center gap-2">
                          {d.review ? (
                            <>
                              <span className="text-[11px]">{d.review.status === "accepted" ? "✓ Used" : "✕ Rejected"} by {d.review.by}</span>
                              <button className="text-[11px] underline-offset-2 hover:underline" onClick={() => reviewDraft(d, "pending")}>Undo</button>
                            </>
                          ) : (
                            <>
                              <button className="btn btn-ghost !px-3 !py-1 text-[11px]" onClick={() => applyDraft(d)}>Check and use</button>
                              <button className="text-[11px] underline-offset-2 hover:underline" onClick={() => reviewDraft(d, "rejected")}>Reject</button>
                            </>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </aside>
          </div>
        </>
      )}
    </main>
  );
}
