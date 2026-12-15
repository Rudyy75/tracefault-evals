import { lazy, Suspense, useState } from 'react';
import { HashRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import { Overview } from './pages/Overview';

const Playground = lazy(() => import('./pages/Playground').then((m) => ({ default: m.Playground })));
const Traces = lazy(() => import('./pages/Traces').then((m) => ({ default: m.Traces })));
const HarnessLab = lazy(() => import('./pages/HarnessLab').then((m) => ({ default: m.HarnessLab })));
const Calibration = lazy(() => import('./pages/Calibration').then((m) => ({ default: m.Calibration })));
const Methodology = lazy(() => import('./pages/Methodology').then((m) => ({ default: m.Methodology })));

const GITHUB_PROFILE_URL = 'https://github.com/Rudyy75';
const GITHUB_URL = 'https://github.com/Rudyy75/tracefault-evals';
const LICENSE_URL = 'https://github.com/Rudyy75/tracefault-evals/blob/main/LICENSE';

function Layout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();

  const closeMenu = () => setMenuOpen(false);

  const navItems = [
    { to: '/', label: 'Overview', end: true },
    { to: '/playground', label: 'Playground', end: false },
    { to: '/traces', label: 'Traces', end: false },
    { to: '/harness-lab', label: 'Harness Lab', end: false },
    { to: '/calibration', label: 'Judge Calibration', end: false },
    { to: '/methodology', label: 'Methodology', end: false },
  ];

  return (
    <>
      <header className="site-nav">
        <div className="container site-nav__inner">
          <Link className="brand" to="/" aria-label="TraceFault Evals home" onClick={closeMenu}>
            <svg
              className="brand__mark"
              width="20"
              height="20"
              viewBox="0 0 20 20"
              fill="none"
              aria-hidden="true"
            >
              <rect x="2" y="2" width="16" height="16" rx="3" stroke="currentColor" strokeWidth="1.5" />
              <path d="M6 7h8M6 10h5M6 13h7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="square" />
            </svg>
            <span>TraceFault</span>
          </Link>

          <button
            type="button"
            className="nav-toggle"
            aria-expanded={menuOpen}
            aria-controls="primary-nav"
            aria-label="Toggle navigation menu"
            onClick={() => setMenuOpen((o) => !o)}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path d="M3 6h14M3 10h14M3 14h14" stroke="currentColor" strokeWidth="1.5" />
            </svg>
          </button>

          <nav
            id="primary-nav"
            aria-label="Primary"
            className={`site-nav__links ${menuOpen ? 'is-open' : ''}`}
          >
            {navItems.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={closeMenu}
                className="nav-link"
                aria-current={
                  (item.end ? location.pathname === '/' : location.pathname.startsWith(item.to))
                    ? 'page'
                    : undefined
                }
              >
                {item.label}
              </NavLink>
            ))}

            <a
              className="nav-github"
              href={GITHUB_URL}
              target="_blank"
              rel="noreferrer"
            >
              <span>GitHub</span>
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path
                  d="M5 11L11 5M11 5H6.5M11 5V9.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="square"
                />
              </svg>
            </a>
          </nav>
        </div>
      </header>

      <main>
        <Suspense
          fallback={
            <div className="container page-shell">
              <p className="muted">Loading view…</p>
            </div>
          }
        >
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/playground" element={<Playground />} />
            <Route path="/traces" element={<Traces />} />
            <Route path="/traces/:traceId" element={<Traces />} />
            <Route path="/harness-lab" element={<HarnessLab />} />
            <Route path="/calibration" element={<Calibration />} />
            <Route path="/methodology" element={<Methodology />} />
            <Route path="*" element={<Overview />} />
          </Routes>
        </Suspense>
      </main>

      <footer className="site-footer">
        <div className="container site-footer__grid">
          <div className="stack-sm">
            <p className="site-footer__statement">
              State checks tell you what changed. Trajectory checks tell you what broke.
            </p>
            <p className="site-footer__author">
              Built by{' '}
              <a className="inline-link" href={GITHUB_PROFILE_URL} target="_blank" rel="noreferrer">
                Aniruddh Yelluri
              </a>{' '}
              · NITK Surathkal
            </p>
          </div>

          <div className="stack-sm">
            <div className="site-footer__links">
              <Link className="inline-link" to="/">Overview</Link>
              <Link className="inline-link" to="/playground">Playground</Link>
              <Link className="inline-link" to="/traces">Traces</Link>
              <Link className="inline-link" to="/harness-lab">Harness Lab</Link>
              <Link className="inline-link" to="/calibration">Judge Calibration</Link>
              <Link className="inline-link" to="/methodology">Methodology</Link>
              <a className="inline-link" href={GITHUB_URL} target="_blank" rel="noreferrer">
                Repository
              </a>
              <a className="inline-link" href={LICENSE_URL} target="_blank" rel="noreferrer">
                MIT License
              </a>
            </div>
            <p className="site-footer__note">
              TraceFault Evals evaluates tool-use trajectories in a custom in-memory retail CRM. All 270 episodes and 92 paired human–judge evaluations are static Python-verified exports from historical local Ollama runs.
            </p>
          </div>
        </div>
      </footer>
    </>
  );
}

export function App() {
  return (
    <HashRouter>
      <Layout />
    </HashRouter>
  );
}

export default App;
