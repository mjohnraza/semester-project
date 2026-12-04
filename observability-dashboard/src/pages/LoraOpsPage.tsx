import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Cpu } from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import type { LoRAStatusResponse } from '../types/api';

export const LoraOpsPage: React.FC = () => {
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
          apiFetch<LoRAStatusResponse>('/api/lora/status').then(setLoraStatus).catch(() => {});
        })
        .catch((err) => {
          if (err instanceof ApiError && err.status === 409) {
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
        setAlreadyRunning(true);
        setTraining(false);
        startPollingForCompletion();
      } else {
        setError(err instanceof ApiError ? `HTTP ${err.status}: ${err.message}` : 'LoRA training failed');
      }
    } finally {
      if (!alreadyRunning) setTraining(false);
    }
  };

  return (
    <div className="stack-lg">
      <header>
        <h1>LoRA Adapter Lab &amp; Telemetry</h1>
        <p className="intro">
          Inspect PEFT/QLoRA adapter artifacts, hyperparameters, readiness checks, and trigger on-demand fine-tuning.
        </p>
      </header>

      {error && <div className="callout error">{error}</div>}

      {alreadyRunning && (
        <div className="callout info row-wrap">
          <span className="spinner" />
          <span>A training run is already in progress on the server. Waiting for completion…</span>
        </div>
      )}

      <section className="panel stack-md">
        <div className="row-between">
          <div>
            <div className="label-caps">PEFT / QLoRA Pipeline</div>
            <h2 style={{ marginBottom: 0 }}>LoRA Adapter Status</h2>
          </div>
          <Cpu size={20} color="var(--accent)" />
        </div>

        {loraStatus && (
          <div className="panel-alt stack-sm">
            <div className="row-between">
              <span className="label-caps">Base Model &amp; Config</span>
              <span className={`tag ${loraStatus.adapter_loaded ? 'tag-success' : 'tag-accent'}`}>
                {loraStatus.adapter_loaded ? 'Adapter Loaded' : 'No Trained Adapter'}
              </span>
            </div>
            <div className="mono">{loraStatus.base_model}</div>
            <div className="mono small">
              r={String(loraStatus.hyperparameters.r)} · alpha=
              {String(loraStatus.hyperparameters.lora_alpha)} · dropout=
              {String(loraStatus.hyperparameters.lora_dropout)} · 4-bit=
              {String(loraStatus.hyperparameters.use_qlora_4bit)}
            </div>
            {loraStatus.adapter_files && loraStatus.adapter_files.length > 0 && (
              <div className="mono small">Files: {loraStatus.adapter_files.join(', ')}</div>
            )}
            {!loraStatus.training_ready && (
              <div className="small" style={{ color: 'var(--status-warning)' }}>
                Training blockers: {(loraStatus.training_blockers || []).join('; ')}
              </div>
            )}
            {(loraStatus.training_notes || []).map((note) => (
              <div key={note} className="small">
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
            ? 'Running Fine-Tuning…'
            : alreadyRunning
              ? 'Waiting for current run…'
              : 'Trigger LoRA Adapter Training'}
        </button>

        {trainResult && (
          <div className="stack-sm">
            <div className="grid-4">
              <div className="kpi-card">
                <span className="kpi-value">
                  {trainResult.duration_seconds != null
                    ? `${Number(trainResult.duration_seconds).toFixed(1)}s`
                    : '—'}
                </span>
                <span className="kpi-label">Duration</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-value">
                  {trainResult.train_loss != null ? Number(trainResult.train_loss).toFixed(4) : '—'}
                </span>
                <span className="kpi-label">Train Loss</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-value">
                  {trainResult.eval_loss != null ? Number(trainResult.eval_loss).toFixed(4) : '—'}
                </span>
                <span className="kpi-label">Eval Loss</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-value">{String(trainResult.num_samples ?? '—')}</span>
                <span className="kpi-label">Samples ({String(trainResult.epochs ?? '—')} epochs)</span>
              </div>
            </div>
            <div className="mono small">
              Adapter: {String(trainResult.adapter_type ?? '—')} · Device: {String(trainResult.device ?? '—')} · Path:{' '}
              {String(trainResult.adapter_path ?? '—')}
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
