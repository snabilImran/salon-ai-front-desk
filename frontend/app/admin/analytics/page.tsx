"use client";

// Phase 5 — the owner's dashboard: is the AI receptionist earning its keep?
// KPI tiles + one bar chart (bookings/day) + plain tables. No chart library:
// a single-series bar chart is just divs with heights.

import { useEffect, useState } from "react";
import Link from "next/link";

const API = "http://localhost:8000";

type Summary = {
  bookings: {
    total: number;
    booked: number;
    cancelled: number;
    upcoming: { id: number; customer_name: string; date: string; time: string; service: string; stylist: string }[];
    top_services: { service: string; bookings: number }[];
    by_day: { day: string; bookings: number }[];
  };
  intake: { total: number; approved: number; needs_review: number; rejected: number };
  sms: { outbox_messages: number };
  ai_usage: { enabled: boolean; days: { day: string; traces: number; cost_usd: number }[] };
};

function Tile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-2xl bg-white p-4 shadow">
      <div className="text-xs text-gray-500">{label}</div>
      <div className="mt-1 text-3xl font-semibold text-gray-800">{value}</div>
      {hint && <div className="mt-1 text-[11px] text-gray-400">{hint}</div>}
    </div>
  );
}

export default function Analytics() {
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API}/api/analytics`)
      .then((r) => r.json())
      .then(setData)
      .catch(() => setError("Cannot reach the backend on port 8000 — is it running?"));
  }, []);

  if (error) return <p className="p-8 text-sm text-red-600">{error}</p>;
  if (!data) return <p className="p-8 text-sm text-gray-400">Loading the numbers…</p>;

  const aiCost = data.ai_usage.days.reduce((s, d) => s + d.cost_usd, 0);
  const aiTraces = data.ai_usage.days.reduce((s, d) => s + d.traces, 0);
  const maxDay = Math.max(1, ...data.bookings.by_day.map((d) => d.bookings));

  return (
    <div className="min-h-screen bg-gradient-to-br from-rose-50 via-purple-50 to-amber-50 p-6">
      <div className="mx-auto max-w-4xl">
        <header className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold text-gray-800">📔 Salon Dashboard</h1>
            <p className="text-sm text-gray-500">
              What your AI front desk has been doing.
            </p>
          </div>
          <Link href="/admin" className="rounded-full bg-white px-4 py-2 text-xs text-purple-700 shadow hover:bg-purple-50">
            👀 Intake review →
          </Link>
        </header>

        {/* KPI tiles — hero numbers wear text colors, per the viz rules */}
        <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Tile label="Active bookings" value={data.bookings.booked} />
          <Tile label="All-time bookings" value={data.bookings.total}
                hint={`${data.bookings.cancelled} cancelled`} />
          <Tile label="Forms read" value={data.intake.total}
                hint={`${data.intake.needs_review} awaiting review`} />
          <Tile label="Texts sent" value={data.sms.outbox_messages} />
          <Tile label="AI conversations" value={aiTraces} hint="last 7 days" />
          <Tile label="AI cost" value={`$${aiCost.toFixed(2)}`} hint="last 7 days" />
        </div>

        {/* Bookings per day — single series: one hue, no legend, hover tooltips */}
        <div className="mb-6 rounded-2xl bg-white p-4 shadow">
          <h2 className="mb-3 text-sm font-medium text-gray-700">Bookings per day (last 14 days)</h2>
          {data.bookings.by_day.length === 0 ? (
            <p className="text-xs text-gray-400">No bookings yet.</p>
          ) : (
            <div className="flex h-36 items-end gap-2 border-b border-gray-200 pb-px">
              {data.bookings.by_day.map((d) => (
                <div key={d.day} className="group flex flex-1 flex-col items-center gap-1">
                  <span className="text-[11px] text-gray-600">{d.bookings}</span>
                  <div
                    className="w-full max-w-10 rounded-t bg-purple-600 transition group-hover:bg-purple-700"
                    style={{ height: `${(d.bookings / maxDay) * 100}px` }}
                    title={`${d.day}: ${d.bookings} booking${d.bookings === 1 ? "" : "s"}`}
                  />
                  <span className="text-[10px] text-gray-400">{d.day.slice(5)}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Upcoming appointments */}
          <div className="rounded-2xl bg-white p-4 shadow">
            <h2 className="mb-3 text-sm font-medium text-gray-700">Upcoming appointments</h2>
            {data.bookings.upcoming.length === 0 ? (
              <p className="text-xs text-gray-400">Nothing on the calendar.</p>
            ) : (
              <table className="w-full text-left text-xs text-gray-600">
                <thead className="text-[10px] uppercase text-gray-400">
                  <tr><th className="pb-2">When</th><th className="pb-2">Customer</th><th className="pb-2">Service</th><th className="pb-2">With</th></tr>
                </thead>
                <tbody>
                  {data.bookings.upcoming.map((u) => (
                    <tr key={u.id} className="border-t border-gray-100">
                      <td className="py-2">{u.date} {u.time}</td>
                      <td className="py-2">{u.customer_name}</td>
                      <td className="py-2">{u.service}</td>
                      <td className="py-2">{u.stylist}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* Top services + AI usage */}
          <div className="space-y-6">
            <div className="rounded-2xl bg-white p-4 shadow">
              <h2 className="mb-3 text-sm font-medium text-gray-700">Most booked services</h2>
              {data.bookings.top_services.length === 0 ? (
                <p className="text-xs text-gray-400">No bookings yet.</p>
              ) : (
                <ul className="space-y-1 text-xs text-gray-600">
                  {data.bookings.top_services.map((s) => (
                    <li key={s.service} className="flex justify-between border-t border-gray-100 py-1.5 first:border-0">
                      <span>{s.service}</span>
                      <span className="text-gray-800">{s.bookings}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="rounded-2xl bg-white p-4 shadow">
              <h2 className="mb-3 text-sm font-medium text-gray-700">AI usage (flight recorder)</h2>
              {!data.ai_usage.enabled ? (
                <p className="text-xs text-gray-400">Langfuse not configured.</p>
              ) : (
                <table className="w-full text-left text-xs text-gray-600">
                  <thead className="text-[10px] uppercase text-gray-400">
                    <tr><th className="pb-2">Day</th><th className="pb-2">Conversations</th><th className="pb-2">Cost</th></tr>
                  </thead>
                  <tbody>
                    {data.ai_usage.days.map((d) => (
                      <tr key={d.day} className="border-t border-gray-100">
                        <td className="py-1.5">{d.day}</td>
                        <td className="py-1.5">{d.traces}</td>
                        <td className="py-1.5">${d.cost_usd.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
