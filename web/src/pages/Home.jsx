import { useState } from 'react';
import { Link } from 'react-router-dom';
import { GRID_QC_MATCHED, PROFILE, REPO_URL } from '../config.js';
import { MapbookBand } from '../components/MapBook.jsx';
import { FLOOD, POWER, RAMP } from '../map/palette.js';

// Card thumbnails live in web/public/img. BASE_URL keeps the path right if the site is served from a subfolder.
const img = (name) => `${import.meta.env.BASE_URL}img/${name}`;

// The About section. Plain data, so the JSX below stays short.
const CREDENTIALS = ['B.S. Environmental Science', 'GIS Certificate', 'LaunchCode (Java, JavaScript)'];
const SKILLS = [
  ['GIS', 'QGIS, PostGIS, pgRouting, data QA/QC, network topology checks'],
  ['Code', 'Python (geopandas, shapely, psycopg), SQL, JavaScript/React'],
  ['Web mapping', 'MapLibre GL JS, vector tiles via pg_tileserv, FastAPI'],
];

// Three cards, one per role-relevant map. Building density is still a page (/buildings), linked
// from the footer and from Methods.
const FEATURED = [
  { to: '/utilities', kicker: 'Utility GIS · 201 substations', title: 'Power grid & flood risk',
    colors: [POWER.kv345, POWER.kv138, POWER.kv34, FLOOD['100-yr']], image: img('card-utilities.png'),
    text: 'Which substations and transmission lines sit in FEMA’s 100-year floodplain, which lose road access, and a topology QC of the grid.' },
  { to: '/flood', kicker: 'Hazard analysis · FEMA NFHL', title: 'Flood exposure',
    colors: [FLOOD.levee, FLOOD['500-yr'], FLOOD['100-yr'], '#0e3257'], image: img('card-flood.png'),
    text: 'Buildings, roads and transit stops in FEMA flood zones, and why levees make most of the City look dry.' },
  { to: '/transportation', kicker: 'Network analysis · pgRouting', title: 'Transit walk access',
    colors: RAMP.teal, image: img('card-transportation.png'),
    text: 'Only 29% of buildings are a ¼-mile walk from a stop on real streets, vs 43% by straight line.' },
];

// Plain-language findings, each a link to where it is shown. Numbers from docs/analysis-results.md
// (15 of 201 substations, 6,680 buildings, 28.9% -> 29%) and docs/qgis-grid-qc.md (QC tile).
const PROOF = [
  { value: '15 of 201', label: 'substations in the 100-year floodplain', to: '/utilities' },
  { value: '6,680', label: 'buildings in the 100-year floodplain', to: '/flood' },
  { value: '29%', label: 'of buildings within a ¼-mile walk of a stop', to: '/transportation' },
  { value: `${GRID_QC_MATCHED.qgis} of ${GRID_QC_MATCHED.sql}`,
    label: 'power-grid QC findings, matched by a separate QGIS model', to: '/methods#check' },
];

// The "More on this site" footer links.
const MORE = [
  ['/buildings', 'Building density map'],
  ['/methods', 'Methods & data sources'],
  ['/methods#flood-history', 'St. Louis flood history'],
];

/** A map thumbnail for a card, or the page's color ramp if the image is missing or fails to load. */
function CardThumb({ image, colors }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="card-media">
      {image && !failed ? (
        <img className="card-img" src={image} alt="" loading="eager" onError={() => setFailed(true)} />
      ) : (
        <span className="card-ramp" aria-hidden="true">
          {colors.map((c) => <span key={c} style={{ background: c }} />)}
        </span>
      )}
    </div>
  );
}

export default function Home() {
  return (
    <div className="home">
      <section className="hero">
        <p className="eyebrow">{PROFILE.name} · GIS analyst · St. Louis area</p>
        <h1>I map St. Louis infrastructure and flood risk from public data</h1>
        <p className="lede">
          Which substations and power lines sit in FEMA flood zones, and who can actually walk to a bus.
        </p>
        {/* The two main buttons lead to the power grid map and to the QC work. */}
        <div className="hero-actions">
          <Link to="/utilities" className="btn-primary">See the power grid map →</Link>
          <Link to="/methods#check" className="btn-secondary">See the QC work and map book →</Link>
          <a href={REPO_URL} className="hero-link" target="_blank" rel="noreferrer">
            Code on GitHub ↗<span className="sr-only"> (opens in a new tab)</span>
          </a>
        </div>
      </section>

      <section className="proof-strip" aria-label="Project highlights">
        {PROOF.map((p) => (
          <Link key={p.to} to={p.to} className="proof-item">
            <strong>{p.value}</strong>
            <span>{p.label}</span>
          </Link>
        ))}
      </section>

      <section className="cards" aria-label="Featured maps">
        {FEATURED.map((f) => (
          // The title is the only link; its ::after stretches it over the whole card, so the card
          // is still one big click target but a screen reader hears just the title.
          <article key={f.to} className="card">
            <CardThumb image={f.image} colors={f.colors} />
            <span className="card-kicker">{f.kicker}</span>
            <h2><Link to={f.to} className="card-link">{f.title}</Link></h2>
            <p>{f.text}</p>
            <span className="card-go" aria-hidden="true">Open map →</span>
          </article>
        ))}
      </section>

      <MapbookBand />

      <section className="about home-lower" aria-labelledby="about-heading">
        <h2 id="about-heading">About</h2>
        <p>
          I came into GIS from environmental science, so I'm drawn to infrastructure and hazard questions, and to
          checking whether the data holds up. I built Gateway Atlas on my own time from public data.
        </p>
        <ul className="credentials">
          {CREDENTIALS.map((c) => <li key={c}>{c}</li>)}
        </ul>
        <dl className="skills">
          {SKILLS.map(([group, tools]) => (
            <div key={group}>
              <dt>{group}</dt>
              <dd>{tools}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="contact">
        <h2>Contact</h2>
        <p>
          {PROFILE.name} · <a href={`mailto:${PROFILE.email}`}>{PROFILE.email}</a> ·{' '}
          <a href={REPO_URL} target="_blank" rel="noreferrer">
            GitHub (brodyb-dev) ↗<span className="sr-only"> (opens in a new tab)</span>
          </a>
        </p>
        <p className="more-on-site">
          <span>More on this site:</span>{' '}
          {MORE.map(([to, label], i) => (
            <span key={to}>{i > 0 && ' · '}<Link to={to}>{label}</Link></span>
          ))}
        </p>
      </section>
    </div>
  );
}
