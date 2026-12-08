const KEY = 'tp_key';

export const getKey = () => localStorage.getItem(KEY) || '';
export const setKey = (k) => localStorage.setItem(KEY, k.trim());

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function errorMessage(data, fallback) {
  const d = data && data.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map((x) => `${(x.loc || []).slice(1).join('.')}: ${x.msg}`).join(' · ');
  return fallback;
}

export async function api(path, { method = 'GET', body, blob = false } = {}) {
  const headers = { 'X-API-Key': getKey() };
  if (body instanceof FormData) {
    // el navegador posa el Content-Type amb el boundary
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, { method, headers, body });
  } catch {
    throw new ApiError(0, 'No es pot connectar amb el servidor');
  }
  if (res.status === 401) window.dispatchEvent(new Event('need-key'));
  if (blob) {
    if (!res.ok) {
      let msg = 'Sense vista prèvia';
      try { msg = errorMessage(await res.json(), msg); } catch { /* sense cos */ }
      throw new ApiError(res.status, msg);
    }
    return res.blob();
  }
  let data = null;
  try { data = await res.json(); } catch { /* sense cos */ }
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, res.statusText));
  return data;
}
