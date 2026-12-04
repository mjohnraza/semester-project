import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Check,
  ChevronDown,
  ChevronUp,
  Radar as RadarIcon,
  Sparkles,
  Trash2,
  UserRound,
} from 'lucide-react';
import { apiFetch, ApiError } from '../api/client';
import { DiamondRule } from '../components/DiamondRule';
import { ShinyHeart } from '../components/ShinyHeart';
import type { CustomerProfile } from '../types/customer';

const STEPS = [
  {
    title: 'Capture the customer',
    detail: 'Profile, pain points, symptoms and the root cause',
  },
  {
    title: 'Validate in Radar',
    detail: 'Check demand and competition before you build',
  },
  {
    title: 'Create the product',
    detail: 'Turn the saved brief into your digital product',
  },
];

const toLines = (value: string): string[] =>
  value
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

const sentence = (value: string): string => value.trim().replace(/\.+$/, '');

const briefFor = (profile: CustomerProfile): string => {
  const who = profile.segment ? `${profile.name} (${profile.segment})` : profile.name;
  return [
    `Build a digital product for ${who}.`,
    `Pain points: ${sentence(profile.pain_points.join(', ')) || 'not captured'}.`,
    `Symptoms: ${sentence(profile.symptoms.join(', ')) || 'not captured'}.`,
    `Root cause: ${sentence(profile.root_cause || '') || 'not captured'}.`,
    'Fix the root cause rather than only the visible symptoms.',
    profile.notes ? `Context: ${sentence(profile.notes)}.` : '',
  ]
    .filter(Boolean)
    .join('\n');
};

