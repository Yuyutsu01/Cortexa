/**
 * Full-viewport aurora: morphing blobs merged through an SVG "goo" filter,
 * with a subtle grid and film grain on top. Purely decorative.
 */
export function LiquidBackground() {
  return (
    <div className="aurora" aria-hidden="true">
      <svg width="0" height="0" style={{ position: "absolute" }}>
        <defs>
          <filter id="goo">
            <feGaussianBlur in="SourceGraphic" stdDeviation="18" result="blur" />
            <feColorMatrix
              in="blur"
              mode="matrix"
              values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -9"
              result="goo"
            />
            <feBlend in="SourceGraphic" in2="goo" />
          </filter>
        </defs>
      </svg>
      <div className="aurora-goo">
        <div className="blob blob-1" />
        <div className="blob blob-2" />
        <div className="blob blob-3" />
        <div className="blob blob-4" />
      </div>
      <div className="aurora-grid" />
      <div className="aurora-grain" />
    </div>
  );
}
