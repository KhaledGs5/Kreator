import type { ReactNode } from "react";
import type { NamedItem } from "../api/types";

/** Small building blocks shared by the document viewers. */

export function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="gdd-block">
      <h4>{title}</h4>
      {children}
    </div>
  );
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="fact">
      <span className="fact-label">{label}</span>
      <span>{children}</span>
    </div>
  );
}

export function ItemCards({ items }: { items: { title: string; body: string; tag?: string }[] }) {
  return (
    <div className="item-grid">
      {items.map((item, i) => (
        <div className="item-card" key={`${item.title}-${i}`}>
          <div className="item-title">
            <span>{item.title}</span>
            {item.tag && <span className={`threat threat-${item.tag.toLowerCase()}`}>{item.tag}</span>}
          </div>
          <p>{item.body}</p>
        </div>
      ))}
    </div>
  );
}

export const named = (items: NamedItem[] = []) => items.map((i) => ({ title: i.name, body: i.description }));

export function Chips({ items = [] }: { items?: string[] }) {
  return (
    <div className="chip-row">
      {items.map((item, i) => (
        <span className="tag" key={`${item}-${i}`}>
          {item}
        </span>
      ))}
    </div>
  );
}

export function Bullets({ items = [], check }: { items?: string[]; check?: boolean }) {
  return (
    <ul className={`bullets ${check ? "bullets-check" : ""}`}>
      {items.map((item, i) => (
        <li key={`${item}-${i}`}>{item}</li>
      ))}
    </ul>
  );
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: { key: T; label: string }[];
  value: T;
  onChange: (key: T) => void;
}) {
  return (
    <nav className="tabs" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.key}
          role="tab"
          aria-selected={value === t.key}
          className={`tab ${value === t.key ? "selected" : ""}`}
          onClick={() => onChange(t.key)}
        >
          {t.label}
        </button>
      ))}
    </nav>
  );
}
