"use client";
import { useEffect, useState } from "react";
import { CheckCircle2, ShieldCheck, ShieldAlert, ChevronDown, ChevronRight, Paperclip, Plus, Trash2, Send, Wrench } from "lucide-react";
import { API, j, post, inr } from "@/lib/api";

const TABS = ["Action Queue", "Properties & Rent Ledger", "Vendors Directory"];
const CATS = ["ALL", "RENT_PAYMENT", "MAINTENANCE", "VACATE_NOTICE", "OTHER_INFO"];
const label = (s: string) => s.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
const badge: any = {
  PENDING_OWNER_APPROVAL: "bg-indigo-50 text-indigo-700 ring-indigo-200", APPROVED: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  HELD_BY_RULE: "bg-amber-50 text-amber-800 ring-amber-200", NEEDS_CLARIFICATION: "bg-orange-50 text-orange-700 ring-orange-200", REJECTED: "bg-slate-100 text-slate-600 ring-slate-200",
  PAID: "bg-emerald-50 text-emerald-700 ring-emerald-200", PENDING: "bg-amber-50 text-amber-800 ring-amber-200", OVERDUE: "bg-red-50 text-red-700 ring-red-200",
};
const Pill = ({ s, children }: any) => <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${badge[s] || "bg-slate-50 text-slate-700 ring-slate-200"}`}>{children ?? label(s)}</span>;

export default function Dashboard({ tick, onChange }: { tick: number; onChange: () => void }) {
  const [tab, setTab] = useState(0);
  return (
    <div className="flex h-full flex-col">
      <nav className="flex gap-1 border-b border-slate-200 bg-white px-4" role="tablist">
        {TABS.map((t, i) => (
          <button key={t} role="tab" aria-selected={tab === i} onClick={() => setTab(i)}
            className={`-mb-px border-b-2 px-3 py-2.5 text-sm ${tab === i ? "border-indigo-600 font-medium text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800"}`}>{t}</button>))}
      </nav>
      <div className="scroll-thin flex-1 overflow-y-auto p-4">
        {tab === 0 && <Queue tick={tick} onChange={onChange} />}
        {tab === 1 && <Ledger tick={tick} />}
        {tab === 2 && <Vendors />}
      </div>
    </div>
  );
}

function Queue({ tick, onChange }: any) {
  const [tickets, setTickets] = useState<any[]>([]);
  const [kpi, setKpi] = useState<any>({});
  const [f, setF] = useState("ALL");
  const load = () => { j("/api/tickets").then(setTickets).catch(() => {}); j("/api/tickets/kpis").then(setKpi).catch(() => {}); };
  useEffect(() => { load(); const i = setInterval(load, 3000); return () => clearInterval(i); }, [tick]);
  const act = async (path: string) => { try { await post(path); } catch (e: any) { alert(e.message); } load(); onChange(); };
  const K = [["Pending approvals", kpi.pending_approvals], ["Rent collected (this month)", inr(kpi.rent_collected)], ["Active maintenance", kpi.active_maintenance], ["Rule holds", kpi.rule_holds]];
  const shown = tickets.filter((t) => f === "ALL" || t.category === f);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 xl:grid-cols-4">
        {K.map(([k, v]: any) => <div key={k} className="bg-white p-3"><div className="text-xs text-slate-500">{k}</div><div className="mt-1 text-xl font-semibold tabular-nums">{v ?? "–"}</div></div>)}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {CATS.map((c) => <button key={c} onClick={() => setF(c)} className={`rounded-md border px-2.5 py-1 text-xs ${f === c ? "border-indigo-600 bg-indigo-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>{c === "ALL" ? "All" : label(c)}</button>)}
      </div>
      {shown.length === 0 && <div className="rounded-lg border border-dashed border-slate-300 bg-white p-10 text-center text-sm text-slate-500">Queue is empty. Run a demo case in the chat on the left, or send a message as a tenant.</div>}
      {shown.map((t) => <Card key={t.id} t={t} act={act} />)}
    </div>
  );
}

