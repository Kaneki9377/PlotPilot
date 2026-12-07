import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";

// If something in the page fails while drawing, show the error instead of a blank page.
class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="app">
        <div className="alert" role="alert">
          <div>
            <strong>Something went wrong while showing this page.</strong>
            <p>{String(this.state.error?.message || this.state.error)}</p>
            <p className="small">If you just updated PlotPilot, rebuild the web page (npm run build in the frontend folder) and reload.</p>
          </div>
          <button className="link" onClick={() => window.location.reload()}>Reload</button>
        </div>
      </div>
    );
  }
}

createRoot(document.getElementById("root")).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>,
);
