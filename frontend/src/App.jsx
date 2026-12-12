import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import Explorer from "./components/Explorer.jsx";
import Login from "./components/Login.jsx";
import { Brand, Loading, Notice } from "./components/Status.jsx";

export default function App() {
  const [state, setState] = useState({ phase: "loading" });
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([api.health(controller.signal), api.config(controller.signal)])
      .then(async ([, config]) => {
        // Load server budgets before any authenticated request, including restoration.
        const session = await api.me(controller.signal).catch((error) => {
          if (error.status === 401) return null;
          throw error;
        });
        if (!controller.signal.aborted)
          setState({ phase: session ? "connected" : "login", config, session });
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          setState({ phase: "error", error: error.message });
      });
    return () => controller.abort();
  }, [revision]);

  const onSessionError = useCallback((error) => {
    if (error.code === "session_changed") {
      setState({ phase: "error", error: error.message });
      return true;
    }
    if (
      error.status === 401 ||
      ["query_timeout", "database_error"].includes(error.code)
    ) {
      setState((current) => ({
        ...current,
        phase: "login",
        session: null,
        message: error.message,
      }));
      return true;
    }
    return false;
  }, []);

  async function logout() {
    setState((current) => ({ ...current, phase: "logout", message: "" }));
    try {
      await api.logout(state.session.csrf_token);
      setState((current) => ({
        ...current,
        phase: "login",
        session: null,
        message: "You have been logged out.",
      }));
    } catch (error) {
      if (!onSessionError(error))
        setState((current) => ({
          ...current,
          phase: "logout-error",
          message: error.message,
        }));
    }
  }

  if (state.phase === "loading" || state.phase === "logout") {
    return (
      <main className="status-page">
        <Brand />
        <Loading>
          {state.phase === "logout"
            ? "Closing your Oracle session…"
            : "Opening your workspace…"}
        </Loading>
      </main>
    );
  }
  if (state.phase === "error" || state.phase === "logout-error") {
    return (
      <main className="status-page">
        <Brand />
        <Notice>{state.error || state.message}</Notice>
        <button
          onClick={() => {
            setState({ phase: "loading" });
            setRevision((value) => value + 1);
          }}
        >
          Retry connection check
        </button>
        {state.phase === "logout-error" && (
          <button onClick={logout}>Retry log out</button>
        )}
      </main>
    );
  }
  if (state.phase === "login") {
    return (
      <Login
        config={state.config}
        message={state.message}
        onLogin={(session) =>
          setState((current) => ({
            ...current,
            phase: "connected",
            session,
            message: "",
          }))
        }
      />
    );
  }
  return (
    <Explorer
      key={state.session.csrf_token}
      session={state.session}
      onLogout={logout}
      onSessionError={onSessionError}
      message={state.message}
      onSwitch={(session) =>
        setState((current) => ({
          ...current,
          session,
          message: "Connection switched. The previous workspace was cleared.",
        }))
      }
      onUncertainSwitch={() =>
        setState({
          phase: "error",
          error:
            "The connection switch outcome is unknown. Recheck the connection before retrying.",
        })
      }
    />
  );
}