function Card({ t, act }: any) {
  const [open, setOpen] = useState(false);
  const ex = t.extracted || {}, done = t.status === "APPROVED" || t.status === "REJECTED";
  const fields = { ...ex }; ["input_text", "transcript", "ocr_text", "rule_decision", "settlement", "entities", "category"].forEach((k) => delete fields[k]);
  const meter = t.confidence_score >= 0.75 ? "bg-emerald-500" : "bg-amber-500";
  const isImg = /\.(png|jpe?g)$/i.test(t.attachment_url || "");
  const banner = t.status === "HELD_BY_RULE" ? "border-amber-300 bg-amber-50 text-amber-900" : t.status === "NEEDS_CLARIFICATION" ? "border-orange-300 bg-orange-50 text-orange-900" : "border-slate-200 bg-slate-50 text-slate-700";
  return (
    <article className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-2.5">
        <div className="font-semibold">{t.flat ? `${t.flat.flat_number} · ${t.flat.tenant_name}` : "Unidentified sender"}</div>
        <span className="text-xs text-slate-400">{t.sender_phone}</span>
        <div className="ml-auto flex items-center gap-1.5"><Pill s="CAT">{label(t.category)}</Pill><Pill s={t.status} /></div>
      </div>
      <div className="grid gap-4 p-4 md:grid-cols-[1fr_auto]">
        <div className="space-y-3 min-w-0">
          <div className="flex items-center gap-2 text-xs"><span className="w-24 text-slate-500">Match confidence</span>
            <div className="h-1.5 w-32 rounded bg-slate-100"><div className={`h-1.5 rounded ${meter}`} style={{ width: `${t.confidence_score * 100}%` }} /></div>
            <span className="font-medium tabular-nums">{t.confidence_score.toFixed(2)}</span>
            <span className={`ml-auto inline-flex items-center gap-1 ${t.guardrail_status === "PASS" ? "text-emerald-700" : "text-red-700"}`}>{t.guardrail_status === "PASS" ? <ShieldCheck className="h-4 w-4" /> : <ShieldAlert className="h-4 w-4" />}SIE Guard: {t.guardrail_status}</span></div>
          {t.rule_decision && <div className={`rounded-md border px-3 py-2 text-sm ${banner}`}>{t.rule_decision}</div>}
          {(ex.transcript || ex.ocr_text || ex.input_text) && <p className="text-sm text-slate-600">“{ex.input_text || ex.transcript || ex.ocr_text}”</p>}
          <pre className="scroll-thin max-h-40 overflow-auto rounded-md bg-slate-900 p-2.5 text-xs leading-relaxed text-slate-100">{JSON.stringify({ ...fields, ...(ex.settlement ? { settlement: ex.settlement } : {}) }, null, 2)}</pre>
          {t.category === "MAINTENANCE" && <div className="flex items-center gap-2 text-sm"><Wrench className="h-4 w-4 text-slate-400" />{t.vendor ? <span>{t.vendor.name} — {t.vendor.phone}{t.vendor_notified && <span className="ml-2 text-emerald-700">Dispatched</span>}</span> : <span className="text-red-600">No active vendor for this category. Add one in Vendors.</span>}</div>}
          {t.category === "VACATE_NOTICE" && ex.settlement && <dl className="grid max-w-sm grid-cols-2 gap-x-4 gap-y-0.5 text-sm"><dt className="text-slate-500">Deposit</dt><dd className="text-right">{inr(ex.settlement.security_deposit)}</dd><dt className="text-slate-500">Pending arrears</dt><dd className="text-right">− {inr(ex.settlement.pending_arrears)}</dd><dt className="text-slate-500">Notice shortfall {ex.settlement.flags?.includes("NOTICE_SHORTFALL") && <span className="text-amber-700">({ex.settlement.notice_shortfall_days}d)</span>}</dt><dd className="text-right">− {inr(ex.settlement.notice_shortfall_amount)}</dd><dt className="font-medium">Estimated refund</dt><dd className="text-right font-medium">{inr(ex.settlement.estimated_refund)}</dd></dl>}
          <div className="rounded-md border border-slate-200 p-2.5 text-sm"><div className="mb-0.5 text-xs text-slate-500">Drafted reply ({t.reply_language})</div>{t.draft_reply}</div>
        </div>
        {t.attachment_url && <a href={API + t.attachment_url} target="_blank" className="block h-28 w-28 shrink-0 overflow-hidden rounded-md border border-slate-200 bg-slate-50">{isImg ? <img src={API + t.attachment_url} alt="Attachment" className="h-full w-full object-cover" /> : <div className="flex h-full flex-col items-center justify-center gap-1 text-xs text-slate-500"><Paperclip className="h-5 w-5" />Open file</div>}</a>}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 px-4 py-2.5">
        {!done && t.status !== "NEEDS_CLARIFICATION" && <>
          {t.status === "HELD_BY_RULE" && <button onClick={() => confirm("Override the arrears hold and dispatch the vendor?") && act(`/api/tickets/${t.id}/approve?override=true`)} className="rounded-md bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700">Override hold</button>}
          {t.status !== "HELD_BY_RULE" && <button disabled={t.guardrail_status === "BLOCKED"} onClick={() => act(`/api/tickets/${t.id}/approve`)} className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40">
            {t.category === "OTHER_INFO" ? <Send className="h-4 w-4" /> : <CheckCircle2 className="h-4 w-4" />}
            {{ RENT_PAYMENT: "Verify & Mark Paid", MAINTENANCE: "Approve & Dispatch Vendor", VACATE_NOTICE: "Acknowledge & Schedule Inspection", OTHER_INFO: "Send Drafted Reply" }[t.category as string]}</button>}
          <button onClick={() => act(`/api/tickets/${t.id}/reject`)} className="rounded-md border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50">Reject</button></>}
        {t.status === "NEEDS_CLARIFICATION" && <span className="text-sm text-orange-700">Waiting for the sender to reply with a flat number.</span>}
        {done && <span className="text-sm text-slate-500">{t.status === "APPROVED" ? "Done. Messages sent in chat." : "Rejected."}</span>}
        <button onClick={() => setOpen(!open)} className="ml-auto inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800">{open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}View SIE Trace</button>
      </div>
      {open && <div className="border-t border-slate-100 bg-slate-50 p-4">
        <div className="mb-2 text-xs text-slate-500">SIE mode: <b>{t.trace?.sie_mode}</b></div>
        <div className="space-y-2">{(t.trace?.steps || []).map((s: any, i: number) => (
          <div key={i} className="rounded-md border border-slate-200 bg-white p-2 text-xs">
            <div className="flex flex-wrap gap-x-3"><b>{s.step}</b><code className="text-indigo-700">client.{s.sie_primitive}()</code><span className="text-slate-500">{s.model}</span><span className="text-slate-400">{s.mode} · {s.latency_ms}ms</span></div>
            {s.error && <div className="mt-1 text-red-600">Error: {s.error}</div>}
            <pre className="scroll-thin mt-1 max-h-32 overflow-auto text-[11px] text-slate-700">{JSON.stringify(s.output, null, 2)}</pre></div>))}</div>
        <details className="mt-2 text-xs"><summary className="cursor-pointer text-slate-500">Raw trace JSON</summary><pre className="scroll-thin mt-1 max-h-60 overflow-auto rounded bg-slate-900 p-2 text-slate-100">{JSON.stringify(t.trace, null, 2)}</pre></details>
      </div>}
    </article>
  );
}

