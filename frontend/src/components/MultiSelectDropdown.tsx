import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Search, X } from 'lucide-react';

export interface MultiSelectOption {
  value: string;
  label: string;
  count?: number;
  logoUrl?: string | null;
}

interface MultiSelectDropdownProps {
  placeholder: string;
  options: MultiSelectOption[];
  selected: string[];
  onChange: (next: string[]) => void;
  icon?: React.ReactNode;
  summaryText?: string;
  hasActiveSelection?: boolean;
  searchable?: boolean;
  searchPlaceholder?: string;
  headerSlot?: React.ReactNode;
  onClearAll?: () => void;
  emptyMessage?: string;
}

export const MultiSelectDropdown: React.FC<MultiSelectDropdownProps> = ({
  placeholder,
  options,
  selected,
  onChange,
  icon,
  summaryText,
  hasActiveSelection,
  searchable = false,
  searchPlaceholder = 'Filtrar opções...',
  headerSlot,
  onClearAll,
  emptyMessage = 'Nenhuma opção disponível.',
}) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open]);

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((opt) => opt.label.toLowerCase().includes(q));
  }, [options, query]);

  const toggleValue = (val: string) => {
    if (selected.includes(val)) {
      onChange(selected.filter((v) => v !== val));
    } else {
      onChange([...selected, val]);
    }
  };

  const active = hasActiveSelection ?? selected.length > 0;

  const computedSummary = useMemo(() => {
    if (summaryText) return summaryText;
    if (selected.length === 0) return placeholder;
    if (selected.length === 1) {
      return options.find((o) => o.value === selected[0])?.label || selected[0];
    }
    const firstLabel = options.find((o) => o.value === selected[0])?.label || selected[0];
    return `${firstLabel} +${selected.length - 1}`;
  }, [summaryText, selected, placeholder, options]);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-sm transition focus:outline-none ${
          active
            ? 'bg-amber-400/10 border-amber-400/50 text-amber-200'
            : 'bg-cinema-elevated border-cinema-border text-white hover:border-slate-500'
        }`}
      >
        <span className="flex items-center gap-2 min-w-0">
          {icon && <span className="shrink-0 text-slate-400">{icon}</span>}
          <span className="truncate">{computedSummary}</span>
        </span>
        <span className="flex items-center gap-1 shrink-0">
          {active && (
            <span
              role="button"
              tabIndex={0}
              title="Limpar seleção"
              onClick={(e) => {
                e.stopPropagation();
                if (onClearAll) {
                  onClearAll();
                } else {
                  onChange([]);
                }
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.stopPropagation();
                  e.preventDefault();
                  if (onClearAll) onClearAll();
                  else onChange([]);
                }
              }}
              className="p-0.5 rounded hover:bg-black/30 text-amber-300"
            >
              <X className="w-3.5 h-3.5" />
            </span>
          )}
          <ChevronDown
            className={`w-4 h-4 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`}
          />
        </span>
      </button>

      {open && (
        <div className="absolute left-0 z-40 mt-2 w-72 max-w-[85vw] rounded-2xl bg-cinema-card border border-cinema-border shadow-2xl shadow-black/60 overflow-hidden">
          {headerSlot && (
            <div className="p-2.5 border-b border-cinema-border bg-cinema-elevated/50">
              {headerSlot}
            </div>
          )}

          {searchable && options.length > 6 && (
            <div className="p-2 border-b border-cinema-border">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={searchPlaceholder}
                  className="w-full pl-8 pr-2.5 py-1.5 rounded-lg bg-cinema-elevated border border-cinema-border text-xs text-white placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
                />
              </div>
            </div>
          )}

          <div className="max-h-64 overflow-y-auto p-1.5 space-y-0.5">
            {filteredOptions.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-slate-400">{emptyMessage}</div>
            ) : (
              filteredOptions.map((opt) => {
                const isSelected = selected.includes(opt.value);
                return (
                  <button
                    key={opt.value}
                    type="button"
                    title={opt.label}
                    onClick={() => toggleValue(opt.value)}
                    className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-left text-xs transition ${
                      isSelected
                        ? 'bg-amber-400/15 text-amber-200 font-medium'
                        : 'text-slate-200 hover:bg-cinema-elevated'
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <span
                        className={`w-4 h-4 rounded flex items-center justify-center border shrink-0 transition ${
                          isSelected
                            ? 'bg-amber-400 border-amber-400 text-slate-950'
                            : 'border-slate-500 bg-cinema-elevated'
                        }`}
                      >
                        {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                      </span>
                      {opt.logoUrl && (
                        <img
                          src={opt.logoUrl}
                          alt={opt.label}
                          className="w-4 h-4 rounded object-cover shrink-0"
                        />
                      )}
                      <span className="truncate">{opt.label}</span>
                    </span>
                    {opt.count !== undefined && (
                      <span className="text-[11px] font-mono text-slate-400 shrink-0">
                        {opt.count.toLocaleString('pt-BR')}
                      </span>
                    )}
                  </button>
                );
              })
            )}
          </div>

          {active && (
            <div className="px-3 py-2 border-t border-cinema-border bg-cinema-elevated/40 flex items-center justify-between">
              <span className="text-[11px] text-slate-400">
                {selected.length > 0 ? `${selected.length} selecionado(s)` : 'Filtro ativo'}
              </span>
              <button
                type="button"
                onClick={() => {
                  if (onClearAll) onClearAll();
                  else onChange([]);
                }}
                className="text-xs font-medium text-amber-300 hover:underline"
              >
                Limpar
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
