import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import "../../styles/login.css";

const BOOT_LINES = [
  "FRIDAY AI CORE INITIALIZING...",
  "ESTABLISHING SECURE CONNECTION...",
  "VERIFYING AUTHENTICATION SERVICE...",
  "SECURITY PROTOCOLS READY...",
  "AWAITING AUTHORIZED USER...",
];

const ROLE_ROUTES = {
  ADMINISTRATOR: "/admin",
  SECURITY_ANALYST: "/analyst",
};

function UserIcon() {
  return (
    <svg className="login-input-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c1-4.5 4.5-6 8-6s7 1.5 8 6" />
    </svg>
  );
}

function LockIcon() {
  return (
    <svg className="login-input-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <rect x="4" y="10" width="16" height="11" rx="2" />
      <path d="M8 10V7a4 4 0 0 1 8 0v3" />
    </svg>
  );
}

function EyeIcon({ hidden }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" />
      <circle cx="12" cy="12" r="3" />
      {hidden && <path d="M3 3l18 18" />}
    </svg>
  );
}

function ParticleField() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return undefined;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    let width = 0;
    let height = 0;
    let animationFrame = 0;
    let particles = [];

    function resize() {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = width * pixelRatio;
      canvas.height = height * pixelRatio;
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      particles = Array.from({ length: width < 700 ? 28 : 80 }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        radius: Math.random() * 1.2 + 0.4,
        velocityX: (Math.random() - 0.5) * 0.25,
        velocityY: -Math.random() * 0.4 - 0.1,
        alpha: Math.random() * 0.5 + 0.2,
      }));
      draw();
    }

    function draw() {
      context.clearRect(0, 0, width, height);
      particles.forEach((particle) => {
        if (!reducedMotion) {
          particle.x += particle.velocityX;
          particle.y += particle.velocityY;
          if (particle.y < -5) {
            particle.y = height + 5;
            particle.x = Math.random() * width;
          }
          if (particle.x < -5) particle.x = width + 5;
          if (particle.x > width + 5) particle.x = -5;
        }

        context.beginPath();
        context.fillStyle = `rgba(0, 229, 255, ${particle.alpha})`;
        context.shadowColor = "#00e5ff";
        context.shadowBlur = 8;
        context.arc(particle.x, particle.y, particle.radius, 0, Math.PI * 2);
        context.fill();
      });
      context.shadowBlur = 0;
      if (!reducedMotion) animationFrame = window.requestAnimationFrame(draw);
    }

    resize();
    window.addEventListener("resize", resize);
    return () => {
      window.cancelAnimationFrame(animationFrame);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={canvasRef} className="login-particles" aria-hidden="true" />;
}

function AICore() {
  const ticks = useMemo(
    () => Array.from({ length: 60 }, (_, index) => {
      const angle = (index / 60) * Math.PI * 2;
      const major = index % 5 === 0;
      const innerRadius = major ? 156 : 161;
      return {
        key: index,
        x1: 200 + Math.cos(angle) * 168,
        y1: 200 + Math.sin(angle) * 168,
        x2: 200 + Math.cos(angle) * innerRadius,
        y2: 200 + Math.sin(angle) * innerRadius,
        major,
      };
    }),
    [],
  );

  return (
    <svg viewBox="0 0 400 400" role="img" aria-label="FRIDAY AI holographic core">
      <defs>
        <radialGradient id="friday-core-glow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#bff9ff" stopOpacity="0.95" />
          <stop offset="40%" stopColor="#00e5ff" stopOpacity="0.55" />
          <stop offset="100%" stopColor="#0070ff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <g className="login-ring login-ring-one">
        <circle cx="200" cy="200" r="190" fill="none" stroke="#00e5ff" strokeOpacity=".5" strokeWidth="1.5" strokeDasharray="6 10" />
      </g>
      <g className="login-ring login-ring-two">
        {ticks.map((tick) => (
          <line
            key={tick.key}
            x1={tick.x1}
            y1={tick.y1}
            x2={tick.x2}
            y2={tick.y2}
            stroke="#00e5ff"
            strokeOpacity={tick.major ? 0.9 : 0.4}
            strokeWidth={tick.major ? 2 : 1}
          />
        ))}
      </g>
      <g className="login-ring login-ring-three">
        <circle cx="200" cy="200" r="140" fill="none" stroke="#1ea7ff" strokeWidth="4" strokeDasharray="120 60 40 80" />
      </g>
      <g className="login-ring login-ring-four">
        <circle cx="200" cy="200" r="116" fill="none" stroke="#00e5ff" strokeWidth="1.5" strokeDasharray="2 7" />
      </g>
      <g className="login-ring login-ring-five">
        <circle cx="200" cy="200" r="100" fill="none" stroke="#00e5ff" strokeOpacity=".35" />
        <circle cx="200" cy="100" r="5" fill="#00e5ff" />
        <circle cx="300" cy="200" r="3" fill="#7ff3ff" />
        <circle cx="130" cy="270" r="4" fill="#1ea7ff" />
      </g>
      <circle className="login-core-glow" cx="200" cy="200" r="82" fill="url(#friday-core-glow)" />
      <g className="login-core-mark" fill="none" stroke="#eaffff" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round">
        <polygon points="200,160 235,180 235,220 200,240 165,220 165,180" />
        <path d="M188 218v-36h26m-26 17h20" />
      </g>
    </svg>
  );
}