function Ledger({ tick }: any) {
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => { const l = () => j("/api/flats").then(setRows).catch(() => {}); l(); const i = setInterval(l, 3000); return () => clearInterval(i); }, [tick]);
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
      <table className="w-full text-sm">
        <thead className="border-b border-slate-200 bg-slate-50 text-left text-xs text-slate-500"><tr>{["Flat", "Tenant", "Phone", "Language", "Monthly rent", "Arrears", "Deposit", "Lease ends", "Status"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id} className="border-b border-slate-100 last:border-0">
            <td className="px-3 py-2 font-medium">{r.flat_number}</td><td className="px-3 py-2">{r.tenant_name}</td><td className="px-3 py-2 text-slate-500">{r.phone}</td><td className="px-3 py-2">{r.preferred_language}</td>
            <td className="px-3 py-2 tabular-nums">{inr(r.monthly_rent)}</td><td className={`px-3 py-2 tabular-nums ${r.arrears_amount > 10000 ? "font-medium text-red-600" : ""}`}>{inr(r.arrears_amount)}</td><td className="px-3 py-2 tabular-nums">{inr(r.security_deposit)}</td><td className="px-3 py-2">{r.lease_end_date}</td><td className="px-3 py-2"><Pill s={r.rent_status} /></td></tr>))}</tbody>
      </table>
    </div>
  );
}

