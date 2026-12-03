import type { LevelLayout, PlacementKind, ZoneType } from "../api/types";

export const ZONE_LABELS: Record<ZoneType, string> = {
  building: "Building",
  street: "Street",
  open: "Open ground",
  safe_zone: "Safe zone",
  hazard: "Hazard",
  water: "Water",
  wall: "Wall",
  objective: "Objective area",
};

export const PLACEMENT_LABELS: Record<PlacementKind, string> = {
  player_spawn: "Player spawn",
  enemy_spawn: "Enemy",
  npc: "NPC",
  item: "Item",
  resource: "Resource",
  objective: "Objective",
  exit: "Exit",
};

// Draw large zones first so smaller ones stay visible on top.
const byArea = (a: { w: number; h: number }, b: { w: number; h: number }) => b.w * b.h - a.w * a.h;

/** Top-down tile map of a level: zones as rectangles, placements as pins. */
export function LevelMap({ layout, names }: { layout: LevelLayout; names: Record<string, string> }) {
  const { grid_width: w, grid_height: h } = layout;
  const patternId = `grid-${layout.id}`;
  const zones = [...layout.zones].sort(byArea);

  return (
    <div className="level-map-wrap">
      <svg
        className="level-map"
        viewBox={`-0.5 -0.5 ${w + 1} ${h + 1}`}
        role="img"
        aria-label={`Map of ${layout.name}, ${w} by ${h} tiles`}
      >
        <defs>
          <pattern id={patternId} width="1" height="1" patternUnits="userSpaceOnUse">
            <path d="M 1 0 L 0 0 0 1" className="map-gridline" />
          </pattern>
        </defs>
        <rect x="0" y="0" width={w} height={h} className="map-ground" />
        <rect x="0" y="0" width={w} height={h} fill={`url(#${patternId})`} />

        {zones.map((z) => (
          <g key={z.id}>
            <rect x={z.x} y={z.y} width={z.w} height={z.h} rx="0.25" className={`zone zone-${z.type}`}>
              <title>{`${z.name} (${ZONE_LABELS[z.type]}), ${z.w}×${z.h} tiles at ${z.x},${z.y}`}</title>
            </rect>
            {z.w >= 4 && z.h >= 2 && (
              <text x={z.x + 0.35} y={z.y + 0.95} className="zone-label">
                {z.name.length > z.w * 1.6 ? `${z.name.slice(0, Math.floor(z.w * 1.6) - 1)}…` : z.name}
              </text>
            )}
          </g>
        ))}

        {layout.placements.map((p, i) => {
          const cx = p.x + 0.5;
          const cy = p.y + 0.5;
          const label = `${PLACEMENT_LABELS[p.kind]}: ${names[p.ref] ?? p.ref} (${p.x},${p.y})`;
          return (
            <g key={i} className={`pin pin-${p.kind}`}>
              <title>{label}</title>
              {p.kind === "player_spawn" && <circle cx={cx} cy={cy} r="0.85" className="pin-halo" />}
              {p.kind === "exit" ? (
                <rect x={p.x + 0.12} y={p.y + 0.12} width="0.76" height="0.76" rx="0.15" />
              ) : p.kind === "objective" ? (
                <path d={`M ${cx} ${cy - 0.48} L ${cx + 0.48} ${cy} L ${cx} ${cy + 0.48} L ${cx - 0.48} ${cy} Z`} />
              ) : (
                <circle cx={cx} cy={cy} r={p.kind === "player_spawn" ? 0.48 : 0.38} />
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function MapLegend({ layout }: { layout: LevelLayout }) {
  const zoneTypes = [...new Set(layout.zones.map((z) => z.type))];
  const kinds = [...new Set(layout.placements.map((p) => p.kind))];
  return (
    <div className="map-legend">
      {zoneTypes.map((t) => (
        <span key={t} className="legend-item">
          <span className={`legend-swatch zone-${t}`} />
          {ZONE_LABELS[t]}
        </span>
      ))}
      {kinds.map((k) => (
        <span key={k} className="legend-item">
          <span className={`legend-pin pin-${k}`} />
          {PLACEMENT_LABELS[k]}
        </span>
      ))}
    </div>
  );
}
