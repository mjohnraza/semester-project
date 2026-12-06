import React from 'react';

interface Props {
  children: React.ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Keeps one broken view from taking down the whole workspace.
 * The route key remounts this boundary on navigation, so moving to another
 * page clears a previous crash.
 */
export class ErrorBoundary extends React.Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('Unhandled UI error', error, info.componentStack);
  }

  private retry = () => this.setState({ error: null });

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <section className="tool-panel stack-sm" role="alert" style={{ marginTop: 32 }}>
        <div className="italic-label">Something went wrong</div>
        <h2 style={{ marginBottom: 0 }}>This view hit an error</h2>
        <p className="small" style={{ margin: 0 }}>
          {error.message || 'An unknown error occurred while rendering this page.'}
        </p>
        <div className="row-wrap" style={{ gap: 8 }}>
          <button type="button" className="btn-primary btn-sm" onClick={this.retry}>
            Try again
          </button>
          <button type="button" className="btn-sm" onClick={() => window.location.reload()}>
            Reload workspace
          </button>
        </div>
      </section>
    );
  }
}

export default ErrorBoundary;
