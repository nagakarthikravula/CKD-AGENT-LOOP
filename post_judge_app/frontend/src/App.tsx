// import { useState } from 'react'
// import heroImg from './assets/hero.png'
// import reactLogo from './assets/react.svg'
// import viteLogo from './assets/vite.svg'
// import './App.css'

// function App() {
//   const [count, setCount] = useState(0)

//   return (
//     <>
//       <section id="center">
//         <div className="hero">
//           <img src={heroImg} className="base" width="170" height="179" alt="" />
//           <img src={reactLogo} className="framework" alt="React logo" />
//           <img src={viteLogo} className="vite" alt="Vite logo" />
//         </div>
//         <div>
//           <h1>Get started</h1>
//           <p>
//             Edit <code>src/App.tsx</code> and save to test <code>HMR</code>
//           </p>
//         </div>
//         <button
//           type="button"
//           className="counter"
//           onClick={() => setCount((count) => count + 1)}
//         >
//           Count is {count}
//         </button>
//       </section>

//       <div className="ticks"></div>

//       <section id="next-steps">
//         <div id="docs">
//           <svg className="icon" role="presentation" aria-hidden="true">
//             <use href="/icons.svg#documentation-icon"></use>
//           </svg>
//           <h2>Documentation</h2>
//           <p>Your questions, answered</p>
//           <ul>
//             <li>
//               <a href="https://vite.dev/" target="_blank">
//                 <img className="logo" src={viteLogo} alt="" />
//                 Explore Vite
//               </a>
//             </li>
//             <li>
//               <a href="https://react.dev/" target="_blank">
//                 <img className="button-icon" src={reactLogo} alt="" />
//                 Learn more
//               </a>
//             </li>
//           </ul>
//         </div>
//         <div id="social">
//           <svg className="icon" role="presentation" aria-hidden="true">
//             <use href="/icons.svg#social-icon"></use>
//           </svg>
//           <h2>Connect with us</h2>
//           <p>Join the Vite community</p>
//           <ul>
//             <li>
//               <a href="https://github.com/vitejs/vite" target="_blank">
//                 <svg
//                   className="button-icon"
//                   role="presentation"
//                   aria-hidden="true"
//                 >
//                   <use href="/icons.svg#github-icon"></use>
//                 </svg>
//                 GitHub
//               </a>
//             </li>
//             <li>
//               <a href="https://chat.vite.dev/" target="_blank">
//                 <svg
//                   className="button-icon"
//                   role="presentation"
//                   aria-hidden="true"
//                 >
//                   <use href="/icons.svg#discord-icon"></use>
//                 </svg>
//                 Discord
//               </a>
//             </li>
//             <li>
//               <a href="https://x.com/vite_js" target="_blank">
//                 <svg
//                   className="button-icon"
//                   role="presentation"
//                   aria-hidden="true"
//                 >
//                   <use href="/icons.svg#x-icon"></use>
//                 </svg>
//                 X.com
//               </a>
//             </li>
//             <li>
//               <a href="https://bsky.app/profile/vite.dev" target="_blank">
//                 <svg
//                   className="button-icon"
//                   role="presentation"
//                   aria-hidden="true"
//                 >
//                   <use href="/icons.svg#bluesky-icon"></use>
//                 </svg>
//                 Bluesky
//               </a>
//             </li>
//           </ul>
//         </div>
//       </section>

//       <div className="ticks"></div>
//       <section id="spacer"></section>
//     </>
//   )
// }

// export default App



import { useEffect, useState } from "react";
import {
  Activity,
  Server,
  ShieldCheck,
  RefreshCw,
  Database,
  CircleAlert,
} from "lucide-react";

import { getHealth } from "./services/api";
import type { HealthResponse } from "./types/health";
import "./App.css";

function App() {
  const [health, setHealth] = useState<HealthResponse | null>(
    null
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function checkBackend() {
    setLoading(true);
    setError("");
    setHealth(null);

    try {
      const data = await getHealth();
      setHealth(data);
    } catch {
      setError(
        "Unable to connect to the FastAPI backend."
      );
    } finally {
      setLoading(false);
    }
  }

  // useEffect(() => {
  //   void checkBackend();
  // }, []);

  useEffect(() => {
  let cancelled = false;

  getHealth()
    .then((data) => {
      if (!cancelled) {
        setHealth(data);
      }
    })
    .catch(() => {
      if (!cancelled) {
        setError("Unable to connect to the FastAPI backend.");
      }
    })
    .finally(() => {
      if (!cancelled) {
        setLoading(false);
      }
    });

  return () => {
    cancelled = true;
  };
}, []);

  return (
    <main className="app">
      <header className="brand">
        <Activity size={42} />
        <h1>Jatayuu – CKD</h1>
        <p>Clinical Decision-Support Research Prototype</p>
      </header>

      <section className="panel">
        <span className="phase-label">
          APP-A02 · Application Foundation
        </span>

        <h2>System Status</h2>
        <p className="description">
          Independent post-Judge application workspace
        </p>

        <div className="status-grid">
          <article className="status-card">
            <Activity />
            <h3>Frontend</h3>
            <span className="status success">
              Operational
            </span>
          </article>

          <article className="status-card">
            <Server />
            <h3>Backend</h3>
            <span
              className={`status ${
                health ? "success" : "pending"
              }`}
            >
              {loading
                ? "Connecting"
                : health
                  ? "Connected"
                  : "Disconnected"}
            </span>
          </article>

          <article className="status-card">
            <Database />
            <h3>Database</h3>
            <span className="status pending">
              Not configured
            </span>
          </article>

          <article className="status-card">
            <ShieldCheck />
            <h3>Approved Model</h3>
            <span className="status pending">
              {health
                ? "Unavailable"
                : "Not verified"}
            </span>
          </article>
        </div>

        {error && (
          <div className="error">
            <CircleAlert size={18} />
            {error}
          </div>
        )}

        {health && (
          <div className="connection-message">
            Frontend and backend communication successful.
            <br />
            API version: {health.version}
          </div>
        )}

        <button
          onClick={() => void checkBackend()}
          disabled={loading}
        >
          <RefreshCw size={18} />
          {loading ? "Checking..." : "Check Connection"}
        </button>
      </section>

      <footer>
        Synthetic-data proof of concept.
        Not clinically validated. Not for clinical use.
        Predictions are disabled.
      </footer>
    </main>
  );
}

export default App;
