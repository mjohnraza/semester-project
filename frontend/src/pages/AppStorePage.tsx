import React, { useCallback, useEffect, useState } from 'react';
import { ExternalLink, Plus, RefreshCw, Store } from 'lucide-react';
import { ApiError } from '../api/client';
import {
  addAppStoreApp,
  addAppStoreTerm,
  fetchAppStoreApps,
  fetchAppStoreBoard,
  fetchAppStoreMarkets,
  fetchAppStoreTerm,
  runAppStoreCheck,
} from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type {
  AppStoreApp,
  AppStoreBoard,
  AppStoreCell,
  AppStoreCheckResult,
  AppStoreMarket,
  AppStoreTermDetail,
} from '../types/api';

const DEFAULT_MARKETS = ['us', 'de', 'jp'];

const VERDICT_LABEL: Record<string, string> = {
  unchecked: 'not checked',
  unknown: 'measurement failed',
  dead: 'no demand',
  swap: 'no demand — swap out',
  own: 'you own this',
  push: 'close — push',
  maybe: 'some demand',
  target: 'target',
  hard: 'strong competition',
};

const VERDICT_CLASS: Record<string, string> = {
  own: 'tag tag-success',
  target: 'tag tag-success',
  push: 'tag tag-gold',
  maybe: 'tag tag-gold',
  hard: 'tag',
  dead: 'tag',
  swap: 'tag',
  unknown: 'tag',
  unchecked: 'tag',
};

function rankLabel(cell: AppStoreCell | undefined): string {
  if (!cell || !cell.checked) return 'not checked';
  return cell.rank == null ? 'not in top 200' : `#${cell.rank}`;
}

