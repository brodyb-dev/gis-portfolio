import { useEffect, useState } from 'react';
import { NavLink, Route, Routes, useLocation } from 'react-router-dom';
import Home from './pages/Home.jsx';
import Buildings from './pages/Buildings.jsx';
import Transportation from './pages/Transportation.jsx';
import Flood from './pages/Flood.jsx';
import Utilities from './pages/Utilities.jsx';
import Methods from './pages/Methods.jsx';

// Labels match each page's h1 and the Home card titles. The URLs stay as they were so shared
// links keep working. /buildings is still a route; it is linked from Home and Methods instead.
const NAV = [
  ['/utilities', 'Power Grid'],
  ['/flood', 'Flood Exposure'],
  ['/transportation', 'Transit Access'],
  ['/methods', 'Methods'],
];
const TITLES = { '/': 'Brody G., GIS analyst', '/utilities': 'Power Grid & Flood Risk',
                 '/flood': 'Flood Exposure', '/transportation': 'Transit Access', '/buildings': 'Building Density',
                 '/methods': 'Methods' };

export default function App() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    setOpen(false);
    document.title = `${TITLES[pathname] || 'Not found'} · Gateway Atlas`;
  }, [pathname]);

  return (
    <div className="app">
      {/* First focusable element: lets keyboard users jump past the header (WCAG 2.4.1). */}
      <a href="#main" className="skip-link">Skip to content</a>
      <header className="site-header">
        <NavLink to="/" className="brand">Gateway Atlas</NavLink>
        <button type="button" className="nav-toggle" aria-expanded={open} aria-controls="site-nav"
                onClick={() => setOpen((o) => !o)}>Menu</button>
        <nav id="site-nav" className={open ? 'open' : ''}>
          {NAV.map(([to, label]) => <NavLink key={to} to={to}>{label}</NavLink>)}
        </nav>
      </header>
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/buildings" element={<Buildings />} />
          <Route path="/transportation" element={<Transportation />} />
          <Route path="/flood" element={<Flood />} />
          <Route path="/utilities" element={<Utilities />} />
          <Route path="/methods" element={<Methods />} />
          <Route path="*" element={<div className="prose"><h1>Page not found</h1><p><NavLink to="/">Back to the home page</NavLink></p></div>} />
        </Routes>
      </main>
    </div>
  );
}
