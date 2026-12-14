import { BASE_CREDIT } from '../map/basemap.js';

/**
 * One legend swatch. `kind` is fill, line, dash, dots, circle, ring, square, zone or hatch.
 * `outline` colors a ring, a zone border or a hatch background; `width` sets a line's thickness
 * in px; `faded` lowers the opacity.
 */
function Swatch({ color, kind, outline, width, faded }) {
  const style = { '--c': color, '--o': outline || color };
  if (width) style['--w'] = `${width}px`;
  if (faded) style.opacity = 0.35;
  return <span className={`swatch swatch-${kind}`} style={style} aria-hidden="true" />;
}

/**
 * A legend: a title and rows of swatches. `kind` is the default swatch kind for every row.
 * A row with `colors: [...]` shows one swatch per color (for example one per flood zone).
 */
export function Legend({ title, items, kind = 'fill', note, columns = 1 }) {
  return (
    <figure className={`legend${columns === 2 ? ' legend-2col' : ''}`}>
      <figcaption>{title}</figcaption>
      <ul>
        {items.map((it) => (
          <li key={it.label}>
            {(it.colors || [it.color]).map((c, i) => (
              <Swatch key={i} color={c} kind={it.kind || kind} outline={it.outline}
                      width={it.width} faded={it.faded} />
            ))}
            {it.label}
          </li>
        ))}
      </ul>
      {note && <p className="legend-note">{note}</p>}
    </figure>
  );
}

/**
 * The side panel on every map page: what it shows, how it was made, controls, credits.
 * `takeaway` is the one-sentence message of the map, shown in bold under the title.
 * `howOpen` sets whether "How it was made" starts expanded (default: no, on every page).
 * `top` is drawn above the title (Transit Access puts its "back" button there), and `titleRef`
 * lets a page move keyboard focus to the title (the h1 can take focus but isn't a Tab stop).
 */
export function MapPanel({ title, takeaway, lede, children, how, credits, howOpen = false, top, titleRef }) {
  return (
    <aside className="panel">
      {top}
      <h1 ref={titleRef} tabIndex={titleRef ? -1 : undefined}>{title}</h1>
      {takeaway && <p className="takeaway">{takeaway}</p>}
      {lede && <p className="lede">{lede}</p>}
      {children}
      {how && (
        <details className="how" open={howOpen}>
          <summary>How it was made</summary>
          {how}
        </details>
      )}
      <p className="credits">
        <strong>Sources:</strong> {credits} {BASE_CREDIT}
      </p>
    </aside>
  );
}

const ARROW_STEP = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/**
 * A row of mutually exclusive buttons. `variant` separates primary page modes from sub-filters.
 * It follows the ARIA radio group pattern: only the selected option is a Tab stop ("roving
 * tabindex"), and the arrow keys move the selection and focus to the next or previous option.
 */
export function Segmented({ options, value, onChange, label, className = '', variant = 'secondary' }) {
  function onKeyDown(e) {
    const step = ARROW_STEP[e.key];
    if (!step) return;
    e.preventDefault();
    const i = options.findIndex((o) => o.value === value);
    const next = (i + step + options.length) % options.length;  // wrap around at either end
    onChange(options[next].value);
    e.currentTarget.children[next]?.focus();
  }
  return (
    <div className={`segmented segmented-${variant} ${className}`.trim()} role="radiogroup" aria-label={label}
         onKeyDown={onKeyDown}>
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
                tabIndex={value === o.value ? 0 : -1}
                className={value === o.value ? 'on' : ''} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/**
 * A collapsed section with the site's disclosure style. Native <details>/<summary> already tells
 * screen readers whether it is open, so no aria-expanded is needed. `count` is a small muted hint
 * after the label. Pass `open` + `onToggle` to control it from the page (Flood does this).
 */
export function Disclosure({ summary, count, children, className = '', ...rest }) {
  return (
    <details className={`how ${className}`.trim()} {...rest}>
      <summary>
        <span>{summary}{count != null && <span className="count">{count}</span>}</span>
      </summary>
      {children}
    </details>
  );
}

/** A labeled checkbox for an overlay. */
export function Toggle({ checked, onChange, children }) {
  return (
    <label className="toggle">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {children}
    </label>
  );
}

/**
 * The terrain shading control: a checkbox plus a "Strength" slider (0-100 %) shown while it is on.
 * `value` is { on, strength }; `onChange` gets the whole updated object (pass it to setHillshade).
 * A native range input already works with the arrow, Page Up/Down and Home/End keys.
 */
export function TerrainControl({ value, onChange }) {
  const { on, strength } = value;
  return (
    <div className="terrain-control">
      <Toggle checked={on} onChange={(checked) => onChange({ ...value, on: checked })}>
        Terrain shading <span className="toggle-sub">QGIS hillshade</span>
      </Toggle>
      {on && (
        <label className="terrain-strength">
          <span>Strength</span>
          <input type="range" min="0" max="100" step="5" value={strength}
                 aria-label="Terrain shading strength" aria-valuetext={`${strength}%`}
                 onChange={(e) => onChange({ ...value, strength: Number(e.target.value) })} />
          <span className="terrain-value" aria-hidden="true">{strength}%</span>
        </label>
      )}
    </div>
  );
}

export function Stat({ value, label }) {
  return (
    <div className="stat">
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}
