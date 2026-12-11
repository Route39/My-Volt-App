// Page filter persistence is intentionally disabled so every page opens with
// clean default filters when navigating back (explicit URL params still apply).

export function getCachedFilterState(_key, fallback = null) {
  return fallback;
}

export function hasCachedFilterState(_key) {
  return true;
}

export async function fetchFilterState(_key) {
  return null;
}

export function saveFilterState(_key, _value) {}

export function flushFilterState(_key) {}

export function clearFilterState(_key) {}

export function resetAllFilterCache() {}
