import { useEffect, useState, useCallback, useRef } from 'react';
import axios from 'axios';

// Poll the API frequently — the response is instant (cached) and shows when
// the backend last completed a full scan of all F&O symbols.
const POLL_INTERVAL_MS = 5_000; // 5 seconds

function AlertBadge({ triggered, label, color }) {
  return (
    <span
      className={`alert-badge ${triggered
        ? `alert-badge--${color} alert-badge--active`
        : 'alert-badge--inactive'
      }`}
    >
      {triggered ? `⚠ ${label}` : `✓ OK`}
    </span>
  );
}

function AlertRow({ item, index }) {
  const { symbol, ce_vol, pe_vol, alert_1_3, alert_put_gt_call } = item;
  const ratio = ce_vol > 0 ? (pe_vol / ce_vol).toFixed(2) : '∞';

  return (
    <tr className={`alerts-row ${(alert_1_3 || alert_put_gt_call) ? 'alerts-row--triggered' : ''}`}>
      <td className="alerts-cell alerts-cell--index">{index + 1}</td>
      <td className="alerts-cell alerts-cell--symbol">
        <span className="alerts-symbol">{symbol}</span>
      </td>
      <td className="alerts-cell alerts-cell--call">
        <span className="alerts-vol-call">{ce_vol.toLocaleString('en-IN')}</span>
      </td>
      <td className="alerts-cell alerts-cell--put">
        <span className="alerts-vol-put">{pe_vol.toLocaleString('en-IN')}</span>
      </td>
      <td className="alerts-cell alerts-cell--ratio">
        <span className={`alerts-ratio ${alert_1_3 ? 'alerts-ratio--danger' : ''}`}>
          1 : {ratio}
        </span>
      </td>
      <td className="alerts-cell alerts-cell--alert">
        <AlertBadge triggered={alert_1_3} label="Put < 1:3 of Call" color="orange" />
      </td>
      <td className="alerts-cell alerts-cell--alert">
        <AlertBadge triggered={alert_put_gt_call} label="Put > Call" color="red" />
      </td>
    </tr>
  );
}

function ShimmerAlertRows({ count = 12 }) {
  return Array.from({ length: count }).map((_, i) => (
    <tr key={i} className="shimmer-row">
      {Array.from({ length: 7 }).map((_, j) => (
        <td key={j} style={{ padding: '10px 12px' }}>
          <div
            className="shimmer"
            style={{ height: 14, borderRadius: 4, width: j === 1 ? 80 : '70%', margin: '0 auto' }}
          />
        </td>
      ))}
    </tr>
  ));
}

