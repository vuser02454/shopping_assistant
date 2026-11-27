"use client";

import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { groupColor, inr } from "@/lib/api";

const axis = { fontSize: 11, fill: "currentColor", opacity: 0.6 };

function Tip({ active, payload, label, money }: { active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string; money?: boolean }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-black/10 bg-white px-3 py-2 text-xs text-[#000000] shadow-lg">
      <p className="mb-1 font-semibold">{label}</p>
      {payload.map((p) => (
        <p key={p.name} className="num flex items-center gap-2">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
          {p.name}: {money ? inr(p.value) : p.value}
        </p>
      ))}
    </div>
  );
}

/** Single series: actual monthly spend from completed purchases. */
export function MonthlySpend({ data }: { data: { month: string; spend: number; purchases: number }[] }) {
  const rows = data.map((d) => ({ ...d, label: new Date(d.month + "-01").toLocaleDateString("en-IN", { month: "short" }) }));
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeOpacity={0.08} />
        <XAxis dataKey="label" tick={axis} axisLine={false} tickLine={false} />
        <YAxis tick={axis} axisLine={false} tickLine={false} width={56} tickFormatter={(v) => inr(v)} />
        <Tooltip content={<Tip money />} cursor={{ fillOpacity: 0.05 }} />
        <Bar dataKey="spend" name="Actual spend" fill="var(--accent)" radius={[4, 4, 0, 0]} maxBarSize={28} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Weekly interactions per category group, stacked. Legend is always rendered beside it. */
export function InterestOverTime({ data, groups }: { data: Record<string, string | number>[]; groups: string[] }) {
  const rows = data.map((d) => ({ ...d, label: new Date(String(d.week)).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) }));
  return (
    <div>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} strokeOpacity={0.08} />
          <XAxis dataKey="label" tick={axis} axisLine={false} tickLine={false} />
          <YAxis tick={axis} axisLine={false} tickLine={false} width={32} allowDecimals={false} />
          <Tooltip content={<Tip />} cursor={{ fillOpacity: 0.05 }} />
          {groups.map((g, i) => (
            <Bar key={g} dataKey={g} name={g} stackId="a" fill={groupColor(g)} stroke="var(--surface)" strokeWidth={2}
              radius={i === groups.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={32} />
          ))}
        </BarChart>
      </ResponsiveContainer>
      <Legend groups={groups} />
    </div>
  );
}

export function Legend({ groups }: { groups: string[] }) {
  return (
    <div className="mt-2 flex flex-wrap gap-3 text-xs">
      {groups.map((g) => (
        <span key={g} className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: groupColor(g) }} /> {g}
        </span>
      ))}
    </div>
  );
}

/** Horizontal labelled bars: name and value are always visible text (no colour-only identity). */
export function LabelledBars({ rows, format = (v: number) => String(v), dark = false }: {
  rows: { label: string; value: number; color?: string; note?: string }[]; format?: (v: number) => string; dark?: boolean;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.label} title={`${r.label}: ${format(r.value)}`}>
          <div className="mb-1 flex justify-between text-sm">
            <span className="font-medium">{r.label}</span>
            <span className="num">{format(r.value)}{r.note ? <span className="ml-2 text-xs opacity-60">{r.note}</span> : null}</span>
          </div>
          <div className={`h-2.5 overflow-hidden rounded-full ${dark ? "bg-white/10" : "bg-black/5"}`}>
            <div className="h-full rounded-full transition-[width] duration-1000 ease-out" style={{ width: `${(r.value / max) * 100}%`, background: r.color ?? groupColor(r.label) }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Single-series line for admin trends. */
export function TrendLine({ data, x, y, name, money = false }: { data: Record<string, number | string>[]; x: string; y: string; name: string; money?: boolean }) {
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} strokeOpacity={0.08} />
        <XAxis dataKey={x} tick={axis} axisLine={false} tickLine={false} />
        <YAxis tick={axis} axisLine={false} tickLine={false} width={money ? 84 : 40} tickFormatter={(v) => (money ? inr(v) : String(v))} />
        <Tooltip content={<Tip money={money} />} />
        <Line dataKey={y} name={name} stroke="var(--accent)" strokeWidth={2} dot={data.length <= 12 ? { r: 4, strokeWidth: 2, stroke: "var(--surface)" } : false} activeDot={{ r: 5 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}
