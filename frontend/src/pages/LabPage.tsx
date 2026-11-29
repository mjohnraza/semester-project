import React, { useEffect, useState } from 'react';
import { Cpu, Globe } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { DigitalProduct, LoRAStatusResponse } from '../types/api';

export const LabPage: React.FC = () => {
  const [crawlUrl, setCrawlUrl] = useState('https://qdrant.tech');
  const [crawling, setCrawling] = useState(false);
  const [crawlResult, setCrawlResult] = useState<{ message: string; product: DigitalProduct } | null>(null);

  const [loraStatus, setLoraStatus] = useState<LoRAStatusResponse | null>(null);
  const [training, setTraining] = useState(false);
  const [trainResult, setTrainResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<LoRAStatusResponse>('/api/lora/status')
      .then(setLoraStatus)
      .catch(() => {});
  }, []);

  const handleCrawl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!crawlUrl.trim()) return;
    setCrawling(true);
    setError(null);
    setCrawlResult(null);
    try {
      const data = await apiFetch<{ status: string; message: string; product: DigitalProduct }>(
        `/api/crawl?url=${encodeURIComponent(crawlUrl.trim())}`,
        { method: 'POST' },
      );
      setCrawlResult({ message: data.message, product: data.product });
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'Web crawl failed');
    } finally {
      setCrawling(false);
    }
  };

  const handleTrainLora = async () => {
    setTraining(true);
    setError(null);
    setTrainResult(null);
    try {
      const data = await apiFetch<{ status: string; training_results: Record<string, unknown> }>(
        '/api/lora/train',
        { method: 'POST' },
      );
      setTrainResult(data.training_results);
    } catch (err) {
      setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'LoRA training failed');
    } finally {
      setTraining(false);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>LoRA Adapter Lab &amp; Live Web Ingestion</h1>
        <DiamondRule />
        <p className="intro">
          Privileged administrative console protected by <span className="mono">write:crawl</span> and{' '}
          <span className="mono">admin:lora</span> OAuth 2.0 scopes.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      <div className="grid-2">
        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">Firecrawl &amp; Playwright MCP</div>
              <h2 style={{ marginBottom: 0 }}>Live Web Product Ingestion</h2>
            </div>
            <Globe size={20} color="var(--gold)" />
          </div>

          <form onSubmit={handleCrawl} className="stack-md">
            <div>
              <label className="field-label" htmlFor="crawlUrlInput">
                Target Product URL
              </label>
              <input
                id="crawlUrlInput"
                className="input mono"
                type="url"
                required
                value={crawlUrl}
                onChange={(e) => setCrawlUrl(e.target.value)}
              />
            </div>
            <button type="submit" className="btn-primary" disabled={crawling}>
              {crawling ? 'Scraping & Normalizing...' : 'Crawl & Index Product'}
            </button>
          </form>

          {crawlResult && (
            <div className="gold-callout stack-sm">
              <div className="italic-label">Indexed Record</div>
              <p className="small" style={{ margin: 0 }}>
                <strong>{crawlResult.message}</strong>
              </p>
              <div className="mono small" style={{ fontSize: '0.76rem' }}>
                ID: {crawlResult.product.id} · Source: {crawlResult.product.provenance_source}
              </div>
            </div>
          )}
        </section>

        <section className="tool-panel stack-md">
          <div className="row-between">
            <div>
              <div className="italic-label">PEFT / QLoRA Pipeline</div>
              <h2 style={{ marginBottom: 0 }}>LoRA Adapter Fine-Tuning</h2>
            </div>
            <Cpu size={20} color="var(--gold)" />
          </div>

          {loraStatus && (
            <div className="gold-callout stack-sm">
              <div className="row-between">
                <span className="italic-label">Base Model &amp; Config</span>
                <span className={`tag ${loraStatus.adapter_loaded ? 'tag-success' : 'tag-gold'}`}>
                  {loraStatus.adapter_loaded ? 'Adapter Loaded' : 'No Trained Adapter'}
                </span>
              </div>
              <div className="mono small" style={{ fontSize: '0.78rem' }}>
                {loraStatus.base_model}
              </div>
              <div className="mono small" style={{ fontSize: '0.76rem' }}>
                r={String(loraStatus.hyperparameters.r)} · alpha=
                {String(loraStatus.hyperparameters.lora_alpha)} · dropout=
                {String(loraStatus.hyperparameters.lora_dropout)} · 4-bit=
                {String(loraStatus.hyperparameters.use_qlora_4bit)}
              </div>
              {loraStatus.adapter_files && loraStatus.adapter_files.length > 0 && (
                <div className="mono small" style={{ fontSize: '0.72rem' }}>
                  Files: {loraStatus.adapter_files.join(', ')}
                </div>
              )}
              {!loraStatus.training_ready && (
                <div className="small" style={{ color: 'var(--status-warning)' }}>
                  Training unavailable:
                  <ul className="editorial-list" style={{ margin: '4px 0 0' }}>
                    {(loraStatus.training_blockers || ['Configuration incomplete']).map((blocker) => (
                      <li key={blocker}>{blocker}</li>
                    ))}
                  </ul>
                </div>
              )}
              {(loraStatus.training_notes || []).map((note) => (
                <div key={note} className="small" style={{ color: 'var(--ink-soft)' }}>
                  {note}
                </div>
              ))}
            </div>
          )}

          <button
            type="button"
            className="btn-primary"
            disabled={training}
            onClick={() => void handleTrainLora()}
          >
            {training ? 'Running Fine-Tuning...' : 'Trigger LoRA Adapter Training'}
          </button>

          {trainResult && (
            <div className="status-callout success mono" style={{ fontSize: '0.78rem' }}>
              Status: {String(trainResult.status)} · Adapter: {String(trainResult.adapter_type)} · Train Loss:{' '}
              {String(trainResult.train_loss)} · Eval Loss: {String(trainResult.eval_loss)} · Device:{' '}
              {String(trainResult.device)}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
