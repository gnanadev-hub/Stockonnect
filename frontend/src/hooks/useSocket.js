import { io } from 'socket.io-client';
import { useState, useEffect, useRef, useCallback } from 'react';

const SOCKET_URL = 'http://localhost:5000';

export function useSocket() {
  const [connected, setConnected] = useState(false);
  const [chainData, setChainData] = useState(null);
  const [error, setError] = useState(null);
  const [lastUpdate, setLastUpdate] = useState(null);

  const socketRef = useRef(null);
  const subRef = useRef({ symbol: 'NIFTY', expiry: null });

  useEffect(() => {
    const socket = io(SOCKET_URL, {
      transports: ['websocket', 'polling'],
      reconnection: true,
      reconnectionDelay: 1000,
      reconnectionAttempts: Infinity,
    });

    socketRef.current = socket;

    socket.on('connect', () => {
      setConnected(true);
      setError(null);
      // Re-subscribe on reconnect
      const { symbol, expiry } = subRef.current;
      socket.emit('subscribe', { symbol, expiry });
    });

    socket.on('disconnect', () => {
      setConnected(false);
    });

    socket.on('chain_data', (data) => {
      setChainData(data);
      setLastUpdate(new Date());
      setError(null);
    });

    socket.on('error', (err) => {
      setError(err.message || 'Unknown error');
    });

    return () => {
      socket.disconnect();
    };
  }, []);

  const subscribe = useCallback((symbol, expiry = null) => {
    subRef.current = { symbol, expiry };
    if (socketRef.current?.connected) {
      socketRef.current.emit('subscribe', { symbol, expiry });
    }
  }, []);

  return { connected, chainData, error, lastUpdate, subscribe };
}
