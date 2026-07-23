import { useEffect, useMemo, useState } from "react";
import {
  Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList,
} from "../components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "../components/ui/popover";
import { ChevronDown } from "lucide-react";

export default function AssetSelector({ assets = [], value, onChange }) {
  const [open, setOpen] = useState(false);
  const current = useMemo(() => assets.find((a) => a.symbol === value), [assets, value]);
  const grouped = useMemo(() => {
    const g = {};
    for (const a of assets) {
      g[a.category] = g[a.category] || [];
      g[a.category].push(a);
    }
    return g;
  }, [assets]);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          data-testid="asset-selector-trigger"
          className="flex items-center gap-2 border border-white/15 bg-[#0A0A0A] px-3 py-1.5 font-mono text-xs text-white/90 hover:border-white/40 rounded-none"
        >
          <span className="text-white/40 uppercase tracking-[0.2em] text-[9px]">Asset</span>
          <span data-testid="asset-selector-value">{current?.display || value || "Select"}</span>
          <ChevronDown className="w-3 h-3 text-white/40" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="p-0 w-[360px] bg-[#0A0A0A] border border-white/15 rounded-none"
      >
        <Command className="bg-transparent">
          <CommandInput placeholder="Search OTC asset…" className="font-mono text-xs" data-testid="asset-search-input" />
          <CommandList className="max-h-[420px]">
            <CommandEmpty className="font-mono text-xs text-white/50 py-4 text-center">No match</CommandEmpty>
            {Object.entries(grouped).map(([cat, items]) => (
              <CommandGroup key={cat} heading={<span className="text-[9px] uppercase tracking-[0.2em] text-white/40">{cat}</span>}>
                {items.map((a) => (
                  <CommandItem
                    key={a.symbol}
                    value={a.symbol + " " + a.display}
                    onSelect={() => { onChange(a.symbol); setOpen(false); }}
                    className="font-mono text-xs rounded-none aria-selected:bg-white/10"
                    data-testid={`asset-option-${a.symbol}`}
                  >
                    <span className="w-40 truncate">{a.display}</span>
                    <span className="ml-auto text-white/40 text-[10px]">{a.symbol}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
