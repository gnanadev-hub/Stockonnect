import { useEffect, useState, useCallback } from 'react';
import axios from 'axios';
import { useSocket } from './hooks/useSocket';
import LiveTimer from './components/LiveTimer';
import OptionChain from './components/OptionChain';
import SpotBar from './components/SpotBar';
import AuthModal from './components/AuthModal';
import AlertsPage from './components/AlertsPage';
import './index.css';

const DEFAULT_SYMBOL = 'NIFTY';

export default function App() {
  // ─── Auth ────────────────────────────────────────────────────────────────
  const [loggedIn, setLoggedIn] = useState(false);
  const [authChecked, setAuthChecked] = useState(false);
  const [userInfo, setUserInfo] = useState(null);

  // ─── Page Navigation ─────────────────────────────────────────────────────
  const [activePage, setActivePage] = useState('chain'); // 'chain' | 'alerts'

  // ─── Controls ────────────────────────────────────────────────────────────
  const [symbols, setSymbols] = useState([]);
  const [selectedSymbol, setSelectedSymbol] = useState(DEFAULT_SYMBOL);
  const [expiries, setExpiries] = useState([]);
  const [selectedExpiry, setSelectedExpiry] = useState(null);

  // ─── Loading ─────────────────────────────────────────────────────────────
  const [chainLoading, setChainLoading] = useState(false);

  // ─── Socket.IO ───────────────────────────────────────────────────────────
  const { connected, chainData, error, lastUpdate, subscribe } = useSocket();

  // ─── Check auth status on mount & handle OAuth callback ──────────────────
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const auth = params.get('auth');
    if (auth) {
      // Clean up URL
      window.history.replaceState({}, '', window.location.pathname);
    }

    axios.get('/api/auth/status').then(res => {
      if (res.data.logged_in) {
        setLoggedIn(true);
        setUserInfo(res.data);
      }
      setAuthChecked(true);
    }).catch(() => {
      setAuthChecked(true);
    });
  }, []);

  // ─── Load symbols list ────────────────────────────────────────────────────
  useEffect(() => {
    axios.get('/api/symbols').then(res => {
      setSymbols(res.data.symbols || []);
    }).catch(() => {});
  }, []);

  // ─── Load expiries when symbol changes ────────────────────────────────────
  useEffect(() => {
    if (!loggedIn) return;
    setExpiries([]);
    setSelectedExpiry(null);

    axios.get(`/api/expiries?symbol=${selectedSymbol}`)
      .then(res => {
        const exps = res.data.expiries || [];
        setExpiries(exps);
        setSelectedExpiry(exps[0] || null); // auto nearest
      })
      .catch(() => {});
  }, [selectedSymbol, loggedIn]);

  // ─── Subscribe Socket.IO whenever symbol/expiry changes ──────────────────
  useEffect(() => {
    if (!loggedIn) return;
    setChainLoading(true);
    subscribe(selectedSymbol, selectedExpiry);
  }, [selectedSymbol, selectedExpiry, loggedIn, subscribe]);

  // ─── Stop loading once data arrives ──────────────────────────────────────
  useEffect(() => {
    if (chainData) setChainLoading(false);
  }, [chainData]);

  // ─── Sync expiries from chain data ───────────────────────────────────────
  useEffect(() => {
    if (chainData?.expiries?.length) {
      setExpiries(chainData.expiries);
      if (!selectedExpiry) setSelectedExpiry(chainData.expiries[0]);
    }
  }, [chainData]);

  function handleSymbolChange(e) {
    setSelectedSymbol(e.target.value);
    setChainLoading(true);
  }

  function handleExpiryChange(e) {
    setSelectedExpiry(e.target.value);
    setChainLoading(true);
    subscribe(selectedSymbol, e.target.value);
  }

  function handleLogout() {
    setLoggedIn(false);
    setUserInfo(null);
  }

  // ─── Show auth modal if not logged in ────────────────────────────────────
  if (!authChecked) {
    return (
      <div className="app" style={{ alignItems: 'center', justifyContent: 'center' }}>
        <div className="live-dot" style={{ width: 16, height: 16 }} />
      </div>
    );
  }

  return (
    <div className="app">
      {/* ── Auth Modal ── */}
      {!loggedIn && (
        <AuthModal onAuthenticated={() => setLoggedIn(true)} />
      )}

      {/* ── Header ── */}
      <header className="header">
        <div className="header-left">
          {/* Logo */}
          <div className="logo">
            <div className="logo-icon">⚡</div>
            <span className="logo-text">OptionKings</span>
          </div>

          {/* ── Page Nav Tabs ── */}
          <div className="page-nav-tabs">
            <button
              className={`page-nav-tab ${activePage === 'chain' ? 'page-nav-tab--active' : ''}`}
              onClick={() => setActivePage('chain')}
            >
              📊 Option Chain
            </button>
            <button
              className={`page-nav-tab ${activePage === 'alerts' ? 'page-nav-tab--active' : ''}`}
              onClick={() => setActivePage('alerts')}
              disabled={!loggedIn}
            >
              🔔 Alerts
            </button>
          </div>

          {/* Symbol Dropdown — only on chain page */}
          {activePage === 'chain' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span className="select-label">Symbol</span>
              <div className="select-wrapper">
                <select
                  id="symbol-select"
                  value={selectedSymbol}
                  onChange={handleSymbolChange}
                  disabled={!loggedIn}
                  style={{ minWidth: 150 }}
                >
                  {symbols.map(s => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {/* Expiry Dropdown — only on chain page */}
          {activePage === 'chain' && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span className="select-label">Expiry</span>
              <div className="select-wrapper">
                <select
                  id="expiry-select"
                  value={selectedExpiry || ''}
                  onChange={handleExpiryChange}
                  disabled={!loggedIn || expiries.length === 0}
                >
                  {expiries.length === 0 && <option value="">Loading…</option>}
                  {expiries.map(e => (
                    <option key={e} value={e}>{e}</option>
                  ))}
                </select>
              </div>
            </div>
          )}

          {/* Error */}
          {error && activePage === 'chain' && (
            <span style={{ color: 'var(--accent-red)', fontSize: 11 }}>
              ⚠ {error}
            </span>
          )}
        </div>

        {/* Right side: User + Timer */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {userInfo && (
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              👤 {userInfo.user_name}
            </span>
          )}
          {loggedIn && (
            <button className="btn btn-ghost" style={{ fontSize: 11, padding: '4px 10px' }} onClick={handleLogout}>
              Logout
            </button>
          )}
          {!loggedIn && authChecked && (
            <button
              className="btn btn-primary"
              style={{ fontSize: 11 }}
              onClick={() => setLoggedIn(false)}
            >
              Login
            </button>
          )}
          <LiveTimer connected={connected} lastUpdate={lastUpdate} marketStatus={chainData?.market_status} />
        </div>
      </header>

      {/* ── Spot Info Bar (only for chain page) ── */}
      {activePage === 'chain' && <SpotBar chainData={chainData} />}

      {/* ── Main Content ── */}
      <main className="main-content">
        {!loggedIn ? (
          <div className="status-panel">
            <div className="status-icon">🔐</div>
            <div className="status-title">Login Required</div>
            <div className="status-desc">
              Please login with your Zerodha Kite account to view live option chain data.
            </div>
          </div>
        ) : activePage === 'chain' ? (
          <OptionChain chainData={chainData} loading={chainLoading} />
        ) : (
          <AlertsPage />
        )}
      </main>
    </div>
  );
}
