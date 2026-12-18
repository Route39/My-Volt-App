import DateRangeFilter, { inRange } from "@/components/DateRangeFilter";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Search, Loader2, ArrowLeft, Send, Paperclip, Mic, Trash2, FileText, Download, Phone, X, Ticket, RefreshCw, MapPin } from "lucide-react";
import { api } from "@/lib/api";

const STATUS = {
  open:        { label: "Open",        cls: "bg-blue-100 text-blue-700",     dot: "bg-blue-500",   border: "border-l-blue-500",   btn: "bg-blue-600 hover:bg-blue-700" },
  seen:        { label: "Seen",        cls: "bg-purple-100 text-purple-700", dot: "bg-purple-500", border: "border-l-purple-500", btn: "bg-purple-600 hover:bg-purple-700" },
  in_progress: { label: "In Progress", cls: "bg-amber-100 text-amber-800",   dot: "bg-amber-500",  border: "border-l-amber-500",  btn: "bg-amber-500 hover:bg-amber-600" },
  pending:     { label: "Pending",     cls: "bg-orange-100 text-orange-700", dot: "bg-orange-500", border: "border-l-orange-500", btn: "bg-orange-500 hover:bg-orange-600" },
  resolved:    { label: "Resolved",    cls: "bg-green-100 text-green-700",   dot: "bg-green-500",  border: "border-l-green-500",  btn: "bg-green-600 hover:bg-green-700" },
  not_solved:  { label: "Not Solved",  cls: "bg-red-100 text-red-700",       dot: "bg-red-500",    border: "border-l-red-500",    btn: "bg-red-600 hover:bg-red-700" },
};
const ORDER = ["open", "seen", "in_progress", "pending", "resolved", "not_solved"];
const sMeta = (s) => STATUS[s] || STATUS.open;
const MAX = 25 * 1024 * 1024;
const OK_EXT = ["jpg","jpeg","png","webp","gif","heic","pdf","mp4","mov","3gp","webm","m4a","mp3","aac","ogg","oga","wav","weba"];
const MIME_EXT = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf", "video/mp4": "mp4",
  "video/quicktime": "mov", "video/webm": "webm", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/ogg": "ogg", "audio/wav": "wav", "audio/webm": "weba" };

const fmtDT = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "");
const fmtTime = (iso) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const fmtSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
const fmtSecs = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const errMsg = (e, d) => e?.response?.data?.detail || d;

function withExt(f) {
  const ext = (f.name || "").includes(".") ? f.name.split(".").pop().toLowerCase() : "";
  if (OK_EXT.includes(ext)) return f;
  const e2 = MIME_EXT[(f.type || "").split(";")[0]];
  return e2 ? new File([f], `${f.name || "file"}.${e2}`, { type: f.type }) : f;
}

