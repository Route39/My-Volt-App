import { useCallback, useEffect, useRef, useState } from "react";
import { MessageCircle, Send, Paperclip, Mic, Image as ImageIcon, Camera, FileText, Loader2, Download, Trash2,
  Check, CheckCheck, ArrowLeft, X, Plus, ChevronRight, RotateCcw, Ticket } from "lucide-react";
import dapi from "../../lib/driverApi";

const MAX = 25 * 1024 * 1024;
const OK_EXT = ["jpg","jpeg","png","webp","gif","heic","pdf","mp4","mov","3gp","webm","m4a","mp3","aac","ogg","oga","wav","weba"];
const MIME_EXT = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/heic": "heic",
  "application/pdf": "pdf", "video/mp4": "mp4", "video/quicktime": "mov", "video/3gpp": "3gp", "video/webm": "webm",
  "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/aac": "aac", "audio/ogg": "ogg", "audio/wav": "wav", "audio/webm": "weba" };

export const STATUS = {
  open:        { label: "Open",        cls: "bg-blue-100 text-blue-700",     dot: "bg-blue-500",   border: "border-l-blue-500" },
  seen:        { label: "Seen",        cls: "bg-purple-100 text-purple-700", dot: "bg-purple-500", border: "border-l-purple-500" },
  in_progress: { label: "In Progress", cls: "bg-amber-100 text-amber-800",   dot: "bg-amber-500",  border: "border-l-amber-500" },
  pending:     { label: "Pending",     cls: "bg-orange-100 text-orange-700", dot: "bg-orange-500", border: "border-l-orange-500" },
  resolved:    { label: "Resolved",    cls: "bg-green-100 text-green-700",   dot: "bg-green-500",  border: "border-l-green-500" },
  not_solved:  { label: "Not Solved",  cls: "bg-red-100 text-red-700",       dot: "bg-red-500",    border: "border-l-red-500" },
};
const CATEGORIES = ["Rent / Payment", "Vehicle", "Charging", "App issue", "Other"];
const sMeta = (s) => STATUS[s] || STATUS.open;

