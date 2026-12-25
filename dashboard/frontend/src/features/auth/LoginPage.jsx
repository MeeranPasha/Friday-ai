import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import "../../styles/login.css";

const ROLE_ROUTES = {
  ADMINISTRATOR: "/admin",
  SECURITY_ANALYST: "/analyst",
};

function NetworkIllustration() {
  return (
    <div className="login-holo-stage" aria-hidden="true">
      <svg className="login-network-illustration" viewBox="0 0 560 360" role="img" aria-label="Connected network devices">
        <defs>
          <linearGradient id="lg-beam" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="rgba(34,211,238,0.15)" />
            <stop offset="50%" stopColor="rgba(34,211,238,0.85)" />
            <stop offset="100%" stopColor="rgba(59,130,246,0.25)" />
          </linearGradient>
          <radialGradient id="lg-core-glow">
            <stop offset="0%" stopColor="rgba(34,211,238,0.55)" />
            <stop offset="100%" stopColor="rgba(34,211,238,0)" />
          </radialGradient>
        </defs>
        <circle cx="280" cy="175" r="145" fill="url(#lg-core-glow)" className="login-holo-aura" />
        <ellipse cx="280" cy="180" rx="220" ry="96" className="login-holo-orbit" />
        <ellipse cx="280" cy="180" rx="150" ry="62" className="login-holo-orbit inner" />
        <path
          id="login-mesh-1"
          className="login-mesh-link"
          d="M84 190 210 92 344 184 468 106"
        />
        <path
          id="login-mesh-2"
          className="login-mesh-link alt"
          d="M84 190 212 276 344 184 466 244"
        />
        <path
          className="login-mesh-link dim"
          d="M210 92 212 276M344 184 468 106M210 92 344 184"
        />
        <circle r="4" className="login-packet-dot">
          <animateMotion dur="3.6s" repeatCount="indefinite">
            <mpath href="#login-mesh-1" />
          </animateMotion>
        </circle>
        <circle r="3.5" className="login-packet-dot alt">
          <animateMotion dur="4.4s" repeatCount="indefinite">
            <mpath href="#login-mesh-2" />
          </animateMotion>
        </circle>
        {[
          { x: 84, y: 190, r: 19, label: "EDGE GW" },
          { x: 210, y: 92, r: 24, label: "CORE RTR", core: true },
          { x: 344, y: 184, r: 22, label: "DIST SW", core: true },
          { x: 468, y: 106, r: 19, label: "APP SRV" },
          { x: 212, y: 276, r: 18, label: "BACKUP" },
          { x: 466, y: 244, r: 19, label: "DB NODE" },
        ].map((node) => (
          <g key={node.label} className="login-holo-node">
            <circle cx={node.x} cy={node.y} r={node.r + 7} className="login-node-ring" />
            <circle cx={node.x} cy={node.y} r={node.r} className="login-node-disc" />
            {node.core && <circle cx={node.x} cy={node.y} r="6" className="login-network-core" />}
            <text x={node.x} y={node.y + node.r + 18} textAnchor="middle">{node.label}</text>
          </g>
        ))}
      </svg>
    </div>
  );
}

function SystemStatus() {
  const [status, setStatus] = useState({ api: "checking", database: "checking" });

  useEffect(() => {
    let active = true;
    let controller;

    async function checkStatus() {
      controller = new AbortController();
      try {
        const response = await fetch("/api/health", {
          credentials: "include",
          signal: controller.signal,
        });
        const data = await response.json().catch(() => ({}));
        if (active) {
          setStatus({
            api: response.ok && data.status === "ok" ? "connected" : "unavailable",
            database: response.ok && data.database === "connected" ? "connected" : "unavailable",
          });
        }
      } catch (error) {
        if (active && error.name !== "AbortError") {
          setStatus({ api: "unavailable", database: "unavailable" });
        }
      }
    }

    checkStatus();
    const interval = window.setInterval(checkStatus, 30000);
    return () => {
      active = false;
      window.clearInterval(interval);
      controller?.abort();
    };
  }, []);

  const label = (state) => state === "checking" ? "Checking" : state === "connected" ? "Connected" : "Unavailable";

  return (
    <section className="login-system-status" aria-label="Service status" aria-live="polite">
      <span className={`login-service-state ${status.api}`}>
        <i aria-hidden="true" /> API {label(status.api)}
      </span>
      <span className={`login-service-state ${status.database}`}>
        <i aria-hidden="true" /> Database {label(status.database)}
      </span>
    </section>
  );
}

