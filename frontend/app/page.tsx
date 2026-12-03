"use client";
import { useState } from "react";
import { Building2, Columns2, MessageCircle, LayoutDashboard } from "lucide-react";
import ChatPanel from "@/components/ChatPanel";
import Dashboard from "@/components/Dashboard";

type Mode = "split" | "tenant" | "owner";

export default function Home() {
  const [mode, setMode] = useState<Mode>("split");
  const [tick, setTick] = useState(0);
  const bump = () => setTick((t) => t + 1);
  const opts: [Mode, string, any][] = [["split", "Split", Columns2], ["tenant", "Tenant only", MessageCircle], ["owner", "Owner only", LayoutDashboard]];
  const w = (side: "tenant" | "owner") => mode === "split" ? (side === "tenant" ? "38%" : "62%") : mode === side ? "100%" : "0%";
  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-4">
        <div className="flex items-center gap-2 font-semibold"><Building2 className="h-5 w-5 text-indigo-600" />Estate Manager</div>
        <div role="tablist" aria-label="View mode" className="flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-sm">
          {opts.map(([m, label, Icon]) => (
            <button key={m} role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
              className={`flex items-center gap-1.5 rounded px-3 py-1 ${mode === m ? "bg-white shadow-sm ring-1 ring-slate-200" : "text-slate-500 hover:text-slate-800"}`}>
              <Icon className="h-4 w-4" />{label}</button>))}
        </div>
      </header>
      <main className="flex min-h-0 flex-1">
        <section style={{ width: w("tenant") }} className={`min-w-0 border-r border-slate-200 ${mode === "owner" ? "hidden" : ""}`}><ChatPanel tick={tick} onChange={bump} /></section>
        <section style={{ width: w("owner") }} className={`min-w-0 ${mode === "tenant" ? "hidden" : ""}`}><Dashboard tick={tick} onChange={bump} /></section>
      </main>
    </div>
  );
}
