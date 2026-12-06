import React from 'react';

interface Props {
  children: React.ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Keeps one crashed dashboard panel from blanking the ops console.
 * A navigation remounts the boundary so another page loads cleanly.
 */
export class ErrorBoundary extends React.Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('Unhandled dashboard error', error, info.componentStack);
  }

  private retry = () => this.setState({ error: null });

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <section
        role="alert"
        style={{
          background: 'var(--surface)',
          border: '1px solid var(--rule-strong)',
          padding: 24,
          display: 'grid',
          gap: 10,
          maxWidth: 640,
        }}
      >
        <span style={{ color: 'var(--accent)', fontSize: '0.7rem', letterSpacing: '0.1em', textTransform: 'uppercase' }}>
          Something went wrong
        </span>
        <h2 style={{ margin: 0, fontSize: '1.2rem' }}>This panel hit an error</h2>
        <p style={{ margin: 0, color: 'var(--ink-soft)', fontSize: '0.86rem' }}>
          {error.message || 'An unknown error occurred while rendering this panel.'}
        </p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="ops-nav-item" style={{ border: '1px solid var(--rule-strong)' }} onClick={this.retry}>
            Try again
          </button>
          <button type="button" className="ops-nav-item" style={{ border: '1px solid var(--rule-strong)' }} onClick={() => window.location.reload()}>
            Reload console
          </button>
        </div>
      </section>
    );
  }
}

export default ErrorBoundary;
