import { useEffect, useState } from "react";
import { runWhois } from "../api";
import type { WhoisResult } from "../types";

interface Props {
  target: string;
  onClose: () => void;
}

const FIELDS: [keyof WhoisResult, string][] = [
  ["org", "Organization"],
  ["name", "Network name"],
  ["network", "Range"],
  ["country", "Country"],
  ["abuse", "Abuse contact"],
];

export function WhoisModal({ target, onClose }: Props) {
  const [result, setResult] = useState<WhoisResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    runWhois(target)
      .then((r) => !cancelled && setResult(r))
      .catch((e) => !cancelled && setError(e instanceof Error ? e.message : "Whois lookup failed"));
    return () => {
      cancelled = true;
    };
  }, [target]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    // Capture phase so the alert drawer underneath doesn't also close.
    document.addEventListener("keydown", handler, true);
    return () => document.removeEventListener("keydown", handler, true);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-30 flex items-stretch justify-center bg-black/70 sm:p-6" role="dialog" aria-label={`Whois ${target}`}>
      <div className="flex w-full max-w-3xl flex-col overflow-hidden bg-slate-900 sm:rounded-lg sm:border sm:border-slate-700 shadow-2xl">
        <header className="flex items-center justify-between gap-3 border-b border-slate-700 px-4 py-3">
          <div className="flex items-center gap-2 min-w-0">
            <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-300">Pro</span>
            <h2 className="text-sm font-semibold text-slate-100 truncate">
              Whois → <span className="font-mono">{target}</span>
            </h2>
          </div>
          <button onClick={onClose} className="text-slate-400 hover:text-white text-xl leading-none px-1" aria-label="Close whois">
            ×
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto p-4 space-y-4">
          {!result && !error && <p className="text-sm text-slate-400" aria-live="polite">Looking up {target}…</p>}
          {error && <p className="text-sm text-red-400">{error}</p>}
          {result && (
            <>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
                {FIELDS.map(([key, label]) => (
                  <div key={key} className="contents">
                    <dt className="text-slate-500">{label}</dt>
                    <dd className="text-slate-200 break-all">
                      {key === "abuse" && result.abuse ? (
                        <a href={`mailto:${result.abuse}`} className="text-indigo-300 underline hover:text-indigo-200">
                          {result.abuse}
                        </a>
                      ) : (
                        result[key] ?? <span className="text-slate-600">—</span>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
              <details>
                <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-200">Full whois reply</summary>
                <pre className="mt-2 max-h-[50vh] overflow-auto rounded bg-slate-950 p-3 text-[11px] leading-snug text-slate-300 whitespace-pre-wrap">
                  {result.raw}
                </pre>
              </details>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default WhoisModal;
