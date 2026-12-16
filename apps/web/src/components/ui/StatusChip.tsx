import { humanize, toneFor } from "@/lib/format";

/** Status label with a tone dot. Meaning is always carried by the text, never color alone. */
export function StatusChip({ status, label }: { status: string; label?: string }) {
  const tone = toneFor(status);
  return (
    <span className={`chip chip-${tone}`}>
      <span className="chip-dot" aria-hidden="true" />
      {label ?? humanize(status)}
    </span>
  );
}
