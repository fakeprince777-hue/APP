import axios from "axios";

export const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
export const API = `${BACKEND_URL}/api`;

export const api = axios.create({ baseURL: API, timeout: 15000 });

export async function fetchAssets() {
  const { data } = await api.get("/assets");
  return data.assets;
}

export async function fetchCandles(asset, limit = 200) {
  const { data } = await api.get(`/candles/${encodeURIComponent(asset)}`, { params: { limit } });
  return data;
}

export async function fetchSignals(asset, limit = 25) {
  const { data } = await api.get(`/signals`, { params: { asset, limit } });
  return data.signals;
}

export async function fetchState() {
  const { data } = await api.get(`/state`);
  return data;
}

export async function startSimulator() {
  const { data } = await api.post(`/simulator/start?count=8`);
  return data;
}

export async function stopSimulator() {
  const { data } = await api.post(`/simulator/stop`);
  return data;
}

export function csvUrl(asset) {
  return `${API}/export/csv/${encodeURIComponent(asset)}`;
}

export function userscriptUrl() {
  return `${API}/bridge/userscript.user.js?request_backend=${encodeURIComponent(BACKEND_URL)}`;
}

export function openDashboardWs(onMessage, onOpen, onClose) {
  const wsUrl = BACKEND_URL.replace(/^http/, "ws") + "/api/ws";
  const ws = new WebSocket(wsUrl);
  ws.onmessage = (ev) => {
    try { onMessage(JSON.parse(ev.data)); } catch (_) {}
  };
  ws.onopen = () => onOpen && onOpen();
  ws.onclose = () => onClose && onClose();
  return ws;
}