function Vendors() {
  const [vs, setVs] = useState<any[]>([]);
  const [n, setN] = useState({ name: "", category: "PLUMBING", phone: "" });
  const load = () => j("/api/vendors").then(setVs).catch(() => {});
  useEffect(() => { load(); }, []);
  const save = (v: any) => j("/api/vendors/" + v.id, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(v) }).then(load);
  const add = async () => { if (!n.name || !n.phone) return; await j("/api/vendors", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(n) }); setN({ ...n, name: "", phone: "" }); load(); };
  const inp = "rounded-md border border-slate-200 px-2 py-1.5 text-sm";
  const cats = ["PLUMBING", "ELECTRICAL", "CARPENTRY", "GENERAL"];
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-500">The agent picks the first active vendor in the matching category when it routes a maintenance issue.</p>
      <div className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
        {vs.map((v) => (
          <div key={v.id} className="flex flex-wrap items-center gap-2 p-2.5">
            <input className={inp + " w-44"} defaultValue={v.name} onBlur={(e) => e.target.value !== v.name && save({ ...v, name: e.target.value })} aria-label="Vendor name" />
            <select className={inp} value={v.category} onChange={(e) => save({ ...v, category: e.target.value })} aria-label="Category">{cats.map((c) => <option key={c}>{c}</option>)}</select>
            <input className={inp + " w-40"} defaultValue={v.phone} onBlur={(e) => e.target.value !== v.phone && save({ ...v, phone: e.target.value })} aria-label="Phone" />
            <label className="flex items-center gap-1 text-sm text-slate-600"><input type="checkbox" checked={v.active} onChange={(e) => save({ ...v, active: e.target.checked })} />Active</label>
            <button aria-label="Delete vendor" onClick={() => confirm(`Delete ${v.name}?`) && j("/api/vendors/" + v.id, { method: "DELETE" }).then(load)} className="ml-auto rounded p-1.5 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 className="h-4 w-4" /></button>
          </div>))}
      </div>
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-slate-300 bg-white p-2.5">
        <input className={inp + " w-44"} placeholder="Vendor name" value={n.name} onChange={(e) => setN({ ...n, name: e.target.value })} />
        <select className={inp} value={n.category} onChange={(e) => setN({ ...n, category: e.target.value })}>{cats.map((c) => <option key={c}>{c}</option>)}</select>
        <input className={inp + " w-40"} placeholder="+91 …" value={n.phone} onChange={(e) => setN({ ...n, phone: e.target.value })} />
        <button onClick={add} className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"><Plus className="h-4 w-4" />Add vendor</button>
      </div>
    </div>
  );
}
