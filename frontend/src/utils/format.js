/** Format large numbers with Indian comma system: 1,00,000 */
export function fmtIndian(num) {
  if (num === null || num === undefined || num === 0) return '—';
  const n = Math.abs(Math.round(num));
  const sign = num < 0 ? '-' : '';
  const s = n.toString();
  if (s.length <= 3) return sign + s;
  // Indian numbering: last 3 digits, then groups of 2
  const last3 = s.slice(-3);
  const rest = s.slice(0, -3);
  const restFormatted = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  return sign + restFormatted + ',' + last3;
}

/** Format OI Change with + sign */
export function fmtChg(num) {
  if (num === null || num === undefined || num === 0) return '—';
  const prefix = num > 0 ? '+' : '';
  return prefix + fmtIndian(num);
}

/** Format price */
export function fmtPrice(num) {
  if (!num) return '—';
  return num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Get CSS class for OI change */
export function oiChgClass(val) {
  if (!val || val === 0) return 'neutral';
  return val > 0 ? 'positive' : 'negative';
}

/**
 * Calculate OI bar width (%) relative to the max OI in the chain.
 * Returns a value 0–100.
 */
export function oiBarWidth(oi, maxOi) {
  if (!maxOi || !oi) return 0;
  return Math.min(100, (oi / maxOi) * 100);
}
