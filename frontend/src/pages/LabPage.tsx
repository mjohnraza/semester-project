import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Cpu } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import type { LoRAStatusResponse } from '../types/api';

export const LabPage: React.FC = () => {
  const [loraStatus, setLoraStatus] = useState<LoRAStatusResponse | null>(null);
  const [training, setTraining] = useState(false);
  const [alreadyRunning, setAlreadyRunning] = useState(false);
  const [trainResult, setTrainResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    apiFetch<LoRAStatusResponse>('/api/lora/status')
      .then(setLoraStatus)
      .catch(() => {});
    return () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    };
  }, []);

  // Poll /api/lora/status every 4 s while another run is in progress,
  // and attempt to re-trigger once the lock is released.
  const startPollingForCompletion = useCallback(() => {
    const attempt = () => {
      apiFetch<{ status: string; training_results: Record<string, unknown> }>(
        '/api/lora/train',
        { method: 'POST' },
      )
        .then((data) => {
          setAlreadyRunning(false);
          setTraining(false);
          setTrainResult(data.training_results);
          // Refresh status badge after a completed run
          apiFetch<LoRAStatusResponse>('/api/lora/status').then(setLoraStatus).catch(() => {});
        })
        .catch((err) => {
          if (err instanceof ApiError && err.status === 409) {
            // Still locked — check again in 4 s
            pollRef.current = setTimeout(attempt, 4000);
          } else {
            setAlreadyRunning(false);
            setTraining(false);
            setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'LoRA training failed');
          }
        });
    };
    pollRef.current = setTimeout(attempt, 4000);
  }, []);

  const handleTrainLora = async () => {
    if (pollRef.current) clearTimeout(pollRef.current);
    setTraining(true);
    setAlreadyRunning(false);
    setError(null);
    setTrainResult(null);
    try {
      const data = await apiFetch<{ status: string; training_results: Record<string, unknown> }>(
        '/api/lora/train',
        { method: 'POST' },
      );
      setTrainResult(data.training_results);
      apiFetch<LoRAStatusResponse>('/api/lora/status').then(setLoraStatus).catch(() => {});
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Another run is active — show waiting banner and poll
        setAlreadyRunning(true);
        setTraining(false);
        startPollingForCompletion();
      } else {
        setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'LoRA training failed');
      }
    } finally {
      // only clear training flag if we didn't start polling
      if (!alreadyRunning) setTraining(false);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>LoRA Adapter Lab</h1>
        <DiamondRule />
        <p className="intro">
          Fine-tune the LoRA ranking adapter on the product dataset on demand. Monitor hyperparameters,
          adapter status, and training metrics in real time.
        </p>
      </header>

      {error && <div className="status-callout error">{error}</div>}

      {alreadyRunning && (
        <div className="status-callout info" style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className="spinner" aria-hidden="true" />
          <span>
            A training run is already in progress on the server.
            Waiting for it to finish — results will appear automatically.
          </span>
        </div>
      )}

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
          disabled={training || alreadyRunning}
          onClick={() => void handleTrainLora()}
        >
          {training
            ? 'Running Fine-Tuning...'
            : alreadyRunning
              ? 'Waiting for current run…'
              : 'Trigger LoRA Adapter Training'}
        </button>

        {trainResult && (
          <div className="gold-callout stack-sm" style={{ marginTop: 8 }}>
            <div className="row-between">
              <span className="italic-label">Training Complete</span>
              <span className="tag tag-success">
                {String(trainResult.status)}
              </span>
            </div>

            <div className="row-wrap" style={{ gap: 12, marginTop: 4 }}>
              <div className="stat-chip">
                <span className="stat-value tabular">
                  {trainResult.duration_seconds != null
                    ? `${Number(trainResult.duration_seconds).toFixed(1)}s`
                    : '—'}
                </span>
                <span className="stat-label">Time taken</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">
                  {trainResult.train_loss != null ? Number(trainResult.train_loss).toFixed(4) : '—'}
                </span>
                <span className="stat-label">Train loss</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">
                  {trainResult.eval_loss != null ? Number(trainResult.eval_loss).toFixed(4) : '—'}
                </span>
                <span className="stat-label">Eval loss</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">{String(trainResult.num_samples ?? '—')}</span>
                <span className="stat-label">Samples</span>
              </div>
              <div className="stat-chip">
                <span className="stat-value tabular">{String(trainResult.epochs ?? '—')}</span>
                <span className="stat-label">Epochs</span>
              </div>
            </div>

            <div className="mono small" style={{ fontSize: '0.75rem', marginTop: 4 }}>
              Adapter: <strong>{String(trainResult.adapter_type ?? '—')}</strong>
              {' · '}Device: <strong>{String(trainResult.device ?? '—')}</strong>
              {' · '}Quantization: <strong>{String(trainResult.quantization != null ? trainResult.quantization : 'none')}</strong>
              {' · '}Seed: <strong>{String(trainResult.random_seed != null ? trainResult.random_seed : '—')}</strong>
            </div>

            {trainResult.adapter_path != null && (
              <div className="mono small" style={{ fontSize: '0.72rem', opacity: 0.75 }}>
                Saved to: {String(trainResult.adapter_path)}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
};
