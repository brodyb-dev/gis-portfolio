import { useState } from 'react';
import { MAPBOOK_PAGES, MAPBOOK_PDF, MAPBOOK_READY, MAPBOOK_THUMBS, mapbookSize } from '../config.js';

// The map book (a QGIS Atlas PDF) appears in three places: a band on Home, a block in the Power
// Grid panel and a button on Methods. Everything here renders nothing while MAPBOOK_READY is false.

const NEW_TAB = <span className="sr-only"> (opens in a new tab)</span>;

/** One page thumbnail that opens the PDF at that page. Hides itself if the image is missing. */
function Thumb({ thumb, width, height }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <a className="mapbook-thumb" href={`${MAPBOOK_PDF}#page=${thumb.page}`} target="_blank" rel="noreferrer">
      <img src={thumb.file} alt={thumb.alt} width={width} height={height} loading="lazy"
           onError={() => setFailed(true)} />
      {NEW_TAB}
    </a>
  );
}

/**
 * The PDF button. The label names the file type, details and size, so the link says what it opens
 * (WCAG 2.4.4): "Open the map book (PDF, 11×17, N MB)". `details` replaces "11×17".
 */
export function MapbookButton({ text = 'Open the map book', details = '11×17', className = 'btn-primary' }) {
  if (!MAPBOOK_READY) return null;
  return (
    <a className={className} href={MAPBOOK_PDF} target="_blank" rel="noreferrer">
      {text} (PDF, {details}{mapbookSize()}){NEW_TAB}
    </a>
  );
}

/** Home: three thumbnails on the left, the pitch and the button on the right. */
export function MapbookBand() {
  if (!MAPBOOK_READY) return null;
  const { cover, waldron, levee } = MAPBOOK_THUMBS;
  return (
    <section className="mapbook-band" aria-labelledby="mapbook-h">
      <div className="mapbook-thumbs mapbook-thumbs-3">
        {[cover, waldron, levee].map((t) => <Thumb key={t.page} thumb={t} width={200} height={129} />)}
      </div>
      <div>
        <span className="card-kicker">Map book · PDF</span>
        <h2 id="mapbook-h">33 substations in FEMA flood zones</h2>
        <p>
          An 11×17 atlas with one page per substation: flood zone, road access and a ground profile.
          A generated report lists every number it prints.
        </p>
        <MapbookButton />
      </div>
    </section>
  );
}

/** Power Grid panel: a 2×2 grid of thumbnails and a full-width button. */
export function MapbookPanel() {
  if (!MAPBOOK_READY) return null;
  const { waldron, floodway, levee, index } = MAPBOOK_THUMBS;
  return (
    <section className="mapbook" aria-labelledby="mapbook-h">
      <h2 id="mapbook-h">Map book (PDF, 11×17)</h2>
      <p className="hint">One 11×17 page for each of the 33 substations touching a FEMA flood zone.</p>
      <div className="mapbook-thumbs mapbook-thumbs-2">
        {[waldron, floodway, levee, index].map((t) => <Thumb key={t.page} thumb={t} width={164} height={106} />)}
      </div>
      <MapbookButton text="Open map book" details={`${MAPBOOK_PAGES} pages`} className="btn-primary btn-block" />
      <p className="mapbook-credit">Built with QGIS Atlas from the same data as this map.</p>
    </section>
  );
}
