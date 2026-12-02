import { api } from "@/lib/api";

const memCache = new Map();
const pendingTimers = new Map();
const pendingValues = new Map();

const isPlainObject = (v) => Boolean(v) && typeof v === "object" && !Array.isArray(v);

export function getCachedFilterState(key, fallback = null) {
  if (!memCache.has(key)) return fallback;
  const cached = memCache.get(key);
  if (isPlainObject(fallback) && isPlainObject(cached)) {
    return { ...fallback, ...cached };
  }
  return cached ?? fallback;
}

export function hasCachedFilterState(key) {
  return memCache.has(key);
}

export async function fetchFilterState(key) {
  try {
    const r = await api.get(`/user/state/${key}`);
    const val = r?.data?.value;
    if (isPlainObject(val) && Object.keys(val).length > 0) {
      memCache.set(key, val);
      return val;
    }
    return null;
  } catch {
    return null;
  }
}

export function saveFilterState(key, value, { immediate = false, debounceMs = 150 } = {}) {
  memCache.set(key, value);
  if (pendingTimers.has(key)) {
    clearTimeout(pendingTimers.get(key));
    pendingTimers.delete(key);
  }
  if (immediate) {
    pendingValues.delete(key);
    api.put(`/user/state/${key}`, { value }).catch(() => {});
    return;
  }
  pendingValues.set(key, value);
  const t = setTimeout(() => {
    pendingTimers.delete(key);
    const val = pendingValues.get(key);
    pendingValues.delete(key);
    if (val !== undefined) {
      api.put(`/user/state/${key}`, { value: val }).catch(() => {});
    }
  }, debounceMs);
  pendingTimers.set(key, t);
}

export function flushFilterState(key) {
  if (pendingTimers.has(key)) {
    clearTimeout(pendingTimers.get(key));
    pendingTimers.delete(key);
  }
  if (pendingValues.has(key)) {
    const val = pendingValues.get(key);
    pendingValues.delete(key);
    api.put(`/user/state/${key}`, { value: val }).catch(() => {});
  }
}

export function clearFilterState(key) {
  if (pendingTimers.has(key)) {
    clearTimeout(pendingTimers.get(key));
    pendingTimers.delete(key);
  }
  pendingValues.delete(key);
  memCache.delete(key);
  api.delete(`/user/state/${key}`).catch(() => {});
}

export function resetAllFilterCache() {
  pendingTimers.forEach((t) => clearTimeout(t));
  pendingTimers.clear();
  pendingValues.clear();
  memCache.clear();
}
