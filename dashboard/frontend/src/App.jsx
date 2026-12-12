import { useEffect, useMemo, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthContext, useAuth } from "./auth/AuthContext";
import { io } from "socket.io-client";
import LoginPage from "./features/auth/LoginPage";
import DashboardShell from "./features/dashboard/DashboardShell";
import "./styles/global.css";

export default function App() {
  const [user, setUser] = useState(null);
  const [csrfToken, setCsrfToken] = useState("");
  const [checkingSession, setCheckingSession] = useState(true);
  const [realtimeEventCount, setRealtimeEventCount] = useState(0);
  const [realtimeSocket, setRealtimeSocket] = useState(null);

  useEffect(() => {
    let active = true;

    async function restoreSession() {
      try {
        const response = await fetch("/api/auth/me", {
          credentials: "include",
        });
        if (response.ok) {
          const data = await response.json();
          if (active) {
            setUser(data.user);
            setCsrfToken(data.csrf_token);
          }
        }
      } catch {
        // The login page remains the secure default when the backend is unavailable.
      } finally {
        if (active) {
          setCheckingSession(false);
        }
      }
    }

    restoreSession();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!user) {
      setRealtimeSocket(null);
      return undefined;
    }

    const socket = io({ withCredentials: true });
    setRealtimeSocket(socket);
    socket.on("friday:event", () => {
      setRealtimeEventCount((count) => count + 1);
    });
    socket.on("connect", () => {
      setRealtimeEventCount((count) => count + 1);
    });

    return () => {
      socket.disconnect();
      setRealtimeSocket((current) => current === socket ? null : current);
    };
  }, [user]);

  const authValue = useMemo(
    () => ({
      user,
      csrfToken,
      setUser,
      setCsrfToken,
      checkingSession,
      realtimeEventCount,
      realtimeSocket,
    }),
    [user, csrfToken, checkingSession, realtimeEventCount, realtimeSocket],
  );

  if (checkingSession) {
    return <SessionLoader />;
  }

  return (
    <AuthContext.Provider value={authValue}>
      <Routes>
        <Route
          path="/login"
          element={
            user ? (
              <Navigate
                to={user.role === "ADMINISTRATOR" ? "/admin" : "/analyst"}
                replace
              />
            ) : (
              <LoginPage />
            )
          }
        />
        <Route
          path="/admin/*"
          element={
            <ProtectedRole role="ADMINISTRATOR">
              <DashboardShell role="ADMINISTRATOR" />
            </ProtectedRole>
          }
        />
        <Route
          path="/analyst/*"
          element={
            <ProtectedRole role="SECURITY_ANALYST">
              <DashboardShell role="SECURITY_ANALYST" />
            </ProtectedRole>
          }
        />
        <Route
          path="*"
          element={
            <Navigate
              to={
                user
                  ? user.role === "ADMINISTRATOR"
                    ? "/admin"
                    : "/analyst"
                  : "/login"
              }
              replace
            />
          }
        />
      </Routes>
    </AuthContext.Provider>
  );
}

function ProtectedRole({ role, children }) {
  const { user, checkingSession } = useAuth();

  if (checkingSession) {
    return <SessionLoader />;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (user.role !== role) {
    return (
      <Navigate
        to={user.role === "ADMINISTRATOR" ? "/admin" : "/analyst"}
        replace
      />
    );
  }
  return children;
}

function SessionLoader() {
  return (
    <main className="foundation session-loader" aria-label="Checking session">
      <div className="ambient-grid" aria-hidden="true" />
      <div className="session-core" role="status">
        <span className="session-ring" aria-hidden="true" />
        <p>Initializing secure session</p>
      </div>
    </main>
  );
}
