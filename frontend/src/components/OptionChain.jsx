import { useMemo } from 'react';
import { fmtIndian, fmtChg, fmtPrice, oiChgClass, oiBarWidth } from '../utils/format';

/** Single data row in the option chain */
function ChainRow({ row, maxCeOi, maxPeOi }) {
  const { strike, is_atm, ce, pe } = row;

  const ceBw = oiBarWidth(ce.oi, maxCeOi);
  const peBw = oiBarWidth(pe.oi, maxPeOi);

  return (
    <tr className={`chain-row${is_atm ? ' atm-row' : ''}`}>
      {/* CE OI Change */}
      <td className="ce-cell">
        <span className={`oi-chg ${oiChgClass(ce.oi_chg)}`}>
          {fmtChg(ce.oi_chg)}
        </span>
      </td>

      {/* CE OI */}
      <td className="ce-cell oi-bar-cell" style={{ position: 'relative' }}>
        <div
          className="oi-bar ce-bar"
          style={{ width: `${ceBw}%`, right: 0, left: 'auto' }}
        />
        <span className="oi-value" style={{ position: 'relative', zIndex: 1 }}>
          {fmtIndian(ce.oi)}
        </span>
      </td>

      {/* CE Volume */}
      <td className="ce-cell">
        <span className="oi-value" style={{ color: 'var(--text-secondary)' }}>
          {fmtIndian(ce.volume)}
        </span>
      </td>

      {/* Strike Price */}
      <td className="strike-cell">
        {strike.toLocaleString('en-IN')}
      </td>

      {/* PE Volume */}
      <td className="pe-cell">
        <span className="oi-value" style={{ color: 'var(--text-secondary)' }}>
          {fmtIndian(pe.volume)}
        </span>
      </td>

      {/* PE OI */}
      <td className="pe-cell oi-bar-cell" style={{ position: 'relative' }}>
        <div
          className="oi-bar pe-bar"
          style={{ width: `${peBw}%`, left: 0, right: 'auto' }}
        />
        <span className="oi-value" style={{ position: 'relative', zIndex: 1 }}>
          {fmtIndian(pe.oi)}
        </span>
      </td>

      {/* PE OI Change */}
      <td className="pe-cell">
        <span className={`oi-chg ${oiChgClass(pe.oi_chg)}`}>
          {fmtChg(pe.oi_chg)}
        </span>
      </td>
    </tr>
  );
}

/** Shimmer loading rows */
function ShimmerRows({ count = 21 }) {
  return Array.from({ length: count }).map((_, i) => (
    <tr key={i} className="shimmer-row">
      {Array.from({ length: 7 }).map((_, j) => (
        <td key={j} className={j < 3 ? 'ce-cell' : j > 3 ? 'pe-cell' : 'strike-cell'}>
          <div className="shimmer" style={{ height: 14, borderRadius: 3, width: j === 3 ? 60 : '80%', margin: '0 auto' }} />
        </td>
      ))}
    </tr>
  ));
}

/** Total / summary row at the bottom */
function TotalRow({ totals }) {
  if (!totals) return null;
  const { ce_oi, pe_oi, ce_vol, pe_vol, ce_oi_chg, pe_oi_chg, pcr } = totals;

  return (
    <tr className="total-row">
      <td className="ce-cell">
        <span className="total-label">Total CE OI Chg</span>
        <span className={`total-value oi-chg ${oiChgClass(ce_oi_chg)}`}>{fmtChg(ce_oi_chg)}</span>
      </td>
      <td className="ce-cell">
        <span className="total-label">Total CE OI</span>
        <span className="total-value">{fmtIndian(ce_oi)}</span>
      </td>
      <td className="ce-cell">
        <span className="total-label">Total CE Vol</span>
        <span className="total-value" style={{ color: 'var(--text-secondary)' }}>{fmtIndian(ce_vol)}</span>
      </td>
      <td className="strike-cell">
        <div className="pcr-badge" data-tooltip="Put-Call Ratio">PCR {pcr}</div>
      </td>
      <td className="pe-cell">
        <span className="total-label">Total PE Vol</span>
        <span className="total-value" style={{ color: 'var(--text-secondary)' }}>{fmtIndian(pe_vol)}</span>
      </td>
      <td className="pe-cell">
        <span className="total-label">Total PE OI</span>
        <span className="total-value">{fmtIndian(pe_oi)}</span>
      </td>
      <td className="pe-cell">
        <span className="total-label">Total PE OI Chg</span>
        <span className={`total-value oi-chg ${oiChgClass(pe_oi_chg)}`}>{fmtChg(pe_oi_chg)}</span>
      </td>
    </tr>
  );
}

/** Main Option Chain Table */
export default function OptionChain({ chainData, loading }) {
  // Max OI for bar width scaling
  const { maxCeOi, maxPeOi } = useMemo(() => {
    if (!chainData?.rows) return { maxCeOi: 1, maxPeOi: 1 };
    const maxCe = Math.max(...chainData.rows.map(r => r.ce.oi || 0), 1);
    const maxPe = Math.max(...chainData.rows.map(r => r.pe.oi || 0), 1);
    return { maxCeOi: maxCe, maxPeOi: maxPe };
  }, [chainData]);

  return (
    <div className="chain-container">
      <table className="chain-table">
        <colgroup>
          <col /><col /><col />
          <col />
          <col /><col /><col />
        </colgroup>

        <thead>
          {/* Section Headers */}
          <tr className="section-header-row">
            <th className="th-calls" colSpan={3}>📉 CALLS</th>
            <th className="th-strike-header">STRIKE</th>
            <th className="th-puts" colSpan={3}>📈 PUTS</th>
          </tr>
          {/* Column Headers */}
          <tr className="col-header-row">
            <th className="ce-col">OI Chg</th>
            <th className="ce-col">OI</th>
            <th className="ce-col">Volume</th>
            <th className="strike-col">Price</th>
            <th className="pe-col">Volume</th>
            <th className="pe-col">OI</th>
            <th className="pe-col">OI Chg</th>
          </tr>
        </thead>

        <tbody>
          {loading || !chainData ? (
            <ShimmerRows />
          ) : chainData.rows?.length === 0 ? (
            <tr>
              <td colSpan={7} style={{ textAlign: 'center', padding: '40px', color: 'var(--text-muted)' }}>
                No data available. Market may be closed or no instruments found.
              </td>
            </tr>
          ) : (
            chainData.rows.map(row => (
              <ChainRow
                key={row.strike}
                row={row}
                maxCeOi={maxCeOi}
                maxPeOi={maxPeOi}
              />
            ))
          )}
        </tbody>

        {chainData?.totals && (
          <tfoot>
            <TotalRow totals={chainData.totals} />
          </tfoot>
        )}
      </table>
    </div>
  );
}
