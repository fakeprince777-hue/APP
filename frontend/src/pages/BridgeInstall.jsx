import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { userscriptUrl, BACKEND_URL } from "../lib/api";
import { toast } from "sonner";
import { Copy, Check, ArrowLeft, ExternalLink } from "lucide-react";

export default function BridgeInstall() {
  const [copied, setCopied] = useState(false);
  const [src, setSrc] = useState("");
  useEffect(() => {
    fetch(userscriptUrl()).then((r) => r.text()).then(setSrc).catch(() => {});
  }, []);

  const doCopy = async () => {
    try {
      await navigator.clipboard.writeText(src);
      setCopied(true);
      toast.success("Userscript copied to clipboard");
      setTimeout(() => setCopied(false), 2000);
    } catch { toast.error("Copy failed — select and copy manually"); }
  };

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-white">
      <div className="border-b border-white/10 px-4 py-3 flex items-center gap-4">
        <Link to="/" className="text-white/60 hover:text-white flex items-center gap-1 text-xs font-mono" data-testid="back-to-dashboard">
          <ArrowLeft className="w-3 h-3" /> DASHBOARD
        </Link>
        <div className="font-mono text-[11px] uppercase tracking-[0.25em] text-white/80">INSTALL BRIDGE</div>
      </div>

      <div className="bg-black text-[#F59E0B] font-mono text-[10px] uppercase tracking-[0.25em] text-center py-1 border-b border-[#F59E0B]/40">
        SIGNAL-ONLY MODE • The bridge only READS market frames • It never places trades
      </div>

      <div className="max-w-5xl mx-auto px-6 py-8">
        <h1 className="font-mono text-3xl tracking-tight">
          Automatic Pocket Option <span className="text-[#F59E0B]">WebSocket</span> discovery
        </h1>
        <p className="text-white/60 text-sm max-w-2xl mt-3 leading-relaxed">
          The bridge is a userscript that runs inside your own browser. When you open pocketoption.com and log in,
          it hooks <span className="font-mono text-white">window.WebSocket</span> before any page script executes,
          identifies the active market-data socket by message frequency + payload shape, and streams the raw ticks
          to this dashboard. It automatically handles reconnects and region switches (<span className="font-mono text-white">api-msk</span>,
          <span className="font-mono text-white"> api-eu</span>, <span className="font-mono text-white">api-us</span>, <span className="font-mono text-white">api-spb</span>).
        </p>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 mt-8">
          <Step n={1} title="Install a userscript manager">
            <p className="text-white/60 text-xs leading-relaxed">
              Install <a className="underline text-white" target="_blank" rel="noreferrer" href="https://www.tampermonkey.net/">Tampermonkey</a> (Chrome, Edge, Brave, Firefox) or
              {" "}<a className="underline text-white" target="_blank" rel="noreferrer" href="https://violentmonkey.github.io/">Violentmonkey</a>.
            </p>
          </Step>
          <Step n={2} title="Add this script">
            <a
              href={userscriptUrl()}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-2 border border-white/20 px-3 py-1.5 hover:border-[#10B981] text-white/90 font-mono text-xs"
              data-testid="userscript-install-link"
            >
              <ExternalLink className="w-3 h-3" /> Open .user.js
            </a>
            <p className="text-white/50 text-[11px] mt-2">Tampermonkey will show an install prompt. Confirm to add.</p>
          </Step>
          <Step n={3} title="Open Pocket Option">
            <p className="text-white/60 text-xs leading-relaxed">
              Log in and open any OTC asset chart. A small terminal overlay appears in the top-right showing feed state.
              Return here — the dashboard will start receiving ticks within seconds.
            </p>
          </Step>
        </div>

        <div className="mt-10 border border-white/10 bg-[#0A0A0A]">
          <div className="flex items-center justify-between px-3 py-2 border-b border-white/10">
            <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-white/40">userscript source</div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-white/40">backend</span>
              <span className="text-[10px] font-mono text-white">{BACKEND_URL}</span>
              <button onClick={doCopy} className="border border-white/15 px-2 py-1 text-[10px] font-mono hover:border-white/40 flex items-center gap-1" data-testid="copy-userscript-button">
                {copied ? <Check className="w-3 h-3 text-[#10B981]" /> : <Copy className="w-3 h-3" />} {copied ? "Copied" : "Copy"}
              </button>
            </div>
          </div>
          <pre className="p-3 text-[11px] font-mono text-white/80 overflow-auto max-h-[420px] leading-relaxed" data-testid="userscript-code">
{src || "loading…"}
          </pre>
        </div>

        <div className="mt-8 border border-[#F59E0B]/40 bg-[#F59E0B]/5 p-4 font-mono text-[11px] text-[#F59E0B]/90">
          <div className="uppercase tracking-[0.2em] text-[10px] mb-1 text-[#F59E0B]">notice</div>
          Running the bridge on your own account may violate Pocket Option's terms of service and could result in
          restrictions. Use at your own risk. This platform is for research and operator decision support only. It
          never places, modifies or cancels trades on your behalf.
        </div>

        <div className="mt-6">
          <Link to="/" className="text-white/70 hover:text-white text-xs font-mono underline" data-testid="return-dashboard">← Return to dashboard</Link>
        </div>
      </div>
    </div>
  );
}

function Step({ n, title, children }) {
  return (
    <div className="border border-white/10 p-4 bg-[#111111]">
      <div className="flex items-center gap-2 mb-2">
        <span className="font-mono text-[10px] px-1.5 py-[1px] bg-white text-black">{n}</span>
        <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-white/80">{title}</div>
      </div>
      <div>{children}</div>
    </div>
  );
}