export default function AlertsPage() {
  const [data, setData]               = useState([]);
  const [loading, setLoading]         = useState(true);
  const [error, setError]             = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [scanning, setScanning]       = useState(false);
  const [progress, setProgress]       = useState('');
  const [scanInterval, setScanInterval] = useState(210);
  const [countdown, setCountdown]     = useState(null);
  const [filter, setFilter]           = useState('all');

  const countdownRef = useRef(null);

  // ── Fetch alerts from backend ──────────────────────────────────────────────
  const fetchAlerts = useCallback(async () => {
    try {
      const res = await axios.get('/api/alerts');
      const { alerts, last_updated, scanning: isScan, cycle_seconds, progress } = res.data;
      setData(alerts || []);
      setLastUpdated(last_updated || null);
      setScanning(isScan || false);
      setScanInterval(cycle_seconds || 210);
      setProgress(progress || '');
      setError(null);

      // Reset countdown based on when last_updated was and how long a cycle takes
      if (last_updated) {
        const scannedAt   = new Date(last_updated);
        const cycleMs     = (cycle_seconds || 210) * 1000;
        const nextAt      = new Date(scannedAt.getTime() + cycleMs);
        const secondsLeft = Math.max(0, Math.round((nextAt - Date.now()) / 1000));
        setCountdown(secondsLeft);
      }
    } catch (err) {
      setError(err?.response?.data?.error || 'Failed to fetch alerts');
    } finally {
      setLoading(false);
    }
  }, []);

  // ── Poll backend every 5 seconds ──────────────────────────────────────────
  useEffect(() => {
    fetchAlerts();
    const id = setInterval(fetchAlerts, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [fetchAlerts]);

  // ── Live countdown timer ──────────────────────────────────────────────────
  useEffect(() => {
    if (countdownRef.current) clearInterval(countdownRef.current);
    countdownRef.current = setInterval(() => {
      setCountdown(c => (c !== null && c > 0 ? c - 1 : 0));
    }, 1000);
    return () => clearInterval(countdownRef.current);
  }, [lastUpdated]);

  // ── Filter data ────────────────────────────────────────────────────────────
  const filtered = data.filter(item => {
    if (filter === 'alert_1_3')         return item.alert_1_3;
    if (filter === 'alert_put_gt_call') return item.alert_put_gt_call;
    if (filter === 'any')               return item.alert_1_3 || item.alert_put_gt_call;
    return true;
  });

  const alert1_3Count  = data.filter(d => d.alert_1_3).length;
  const alertPutCount  = data.filter(d => d.alert_put_gt_call).length;
  const anyCount       = data.filter(d => d.alert_1_3 || d.alert_put_gt_call).length;

  // ── Helpers ────────────────────────────────────────────────────────────────
  const fmtTime = iso => {
    if (!iso) return '—';
    try { return new Date(iso).toLocaleTimeString('en-IN'); }
    catch { return '—'; }
  };

  const countdownLabel =
    scanning         ? '🔄 Scanning…' :
    countdown === 0  ? '⏳ Scan due now' :
    countdown !== null ? `Next scan in ${countdown}s` : '';

  return (
    <div className="alerts-page">
      {/* ── Page Header ── */}
      <div className="alerts-header">
        <div className="alerts-header-left">
          <h2 className="alerts-title">
            <span className="alerts-title-icon">🔔</span>
            Volume Alert Monitor
          </h2>
          <p className="alerts-subtitle">
            Live scan across {data.length} active F&O symbols · refreshes every {scanInterval}s
          </p>
        </div>

        <div className="alerts-header-right">
          {/* Scan status pill */}
          <div className={`alerts-scan-status ${scanning ? 'alerts-scan-status--active' : ''}`}>
            {scanning ? (
              <>
                <span className="alerts-scan-dot alerts-scan-dot--pulsing" />
                {progress || 'Scanning all stocks…'}
              </>
            ) : (
              <>
                <span className="alerts-scan-dot" />
                {countdownLabel}
              </>
            )}
          </div>

          {/* Last updated */}
          {lastUpdated && (
            <span className="alerts-last-update">
              Updated: {fmtTime(lastUpdated)}
            </span>
          )}

          <button className="btn btn-ghost" onClick={fetchAlerts} style={{ fontSize: 11 }}>
            ↻ Refresh
          </button>
        </div>
      </div>

      {/* ── Summary Cards ── */}
      <div className="alerts-summary">
        <div className="alert-stat-card alert-stat-card--total">
          <span className="alert-stat-label">Active Symbols</span>
          <span className="alert-stat-value">{data.length}</span>
        </div>
        <div className={`alert-stat-card alert-stat-card--orange ${alert1_3Count > 0 ? 'alert-stat-card--lit' : ''}`}>
          <span className="alert-stat-label">⚠ Put &lt; 1:3 of Call</span>
          <span className="alert-stat-value">{alert1_3Count}</span>
        </div>
        <div className={`alert-stat-card alert-stat-card--red ${alertPutCount > 0 ? 'alert-stat-card--lit' : ''}`}>
          <span className="alert-stat-label">⚠ Put &gt; Call Vol</span>
          <span className="alert-stat-value">{alertPutCount}</span>
        </div>
        <div className={`alert-stat-card alert-stat-card--any ${anyCount > 0 ? 'alert-stat-card--lit' : ''}`}>
          <span className="alert-stat-label">Any Alert</span>
          <span className="alert-stat-value">{anyCount}</span>
        </div>
      </div>

      {/* ── Filter Tabs ── */}
      <div className="alerts-filter-bar">
        {[
          { key: 'all',              label: 'All Symbols' },
          { key: 'alert_1_3',       label: '⚠ Put < 1:3 of Call' },
          { key: 'alert_put_gt_call', label: '⚠ Put > Call' },
          { key: 'any',             label: '🔴 Any Alert' },
        ].map(f => (
          <button
            key={f.key}
            className={`alerts-filter-btn ${filter === f.key ? 'alerts-filter-btn--active' : ''}`}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* ── Error ── */}
      {error && <div className="alerts-error">⚠ {error}</div>}

      {/* ── Table ── */}
      <div className="alerts-table-wrapper">
        <table className="alerts-table">
          <thead>
            <tr>
              <th className="alerts-th alerts-th--index">#</th>
              <th className="alerts-th alerts-th--symbol">Symbol</th>
              <th className="alerts-th alerts-th--call">📉 Call Volume</th>
              <th className="alerts-th alerts-th--put">📈 Put Volume</th>
              <th className="alerts-th alerts-th--ratio">Put:Call Ratio</th>
              <th className="alerts-th alerts-th--alert">Alert 1 — Put &lt; 1:3</th>
              <th className="alerts-th alerts-th--alert">Alert 2 — Put &gt; Call</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <ShimmerAlertRows />
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', padding: '48px', color: 'var(--text-muted)' }}>
                  {filter === 'all'
                    ? (scanning ? 'Scanning all symbols… data will appear shortly.' : 'No active data yet. Waiting for next scan.')
                    : 'No symbols match this filter.'}
                </td>
              </tr>
            ) : (
              filtered.map((item, i) => (
                <AlertRow key={item.symbol} item={item} index={i} />
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* ── Legend ── */}
      <div className="alerts-legend">
        <div className="alerts-legend-item">
          <span className="alert-badge alert-badge--orange alert-badge--active">⚠ Alert 1</span>
          <span>Put volume is less than <strong>1/3</strong> of Call volume (low put activity vs calls)</span>
        </div>
        <div className="alerts-legend-item">
          <span className="alert-badge alert-badge--red alert-badge--active">⚠ Alert 2</span>
          <span>Put volume is <strong>greater</strong> than Call volume (bearish pressure signal)</span>
        </div>
        <div className="alerts-legend-item" style={{ color: 'var(--text-muted)', fontSize: 11 }}>
          ℹ Only symbols with active option volume are shown. Symbols with zero volume (market closed, etc.) are automatically hidden.
        </div>
      </div>
    </div>
  );
}
