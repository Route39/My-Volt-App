import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ShieldAlert, AlertTriangle } from "lucide-react";
import { api } from "@/lib/api";

// Web Audio API Synthesizer - 100% pure web audio alarm sound
export const playAlarmSound = () => {
  try {
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!AudioContext) return;
    const ctx = new AudioContext();

    const beep = (freq, start, duration) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(freq, ctx.currentTime + start);
      
      gain.gain.setValueAtTime(0.25, ctx.currentTime + start);
      gain.gain.exponentialRampToValueAtTime(0.01, ctx.currentTime + start + duration);
      
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ctx.currentTime + start);
      osc.stop(ctx.currentTime + start + duration);
    };

    // Siren alarm sequence: high-low-high-low urgent pattern
    beep(950, 0, 0.18);
    beep(650, 0.22, 0.18);
    beep(950, 0.44, 0.18);
    beep(650, 0.66, 0.22);
  } catch (err) {
    console.warn("Web audio playback failed or user interaction required:", err);
  }
};

export const FakeScreenshotNotifier = ({ onCountChange }) => {
  const navigate = useNavigate();
  const lastAlertIdRef = useRef(null);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
    let isCancelled = false;

    const checkAlerts = async () => {
      try {
        const { data } = await api.get("/fake-screenshots/unresolved");
        if (isCancelled) return;

        const count = data.count || 0;
        if (onCountChange) onCountChange(count);

        if (data.latest && data.latest.id) {
          const latestId = data.latest.id;

          // If a new alert has appeared that we haven't alarmed yet
          if (lastAlertIdRef.current && lastAlertIdRef.current !== latestId) {
            // Trigger audio alarm!
            playAlarmSound();

            // Right-side prominent notification with sound effect
            toast.error(
              (t) => (
                <div className="flex flex-col gap-1.5 p-1 text-left">
                  <div className="flex items-center gap-2 font-bold text-red-600">
                    <ShieldAlert className="h-4 w-4 animate-bounce shrink-0" />
                    <span>🚨 FAKE SCREENSHOT BLOCKED!</span>
                  </div>
                  <div className="text-xs text-slate-800 font-medium">
                    <strong>{data.latest.driver_name}</strong> ({data.latest.driver_code || data.latest.driver_phone}) attempted to submit a duplicate screenshot.
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {data.latest.reason} · Copied from: <strong>{data.latest.original_driver_name}</strong>
                  </div>
                  <div className="mt-1 flex items-center gap-2">
                    <button
                      onClick={() => {
                        toast.dismiss(t);
                        navigate("/fake-screenshots");
                      }}
                      className="rounded bg-red-600 px-3 py-1 text-xs font-semibold text-white shadow-sm hover:bg-red-700"
                    >
                      View Fake Screenshot
                    </button>
                    <button
                      onClick={() => toast.dismiss(t)}
                      className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              ),
              {
                duration: 15000,
                position: "top-right",
              }
            );
          }

          lastAlertIdRef.current = latestId;
        } else if (count === 0) {
          lastAlertIdRef.current = null;
        }
      } catch (err) {
        // quiet failure on poll
      }
    };

    checkAlerts();
    const interval = setInterval(checkAlerts, 4000); // Poll every 4 seconds

    return () => {
      isCancelled = true;
      clearInterval(interval);
    };
  }, [navigate, onCountChange]);

  return null;
};
