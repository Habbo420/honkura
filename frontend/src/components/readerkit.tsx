import { useEffect, useState, type ReactNode } from "react";
import { Icon } from "./ui";

/** Pieces shared by the manga, book and novel readers, so all three look and behave like one app:
 * the same top bar, the same settings sheet (tabs, option chips, switches, steppers) and the same screen helpers. */

export function useFullscreen() {
  const [full, setFull] = useState(!!document.fullscreenElement);
  useEffect(() => {
    const on = () => setFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  const toggle = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => undefined);
    else document.documentElement.requestFullscreen().catch(() => undefined);
  };
  return [full, toggle] as const;
}

export function useWakeLock(on: boolean) {
  useEffect(() => {
    if (!on || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    const get = () => navigator.wakeLock.request("screen").then((l) => { lock = l; }).catch(() => undefined);
    get();
    const vis = () => { if (document.visibilityState === "visible") get(); };
    document.addEventListener("visibilitychange", vis);
    return () => { document.removeEventListener("visibilitychange", vis); lock?.release().catch(() => undefined); };
  }, [on]);
}

/** The bar across the top while the controls are showing. */
export function ReaderTop({ title, subtitle, onBack, backLabel = "Back", children }: {
  title: string; subtitle?: string; onBack: () => void; backLabel?: string; children?: ReactNode;
}) {
  return (
    <div className="reader-bar top">
      <button className="icon-btn" onClick={onBack} aria-label={backLabel}><Icon name="back" /></button>
      <div className="reader-title"><strong>{title}</strong>{subtitle ? <span>{subtitle}</span> : null}</div>
      {children}
    </div>
  );
}

/** The small round back button that stays on screen while the controls are hidden. */
export function FloatingBack({ onBack, label = "Back" }: { onBack: () => void; label?: string }) {
  return <button className="reader-back" onClick={onBack} aria-label={label}><Icon name="back" size={22} /></button>;
}

export type SheetTab<T extends string> = { id: T; label: string };

/** The bottom sheet: tabs with an underline, then the content. */
export function ReaderSheet<T extends string>({ tabs, tab, onTab, onClose, label, tall, children }: {
  tabs: SheetTab<T>[]; tab: T; onTab: (t: T) => void; onClose: () => void; label: string; tall?: boolean; children: ReactNode;
}) {
  return (
    <div className="sheet-backdrop" onClick={onClose}>
      <div className={`reader-sheet${tall ? " tall" : ""}`} role="dialog" aria-label={label} onClick={(e) => e.stopPropagation()}>
        <div className="sheet-tabs" role="tablist">
          {tabs.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : ""} onClick={() => onTab(t.id)}>{t.label}</button>
          ))}
          <button className="icon-btn sheet-close" onClick={onClose} aria-label="Close settings"><Icon name="close" size={20} /></button>
        </div>
        <div className="sheet-body">{children}</div>
      </div>
    </div>
  );
}

export function SheetTitle({ children }: { children: ReactNode }) {
  return <h4 className="sheet-title">{children}</h4>;
}

/** Row of option buttons (one can be on). */
export function Chips<T extends string | number>({ label, value, options, onChange }: {
  label?: string; value: T; options: [T, string][]; onChange: (v: T) => void;
}) {
  return (
    <div className="sheet-group">
      {label ? <SheetTitle>{label}</SheetTitle> : null}
      <div className="chips" role="radiogroup" aria-label={label}>
        {options.map(([v, text]) => (
          <button key={String(v)} role="radio" aria-checked={value === v} className={`chip${value === v ? " on" : ""}`} onClick={() => onChange(v)}>{text}</button>
        ))}
      </div>
    </div>
  );
}

export function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="check-row">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="box" aria-hidden="true">{checked ? <Icon name="check" size={16} /> : null}</span>
      <span>{label}</span>
    </label>
  );
}

/** A value with minus and plus buttons around it. */
export function Stepper({ label, text, onMinus, onPlus, minusDisabled, plusDisabled }: {
  label: string; text: string; onMinus: () => void; onPlus: () => void; minusDisabled?: boolean; plusDisabled?: boolean;
}) {
  return (
    <div className="sheet-group">
      <SheetTitle>{label}</SheetTitle>
      <div className="stepper">
        <button className="round-btn" onClick={onMinus} disabled={minusDisabled} aria-label={`Less ${label.toLowerCase()}`}>−</button>
        <output>{text}</output>
        <button className="round-btn" onClick={onPlus} disabled={plusDisabled} aria-label={`More ${label.toLowerCase()}`}>+</button>
      </div>
    </div>
  );
}

export function SheetSlider({ label, value, min, max, step = 1, text, onChange }: {
  label: string; value: number; min: number; max: number; step?: number; text?: string; onChange: (v: number) => void;
}) {
  return (
    <div className="sheet-group">
      <SheetTitle>{label}{text ? <span className="sheet-value">{text}</span> : null}</SheetTitle>
      <input type="range" min={min} max={max} step={step} value={value} aria-label={label} onChange={(e) => onChange(Number(e.target.value))} />
    </div>
  );
}

/** The slider along the bottom bar plus its caption. */
export function ReaderSeek({ value, max, min = 0, onChange, onCommit, text, rtl, label }: {
  value: number; max: number; min?: number; onChange: (v: number) => void; onCommit?: (v: number) => void; text: string; rtl?: boolean; label: string;
}) {
  return (
    <div className="row seek-row">
      <input type="range" min={min} max={max} value={value} aria-label={label} style={{ direction: rtl ? "rtl" : "ltr" }}
        onChange={(e) => onChange(Number(e.target.value))}
        onPointerUp={(e) => onCommit?.(Number((e.target as HTMLInputElement).value))}
        onKeyUp={(e) => onCommit?.(Number((e.target as HTMLInputElement).value))} />
      <span className="small seek-text">{text}</span>
    </div>
  );
}
