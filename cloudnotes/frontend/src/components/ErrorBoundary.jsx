import { Component } from "react";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || "An unexpected interface error occurred.",
    };
  }

  componentDidCatch(error, info) {
    console.error("CloudNotes UI error:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-paper text-ink flex items-center justify-center p-6">
          <div className="max-w-md w-full bg-white border border-line rounded-3xl p-6 sm:p-8 shadow-xl space-y-4 text-center">
            <h1 className="font-display text-xl font-bold text-ink">Something went wrong</h1>
            <p className="text-xs text-muted leading-relaxed">
              CloudNotes ran into an unexpected display error. Your saved notes remain safe in the cloud.
            </p>
            <p className="text-[11px] font-mono bg-paper border border-line rounded-xl p-2.5 text-rose-700 break-words">
              {this.state.message}
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="px-5 py-2.5 rounded-xl bg-accent text-white text-xs font-semibold hover:opacity-90 transition cursor-pointer"
            >
              Reload CloudNotes
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