export const ServeCustomersPage: React.FC = () => {
  const [profiles, setProfiles] = useState<CustomerProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [segment, setSegment] = useState('');
  const [contact, setContact] = useState('');
  const [painPoints, setPainPoints] = useState('');
  const [symptoms, setSymptoms] = useState('');
  const [rootCause, setRootCause] = useState('');
  const [notes, setNotes] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<{ count: number; items: CustomerProfile[] }>('/api/customers');
      setProfiles(data.items || []);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'The customer store is not answering. Start the API to save profiles.',
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const resetForm = () => {
    setName('');
    setSegment('');
    setContact('');
    setPainPoints('');
    setSymptoms('');
    setRootCause('');
    setNotes('');
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);

    if (!name.trim()) {
      setFormError('Give the customer a name so the brief can be addressed to them.');
      return;
    }
    const pains = toLines(painPoints);
    const signs = toLines(symptoms);
    if (!pains.length && !signs.length && !rootCause.trim()) {
      setFormError('Capture at least one pain point, symptom, or the root cause.');
      return;
    }

    setSaving(true);
    try {
      const data = await apiFetch<{ profile: CustomerProfile; brief: string }>('/api/customers', {
        method: 'POST',
        body: JSON.stringify({
          name: name.trim(),
          segment: segment.trim() || null,
          contact: contact.trim() || null,
          pain_points: pains,
          symptoms: signs,
          root_cause: rootCause.trim() || null,
          notes: notes.trim() || null,
        }),
      });
      setProfiles((prev) => [data.profile, ...prev]);
      setExpandedId(data.profile.id);
      resetForm();
      setNotice(`Profile saved for ${data.profile.name}. Next: validate it in Radar, then create the product.`);
    } catch (err) {
      setFormError(
        err instanceof ApiError ? err.message : 'Could not save the profile — check the API.',
      );
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (profile: CustomerProfile) => {
    if (!window.confirm(`Delete the profile for ${profile.name}?`)) return;
    try {
      await apiFetch(`/api/customers/${encodeURIComponent(profile.id)}`, { method: 'DELETE' });
      setProfiles((prev) => prev.filter((item) => item.id !== profile.id));
      if (expandedId === profile.id) setExpandedId(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not delete the profile.');
    }
  };

  return (
    <div className="stack-lg">
      <header className="serve-hero">
        <h1 className="serve-title">
          Serve Your Customers <ShinyHeart size={24} />
        </h1>
        <DiamondRule />
        <p className="intro">
          Serve a real customer with a product you created for them. Capture their profile, their pain
          points, the symptoms you can see and the root cause underneath — then take that brief through
          Radar and into Create.
        </p>

        <div className="serve-steps">
          {STEPS.map((step, index) => (
            <div key={step.title} className="serve-step">
              <span className="serve-step-num">{index + 1}</span>
              <div>
                <strong>{step.title}</strong>
                <span className="small">{step.detail}</span>
              </div>
            </div>
          ))}
        </div>

        <div className="row-wrap" style={{ gap: 8 }}>
          <span className="tag tag-success">
            <UserRound size={11} /> {profiles.length} customer profile{profiles.length === 1 ? '' : 's'}
          </span>
          <span className="tag">Pain → symptoms → root cause</span>
          <span className="tag">
            <ShinyHeart size={11} /> Stored server-side
          </span>
        </div>
      </header>

      {error && <div className="status-callout error small">{error}</div>}
      {notice && (
        <div className="status-callout success small row-between">
          <span>{notice}</span>
          <button type="button" className="claude-icon-btn" onClick={() => setNotice(null)} aria-label="Dismiss">
            ×
          </button>
        </div>
      )}

      <section className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Step 1 · Customer intake</div>
            <h2 style={{ marginBottom: 0 }}>Who are you serving, and what hurts?</h2>
          </div>
          <span className="tag tag-gold">Saved for Radar &amp; Create</span>
        </div>

        <form className="serve-form" onSubmit={handleSubmit}>
          <label className="stack-sm" style={{ gap: 6 }}>
            <span className="field-label">Customer name *</span>
            <input
              className="input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Maya, ops lead at a 12-person studio"
              required
            />
          </label>

          <label className="stack-sm" style={{ gap: 6 }}>
            <span className="field-label">Segment / company</span>
            <input
              className="input"
              value={segment}
              onChange={(event) => setSegment(event.target.value)}
              placeholder="Independent creative studio"
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Contact (optional)</span>
            <input
              className="input"
              value={contact}
              onChange={(event) => setContact(event.target.value)}
              placeholder="maya@example.com"
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Pain points · one per line</span>
            <textarea
              className="textarea"
              rows={3}
              value={painPoints}
              onChange={(event) => setPainPoints(event.target.value)}
              placeholder={'Clients ask for the same four reports every week\nNo single place shows a project’s real margin'}
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Symptoms · what you can observe</span>
            <textarea
              className="textarea"
              rows={3}
              value={symptoms}
              onChange={(event) => setSymptoms(event.target.value)}
              placeholder={'Friday afternoons disappear into copy-pasting\nQuotes are rebuilt by hand in spreadsheets'}
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Root cause · why it keeps happening</span>
            <textarea
              className="textarea"
              rows={3}
              value={rootCause}
              onChange={(event) => setRootCause(event.target.value)}
              placeholder="Project data lives in three tools with no shared schema, so every report is assembled manually."
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Context / notes (optional)</span>
            <textarea
              className="textarea"
              rows={2}
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="They already pay for a CRM; anything that needs a new login is a hard sell."
            />
          </label>

          {formError && (
            <div className="status-callout error small span-2">{formError}</div>
          )}

          <div className="row-wrap span-2" style={{ gap: 10 }}>
            <button type="submit" className="btn-primary" disabled={saving || !name.trim()}>
              {saving ? 'Saving profile…' : 'Save customer profile'}
            </button>
            <span className="small">
              Stored on the server; the brief is derived from these fields, not retyped.
            </span>
          </div>
        </form>
      </section>

      <section className="stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Customer profiles</div>
            <h2 style={{ marginBottom: 0 }}>Serve them with a product you created</h2>
          </div>
          <span className="small mono">{profiles.length} saved</span>
        </div>

        {loading ? (
          <div className="loading-panel">
            <span className="spinner" aria-hidden="true" />
            <span className="small">Loading customer profiles…</span>
          </div>
        ) : profiles.length === 0 ? (
          <div className="tool-panel small" style={{ textAlign: 'center' }}>
            No customer profiles yet. Capture one above, then follow it through Radar into Create.
          </div>
        ) : (
          <div className="grid-2">
            {profiles.map((profile) => {
              const expanded = expandedId === profile.id;
              const brief = briefFor(profile);
              return (
                <article key={profile.id} className="tool-panel stack-sm serve-card customer-card">
                  <div className="row-between" style={{ alignItems: 'flex-start' }}>
                    <div className="row-wrap" style={{ gap: 10 }}>
                      <span className="customer-avatar" aria-hidden="true">
                        {profile.name.trim().charAt(0).toUpperCase() || '?'}
                      </span>
                      <div>
                        <h3 style={{ margin: 0 }}>{profile.name}</h3>
                        <span className="small mono customer-meta">
                          {profile.segment || 'No segment'} · saved{' '}
                          {new Date(profile.created_at).toLocaleDateString()}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="claude-icon-btn"
                      onClick={() => void handleDelete(profile)}
                      aria-label={`Delete profile for ${profile.name}`}
                      title="Delete profile"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>

                  {profile.contact && <span className="small mono customer-meta">{profile.contact}</span>}

                  <div className="stack-sm customer-block">
                    {profile.pain_points.length > 0 && (
                      <div>
                        <span className="field-label">Pain points</span>
                        <ul className="editorial-list small">
                          {profile.pain_points.slice(0, expanded ? undefined : 2).map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {profile.symptoms.length > 0 && (
                      <div>
                        <span className="field-label">Symptoms</span>
                        <ul className="editorial-list small">
                          {profile.symptoms.slice(0, expanded ? undefined : 2).map((item) => (
                            <li key={item}>{item}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {profile.root_cause && (
                      <div>
                        <span className="field-label">Root cause</span>
                        <p className="small" style={{ margin: 0 }}>
                          {profile.root_cause}
                        </p>
                      </div>
                    )}

                    {expanded && profile.notes && (
                      <div>
                        <span className="field-label">Context</span>
                        <p className="small" style={{ margin: 0 }}>
                          {profile.notes}
                        </p>
                      </div>
                    )}
                  </div>

                  <button
                    type="button"
                    className="btn-sm customer-details-toggle"
                    onClick={() => setExpandedId(expanded ? null : profile.id)}
                    aria-expanded={expanded}
                  >
                    {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    {expanded ? 'Hide brief' : 'Show full brief'}
                  </button>

                  {expanded && <pre className="serve-request-preview customer-brief">{brief}</pre>}

                  <div className="row-wrap customer-actions">
                    <Link
                      to={`/radar?brief=${encodeURIComponent(brief)}`}
                      className="btn-sm"
                      title="Validate this customer's problem in the market radar"
                    >
                      <RadarIcon size={13} /> 2 · Radar
                    </Link>
                    <Link
                      to={`/create?brief=${encodeURIComponent(brief)}`}
                      className="btn btn-primary btn-sm"
                      title="Create the digital product for this customer"
                    >
                      <Sparkles size={13} /> 3 · Create product
                    </Link>
                    <span className="small customer-check">
                      <Check size={12} /> stored
                    </span>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
};

export default ServeCustomersPage;
