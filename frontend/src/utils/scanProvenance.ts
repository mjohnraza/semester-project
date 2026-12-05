import type { AppStoreOpportunityScan } from '../types/api';

/**
 * Say where an opportunity scan came from, so the chat and the radar page never
 * present a cached answer as a fresh App Store measurement.
 */
export function describeScanSource(
  scan: AppStoreOpportunityScan,
  elapsedMs: number,
): string {
  const cache = scan.cache;
  if (!cache) return `measured live in ${elapsedMs} ms`;
  const pairs = (count: number) => (count === 1 ? 'pair' : 'pairs');
  switch (cache.served_from) {
    case 'browser':
      return `served from the browser cache · ${cache.pairs_total} ${pairs(cache.pairs_total)} · 0 ms`;
    case 'memory':
      return `served from the server cache · ${cache.pairs_total} ${pairs(cache.pairs_total)} measured today · ${elapsedMs} ms`;
    case 'cache':
      return `served from today's measurements · ${cache.pairs_cached} of ${cache.pairs_total} ${pairs(cache.pairs_total)} cached · ${elapsedMs} ms`;
    case 'mixed':
      return `${cache.pairs_searched} ${pairs(cache.pairs_searched)} measured live, ${cache.pairs_cached} cached · ${elapsedMs} ms`;
    default:
      return `${cache.pairs_searched} ${pairs(cache.pairs_searched)} measured live · ${elapsedMs} ms`;
  }
}
