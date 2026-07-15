import { useEffect, useState } from 'react';

/**
 * LiveTimer — shows current IST time and market status.
 * Reads market_status from chainData (injected by backend broadcast loop).
 * Falls back to computed time-based logic when chainData unavailable.
 */
export default function LiveTimer({ connected, lastUpdate, marketStatus }) {
  const [now, setNow] = useState(new Date());

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);

  const timeStr = now.toLocaleTimeString('en-IN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
    timeZone: 'Asia/Kolkata',
  });

  const dateStr = now.toLocaleDateString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'Asia/Kolkata',
  });

  const lagMs = lastUpdate ? now - lastUpdate : null;
  const isStale = lagMs !== null && lagMs > 5000;

  // Determine market status badge
  let badge = null;
  let dotClass = 'disconnected';

  if (!connected) {
    badge = <span style={{ color: 'var(--accent-red)', fontSize: '10px', fontFamily: 'var(--font-main)' }}>DISCONNECTED</span>;
  } else if (marketStatus) {
    if (marketStatus.is_open) {
      dotClass = '';  // green pulsing
      badge = <span style={{ color: 'var(--accent-green)', fontSize: '10px', fontFamily: 'var(--font-main)', fontWeight: 600 }}>● LIVE</span>;
    } else if (marketStatus.is_holiday) {
      dotClass = 'disconnected';
      badge = (
        <span style={{ color: 'var(--accent-gold)', fontSize: '10px', fontFamily: 'var(--font-main)' }}
          title={marketStatus.holiday_name || 'Holiday'}>
          🎉 HOLIDAY
        </span>
      );
    } else if (marketStatus.is_weekend) {
      dotClass = 'disconnected';
      badge = <span style={{ color: 'var(--text-muted)', fontSize: '10px', fontFamily: 'var(--font-main)' }}>WEEKEND</span>;
    } else {
      // Trading day but outside hours
      dotClass = 'disconnected';
      const t = marketStatus.current_time_ist || '';
      const beforeOpen = t < '09:15:00';
      badge = (
        <span style={{ color: '#94a3b8', fontSize: '10px', fontFamily: 'var(--font-main)' }}>
          {beforeOpen ? 'PRE-MARKET' : 'CLOSED'}
        </span>
      );
    }
  } else {
    // No market status yet — show basic live/stale
    dotClass = isStale ? 'disconnected' : '';
    badge = isStale
      ? <span style={{ color: 'var(--accent-gold)', fontSize: '10px', fontFamily: 'var(--font-main)' }}>STALE</span>
      : lastUpdate
        ? <span style={{ color: 'var(--accent-green)', fontSize: '10px', fontFamily: 'var(--font-main)' }}>LIVE</span>
        : null;
  }

  return (
    <div
      className="live-timer"
      title={
        marketStatus?.holiday_name
          ? `Today is a holiday: ${marketStatus.holiday_name}`
          : lastUpdate
            ? `Last data: ${lastUpdate.toLocaleTimeString()}`
            : 'Waiting for data…'
      }
    >
      <div className={`live-dot ${dotClass}`} />
      <span>{timeStr}</span>
      <span style={{ color: 'var(--text-muted)', fontSize: '10px' }}>{dateStr}</span>
      {badge}
      {marketStatus && !marketStatus.is_open && marketStatus.next_trading_day && (
        <span style={{ color: 'var(--text-muted)', fontSize: '10px', fontFamily: 'var(--font-main)' }}>
          Next: {marketStatus.next_trading_day}
        </span>
      )}
    </div>
  );
}