export default function LoginPage() {
  const navigate = useNavigate();
  const { setUser, setCsrfToken } = useAuth();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(false);
  const [touched, setTouched] = useState({ identifier: false, password: false });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const submitLock = useRef(false);

  const identifierError = !identifier.trim()
    ? "Username or email is required."
    : identifier.includes("@") && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(identifier.trim())
      ? "Enter a valid email address."
      : identifier.trim().length < 3
        ? "Must be at least 3 characters."
        : "";
  const passwordError = password ? "" : "Password is required.";

  async function handleSubmit(event) {
    event.preventDefault();
    if (loading || submitLock.current) return;
    setTouched({ identifier: true, password: true });
    if (identifierError || passwordError) return;

    submitLock.current = true;
    setLoading(true);
    setError("");
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({ username: identifier.trim(), password, remember }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setError(response.status === 429
          ? "Too many attempts. Please wait a moment and try again."
          : response.status >= 500
            ? "The sign-in service is temporarily unavailable."
            : data.error || "Invalid username or password.");
        return;
      }

      const user = data.user;
      const route = ROLE_ROUTES[user?.role];
      if (!user || !route || !data.csrf_token) {
        setError("Your account role could not be verified. Contact your administrator.");
        return;
      }
      setUser(user);
      setCsrfToken(data.csrf_token);
      navigate(route, { replace: true });
    } catch {
      setError("Cannot reach the server. Check your connection and try again.");
    } finally {
      submitLock.current = false;
      setLoading(false);
    }
  }

  return (
    <main className="login-screen login-futuristic">
      <div className="login-backdrop-grid" aria-hidden="true" />
      <div className="login-backdrop-glow" aria-hidden="true" />
      <div className="login-layout">
        <section className="login-brand-column" aria-label="FRIDAY AI">
          <div className="login-brand" aria-label="FRIDAY AI">
            <svg viewBox="0 0 64 64" role="img" aria-label="FRIDAY AI">
              <polygon points="32,4 56,18 56,46 32,60 8,46 8,18" className="login-brand-hex" />
              <circle cx="32" cy="32" r="18" className="login-brand-ring" />
              <path d="M24 44V21h18M24 31.5h13" />
              <circle cx="43" cy="41" r="3" />
            </svg>
            <span>FRIDAY <b>AI</b></span>
          </div>
          <div className="login-brand-copy">
            <span className="login-eyebrow">FAULT RECOVERY &amp; INTELLIGENT DEFENSE ASSISTANT</span>
            <h1>Autonomous Network Command.</h1>
            <p>Visualize live 3D topologies, simulate real packet flows, and execute verified manual or automatic recovery from one command center.</p>
          </div>
          <NetworkIllustration />
          <p className="login-illustration-caption">10 Ready-Made Topologies · Real-Time Packet Engine · Verified Failover</p>
        </section>

        <section className="login-access-column" aria-label="Sign in">
          <form className="login-panel" onSubmit={handleSubmit} noValidate aria-labelledby="login-title">
            <div className="login-panel-heading">
              <span className="login-eyebrow">SECURE WORKSPACE</span>
              <h2 id="login-title">Welcome back</h2>
              <p>Sign in with your FRIDAY AI account.</p>
            </div>

            {error && <div className="login-error" role="alert">{error}</div>}

            <div className={`login-field ${touched.identifier && identifierError ? "has-error" : ""}`}>
              <label htmlFor="login-identifier">Username or email</label>
              <input
                id="login-identifier"
                name="username"
                type="text"
                autoComplete="username"
                value={identifier}
                onChange={(event) => {
                  setIdentifier(event.target.value);
                  setError("");
                }}
                onBlur={() => setTouched((current) => ({ ...current, identifier: true }))}
                aria-invalid={touched.identifier && Boolean(identifierError)}
                aria-describedby="login-identifier-error"
                disabled={loading}
              />
              <p id="login-identifier-error" className="login-field-message">
                {touched.identifier && identifierError}
              </p>
            </div>

            <div className={`login-field ${touched.password && passwordError ? "has-error" : ""}`}>
              <label htmlFor="login-password">Password</label>
              <div className="login-password-input">
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    setError("");
                  }}
                  onBlur={() => setTouched((current) => ({ ...current, password: true }))}
                  aria-invalid={touched.password && Boolean(passwordError)}
                  aria-describedby="login-password-error"
                  disabled={loading}
                />
                <button
                  type="button"
                  className="login-password-toggle"
                  onClick={() => setShowPassword((visible) => !visible)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={loading}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              <p id="login-password-error" className="login-field-message">
                {touched.password && passwordError}
              </p>
            </div>

            <label className="login-remember">
              <input
                type="checkbox"
                checked={remember}
                onChange={(event) => setRemember(event.target.checked)}
                disabled={loading}
              />
              <span>Remember me on this device</span>
            </label>

            <button type="submit" className="login-button" disabled={loading} aria-busy={loading}>
              {loading ? <><span className="login-spinner" aria-hidden="true" /> Signing in…</> : "Sign in"}
            </button>
            <SystemStatus />
          </form>
          <p className="login-security-note">Access is protected by account authentication and role-based permissions.</p>
        </section>
      </div>
    </main>
  );
}
