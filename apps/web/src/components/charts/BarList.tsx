/**
 * Single-series horizontal bar list. One series means no legend: the card title names
 * the measure; each row carries its own label and value as text.
 */
export interface BarItem {
  label: string;
  value: number;
  display?: string;
  sublabel?: string;
}

export function BarList({
  items,
  emptyText = "No data yet",
}: {
  items: BarItem[];
  emptyText?: string;
}) {
  const max = Math.max(0, ...items.map((i) => i.value));
  if (!items.length || max === 0) return <p className="card-subtitle">{emptyText}</p>;
  return (
    <ul className="barlist">
      {items.map((item) => (
        <li key={item.label} title={`${item.label}: ${item.display ?? item.value}`}>
          <div className="barlist-head">
            <span className="barlist-label">{item.label}</span>
            <span className="barlist-value">
              {item.display ?? item.value}
              {item.sublabel && <small> {item.sublabel}</small>}
            </span>
          </div>
          <div className="barlist-track">
            <div
              className="barlist-fill"
              style={{ width: item.value > 0 ? `${Math.max(2, (item.value / max) * 100)}%` : 0 }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}