export const AppStorePage: React.FC = () => {
  const [markets, setMarkets] = useState<AppStoreMarket[]>([]);
  const [apps, setApps] = useState<AppStoreApp[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [board, setBoard] = useState<AppStoreBoard | null>(null);
  const [detail, setDetail] = useState<AppStoreTermDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [appInput, setAppInput] = useState('');
  const [chosenMarkets, setChosenMarkets] = useState<string[]>(DEFAULT_MARKETS);
  const [termMarket, setTermMarket] = useState('us');
  const [termText, setTermText] = useState('');
  const [checking, setChecking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<AppStoreCheckResult | null>(null);

  const loadApps = useCallback(async (selectId?: string) => {
    const next = await fetchAppStoreApps();
    setApps(next);
    setSelectedId((current) => selectId || current || next[0]?.app_id || null);
  }, []);

  useEffect(() => {
    fetchAppStoreMarkets()
      .then(setMarkets)
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Could not load markets'));
    loadApps().catch(() => {});
  }, [loadApps]);

  useEffect(() => {
    if (!selectedId) {
      setBoard(null);
      return;
    }
    fetchAppStoreBoard(selectedId)
      .then((next) => {
        setBoard(next);
        if (next.markets.length && !next.markets.some((m) => m.code === termMarket)) {
          setTermMarket(next.markets[0].code);
        }
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Could not load board'));
  }, [selectedId, termMarket]);

  const handleAddApp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!appInput.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const app = await addAppStoreApp(appInput.trim(), chosenMarkets, 'competitor');
      setAppInput('');
      await loadApps(app.app_id);
      setSelectedId(app.app_id);
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Could not add app');
    } finally {
      setBusy(false);
    }
  };

  const handleAddTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !termText.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await addAppStoreTerm(selectedId, termMarket, termText.trim());
      setTermText('');
      setBoard(await fetchAppStoreBoard(selectedId));
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Could not add phrase');
    } finally {
      setBusy(false);
    }
  };

  const handleCheck = async (force: boolean) => {
    if (!selectedId) return;
    setChecking(true);
    setError(null);
    setSummary(null);
    try {
      const result = await runAppStoreCheck(selectedId, force, 10);
      setSummary(result);
      setBoard(await fetchAppStoreBoard(selectedId));
      if (result.stopped) setError(result.stopped);
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Check failed');
    } finally {
      setChecking(false);
    }
  };

  const openDetail = async (cell: AppStoreCell, storefront: string) => {
    if (!selectedId || !cell.text) return;
    setDetailLoading(true);
    setDetail(null);
    try {
      setDetail(await fetchAppStoreTerm(selectedId, cell.text, storefront));
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Could not load phrase');
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>App Store Market Intelligence</h1>
        <DiamondRule />
        <p className="intro">
          Real App Store search ranks per phrase and market, with estimated demand and difficulty.
          Every number comes from one App Store search per phrase per day; a missing measurement is
          shown as “not checked”, never as zero.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      <section className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Track an app</div>
            <h2 style={{ marginBottom: 0 }}>Paste an App Store id or URL</h2>
          </div>
          <Store size={20} color="var(--gold)" />
        </div>
        <form onSubmit={handleAddApp} className="stack-md">
          <div className="grid-2">
            <div>
              <label className="field-label" htmlFor="asoAppInput">
                App id or apps.apple.com URL
              </label>
              <input
                id="asoAppInput"
                className="input mono"
                value={appInput}
                onChange={(e) => setAppInput(e.target.value)}
                placeholder="https://apps.apple.com/us/app/id123456789"
              />
            </div>
            <div>
              <span className="field-label">Markets</span>
              <div className="row-wrap" style={{ gap: 8, maxHeight: 120, overflowY: 'auto' }}>
                {markets.slice(0, 12).map((market) => (
                  <label key={market.code} className="small" style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                    <input
                      type="checkbox"
                      checked={chosenMarkets.includes(market.code)}
                      onChange={(e) =>
                        setChosenMarkets((current) =>
                          e.target.checked
                            ? [...current, market.code]
                            : current.filter((code) => code !== market.code),
                        )
                      }
                    />
                    <span className="mono">{market.code}</span> {market.flag} {market.name}
                  </label>
                ))}
              </div>
            </div>
          </div>
          <button type="submit" className="btn-primary" disabled={busy || !appInput.trim()}>
            <Plus size={14} /> {busy ? 'Looking up…' : 'Track app'}
          </button>
        </form>
      </section>

      {apps.length === 0 ? (
        <section className="tool-panel">
          <p className="small" style={{ margin: 0 }}>
            No apps tracked yet. Add one above, then add phrases per market and run a check. The first
            check measures each phrase with a live App Store search and stores the result for today.
          </p>
        </section>
      ) : (
        <section className="stack-md">
          <div className="row-wrap">
            {apps.map((app) => (
              <button
                key={app.app_id}
                type="button"
                className={selectedId === app.app_id ? 'btn-primary btn-sm' : 'btn btn-sm'}
                onClick={() => setSelectedId(app.app_id)}
              >
                {app.name}
                <span className="mono small" style={{ marginLeft: 6 }}>
                  {app.app_id}
                </span>
              </button>
            ))}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void handleCheck(false)}
              disabled={checking || !selectedId}
            >
              <RefreshCw size={13} /> {checking ? 'Measuring…' : 'Check now'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void handleCheck(true)}
              disabled={checking || !selectedId}
              title="Re-measure pairs that were already checked today"
            >
              Force re-measure
            </button>
          </div>

          {summary && (
            <div className="status-callout success small">
              {summary.pairs_checked} measured · {summary.pairs_skipped_today} already measured today ·
              {' '}{summary.pairs_failed.length} failed
            </div>
          )}

          {board && (
            <div className="tool-panel" style={{ overflowX: 'auto' }}>
              <div className="row-between" style={{ marginBottom: 10 }}>
                <div>
                  <div className="italic-label">Board</div>
                  <h2 style={{ marginBottom: 0 }}>{board.app.name}</h2>
                </div>
                <span className="small">{board.tracked_pairs} tracked phrases</span>
              </div>

              <table className="aso-board">
                <thead>
                  <tr>
                    <th>Concept</th>
                    {board.markets.map((market) => (
                      <th key={market.code}>
                        {market.flag} {market.code.toUpperCase()}
                        <div className="small mono" style={{ fontWeight: 400 }}>
                          {market.language}
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {board.rows.map((row) => (
                    <tr key={row.concept_id || row.label}>
                      <td>
                        <strong>{row.label}</strong>
                        <div className="small mono">{row.tier}</div>
                      </td>
                      {board.markets.map((market) => {
                        const cell = row.cells[market.code];
                        return (
                          <td
                            key={market.code}
                            onClick={() => cell && void openDetail(cell, market.code)}
                            style={{ cursor: cell?.text ? 'pointer' : 'default' }}
                          >
                            {cell?.text ? (
                              <>
                                <div className="mono small">{cell.text}</div>
                                <div className="small">
                                  {rankLabel(cell)} ·{' '}
                                  {cell.volume == null ? 'demand —' : `${cell.volume} est.`} ·{' '}
                                  {cell.difficulty == null ? 'difficulty —' : `${cell.difficulty}`}
                                </div>
                                <span className={VERDICT_CLASS[cell.verdict] || 'tag'}>
                                  {VERDICT_LABEL[cell.verdict] || cell.verdict}
                                </span>
                              </>
                            ) : (
                              <span className="small" style={{ color: 'var(--ink-soft)' }}>
                                not tracked
                              </span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <form onSubmit={handleAddTerm} className="tool-panel stack-md">
            <div className="italic-label">Add phrase</div>
            <div className="row-wrap" style={{ gap: 10 }}>
              <select
                className="select"
                value={termMarket}
                onChange={(e) => setTermMarket(e.target.value)}
                aria-label="Phrase market"
              >
                {(board?.markets || []).map((market) => (
                  <option key={market.code} value={market.code}>
                    {market.flag} {market.name} ({market.language})
                  </option>
                ))}
              </select>
              <input
                className="input mono"
                value={termText}
                onChange={(e) => setTermText(e.target.value)}
                placeholder="phrase in that market's language"
                style={{ flex: 1, minWidth: 220 }}
              />
              <button type="submit" className="btn-primary" disabled={busy || !termText.trim()}>
                Add
              </button>
            </div>
          </form>

          <div className="tool-panel stack-sm">
            <div className="row-between">
              <span className="italic-label">Phrase detail</span>
              {detailLoading && <span className="small">loading…</span>}
            </div>
            {!detail && !detailLoading && (
              <p className="small" style={{ margin: 0 }}>
                Select a measured cell to see the top apps Apple returns, the rank history and the
                hint depth used for the demand estimate.
              </p>
            )}
            {detail && (
              <>
                <div className="row-wrap" style={{ gap: 10 }}>
                  <strong className="mono">{detail.text}</strong>
                  <span className="tag">{detail.storefront.name}</span>
                  <span className={VERDICT_CLASS[detail.verdict] || 'tag'}>
                    {VERDICT_LABEL[detail.verdict] || detail.verdict}
                  </span>
                  <span className="small">{rankLabel(detail as unknown as AppStoreCell)}</span>
                </div>
                <p className="small" style={{ margin: 0 }}>
                  {detail.volume_parts?.basis ||
                    'Demand is estimated from App Store result relevance; Apple does not publish search volume.'}
                  {detail.hint_depth != null &&
                    ` Apple suggests this phrase after ${detail.hint_depth} characters.`}
                  {' '}Density used: {detail.density ?? 'not applied'}.
                </p>
                <div className="stack-sm">
                  {detail.top.map((app, index) => (
                    <div key={app.id} className="row-wrap" style={{ gap: 8 }}>
                      <span className="mono small" style={{ width: 22 }}>
                        {index + 1}.
                      </span>
                      {app.icon_url && (
                        <img src={app.icon_url} alt="" width={28} height={28} style={{ borderRadius: 6 }} />
                      )}
                      <span className="small">
                        <strong>{app.name}</strong>
                        {app.subtitle ? ` — ${app.subtitle}` : ''}
                        {' · '}
                        {app.rating_count == null ? 'ratings —' : `${app.rating_count} ratings`}
                      </span>
                      {app.store_url && (
                        <a href={app.store_url} target="_blank" rel="noreferrer" className="small">
                          <ExternalLink size={12} />
                        </a>
                      )}
                    </div>
                  ))}
                </div>
                {detail.history.length > 0 && (
                  <div className="small mono">
                    history: {detail.history.map((point) => `${point.day} ${point.rank == null ? '200+' : `#${point.rank}`}`).join(' · ')}
                  </div>
                )}
              </>
            )}
          </div>
        </section>
      )}
    </div>
  );
};