function StatusPill({ s }) {
  const m = sMeta(s);
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full text-[11px] font-semibold px-2.5 py-0.5 whitespace-nowrap ${m.cls}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${m.dot}`} />{m.label}
    </span>
  );
}

function useBlobUrl(mid) {
  const [url, setUrl] = useState(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let u, alive = true;
    api.get(`/chats/media/${mid}`, { responseType: "blob" })
      .then((r) => { if (alive) { u = URL.createObjectURL(r.data); setUrl(u); } })
      .catch(() => alive && setErr(true));
    return () => { alive = false; if (u) URL.revokeObjectURL(u); };
  }, [mid]);
  return [url, err];
}

function MediaView({ media, mine, onZoom }) {
  const [url, err] = useBlobUrl(media.id);
  if (err) return <div className="text-xs opacity-70 py-2">Could not load file</div>;
  if (!url) return <div className="w-48 h-20 flex items-center justify-center"><Loader2 className="w-5 h-5 animate-spin opacity-60" /></div>;
  if (media.kind === "image") return <img src={url} alt="" onClick={() => onZoom(url)} className="rounded-lg max-h-60 max-w-full object-cover cursor-pointer" />;
  if (media.kind === "video") return <video src={url} controls preload="metadata" className="rounded-lg max-h-60 w-72 max-w-full bg-black" />;
  if (media.kind === "audio" || media.kind === "voice")
    return <div className="flex items-center gap-2">{media.kind === "voice" && <Mic className="w-4 h-4 opacity-80" />}<audio src={url} controls preload="metadata" className="h-10 w-64 max-w-full" /></div>;
  return (
    <a href={url} download={media.name} target="_blank" rel="noreferrer" className={`flex items-center gap-3 p-2.5 rounded-lg ${mine ? "bg-red-800/40" : "bg-slate-100"}`}>
      <FileText className="w-7 h-7 shrink-0" />
      <div className="min-w-0"><div className="text-sm font-semibold truncate max-w-[200px]">{media.name}</div><div className="text-[11px] opacity-70">{fmtSize(media.size)}</div></div>
      <Download className="w-4 h-4 shrink-0" />
    </a>
  );
}

function useRecorder(onDone, onError) {
  const [rec, setRec] = useState(null);
  const ref = useRef(null);
  const start = async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") { onError("Voice recording is not supported in this browser"); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
      const mr = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const chunks = [];
      const started = Date.now();
      mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      const timer = setInterval(() => {
        const secs = Math.floor((Date.now() - started) / 1000);
        setRec({ secs });
        if (secs >= 300 && mr.state === "recording") mr.stop();
      }, 500);
      ref.current = { mr, cancel: false };
      mr.onstop = () => {
        clearInterval(timer);
        stream.getTracks().forEach((t) => t.stop());
        const r = ref.current; ref.current = null; setRec(null);
        if (!r || r.cancel || !chunks.length) return;
        const mime = (mr.mimeType || type || "audio/webm").split(";")[0];
        onDone(new File(chunks, `voice-note.${mime.includes("mp4") ? "m4a" : "webm"}`, { type: mime }));
      };
      mr.start(250);
      setRec({ secs: 0 });
    } catch { onError("Please allow microphone permission"); }
  };
  const stop = useCallback((cancel) => { const r = ref.current; if (r) { r.cancel = cancel; r.mr.stop(); } }, []);
  useEffect(() => () => stop(true), [stop]);
  return { rec, start, stop };
}

export default function TicketsPage() {
  const [status, setStatus] = useState("all");
  const [q, setQ] = useState("");
  const [dr, setDr] = useState({ from: "", to: "" });
  const [data, setData] = useState(null);
  const [selId, setSelId] = useState(null);
  const [sel, setSel] = useState(null);
  const [note, setNote] = useState("");
  const [updating, setUpdating] = useState(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(null);
  const [zoom, setZoom] = useState(null);
  const fileRef = useRef(null);
  const endRef = useRef(null);
  const lastCount = useRef(0);

  const loadList = useCallback(async () => {
    try { const r = await api.get("/driver-tickets", { params: { status, q } }); setData(r.data); }
    catch { setData((d) => d || { tickets: [], counts: {} }); }
  }, [status, q]);

  useEffect(() => {
    const t0 = setTimeout(loadList, 250);
    const t = setInterval(() => { if (!document.hidden) loadList(); }, 15000);
    return () => { clearTimeout(t0); clearInterval(t); };
  }, [loadList]);

  const loadSel = useCallback(async (id) => {
    try { const r = await api.get(`/driver-tickets/${id}`); setSel(r.data); }
    catch { toast.error("Could not load ticket"); }
  }, []);

  useEffect(() => {
    if (!selId) return;
    lastCount.current = 0;
    setSel(null); setNote(""); setText("");
    loadSel(selId).then(loadList);
    const t = setInterval(() => { if (!document.hidden) loadSel(selId); }, 5000);
    return () => clearInterval(t);
  }, [selId, loadSel, loadList]);

  useEffect(() => {
    const n = sel?.messages?.length || 0;
    if (n !== lastCount.current) { lastCount.current = n; setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 50); }
  }, [sel]);

  const setTicketStatus = async (s) => {
    if (!sel || updating) return;
    setUpdating(s);
    try {
      const r = await api.post(`/driver-tickets/${sel.id}/status`, { status: s, note: note.trim() });
      setSel((x) => ({ ...x, ...r.data }));
      setNote("");
      toast.success(`${sel.number} marked ${sMeta(s).label}`);
      loadList();
    } catch (e) { toast.error(errMsg(e, "Could not update status")); }
    finally { setUpdating(null); }
  };

  const send = async ({ message = "", file = null, isVoice = false, label = "Sending…" }) => {
    if (!sel || sending) return false;
    if (file && file.size > MAX) { toast.error("File too large (max 25 MB)"); return false; }
    setSending({ label, pct: 0 });
    const fd = new FormData();
    fd.append("message", message);
    fd.append("is_voice", isVoice ? "true" : "false");
    if (file) fd.append("file", file, file.name);
    try {
      const r = await api.post(`/driver-tickets/${sel.id}/messages`, fd, {
        onUploadProgress: (e) => e.total && setSending((s) => s && { ...s, pct: Math.round((e.loaded * 100) / e.total) }),
      });
      setSel((x) => ({ ...x, messages: [...(x.messages || []), r.data] }));
      loadList();
      return true;
    } catch (e) { toast.error(errMsg(e, "Could not send")); return false; }
    finally { setSending(null); }
  };

  const { rec, start, stop } = useRecorder((f) => send({ file: f, isVoice: true, label: "Sending voice note" }), (m) => toast.error(m));
  useEffect(() => { stop(true); }, [selId, stop]);

  const sendText = async () => { const t = text.trim(); if (t && (await send({ message: t }))) setText(""); };
  const onPick = (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) { const g = withExt(f); send({ file: g, label: `Uploading ${g.name}` }); } };

  const counts = data?.counts || {};
  const total = Object.values(counts).reduce((a, b) => a + b, 0);

  return (
    <div className="p-4 md:p-6">
      <div className="flex items-center justify-between gap-3 mb-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Driver Tickets</h1>
          <p className="text-sm text-slate-500">Queries and issues raised from the driver app</p>
        </div>
        <button onClick={loadList} className="h-10 px-3 rounded-xl border border-slate-200 bg-white text-sm flex items-center gap-2 hover:bg-slate-50"><RefreshCw className="w-4 h-4" /> Refresh</button>
      </div>

      <div className="flex flex-wrap gap-2 mb-4">
        {["all", ...ORDER].map((s) => {
          const active = status === s;
          const n = s === "all" ? total : counts[s] || 0;
          const m = s === "all" ? null : sMeta(s);
          return (
            <button key={s} onClick={() => setStatus(s)}
              className={`h-9 px-3.5 rounded-full text-sm font-medium border flex items-center gap-2 transition ${active ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"}`}>
              {m && <span className={`w-2 h-2 rounded-full ${m.dot}`} />}
              {s === "all" ? "All" : m.label}
              <span className={`text-xs rounded-full px-1.5 ${active ? "bg-white/20" : "bg-slate-100"}`}>{n}</span>
            </button>
          );
        })}
      </div>

      <div className="grid lg:grid-cols-[380px_1fr] gap-4 h-[calc(100vh-240px)] min-h-[520px]">
        {/* List */}
        <div className={`${selId ? "hidden lg:flex" : "flex"} flex-col bg-white rounded-2xl border border-slate-200 overflow-hidden`}>
          <div className="p-3 border-b border-slate-100">
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search ticket no, driver, phone, subject…"
                className="w-full h-10 pl-9 pr-3 rounded-xl bg-slate-50 border border-slate-200 text-sm outline-none focus:ring-2 focus:ring-red-200" />
            </div>
            <div className="mt-2"><DateRangeFilter from={dr.from} to={dr.to} onChange={setDr} testId="tickets-range" /></div>
          </div>
          <div className="flex-1 overflow-y-auto">
            {data === null && <div className="flex justify-center py-10"><Loader2 className="w-6 h-6 animate-spin text-red-500" /></div>}
            {data && (data.tickets || []).filter((t) => inRange(t.created_at, dr.from, dr.to)).length === 0 && (
              <div className="text-center py-12 px-6 text-slate-500"><Ticket className="w-10 h-10 mx-auto mb-2 text-slate-300" />No tickets here</div>
            )}
            {(data?.tickets || []).filter((t) => inRange(t.created_at, dr.from, dr.to)).map((t) => (
              <button key={t.id} onClick={() => setSelId(t.id)}
                className={`w-full text-left px-4 py-3 border-b border-slate-100 border-l-4 ${sMeta(t.status).border} hover:bg-slate-50 ${selId === t.id ? "bg-red-50/60" : ""}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-slate-500 flex items-center gap-1.5">
                    {t.number}{t.staff_unread && <span className="w-2 h-2 rounded-full bg-red-600" title="New update" />}
                  </span>
                  <StatusPill s={t.status} />
                </div>
                <div className={`mt-1 truncate ${t.staff_unread ? "font-bold text-slate-900" : "font-semibold text-slate-800"}`}>{t.subject}</div>
                <div className="text-xs text-slate-500 mt-0.5 truncate">{t.driver_name || "Driver"}{t.driver_code ? ` · ${t.driver_code}` : ""} · {t.category}</div>
                <div className="text-[11px] text-slate-400 mt-0.5">Updated {fmtDT(t.updated_at)}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Detail */}
        <div className={`${selId ? "flex" : "hidden lg:flex"} flex-col bg-slate-50 rounded-2xl border border-slate-200 overflow-hidden`}>
          {!selId ? (
            <div className="flex-1 flex flex-col items-center justify-center text-slate-400"><Ticket className="w-12 h-12 mb-2" />Select a ticket to view</div>
          ) : !sel ? (
            <div className="flex-1 flex items-center justify-center"><Loader2 className="w-6 h-6 animate-spin text-red-500" /></div>
          ) : (
            <>
              <div className="shrink-0 bg-white border-b border-slate-200 px-4 py-3 flex items-center gap-3">
                <button onClick={() => setSelId(null)} className="lg:hidden p-1.5 rounded-lg hover:bg-slate-100"><ArrowLeft className="w-5 h-5" /></button>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2"><span className="font-bold text-slate-900">{sel.number}</span><StatusPill s={sel.status} /></div>
                  <div className="text-xs text-slate-500 flex flex-wrap items-center gap-x-3 gap-y-0.5 mt-0.5">
                    <span className="font-semibold text-slate-700">{sel.driver_name}{sel.driver_code ? ` (${sel.driver_code})` : ""}</span>
                    {sel.phone && <a href={`tel:${sel.phone}`} className="flex items-center gap-1 hover:text-red-600"><Phone className="w-3 h-3" />{sel.phone}</a>}
                    {sel.city && <span className="flex items-center gap-1"><MapPin className="w-3 h-3" />{sel.city}</span>}
                  </div>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto p-4 space-y-3">
                <div className={`bg-white rounded-xl p-4 border border-slate-200 border-l-4 ${sMeta(sel.status).border}`}>
                  <div className="text-xs text-slate-500">{sel.category} · Raised {fmtDT(sel.created_at)}</div>
                  <div className="font-bold text-slate-900 mt-1">{sel.subject}</div>
                  {sel.description && <div className="text-sm text-slate-700 mt-2 whitespace-pre-wrap break-words">{sel.description}</div>}
                </div>

                <div className="bg-white rounded-xl p-4 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide mb-2">Update status</div>
                  <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="Note to driver (optional) — e.g. Technician assigned, will visit today"
                    className="w-full h-10 px-3 rounded-lg bg-slate-50 border border-slate-200 text-sm outline-none focus:ring-2 focus:ring-red-200 mb-2" />
                  <div className="flex flex-wrap gap-2">
                    {ORDER.filter((s) => s !== "open").map((s) => (
                      <button key={s} onClick={() => setTicketStatus(s)} disabled={!!updating}
                        className={`h-9 px-3.5 rounded-lg text-sm font-semibold text-white flex items-center gap-1.5 disabled:opacity-60 ${sMeta(s).btn} ${sel.status === s ? "ring-2 ring-offset-2 ring-slate-400" : ""}`}>
                        {updating === s && <Loader2 className="w-3.5 h-3.5 animate-spin" />}{sMeta(s).label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-xl p-4 border border-slate-200">
                  <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide mb-2">Status history</div>
                  <ol className="space-y-2.5">
                    {[...(sel.history || [])].reverse().map((h, i) => (
                      <li key={i} className="flex gap-2.5">
                        <span className={`mt-1.5 w-2.5 h-2.5 rounded-full shrink-0 ${sMeta(h.status).dot}`} />
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-slate-800">{sMeta(h.status).label}{h.note ? <span className="font-normal text-slate-500"> — {h.note}</span> : null}</div>
                          <div className="text-[11px] text-slate-400">{h.by_name} · {fmtDT(h.at)}</div>
                        </div>
                      </li>
                    ))}
                  </ol>
                </div>

                <div className="text-center text-[11px] text-slate-400 pt-1">Conversation</div>
                {!sel.messages?.length && <div className="text-center text-sm text-slate-400">No messages yet. Reply below.</div>}
                <div className="space-y-2">
                  {(sel.messages || []).map((m) => {
                    const mine = m.sender === "staff";
                    return (
                      <div key={m.id} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
                        <div className={`max-w-[75%] rounded-2xl px-3 py-2 shadow-sm ${mine ? "bg-red-600 text-white rounded-br-md" : "bg-white text-slate-800 border border-slate-200 rounded-bl-md"}`}>
                          <div className={`text-[11px] font-semibold mb-0.5 ${mine ? "text-red-100" : "text-red-600"}`}>{m.sender_name}</div>
                          {m.media && <div className="mb-1"><MediaView media={m.media} mine={mine} onZoom={setZoom} /></div>}
                          {m.body && <div className="text-sm whitespace-pre-wrap break-words">{m.body}</div>}
                          <div className={`text-[10px] text-right mt-0.5 ${mine ? "text-red-100" : "text-slate-400"}`}>{fmtTime(m.created_at)} · {fmtDT(m.created_at).split(",")[0]}</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
                <div ref={endRef} />
              </div>

              {sending && (
                <div className="shrink-0 mx-4 mb-1 flex items-center gap-2 text-xs text-slate-600 bg-white rounded-lg px-3 py-2 border border-slate-200">
                  <Loader2 className="w-4 h-4 animate-spin text-red-500" /><span className="truncate flex-1">{sending.label}</span>{sending.pct > 0 && <b>{sending.pct}%</b>}
                </div>
              )}
              <div className="shrink-0 bg-white border-t border-slate-200 p-2 flex items-end gap-2">
                {rec ? (
                  <>
                    <button onClick={() => stop(true)} className="w-10 h-10 rounded-full text-slate-500 hover:bg-slate-100 flex items-center justify-center" title="Cancel"><Trash2 className="w-5 h-5" /></button>
                    <div className="flex-1 h-10 flex items-center gap-2 px-3 rounded-full bg-red-50 text-red-700 font-semibold text-sm">
                      <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" /> Recording {fmtSecs(rec.secs)}
                    </div>
                    <button onClick={() => stop(false)} className="w-10 h-10 rounded-full bg-red-600 text-white flex items-center justify-center" title="Send voice note"><Send className="w-4 h-4" /></button>
                  </>
                ) : (
                  <>
                    <button onClick={() => fileRef.current?.click()} disabled={!!sending} className="w-10 h-10 rounded-full text-slate-500 hover:bg-slate-100 flex items-center justify-center disabled:opacity-40" title="Attach photo / video / PDF / audio"><Paperclip className="w-5 h-5" /></button>
                    <input ref={fileRef} type="file" accept="image/*,video/*,application/pdf,audio/*" className="hidden" onChange={onPick} />
                    <textarea value={text} onChange={(e) => setText(e.target.value)} rows={1} placeholder="Reply to driver…"
                      onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendText(); } }}
                      className="flex-1 resize-none max-h-28 min-h-[40px] rounded-2xl bg-slate-100 px-4 py-2 text-sm outline-none focus:ring-2 focus:ring-red-200" />
                    {text.trim() ? (
                      <button onClick={sendText} disabled={!!sending} className="w-10 h-10 rounded-full bg-red-600 text-white flex items-center justify-center disabled:opacity-50" title="Send"><Send className="w-4 h-4" /></button>
                    ) : (
                      <button onClick={start} disabled={!!sending} className="w-10 h-10 rounded-full bg-red-600 text-white flex items-center justify-center disabled:opacity-50" title="Record voice note"><Mic className="w-4 h-4" /></button>
                    )}
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {zoom && (
        <div className="fixed inset-0 z-[100] bg-black/90 flex items-center justify-center" onClick={() => setZoom(null)}>
          <img src={zoom} alt="" className="max-w-full max-h-full object-contain" />
          <button className="absolute top-4 right-4 text-white p-2"><X className="w-7 h-7" /></button>
        </div>
      )}
    </div>
  );
}