const fmtTime = (iso) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const fmtDT = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const fmtDay = (iso) => {
  const d = new Date(iso), t = new Date(), y = new Date(); y.setDate(t.getDate() - 1);
  if (d.toDateString() === t.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
};
const fmtSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
const fmtSecs = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const errMsg = (e, d) => e?.response?.data?.detail || d;

function withExt(f) {
  const ext = (f.name || "").includes(".") ? f.name.split(".").pop().toLowerCase() : "";
  if (OK_EXT.includes(ext)) return f;
  const e2 = MIME_EXT[(f.type || "").split(";")[0]];
  return e2 ? new File([f], `${f.name || "file"}.${e2}`, { type: f.type }) : f;
}

function StatusPill({ s, big }) {
  const m = sMeta(s);
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full font-semibold whitespace-nowrap ${big ? "text-xs px-3 py-1" : "text-[11px] px-2.5 py-0.5"} ${m.cls}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${m.dot}`} />{m.label}
    </span>
  );
}

function useBlobUrl(mid) {
  const [url, setUrl] = useState(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let u, alive = true;
    dapi.get(`/driver/chat/media/${mid}`, { responseType: "blob" })
      .then((r) => { if (alive) { u = URL.createObjectURL(r.data); setUrl(u); } })
      .catch(() => alive && setErr(true));
    return () => { alive = false; if (u) URL.revokeObjectURL(u); };
  }, [mid]);
  return [url, err];
}

function MediaView({ media, mine, onZoom }) {
  const [url, err] = useBlobUrl(media.id);
  if (err) return <div className="text-xs opacity-70 py-2">Could not load file</div>;
  if (!url) return <div className="w-48 h-24 flex items-center justify-center"><Loader2 className="w-5 h-5 animate-spin opacity-60" /></div>;
  if (media.kind === "image")
    return <img src={url} alt="" onClick={() => onZoom(url)} className="rounded-xl max-h-64 max-w-full object-cover cursor-pointer" />;
  if (media.kind === "video")
    return <video src={url} controls playsInline preload="metadata" className="rounded-xl max-h-64 w-64 max-w-full bg-black" />;
  if (media.kind === "audio" || media.kind === "voice")
    return (
      <div className="flex items-center gap-2 py-1">
        {media.kind === "voice" && <Mic className="w-4 h-4 shrink-0 opacity-80" />}
        <audio src={url} controls preload="metadata" className="h-10 w-56 max-w-full" />
      </div>
    );
  return (
    <a href={url} download={media.name} target="_blank" rel="noreferrer"
      className={`flex items-center gap-3 p-2.5 rounded-xl ${mine ? "bg-red-800/40" : "bg-slate-100"}`}>
      <FileText className="w-8 h-8 shrink-0" />
      <div className="min-w-0">
        <div className="text-sm font-semibold truncate max-w-[160px]">{media.name}</div>
        <div className="text-[11px] opacity-70">{fmtSize(media.size)} · Tap to open</div>
      </div>
      <Download className="w-4 h-4 shrink-0" />
    </a>
  );
}

function useRecorder(onDone, onError) {
  const [rec, setRec] = useState(null);
  const ref = useRef(null);
  const start = async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") { onError("Voice notes are not supported on this device"); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/aac"].find((t) => MediaRecorder.isTypeSupported?.(t)) || "";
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
        const ext = mime.includes("mp4") ? "m4a" : mime.includes("aac") ? "aac" : "webm";
        onDone(new File(chunks, `voice-note.${ext}`, { type: mime }));
      };
      mr.start(250);
      setRec({ secs: 0 });
    } catch {
      onError("Please allow microphone permission to send voice notes");
    }
  };
  const stop = useCallback((cancel) => { const r = ref.current; if (r) { r.cancel = cancel; r.mr.stop(); } }, []);
  useEffect(() => () => stop(true), [stop]);
  return { rec, start, stop };
}

function AttachMenu({ onFile }) {
  const g = useRef(null), c = useRef(null), d = useRef(null);
  const pick = (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(withExt(f)); };
  const items = [
    { r: g, Icon: ImageIcon, label: "Gallery", cls: "bg-violet-100 text-violet-600" },
    { r: c, Icon: Camera, label: "Camera", cls: "bg-rose-100 text-rose-600" },
    { r: d, Icon: FileText, label: "PDF / Audio", cls: "bg-sky-100 text-sky-600" },
  ];
  return (
    <div className="bg-white rounded-2xl shadow-lg p-2 grid grid-cols-3 gap-2">
      {items.map(({ r, Icon, label, cls }) => (
        <button key={label} type="button" onClick={() => r.current?.click()} className="flex flex-col items-center gap-1 py-3 rounded-xl hover:bg-slate-50">
          <span className={`w-11 h-11 rounded-full flex items-center justify-center ${cls}`}><Icon className="w-5 h-5" /></span>
          <span className="text-xs text-slate-600">{label}</span>
        </button>
      ))}
      <input ref={g} type="file" accept="image/*,video/*" className="hidden" onChange={pick} />
      <input ref={c} type="file" accept="image/*" capture="environment" className="hidden" onChange={pick} />
      <input ref={d} type="file" accept="application/pdf,audio/*" className="hidden" onChange={pick} />
    </div>
  );
}

function Composer({ onSend, busy, onError }) {
  const [text, setText] = useState("");
  const [menu, setMenu] = useState(false);
  const { rec, start, stop } = useRecorder((f) => onSend({ file: f, isVoice: true, label: "Sending voice note" }), onError);
  const sendText = async () => { const t = text.trim(); if (!t || busy) return; if (await onSend({ message: t })) setText(""); };
  return (
    <>
      {menu && <div className="shrink-0 mx-3 mb-2"><AttachMenu onFile={(f) => { setMenu(false); onSend({ file: f, label: `Uploading ${f.name}` }); }} /></div>}
      <div className="shrink-0 bg-white border-t border-slate-200 px-2 py-2 flex items-end gap-2" style={{ paddingBottom: "max(0.5rem, env(safe-area-inset-bottom))" }}>
        {rec ? (
          <>
            <button onClick={() => stop(true)} className="w-11 h-11 rounded-full text-slate-500 hover:bg-slate-100 flex items-center justify-center" aria-label="Cancel recording"><Trash2 className="w-5 h-5" /></button>
            <div className="flex-1 h-11 flex items-center gap-2 px-3 rounded-full bg-red-50 text-red-700 font-semibold text-sm">
              <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" /> Recording {fmtSecs(rec.secs)}
            </div>
            <button onClick={() => stop(false)} className="w-11 h-11 rounded-full bg-red-600 text-white flex items-center justify-center" aria-label="Send voice note"><Send className="w-5 h-5" /></button>
          </>
        ) : (
          <>
            <button onClick={() => setMenu((v) => !v)} disabled={busy}
              className="w-11 h-11 rounded-full text-slate-500 hover:bg-slate-100 flex items-center justify-center disabled:opacity-40" aria-label="Attach"><Paperclip className="w-5 h-5" /></button>
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={1} placeholder="Type a reply"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendText(); } }}
              className="flex-1 resize-none max-h-28 min-h-[44px] rounded-3xl bg-slate-100 px-4 py-2.5 text-sm outline-none focus:ring-2 focus:ring-red-200" />
            {text.trim() ? (
              <button onClick={sendText} disabled={busy} className="w-11 h-11 rounded-full bg-red-600 text-white flex items-center justify-center disabled:opacity-50" aria-label="Send"><Send className="w-5 h-5" /></button>
            ) : (
              <button onClick={() => { setMenu(false); start(); }} disabled={busy} className="w-11 h-11 rounded-full bg-red-600 text-white flex items-center justify-center disabled:opacity-50" aria-label="Record voice note"><Mic className="w-5 h-5" /></button>
            )}
          </>
        )}
      </div>
    </>
  );
}

function Thread({ messages, onZoom }) {
  let lastDay = "";
  return (
    <div className="space-y-1.5">
      {messages.map((m) => {
        const mine = m.sender === "driver";
        const day = fmtDay(m.created_at);
        const showDay = day !== lastDay; lastDay = day;
        return (
          <div key={m.id}>
            {showDay && <div className="flex justify-center my-2"><span className="text-[11px] bg-white/80 text-slate-500 px-3 py-1 rounded-full shadow-sm">{day}</span></div>}
            <div className={`flex ${mine ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[80%] rounded-2xl px-3 py-2 shadow-sm ${mine ? "bg-red-600 text-white rounded-br-md" : "bg-white text-slate-800 rounded-bl-md"}`}>
                {!mine && <div className="text-[11px] font-semibold text-red-600 mb-0.5">{m.sender_name || "Route39 Support"}</div>}
                {m.media && <div className="mb-1"><MediaView media={m.media} mine={mine} onZoom={onZoom} /></div>}
                {m.body && <div className="text-sm whitespace-pre-wrap break-words">{m.body}</div>}
                <div className={`flex items-center justify-end gap-1 text-[10px] mt-0.5 ${mine ? "text-red-100" : "text-slate-400"}`}>
                  {fmtTime(m.created_at)}
                  {mine && (m.read ? <CheckCheck className="w-3.5 h-3.5 text-sky-200" /> : <Check className="w-3.5 h-3.5" />)}
                </div>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function NewTicket({ onCreated }) {
  const [category, setCategory] = useState("");
  const [subject, setSubject] = useState("");
  const [desc, setDesc] = useState("");
  const [att, setAtt] = useState(null);
  const [menu, setMenu] = useState(false);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState("");
  const { rec, start, stop } = useRecorder((f) => setAtt({ file: f, isVoice: true }), setError);

  const submit = async () => {
    if (!category) return setError("Please choose a category");
    if (subject.trim().length < 3) return setError("Please enter a short subject");
    if (att && att.file.size > MAX) return setError("File too large (max 25 MB)");
    setError(""); setBusy({ pct: 0 });
    const fd = new FormData();
    fd.append("category", category);
    fd.append("subject", subject.trim());
    fd.append("description", desc.trim());
    fd.append("is_voice", att?.isVoice ? "true" : "false");
    if (att) fd.append("file", att.file, att.file.name);
    try {
      const { data } = await dapi.post("/driver/tickets", fd, {
        onUploadProgress: (e) => e.total && setBusy({ pct: Math.round((e.loaded * 100) / e.total) }),
      });
      onCreated(data);
    } catch (e) {
      setError(errMsg(e, "Could not raise the ticket. Check your internet and try again."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex-1 overflow-y-auto p-4 space-y-4">
      <div>
        <div className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Category</div>
        <div className="flex flex-wrap gap-2">
          {CATEGORIES.map((c) => (
            <button key={c} type="button" onClick={() => setCategory(c)}
              className={`px-3.5 py-2 rounded-full text-sm font-medium border transition ${category === c ? "bg-red-600 text-white border-red-600" : "bg-white text-slate-700 border-slate-200"}`}>{c}</button>
          ))}
        </div>
      </div>
      <div>
        <div className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Subject</div>
        <input value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={150} placeholder="e.g. Rent paid but showing due"
          className="w-full h-12 rounded-2xl bg-white border border-slate-200 px-4 text-sm outline-none focus:ring-2 focus:ring-red-200" />
      </div>
      <div>
        <div className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Describe the issue</div>
        <textarea value={desc} onChange={(e) => setDesc(e.target.value)} rows={4} maxLength={5000} placeholder="Explain your query or issue in detail"
          className="w-full rounded-2xl bg-white border border-slate-200 px-4 py-3 text-sm outline-none focus:ring-2 focus:ring-red-200 resize-none" />
      </div>
      <div>
        <div className="text-xs font-semibold text-slate-500 uppercase tracking-wide mb-2">Attachment (optional)</div>
        {att ? (
          <div className="flex items-center gap-3 bg-white rounded-2xl border border-slate-200 p-3">
            {att.isVoice ? <Mic className="w-6 h-6 text-red-600" /> : <FileText className="w-6 h-6 text-red-600" />}
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold truncate">{att.isVoice ? "Voice note" : att.file.name}</div>
              <div className="text-[11px] text-slate-400">{fmtSize(att.file.size)}</div>
            </div>
            <button onClick={() => setAtt(null)} className="p-1.5 text-slate-400 hover:text-red-600" aria-label="Remove"><X className="w-5 h-5" /></button>
          </div>
        ) : rec ? (
          <div className="flex items-center gap-2">
            <button onClick={() => stop(true)} className="w-11 h-11 rounded-full text-slate-500 bg-white border border-slate-200 flex items-center justify-center"><Trash2 className="w-5 h-5" /></button>
            <div className="flex-1 h-11 flex items-center gap-2 px-3 rounded-full bg-red-50 text-red-700 font-semibold text-sm">
              <span className="w-2.5 h-2.5 rounded-full bg-red-600 animate-pulse" /> Recording {fmtSecs(rec.secs)}
            </div>
            <button onClick={() => stop(false)} className="h-11 px-4 rounded-full bg-red-600 text-white text-sm font-semibold flex items-center gap-1"><Check className="w-4 h-4" /> Done</button>
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setMenu((v) => !v)} className="h-11 rounded-2xl bg-white border border-slate-200 text-sm font-medium text-slate-700 flex items-center justify-center gap-2"><Paperclip className="w-4 h-4" /> Photo / Video / PDF</button>
            <button type="button" onClick={() => { setMenu(false); start(); }} className="h-11 rounded-2xl bg-white border border-slate-200 text-sm font-medium text-slate-700 flex items-center justify-center gap-2"><Mic className="w-4 h-4" /> Voice note</button>
          </div>
        )}
        {menu && !att && !rec && <div className="mt-2"><AttachMenu onFile={(f) => { setMenu(false); setAtt({ file: f, isVoice: false }); }} /></div>}
      </div>
      {error && <div className="text-sm text-red-700 bg-red-50 border border-red-100 rounded-xl px-3 py-2">{error}</div>}
      <button onClick={submit} disabled={!!busy || !!rec}
        className="w-full h-12 rounded-2xl bg-red-600 hover:bg-red-700 text-white font-semibold flex items-center justify-center gap-2 disabled:opacity-60">
        {busy ? <><Loader2 className="w-4 h-4 animate-spin" /> Submitting{busy.pct ? ` ${busy.pct}%` : "…"}</> : "Submit Ticket"}
      </button>
    </div>
  );
}

export default function DriverChat({ lift }) {
  const [open, setOpen] = useState(false);
  const [view, setView] = useState("list");
  const [unread, setUnread] = useState(0);
  const [tickets, setTickets] = useState(null);
  const [curId, setCurId] = useState(null);
  const [cur, setCur] = useState(null);
  const [sending, setSending] = useState(null);
  const [error, setError] = useState("");
  const [zoom, setZoom] = useState(null);
  const [reopening, setReopening] = useState(false);
  const endRef = useRef(null);
  const lastCount = useRef(0);

  const loadUnread = useCallback(async () => {
    try { const { data } = await dapi.get("/driver/tickets-unread"); setUnread(data.unread || 0); } catch {}
  }, []);
  const loadList = useCallback(async () => {
    try { const { data } = await dapi.get("/driver/tickets"); setTickets(data); setUnread(data.filter((t) => t.has_update).length); }
    catch { setTickets((t) => t || []); }
  }, []);
  const loadCur = useCallback(async (id) => {
    try { const { data } = await dapi.get(`/driver/tickets/${id}`); setCur(data); } catch {}
  }, []);

  useEffect(() => {
    loadUnread();
    const t = setInterval(() => { if (!document.hidden && !open) loadUnread(); }, 20000);
    return () => clearInterval(t);
  }, [open, loadUnread]);

  useEffect(() => {
    if (!open || view !== "list") return;
    loadList();
    const t = setInterval(() => { if (!document.hidden) loadList(); }, 10000);
    return () => clearInterval(t);
  }, [open, view, loadList]);

  useEffect(() => {
    if (!open || view !== "detail" || !curId) return;
    lastCount.current = 0;
    loadCur(curId);
    const t = setInterval(() => { if (!document.hidden) loadCur(curId); }, 5000);
    return () => clearInterval(t);
  }, [open, view, curId, loadCur]);

  useEffect(() => {
    const n = cur?.messages?.length || 0;
    if (n !== lastCount.current) {
      lastCount.current = n;
      setTimeout(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
    }
  }, [cur]);

  const openTicket = (id) => { setCur(null); setCurId(id); setError(""); setView("detail"); };
  const back = () => {
    setError("");
    if (view === "list") { setOpen(false); loadUnread(); }
    else { setView("list"); setCurId(null); setCur(null); }
  };

  const sendMsg = async ({ message = "", file = null, isVoice = false, label = "Sending…" }) => {
    if (sending || !curId) return false;
    if (file && file.size > MAX) { setError("File too large (max 25 MB)"); return false; }
    setError(""); setSending({ label, pct: 0 });
    const fd = new FormData();
    fd.append("message", message);
    fd.append("is_voice", isVoice ? "true" : "false");
    if (file) fd.append("file", file, file.name);
    try {
      const { data } = await dapi.post(`/driver/tickets/${curId}/messages`, fd, {
        onUploadProgress: (e) => e.total && setSending((s) => s && { ...s, pct: Math.round((e.loaded * 100) / e.total) }),
      });
      setCur((c) => c && { ...c, messages: [...(c.messages || []), data] });
      return true;
    } catch (e) {
      setError(errMsg(e, "Could not send. Check your internet and try again."));
      return false;
    } finally {
      setSending(null);
    }
  };

  const reopen = async () => {
    setReopening(true); setError("");
    try { await dapi.post(`/driver/tickets/${curId}/reopen`); await loadCur(curId); }
    catch (e) { setError(errMsg(e, "Could not reopen the ticket")); }
    finally { setReopening(false); }
  };

  const closed = cur && (cur.status === "resolved" || cur.status === "not_solved");

  return (
    <>
      <button onClick={() => { setView("list"); setOpen(true); }} aria-label="My tickets" data-testid="driver-chat-fab"
        className={`absolute right-4 z-40 rounded-full bg-red-600 hover:bg-red-700 text-white shadow-lg shadow-red-600/40 flex items-center justify-center active:scale-95 transition ${lift ? "top-4 w-11 h-11" : "bottom-20 w-14 h-14"}`}>
        <MessageCircle className={lift ? "w-5 h-5" : "w-6 h-6"} />
        {unread > 0 && (
          <span className="absolute -top-1 -right-1 min-w-[20px] h-5 px-1 rounded-full bg-amber-400 text-slate-900 text-[11px] font-bold flex items-center justify-center ring-2 ring-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="fixed inset-0 z-[90] bg-slate-900/40 flex justify-center" data-testid="driver-tickets">
          <div className="w-full max-w-md h-[100dvh] bg-[#f3efe9] flex flex-col">
            <div className="shrink-0 bg-red-600 text-white flex items-center gap-3 px-3 h-16 shadow">
              <button onClick={back} className="p-1.5 -ml-1 rounded-full hover:bg-white/10" aria-label="Back"><ArrowLeft className="w-5 h-5" /></button>
              {view === "detail" ? (
                <div className="min-w-0 flex-1 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-bold leading-tight">{cur?.number || "Ticket"}</div>
                    <div className="text-[11px] text-red-100 truncate">{cur?.subject || "Loading…"}</div>
                  </div>
                  {cur && <span className="bg-white rounded-full"><StatusPill s={cur.status} /></span>}
                </div>
              ) : (
                <div className="min-w-0">
                  <div className="font-bold leading-tight">{view === "new" ? "Raise a Ticket" : "My Tickets"}</div>
                  <div className="text-[11px] text-red-100">{view === "new" ? "Tell us your query or issue" : "Raise and track your queries & issues"}</div>
                </div>
              )}
            </div>

            {view === "list" && (
              <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
                <button onClick={() => setView("new")}
                  className="w-full h-12 rounded-2xl bg-red-600 hover:bg-red-700 text-white font-semibold flex items-center justify-center gap-2 shadow">
                  <Plus className="w-5 h-5" /> Raise a Ticket
                </button>
                {tickets === null && <div className="flex justify-center py-10"><Loader2 className="w-6 h-6 animate-spin text-red-500" /></div>}
                {tickets?.length === 0 && (
                  <div className="mx-auto mt-8 max-w-[280px] text-center bg-white rounded-2xl p-5 shadow-sm">
                    <Ticket className="w-10 h-10 mx-auto text-red-500 mb-2" />
                    <div className="font-bold text-slate-800">No tickets yet</div>
                    <div className="text-sm text-slate-500 mt-1">Have a query or issue? Tap “Raise a Ticket” and our team will help you.</div>
                  </div>
                )}
                {tickets?.map((t) => (
                  <button key={t.id} onClick={() => openTicket(t.id)}
                    className={`w-full text-left bg-white rounded-2xl p-3.5 shadow-sm flex items-center gap-3 border-l-4 ${sMeta(t.status).border}`}>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-400 flex items-center gap-1.5">
                          {t.number}{t.has_update && <span className="w-2 h-2 rounded-full bg-red-600" />}
                        </span>
                        <StatusPill s={t.status} />
                      </div>
                      <div className="font-semibold text-slate-900 mt-1 truncate">{t.subject}</div>
                      <div className="text-[11px] text-slate-400 mt-0.5">{t.category} · Updated {fmtDT(t.updated_at)}</div>
                    </div>
                    <ChevronRight className="w-4 h-4 text-slate-300 shrink-0" />
                  </button>
                ))}
              </div>
            )}

            {view === "new" && <NewTicket onCreated={(t) => { setTickets(null); openTicket(t.id); }} />}

            {view === "detail" && (
              <>
                <div className="flex-1 overflow-y-auto px-3 py-3 space-y-3">
                  {!cur ? (
                    <div className="flex justify-center py-10"><Loader2 className="w-6 h-6 animate-spin text-red-500" /></div>
                  ) : (
                    <>
                      <div className={`bg-white rounded-2xl p-4 shadow-sm border-l-4 ${sMeta(cur.status).border}`}>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold text-slate-400">{cur.number}</span>
                          <StatusPill s={cur.status} big />
                        </div>
                        <div className="font-bold text-slate-900 mt-1">{cur.subject}</div>
                        <div className="text-xs text-slate-500 mt-0.5">{cur.category} · Raised {fmtDT(cur.created_at)}</div>
                        {cur.description && <div className="text-sm text-slate-700 mt-2 whitespace-pre-wrap break-words">{cur.description}</div>}
                      </div>
                      <div className="bg-white rounded-2xl p-4 shadow-sm">
                        <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wide mb-2">Status history</div>
                        <ol className="space-y-2.5">
                          {[...(cur.history || [])].reverse().map((h, i) => (
                            <li key={i} className="flex gap-2.5">
                              <span className={`mt-1.5 w-2.5 h-2.5 rounded-full shrink-0 ${sMeta(h.status).dot}`} />
                              <div className="min-w-0">
                                <div className="text-sm font-semibold text-slate-800">
                                  {sMeta(h.status).label}{h.note ? <span className="font-normal text-slate-500"> — {h.note}</span> : null}
                                </div>
                                <div className="text-[11px] text-slate-400">{h.by_name} · {fmtDT(h.at)}</div>
                              </div>
                            </li>
                          ))}
                        </ol>
                      </div>
                      {cur.messages?.length > 0 && <div className="text-center text-[11px] text-slate-400 pt-1">Conversation</div>}
                      <Thread messages={cur.messages || []} onZoom={setZoom} />
                      <div ref={endRef} />
                    </>
                  )}
                </div>

                {sending && (
                  <div className="shrink-0 mx-3 mb-1 flex items-center gap-2 text-xs text-slate-600 bg-white rounded-xl px-3 py-2 shadow-sm">
                    <Loader2 className="w-4 h-4 animate-spin text-red-500" />
                    <span className="truncate flex-1">{sending.label}</span>
                    {sending.pct > 0 && <span className="font-semibold">{sending.pct}%</span>}
                  </div>
                )}
                {error && (
                  <div className="shrink-0 mx-3 mb-1 flex items-center gap-2 text-xs text-red-700 bg-red-50 border border-red-100 rounded-xl px-3 py-2">
                    <span className="flex-1">{error}</span>
                    <button onClick={() => setError("")}><X className="w-4 h-4" /></button>
                  </div>
                )}
                {cur && (closed ? (
                  <div className="shrink-0 bg-white border-t border-slate-200 p-3 text-center" style={{ paddingBottom: "max(0.75rem, env(safe-area-inset-bottom))" }}>
                    <div className="text-sm text-slate-600 mb-2">This ticket is marked <b>{sMeta(cur.status).label}</b>.</div>
                    <button onClick={reopen} disabled={reopening}
                      className="w-full h-11 rounded-2xl border-2 border-red-600 text-red-600 font-semibold flex items-center justify-center gap-2 disabled:opacity-60">
                      {reopening ? <Loader2 className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />} Reopen Ticket
                    </button>
                  </div>
                ) : (
                  <Composer onSend={sendMsg} busy={!!sending} onError={setError} />
                ))}
              </>
            )}
          </div>

          {zoom && (
            <div className="fixed inset-0 z-[95] bg-black flex items-center justify-center" onClick={() => setZoom(null)}>
              <img src={zoom} alt="" className="max-w-full max-h-full object-contain" />
              <button className="absolute top-4 right-4 text-white p-2" aria-label="Close"><X className="w-7 h-7" /></button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
