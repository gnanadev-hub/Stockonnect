import { fmtPrice } from '../utils/format';

/**
 * SpotBar — shows the underlying spot price, ATM strike, expiry info.
 */
export default function SpotBar({ chainData }) {
  if (!chainData) return null;

  const { symbol, spot, expiry, atm_strike, totals } = chainData;

  const priceClass = spot > 0 ? '' : 'muted';

  return (
    <div className="spot-bar">
      <span className="spot-symbol">{symbol}</span>

      <span
        className="spot-price"
        data-tooltip="Current Spot / Index Price"
      >
        {spot ? fmtPrice(spot) : '—'}
      </span>

      {expiry && (
        <span className="spot-detail">
          Expiry: <span>{expiry}</span>
        </span>
      )}

      {atm_strike > 0 && (
        <span className="spot-detail">
          ATM Strike: <span style={{ color: 'var(--accent-gold)' }}>{atm_strike.toLocaleString('en-IN')}</span>
        </span>
      )}

      {totals && (
        <>
          <span className="spot-detail">
            PCR: <span style={{ color: totals.pcr >= 1 ? 'var(--accent-green)' : 'var(--accent-red)' }}>
              {totals.pcr}
            </span>
          </span>
          <span className="spot-detail">
            CE OI: <span>{(totals.ce_oi / 1e5).toFixed(2)}L</span>
          </span>
          <span className="spot-detail">
            PE OI: <span>{(totals.pe_oi / 1e5).toFixed(2)}L</span>
          </span>
        </>
      )}
    </div>
  );
}
