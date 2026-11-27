import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  fallbackTitle?: string;
}

interface State {
  hasError: boolean;
  error?: Error;
}

export class ErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error("Uncaught error in component tree:", error, errorInfo);
  }

  public render() {
    if (this.state.hasError) {
      return (
        <div className="p-6 m-4 bg-rose-50 border border-rose-200 rounded-xl text-rose-800">
          <div className="flex items-center gap-2 mb-2">
            <span className="text-xl">⚠️</span>
            <h2 className="text-base font-bold">{this.props.fallbackTitle || "Something went wrong in this view"}</h2>
          </div>
          <p className="text-xs font-mono mb-4 text-rose-600 bg-white p-3 rounded border border-rose-100 overflow-x-auto">
            {this.state.error?.message || "Unknown error"}
          </p>
          <button
            type="button"
            onClick={() => {
              this.setState({ hasError: false });
              window.location.reload();
            }}
            className="px-4 py-2 bg-rose-600 text-white rounded-lg text-xs font-semibold hover:bg-rose-700 transition"
          >
            Reload View
          </button>
        </div>
      );
    }

    return this.props.children;
  }
}