function Terminal({ reducedMotion }) {
  const [lines, setLines] = useState(reducedMotion ? BOOT_LINES : []);
  const [typing, setTyping] = useState("");

  useEffect(() => {
    if (reducedMotion) return undefined;
    let lineIndex = 0;
    let characterIndex = 0;
    const interval = window.setInterval(() => {
      if (lineIndex >= BOOT_LINES.length) {
        window.clearInterval(interval);
        setTyping("");
        return;
      }

      characterIndex += 1;
      setTyping(BOOT_LINES[lineIndex].slice(0, characterIndex));
      if (characterIndex >= BOOT_LINES[lineIndex].length) {
        setLines((current) => [...current, BOOT_LINES[lineIndex]]);
        setTyping("");
        lineIndex += 1;
        characterIndex = 0;
      }
    }, 28);
    return () => window.clearInterval(interval);
  }, [reducedMotion]);

  return (
    <div className="login-terminal" aria-hidden="true">
      <header>INTERFACE INITIALIZATION — DECORATIVE DISPLAY</header>
      {lines.map((line, index) => <div key={`${index}-${line}`}>&gt; {line}</div>)}
      {typing && <div className="login-terminal-caret">&gt; {typing}</div>}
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
        if (!active) return;
        setStatus({
          api: response.ok && data.status === "ok" ? "ok" : "down",
          database: response.ok && data.database === "connected" ? "ok" : "down",
        });
      } catch (error) {
        if (active && error.name !== "AbortError") {
          setStatus({ api: "down", database: "down" });
        }
      }
    }

    checkStatus();
    const interval = window.setInterval(checkStatus, 20000);
    return () => {
      active = false;
      window.clearInterval(interval);
      controller?.abort();
    };
  }, []);

  const services = [
    { key: "api", label: "BACKEND API" },
    { key: "database", label: "DATABASE CONNECTION" },
  ];

  return (
    <section className="login-status-panel" aria-label="System status" aria-live="polite">
      <h3>SYSTEM STATUS</h3>
      <div className="login-status-row">
        <span>FRIDAY AI INTERFACE</span>
        <b className="status-ok"><i />READY</b>
      </div>
      {services.map((service) => {
        const state = status[service.key];
        const label = state === "checking" ? "CHECKING" : state === "ok" ? "CONNECTED" : "DISCONNECTED";
        return (
          <div className={`login-status-row status-${state}`} key={service.key}>
            <span>{service.label}</span>
            <b><i />{label}</b>
          </div>
        );
      })}
    </section>
  );
}

