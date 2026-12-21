import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";
import { api } from "@/lib/api";

export function useUtrCheck(utr, { excludeId = null, enabled = true } = {}) {
  const clean = String(utr || "").trim().toUpperCase();
  const alnum = clean.replace(/[^A-Z0-9]/g, "");
  const seqRef = useRef(0);
  const [state, setState] = useState({ checking: false, valid: false, duplicate: false, message: "" });

  useEffect(() => {
    seqRef.current += 1;
    const seq = seqRef.current;

    if (!enabled) {
      setState({ checking: false, valid: true, duplicate: false, message: "" });
      return undefined;
    }
    if (!clean) {
      setState({
        checking: false,
        valid: false,
        duplicate: false,
        message: "UTR / transaction reference is required (min 6 alphanumeric characters)",
      });
      return undefined;
    }
    if (alnum.length < 12 || alnum.length > 17) {
      setState({
        checking: false,
        valid: false,
        duplicate: false,
        message: "UTR must be 12 to 17 letters/digits (e.g. MBX0007EF2B267298)",
      });
      return undefined;
    }

    setState((prev) => ({ ...prev, checking: true, message: "Checking UTR..." }));
    const timer = setTimeout(async () => {
      try {
        const params = excludeId ? { utr: clean, exclude_id: excludeId } : { utr: clean };
        const { data } = await api.get("/utr/check", { params });
        if (seq !== seqRef.current) return;
        setState({
          checking: false,
          valid: !!data.valid,
          duplicate: !!data.duplicate,
          message: data.valid ? "UTR verified — unique" : data.message || "Invalid UTR",
        });
      } catch {
        if (seq !== seqRef.current) return;
        setState({
          checking: false,
          valid: false,
          duplicate: false,
          message: "Could not verify UTR right now",
        });
      }
    }, 300);

    return () => {
      clearTimeout(timer);
      seqRef.current += 1;
    };
  }, [clean, alnum, excludeId, enabled]);

  return state;
}

export function UtrStatusLine({ utr, status, testId }) {
  const hasInput = String(utr || "").trim().length > 0;
  if (!status?.message && !status?.checking) return null;

  if (status.checking) {
    return (
      <p className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground" data-testid={testId}>
        <Loader2 className="h-3.5 w-3.5 animate-spin shrink-0" />
        <span>Checking UTR uniqueness...</span>
      </p>
    );
  }
  if (status.valid) {
    return (
      <p className="mt-1 flex items-center gap-1.5 text-xs font-medium text-emerald-700" data-testid={testId}>
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
        <span>{status.message}</span>
      </p>
    );
  }
  return (
    <p
      className={`mt-1 flex items-start gap-1.5 text-xs ${hasInput ? "font-medium text-red-600" : "text-muted-foreground"}`}
      data-testid={testId}
    >
      {hasInput && <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />}
      <span>{status.message}</span>
    </p>
  );
}
