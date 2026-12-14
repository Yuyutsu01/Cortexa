import { USER_ROLES, type UserRole } from "@/lib/api";
import { ROLE_LABELS } from "@/lib/format";

/** Fixed role → categorical slot mapping (validated dark palette, slots 1–4). */
export const ROLE_COLORS: Record<UserRole, string> = {
  owner: "var(--series-1)",
  admin: "var(--series-2)",
  member: "var(--series-3)",
  viewer: "var(--series-4)",
};

interface RoleDistributionProps {
  counts: Record<UserRole, number>;
}

/**
 * Segmented part-to-whole bar with a legend that carries name, count and
 * share — identity is never color alone. Colors follow the role, not rank.
 */
export function RoleDistribution({ counts }: RoleDistributionProps) {
  const total = USER_ROLES.reduce((s, r) => s + counts[r], 0);

  return (
    <div>
      <div
        className="segbar"
        role="img"
        aria-label={USER_ROLES.map((r) => `${ROLE_LABELS[r]}: ${counts[r]}`).join(", ")}
      >
        {total === 0 ? (
          <div style={{ flexGrow: 1, ["--seg-color" as string]: "rgba(255,255,255,0.08)" }} />
        ) : (
          USER_ROLES.filter((r) => counts[r] > 0).map((r) => (
            <div
              key={r}
              title={`${ROLE_LABELS[r]}: ${counts[r]} (${Math.round((counts[r] / total) * 100)}%)`}
              style={{ flexGrow: counts[r], ["--seg-color" as string]: ROLE_COLORS[r] }}
            />
          ))
        )}
      </div>
      <div className="legend">
        {USER_ROLES.map((r) => (
          <div className="legend-item" key={r}>
            <span className="role-chip" style={{ ["--chip-color" as string]: ROLE_COLORS[r] }}>
              <i />
              {ROLE_LABELS[r]}
            </span>
            <span>
              <b>{counts[r]}</b>
              <small>{total ? Math.round((counts[r] / total) * 100) : 0}%</small>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
