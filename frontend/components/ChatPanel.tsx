"use client";
import { useEffect, useRef, useState } from "react";
import { Paperclip, Send, FileText, Wrench, User, HelpCircle, Zap } from "lucide-react";
import { API, j, post } from "@/lib/api";

const kindIcon: any = { tenant: User, unknown: HelpCircle, vendor: Wrench };

export default function ChatPanel({ tick, onChange }: { tick: number; onChange: () => void }) {
  const [contacts, setContacts] = useState<any[]>([]);
  const [presets, setPresets] = useState<any[]>([]);
  const [phone, setPhone] = useState("");
  const [msgs, setMsgs] = useState<any[]>([]);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { j("/api/simulator/contacts").then((c) => { setContacts(c); setPhone((p) => p || c[0]?.phone); }).catch(() => setErr("Backend not reachable at " + API));
    j("/api/simulator/presets").then(setPresets).catch(() => {}); }, []);
  const load = () => phone && j("/api/simulator/thread?phone=" + encodeURIComponent(phone)).then(setMsgs).catch(() => {});
  useEffect(() => { load(); const i = setInterval(load, 2500); return () => clearInterval(i); }, [phone, tick]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs.length, phone]);

  const send = async () => {
    if (!text.trim() && !file) return; // empty text is fine when a document is attached
    setBusy(true); setErr("");
    const fd = new FormData(); fd.append("phone", phone); fd.append("text", text); if (file) fd.append("file", file);
    try { await j("/api/simulator/message", { method: "POST", body: fd }); setText(""); setFile(null); if (fileRef.current) fileRef.current.value = ""; await load(); onChange(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const runPreset = async (id: number) => {
    setBusy(true); setErr("");
    try { const r = await post("/api/simulator/preset/" + id); setPhone(r.phone); onChange(); } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const cur = contacts.find((c) => c.phone === phone);

  return (
    <div className="flex h-full flex-col">
      <div className="bg-wa-head text-white">
        <div className="flex items-center gap-2 px-3 py-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-white/20">{cur && (() => { const I = kindIcon[cur.kind]; return <I className="h-5 w-5" />; })()}</div>
          <div className="min-w-0"><div className="truncate font-medium leading-tight">{cur?.name || "…"}</div><div className="text-xs text-white/70">{cur?.phone}</div></div>
        </div>
        <div className="scroll-thin flex gap-1.5 overflow-x-auto px-2 pb-2" role="tablist" aria-label="Switch chat">
          {contacts.map((c) => (
            <button key={c.phone} role="tab" aria-selected={c.phone === phone} onClick={() => setPhone(c.phone)}
              className={`shrink-0 rounded-full px-3 py-1 text-xs ${c.phone === phone ? "bg-white text-wa-head font-medium" : "bg-white/15 hover:bg-white/25"}`}>
              {c.kind === "vendor" ? "🔧 " : ""}{c.name}</button>))}
        </div>
      </div>
      <div className="border-b border-slate-200 bg-white px-2 py-1.5">
        <div className="mb-1 flex items-center gap-1 text-xs text-slate-500"><Zap className="h-3 w-3" />One-click demo cases</div>
        <div className="scroll-thin flex gap-1.5 overflow-x-auto">
          {presets.map((p) => (
            <button key={p.id} disabled={busy} onClick={() => runPreset(p.id)} className="shrink-0 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs hover:border-indigo-300 hover:bg-indigo-50 disabled:opacity-50">
              <span className="font-medium">Case {p.id}</span> <span className="text-slate-500">{p.label}</span></button>))}
        </div>
      </div>
      <div className="chat-bg scroll-thin flex-1 space-y-1.5 overflow-y-auto p-3">
        {msgs.length === 0 && <p className="mx-auto mt-10 max-w-xs rounded-lg bg-white/80 p-3 text-center text-sm text-slate-500">No messages yet. Run a demo case above or type as {cur?.name}.</p>}
        {msgs.map((m) => {
          const mine = m.sender_type === "TENANT"; // tenant is "me" in the simulator
          const url = m.media_url ? API + m.media_url : "";
          return (
            <div key={m.id} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[82%] rounded-lg px-2.5 py-1.5 text-sm shadow-sm ${mine ? "bg-wa-green" : "bg-white"}`}>
                {m.sender_type === "AGENT" && <div className="text-[11px] font-medium text-teal-700">Estate Desk</div>}
                {m.sender_type === "VENDOR_DISPATCH" && <div className="text-[11px] font-medium text-amber-700">Dispatch from Owner</div>}
                {m.media_type === "image" && <img src={url} alt="attachment" className="mb-1 max-h-56 rounded" />}
                {m.media_type === "audio" && <audio controls src={url} className="mb-1 h-9 w-56" />}
                {m.media_type === "pdf" && <a href={url} target="_blank" className="mb-1 flex items-center gap-2 rounded bg-slate-100 p-2 text-xs"><FileText className="h-4 w-4 text-red-500" />PDF document</a>}
                {m.content && <div className="whitespace-pre-wrap break-words">{m.content}</div>}
                <div className="text-right text-[10px] text-slate-400">{new Date(m.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}{mine && " ✓✓"}</div>
              </div>
            </div>);
        })}
        <div ref={end} />
      </div>
      {err && <div className="bg-red-50 px-3 py-1 text-xs text-red-700">{err}</div>}
      {file && <div className="flex items-center justify-between bg-slate-100 px-3 py-1 text-xs"><span className="truncate">📎 {file.name}</span><button onClick={() => { setFile(null); if (fileRef.current) fileRef.current.value = ""; }} className="text-slate-500">Remove</button></div>}
      <div className="flex items-center gap-2 bg-slate-100 p-2">
        <input ref={fileRef} type="file" hidden accept=".jpg,.jpeg,.png,.pdf,.ogg,.mp3,.wav" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <button aria-label="Attach file" onClick={() => fileRef.current?.click()} className="rounded-full p-2 text-slate-600 hover:bg-slate-200"><Paperclip className="h-5 w-5" /></button>
        <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()} placeholder={`Message as ${cur?.name || "…"}`} className="min-w-0 flex-1 rounded-full border border-slate-200 bg-white px-4 py-2 text-sm" />
        <button aria-label="Send" disabled={busy || (!text.trim() && !file)} onClick={send} className="rounded-full bg-wa-head p-2 text-white disabled:opacity-40"><Send className="h-5 w-5" /></button>
      </div>
    </div>
  );
}
