import { useState } from 'react';
import axios from 'axios';

/**
 * AuthModal — handles three login paths:
 *   1. Full OAuth: button opens Kite login URL
 *   2. Request Token: user pastes request_token manually
 *   3. Access Token: user pastes access_token directly (e.g. from developer app)
 */
export default function AuthModal({ onAuthenticated }) {
  const [accessToken, setAccessToken] = useState('');
  const [requestToken, setRequestToken] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('oauth'); // 'oauth' | 'request' | 'manual'

  async function handleKiteLogin() {
    setLoading(true);
    setError('');
    try {
      const res = await axios.get('/api/auth/login');
      // Redirect to Kite login
      window.location.href = res.data.login_url;
    } catch (e) {
      setError('Failed to get login URL. Is the backend running?');
      setLoading(false);
    }
  }

  async function handleManualToken() {
    if (!accessToken.trim()) {
      setError('Please enter an access token.');
      return;
    }
    setLoading(true);
    setError('');
    try {
      await axios.post('/api/auth/set-token', { access_token: accessToken.trim() });
      onAuthenticated();
    } catch (e) {
      setError(e.response?.data?.error || 'Failed to set token.');
      setLoading(false);
    }
  }

  async function handleRequestTokenExchange() {
    if (!requestToken.trim()) {
      setError('Please enter a request token.');
      return;
    }
    setLoading(true);
    setError('');
    try {
      await axios.post('/api/auth/set-request-token', { request_token: requestToken.trim() });
      onAuthenticated();
    } catch (e) {
      setError(e.response?.data?.error || 'Failed to exchange request token.');
      setLoading(false);
    }
  }

  return (
    <div className="modal-overlay">
      <div className="modal" style={{ width: 440 }}>
        {/* Logo */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 18 }}>
          <div className="logo-icon" style={{ width: 36, height: 36, fontSize: 18 }}>⚡</div>
          <div>
            <div className="logo-text" style={{ fontSize: 20 }}>OptionKings</div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>Live F&amp;O Option Chain Dashboard</div>
          </div>
        </div>

        {/* Tabs */}
        <div style={{ display: 'flex', gap: 4, marginBottom: 18 }}>
          {[
            ['oauth', '🔐 Direct OAuth'],
            ['request', '🎟️ Request Token'],
            ['manual', '🔑 Access Token']
          ].map(([key, label]) => (
            <button
              key={key}
              className={`btn ${tab === key ? 'btn-primary' : 'btn-ghost'}`}
              style={{ flex: 1, justifyContent: 'center', fontSize: 11, padding: '6px 4px' }}
              onClick={() => { setTab(key); setError(''); }}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === 'oauth' && (
          <>
            <p>
              Click below to login via Zerodha Kite. You'll be redirected to Kite's login page.
              After logging in, you'll be automatically redirected back.
            </p>
            <div style={{ background: 'rgba(59,130,246,0.08)', border: '1px solid rgba(59,130,246,0.2)', borderRadius: 6, padding: '10px 12px', marginBottom: 16, fontSize: 12, color: 'var(--text-secondary)' }}>
              <strong style={{ color: 'var(--accent-blue)' }}>Redirect URI</strong> must be set to{' '}
              <code style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>
                http://127.0.0.1:5000/api/auth/callback
              </code>{' '}
              in your Kite developer app settings.
            </div>
            <button
              className="btn btn-primary"
              style={{ width: '100%', justifyContent: 'center', padding: '10px', fontSize: 14 }}
              onClick={handleKiteLogin}
              disabled={loading}
            >
              {loading ? 'Redirecting…' : '🚀 Login with Zerodha Kite'}
            </button>
          </>
        )}

        {tab === 'request' && (
          <>
            <p>
              If the redirect fails or you prefer to exchange manually: paste the <code>request_token</code> (the query parameter from the browser URL after logging in on Kite).
            </p>
            <div className="input-group">
              <label>Request Token</label>
              <input
                type="text"
                placeholder="Paste request_token here (e.g. 32-char string)…"
                value={requestToken}
                onChange={e => setRequestToken(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleRequestTokenExchange()}
                autoFocus
              />
            </div>
            <button
              className="btn btn-primary"
              style={{ width: '100%', justifyContent: 'center', padding: '10px', fontSize: 14 }}
              onClick={handleRequestTokenExchange}
              disabled={loading}
            >
              {loading ? 'Exchanging…' : '🎟️ Exchange Request Token'}
            </button>
          </>
        )}

        {tab === 'manual' && (
          <>
            <p>
              Paste your access token from the{' '}
              <a href="https://kite.trade/connect/login?api_key=tmp23p1tsmywqb5s" target="_blank" rel="noreferrer" style={{ color: 'var(--accent-blue)' }}>
                Kite developer console
              </a>{' '}
              if you generate it manually.
            </p>
            <div className="input-group">
              <label>Access Token</label>
              <input
                type="text"
                placeholder="Paste your access_token here…"
                value={accessToken}
                onChange={e => setAccessToken(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleManualToken()}
                autoFocus
              />
            </div>
            <button
              className="btn btn-primary"
              style={{ width: '100%', justifyContent: 'center', padding: '10px', fontSize: 14 }}
              onClick={handleManualToken}
              disabled={loading}
            >
              {loading ? 'Verifying…' : '✅ Set Token & Continue'}
            </button>
          </>
        )}

        {error && (
          <div style={{ marginTop: 12, padding: '8px 12px', background: 'rgba(239,68,68,0.12)', border: '1px solid rgba(239,68,68,0.3)', borderRadius: 6, color: '#fca5a5', fontSize: 12 }}>
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