export default function LoginPage() {
  const navigate = useNavigate();
  const { setUser, setCsrfToken } = useAuth();
  const reducedMotion = useMemo(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    [],
  );
  const [stage, setStage] = useState(reducedMotion ? 5 : 0);
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(false);
  const [touched, setTouched] = useState({ identifier: false, password: false });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [granted, setGranted] = useState(false);
  const submitLock = useRef(false);
  const timers = useRef([]);

  useEffect(() => {
    if (reducedMotion) return undefined;
    const stages = [150, 450, 800, 1150, 1500];
    stages.forEach((delay, index) => {
      timers.current.push(window.setTimeout(() => setStage(index + 1), delay));
    });
    const skipBoot = () => setStage(5);
    window.addEventListener("keydown", skipBoot, { once: true });
    window.addEventListener("pointerdown", skipBoot, { once: true });
    return () => {
      timers.current.forEach(window.clearTimeout);
      window.removeEventListener("keydown", skipBoot);
      window.removeEventListener("pointerdown", skipBoot);
    };
  }, [reducedMotion]);

  useEffect(
    () => () => timers.current.forEach(window.clearTimeout),
    [],
  );

  const identifierError = !identifier.trim()
    ? "Username or email is required."
    : identifier.includes("@") && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(identifier.trim())
      ? "Enter a valid email address."
      : identifier.trim().length < 3
        ? "Must be at least 3 characters."
        : "";
  const passwordError = password ? "" : "Password is required.";

  const handleSubmit = useCallback(async (event) => {
    event.preventDefault();
    if (submitLock.current || loading) return;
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
        body: JSON.stringify({
          username: identifier.trim(),
          password,
          remember,
        }),
      });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        if (response.status === 429) {
          setError("Too many attempts. Please wait a moment and try again.");
        } else if (response.status >= 500) {
          setError("Server error. Please try again shortly.");
        } else {
          setError(data.error || "Invalid username or password.");
        }
        submitLock.current = false;
        setLoading(false);
        return;
      }

      const user = data.user;
      const route = ROLE_ROUTES[user?.role];
      if (!user || !route || !data.csrf_token) {
        setError("Your account role could not be verified. Contact your administrator.");
        submitLock.current = false;
        setLoading(false);
        return;
      }

      setUser(user);
      setCsrfToken(data.csrf_token);
      setGranted(true);
      timers.current.push(window.setTimeout(() => {
        navigate(route, { replace: true });
      }, 1200));
    } catch {
      setError("Cannot reach the server. Check your connection and try again.");
      submitLock.current = false;
      setLoading(false);
    }
  }, [
    identifier,
    identifierError,
    loading,
    navigate,
    password,
    passwordError,
    remember,
    setCsrfToken,
    setUser,
  ]);

  return (
    <main className={`login-screen stage-${stage}`}>
      <div className="login-glow" aria-hidden="true" />
      <div className="login-glow login-glow-secondary" aria-hidden="true" />
      <div className="login-circuit" aria-hidden="true" />
      <div className="login-floor" aria-hidden="true" />
      <ParticleField />
      <div className="login-trail trail-one" aria-hidden="true" />
      <div className="login-trail trail-two" aria-hidden="true" />
      <div className="login-trail trail-three" aria-hidden="true" />
      <div className="login-scan" aria-hidden="true" />
      <div className="login-lines" aria-hidden="true" />

      <div className="login-layout">
        <section className="login-brand-column" aria-label="FRIDAY AI">
          <div className="login-core">
            <AICore />
          </div>
          <div className="login-brand">
            <h1>FRIDAY AI</h1>
            <p>ADVANCED CYBER DEFENCE SYSTEM</p>
            <small>FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT</small>
          </div>
          <Terminal reducedMotion={reducedMotion} />
        </section>

        <section className="login-access-column" aria-label="Secure sign in" aria-hidden={stage < 5}>
          <form className="login-panel" onSubmit={handleSubmit} noValidate aria-labelledby="login-title">
            <h2 id="login-title">WELCOME BACK</h2>
            <p className="login-subtitle">AUTHENTICATE TO ACCESS FRIDAY AI</p>
            <div className="login-separator" />

            {error && <div className="login-error" role="alert">{error}</div>}

            <div className={`login-field ${touched.identifier && identifierError ? "has-error" : ""}`}>
              <UserIcon />
              <input
                id="login-identifier"
                name="username"
                type="text"
                placeholder=" "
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
              <label htmlFor="login-identifier">Username / Email</label>
              <p id="login-identifier-error" className="login-field-message" role={touched.identifier && identifierError ? "alert" : undefined}>
                {touched.identifier && identifierError}
              </p>
            </div>

            <div className={`login-field ${touched.password && passwordError ? "has-error" : ""}`}>
              <LockIcon />
              <input
                id="login-password"
                name="password"
                type={showPassword ? "text" : "password"}
                placeholder=" "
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
              <label htmlFor="login-password">Password</label>
              <button
                type="button"
                className="login-password-toggle"
                onClick={() => setShowPassword((visible) => !visible)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                disabled={loading}
              >
                <EyeIcon hidden={!showPassword} />
              </button>
              <p id="login-password-error" className="login-field-message" role={touched.password && passwordError ? "alert" : undefined}>
                {touched.password && passwordError}
              </p>
            </div>

            <div className="login-options">
              <label className="login-remember">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(event) => setRemember(event.target.checked)}
                  disabled={loading}
                />
                <span className="login-checkbox" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3">
                    <path d="m5 12 5 5 9-10" />
                  </svg>
                </span>
                REMEMBER ME
              </label>
              <span className="login-forgot" title="Password reset is not enabled yet">
                FORGOT PASSWORD?
              </span>
            </div>

            <button type="submit" className="login-button" disabled={loading} aria-busy={loading}>
              {loading ? (
                <>
                  <span className="login-spinner" aria-hidden="true" />
                  AUTHENTICATING
                </>
              ) : "LOGIN"}
            </button>
          </form>

          <SystemStatus />
        </section>
      </div>

      {granted && (
        <div className="login-granted" role="status" aria-live="assertive">
          <div>
            <svg viewBox="0 0 100 100" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="50" cy="50" r="44" />
              <path d="m30 52 14 14 27-31" />
            </svg>
            <h2>ACCESS GRANTED</h2>
            <p>LOADING YOUR DASHBOARD...</p>
          </div>
        </div>
      )}
    </main>
  );
}
