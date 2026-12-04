import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Check,
  ClipboardCopy,
  LifeBuoy,
  Mail,
  MessageCircle,
  ShieldCheck,
} from 'lucide-react';
import { DiamondRule } from '../components/DiamondRule';
import { ShinyHeart } from '../components/ShinyHeart';

const SERVICES = [
  {
    icon: <LifeBuoy size={18} />,
    title: 'Self-serve answers',
    body: 'Search the Vault, History and Radar before you write in — most questions are answered in two clicks.',
    action: 'Open the Vault 🎁',
    href: '/vault',
  },
  {
    icon: <MessageCircle size={18} />,
    title: 'Talk to a human',
    body: 'A named specialist reads every request and replies within one business day. No bots, no scripts.',
    action: 'Start a request',
    href: '#care-form',
  },
  {
    icon: <ShieldCheck size={18} />,
    title: 'Report a problem',
    body: 'Paste the trace id from any run so the exact retrieval and ranking steps can be replayed.',
    action: 'Send the details',
    href: '#care-form',
  },
];

const TOPICS = ['Product question', 'Billing', 'Bug report', 'Partnership', 'Something else'];

const FAQS = [
  {
    q: 'How fast do you reply?',
    a: 'First replies land within four hours on average and always inside one business day. Every request stays open for seven days.',
  },
  {
    q: 'Can I see what the assistant did?',
    a: 'Yes. Open the thought process on any result to see the retrieval, ranking and verification steps with their trace id.',
  },
  {
    q: 'Do tools run without my approval?',
    a: 'No. Any @ tool asks for an explicit approve or decline before it touches your data or the web.',
  },
];

export const ServeYouPage: React.FC = () => {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [topic, setTopic] = useState(TOPICS[0]);
  const [message, setMessage] = useState('');
  const [request, setRequest] = useState<{ mailto: string; body: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!message.trim()) return;
    const subject = `${topic} — ${name.trim() || 'Customer'}`;
    const body = [
      `From: ${name.trim() || '—'} <${email.trim() || '—'}>`,
      `Topic: ${topic}`,
      '',
      message.trim(),
    ].join('\n');
    setRequest({
      mailto: `mailto:care@agentic-studio.app?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`,
      body,
    });
    setCopied(false);
  };

  const handleCopy = () => {
    if (!request) return;
    navigator.clipboard
      ?.writeText(request.body)
      .then(() => setCopied(true))
      .catch(() => setCopied(false));
  };

  return (
    <div className="stack-lg">
      <header className="serve-hero">
        <h1 className="serve-title">
          Serve You <ShinyHeart size={24} />
        </h1>
        <DiamondRule />
        <p className="intro">
          One place to look after the people using what you build. Ask for help, report a problem,
          or see how care is handled here — a human stays in the loop.
        </p>
        <div className="row-wrap" style={{ gap: 8 }}>
          <span className="tag tag-success">
            <ShinyHeart size={11} /> Human in the loop
          </span>
          <span className="tag">First reply ≈ 4h</span>
          <span className="tag">7-day care window</span>
        </div>
      </header>

      <section className="grid-3">
        {SERVICES.map((service) => (
          <article key={service.title} className="tool-panel stack-sm serve-card">
            <span className="serve-card-icon">{service.icon}</span>
            <h3 style={{ margin: 0 }}>{service.title}</h3>
            <p className="small" style={{ margin: 0 }}>
              {service.body}
            </p>
            {service.href.startsWith('/') ? (
              <Link
                to={service.href}
                className="small"
                style={{ marginTop: 'auto', fontWeight: 600, color: 'var(--accent-deep)' }}
              >
                {service.action} →
              </Link>
            ) : (
              <a
                href={service.href}
                className="small"
                style={{ marginTop: 'auto', fontWeight: 600, color: 'var(--accent-deep)' }}
              >
                {service.action} →
              </a>
            )}
          </article>
        ))}
      </section>

      <section id="care-form" className="tool-panel stack-md">
        <div className="row-between">
          <div>
            <div className="italic-label">Customer care</div>
            <h2 style={{ marginBottom: 0 }}>Tell us what you need</h2>
          </div>
          <span className="tag tag-gold">
            <Mail size={11} /> Replies from a person
          </span>
        </div>

        <form className="serve-form" onSubmit={handleSubmit}>
          <label className="stack-sm" style={{ gap: 6 }}>
            <span className="field-label">Your name</span>
            <input
              className="input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Ada Lovelace"
            />
          </label>

          <label className="stack-sm" style={{ gap: 6 }}>
            <span className="field-label">Email</span>
            <input
              className="input"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@example.com"
            />
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Topic</span>
            <select className="select" value={topic} onChange={(event) => setTopic(event.target.value)}>
              {TOPICS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>

          <label className="stack-sm span-2" style={{ gap: 6 }}>
            <span className="field-label">Message</span>
            <textarea
              className="textarea"
              rows={5}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              placeholder="Describe the situation. Include a trace id if you have one."
            />
          </label>

          <div className="row-wrap span-2" style={{ gap: 10 }}>
            <button type="submit" className="btn-primary" disabled={!message.trim()}>
              <Mail size={14} /> Prepare request
            </button>
            <span className="small">Nothing is sent until you choose to open it in your mail app.</span>
          </div>
        </form>

        {request && (
          <div className="gold-callout stack-sm">
            <div className="row-between">
              <span className="italic-label">Request ready</span>
              <span className="tag tag-success">
                <Check size={11} /> Reviewed locally
              </span>
            </div>
            <pre className="serve-request-preview">{request.body}</pre>
            <div className="row-wrap" style={{ gap: 8 }}>
              <a className="btn btn-primary btn-sm" href={request.mailto}>
                <Mail size={13} /> Open in mail app
              </a>
              <button type="button" className="btn-sm" onClick={handleCopy}>
                {copied ? <Check size={13} /> : <ClipboardCopy size={13} />}
                {copied ? 'Copied' : 'Copy request'}
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="stack-sm serve-faq">
        <div className="italic-label">Good to know</div>
        {FAQS.map((item) => (
          <details key={item.q}>
            <summary>{item.q}</summary>
            <p className="small" style={{ margin: '8px 0 0' }}>
              {item.a}
            </p>
          </details>
        ))}
      </section>
    </div>
  );
};

export default ServeYouPage;
