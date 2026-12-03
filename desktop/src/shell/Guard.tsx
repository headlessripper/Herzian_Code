import { Component, type ErrorInfo, type ReactNode } from "react";

/** Catches a render error so one broken panel never blanks the whole window: it says what broke and offers a way out.
 *  `onClose` (for overlays) closes just that piece; without it the guard offers a reload. */
export class Guard extends Component<{ children: ReactNode; name: string; onClose?: () => void }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[${this.props.name}]`, error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const close = this.props.onClose;
    return (
      <div className={close ? "guard guard-overlay" : "guard"} role="alert">
        <div className="guard-card">
          <b>{this.props.name} ran into a problem</b>
          <span className="mono guard-msg">{error.message || String(error)}</span>
          <div className="row" style={{ gap: 8, justifyContent: "flex-end" }}>
            {close
              ? <button type="button" className="btn pri" onClick={() => { this.setState({ error: null }); close(); }}>Close</button>
              : <button type="button" className="btn pri" onClick={() => window.location.reload()}>Reload</button>}
          </div>
        </div>
      </div>
    );
  }
}
