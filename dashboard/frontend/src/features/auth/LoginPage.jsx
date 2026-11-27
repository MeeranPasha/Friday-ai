import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import "../../styles/login.css";

export default function LoginPage() {
  const navigate = useNavigate();
  const { setUser, setCsrfToken } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setLoading(true);

    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ username, password, remember }),
      });
      const data = await response.json();

      if (!response.ok) {
        setError(data.error || "Unable to sign in.");
        return;
      }

      setUser(data.user);
      setCsrfToken(data.csrf_token);
      navigate(
        data.user.role === "ADMINISTRATOR" ? "/admin" : "/analyst",
        { replace: true },
      );
    } catch {
      setError("The authentication service is unavailable.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login-screen">
      <div className="login-grid" aria-hidden="true" />
      <div className="login-orbit orbit-one" aria-hidden="true" />
      <div className="login-orbit orbit-two" aria-hidden="true" />

      <section className="login-panel" aria-labelledby="login-title">
        <div className="login-identity" aria-hidden="true">
          <span className="login-identity-ring" />
          <span className="login-identity-core" />
        </div>

        <header className="login-heading">
          <p className="login-kicker">SECURE NETWORK OPERATIONS ACCESS</p>
          <h1 id="login-title">FRIDAY AI</h1>
          <p>FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT</p>
        </header>

        <form className="login-form" onSubmit={handleSubmit} noValidate>
          <label htmlFor="username">Username or email</label>
          <div className="login-field">
            <span aria-hidden="true">ID</span>
            <input
              id="username"
              name="username"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              disabled={loading}
              required
            />
          </div>

          <label htmlFor="password">Password</label>
          <div className="login-field">
            <span aria-hidden="true">PW</span>
            <input
              id="password"
              name="password"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={loading}
              required
            />
            <button
              className="password-toggle"
              type="button"
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
              onClick={() => setShowPassword((visible) => !visible)}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>

          <div className="login-options">
            <label className="remember-option">
              <input
                type="checkbox"
                checked={remember}
                onChange={(event) => setRemember(event.target.checked)}
                disabled={loading}
              />
              <span>Remember me</span>
            </label>
            <span className="forgot-label" title="Password reset is not enabled yet">
              Forgot password
            </span>
          </div>

          {error && (
            <div className="login-error" role="alert" aria-live="assertive">
              {error}
            </div>
          )}

          <button className="login-button" type="submit" disabled={loading}>
            {loading ? (
              <>
                <span className="button-spinner" aria-hidden="true" />
                Authenticating
              </>
            ) : (
              "Initialize Session"
            )}
          </button>
        </form>

        <div className="login-status" aria-label="Authentication system status">
          <span className="status-dot" />
          Authentication gateway ready
        </div>
      </section>
    </main>
  );
}
