import { useState } from "react";

/**
 * Tab state mirrored in the URL hash (e.g. #gameplay or #world-levels), so a tab
 * can be linked to directly. `prefix` keeps different viewers' tabs apart.
 */
export function useHashTab<T extends string>(keys: readonly T[], fallback: T, prefix = ""): [T, (tab: T) => void] {
  const [tab, setTab] = useState<T>(() => {
    const hash = window.location.hash.slice(1);
    if (!hash.startsWith(prefix)) return fallback;
    const key = hash.slice(prefix.length);
    return (keys as readonly string[]).includes(key) ? (key as T) : fallback;
  });

  function select(next: T) {
    setTab(next);
    // Keep the router's history state; only the hash changes.
    history.replaceState(history.state, "", next === fallback ? window.location.pathname : `#${prefix}${next}`);
  }

  return [tab, select];
}
