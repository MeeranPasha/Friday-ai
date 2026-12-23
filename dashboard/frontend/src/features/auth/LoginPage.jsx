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
    <svg className="login-network-illustration" viewBox="0 0 520 340" role="img" aria-label="Connected network devices">
      <path d="M92 180 215 92l112 94 98-78M92 180l120 91 115-85 98 50M215 92l-3 179m115-85 98 50" />
      <circle cx="92" cy="180" r="20" />
      <circle cx="215" cy="92" r="24" />
      <circle cx="327" cy="186" r="22" />
      <circle cx="425" cy="108" r="18" />
      <circle cx="212" cy="271" r="17" />
      <circle cx="425" cy="236" r="19" />
      <path className="login-network-core" d="M205 86h20v12h-20zM319 180h16v12h-16z" />
      <text x="92" y="221" textAnchor="middle">EDGE</text>
      <text x="215" y="137" textAnchor="middle">ROUTER</text>
      <text x="327" y="231" textAnchor="middle">SWITCH</text>
      <text x="425" y="148" textAnchor="middle">SERVER</text>
    </svg>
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
    <main className="login-screen">
      <div className="login-layout">
        <section className="login-brand-column" aria-label="FRIDAY AI">
          <div className="login-brand" aria-label="FRIDAY AI">
            <svg viewBox="0 0 44 44" role="img" aria-label="FRIDAY AI">
              <rect x="2" y="2" width="40" height="40" rx="12" />
              <path d="M14 31V13h17M14 22h13" />
              <circle cx="31" cy="30" r="2" />
            </svg>
            <span>FRIDAY <b>AI</b></span>
          </div>
          <div className="login-brand-copy">
            <span className="login-eyebrow">NETWORK OPERATIONS PLATFORM</span>
            <h1>Clarity across your network.</h1>
            <p>Design network topologies, monitor simulated component health, and investigate incidents from one workspace.</p>
          </div>
          <NetworkIllustration />
          <p className="login-illustration-caption">FRIDAY’s internal network model · no external simulator required</p>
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
