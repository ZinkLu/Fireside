export interface TabItem {
  value: string;
  label: string;
}

export interface TabsProps {
  items: TabItem[];
  value: string;
  onChange: (value: string) => void;
  className?: string;
}

/** 分段切换：右栏的"幕总结 / 诊断 / 对照"，以及视角切换。 */
export function Tabs({ items, value, onChange, className = "" }: TabsProps) {
  return (
    <div className={`ty-tabs ${className}`} role="tablist">
      {items.map((item) => (
        <button
          key={item.value}
          type="button"
          role="tab"
          aria-selected={item.value === value}
          className={`ty-tab ${item.value === value ? "active" : ""}`}
          onClick={() => onChange(item.value)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
