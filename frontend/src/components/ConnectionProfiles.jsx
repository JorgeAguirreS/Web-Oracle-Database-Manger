import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import ConfirmAction from "./ConfirmAction.jsx";
import { Loading, Notice } from "./Status.jsx";

export default function ConnectionProfiles({
  session,
  pending,
  onBusy,
  onError,
  onSwitch,
  onUncertain,
  onResolve,
}) {
  const [state, setState] = useState({ loading: true });
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState(null);
  const [label, setLabel] = useState("");
  const [destination, setDestination] = useState(
    session.destination?.id || "default",
  );
  const [target, setTarget] = useState(
    `destination:${session.destination?.id || "default"}`,
  );
  const [deleting, setDeleting] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const alive = useRef(true);
  const running = useRef(false);
  const token = session.csrf_token;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    api
      .profiles(token, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, loading: false });
      })
      .catch((failure) => {
        if (!controller.signal.aborted && !onError(failure))
          setState({ error: failure.message, loading: false });
      });
    return () => controller.abort();
  }, [token, onError, revision]);
  async function operation(action, switching = false) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    onBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
    } catch (failure) {
      if (!alive.current) return;
      if (switching && failure.status === 0) {
        onUncertain();
        return;
      }
      const connectionFailure = [
        "authentication_failed",
        "connect_timeout",
        "initialization_timeout",
        "database_unavailable",
        "identity_error",
      ].includes(failure.code);
      if ((switching && connectionFailure) || !onError(failure))
        setError(
          failure.message +
            (switching && connectionFailure
              ? " Your previous connection is still active."
              : ""),
        );
    } finally {
      running.current = false;
      if (alive.current) {
        setBusy(false);
        onBusy(false);
      }
    }
  }
  function refresh() {
    setState({ loading: true });
    setRevision((value) => value + 1);
  }
  async function save(event) {
    event.preventDefault();
    await operation(async () => {
      await api.saveProfile(
        {
          label,
          destination_id: destination,
          ...(editing ? { revision: editing.revision } : {}),
        },
        token,
        editing?.id,
      );
      setEditing(null);
      setLabel("");
      setMessage("Profile saved.");
      refresh();
    });
  }
  async function connect(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const username = form.elements.switchUsername.value.trim();
    const password = form.elements.switchPassword.value;
    form.elements.switchPassword.value = "";
    const [kind, id] = target.split(":");
    await operation(async () => {
      const connection = await api.switchConnection(
        {
          username,
          password,
          confirmed: true,
          ...(kind === "profile"
            ? {
                profile_id: id,
                profile_revision: state.data.profiles.find((p) => p.id === id)
                  ?.revision,
              }
            : { destination_id: id }),
        },
        token,
      );
      if (alive.current) onSwitch(connection);
    }, true);
  }
  const data = state.data;
  return (
    <section className="tool-page" aria-label="Connection profiles">
      <h1>Connection profiles</h1>
      <p className="muted">
        Profiles contain a label and an approved destination reference. No
        username or password is saved. Profiles are private to your Oracle
        account at this destination.
      </p>
      <p className="info-message">
        Connected to {session.destination?.label || session.user.service}
        {session.profile ? ` using ${session.profile.label}` : ""}. Editing or
        deleting a saved profile does not retarget an active connection.
      </p>
      {state.loading && <Loading>Loading saved profiles…</Loading>}
      {(error || state.error) && <Notice>{error || state.error}</Notice>}
      {message && <p role="status">{message}</p>}
      <button disabled={busy || state.loading} onClick={refresh}>
        Refresh profiles
      </button>
      {data && (
        <>
          <section>
            <h2>Saved profiles</h2>
            {data.profiles.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Profile</th>
                      <th>Destination</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.profiles.map((profile) => (
                      <tr key={profile.id}>
                        <td>{profile.label}</td>
                        <td>
                          {data.destinations.find(
                            (d) => d.id === profile.destination_id,
                          )?.label || "Removed destination"}
                          {!profile.available && " — review required"}
                        </td>
                        <td>
                          <div className="action-row">
                            <button
                              disabled={busy}
                              aria-label={`Edit profile ${profile.label}`}
                              onClick={() => {
                                setEditing(profile);
                                setLabel(profile.label);
                                setDestination(profile.destination_id);
                              }}
                            >
                              Edit
                            </button>
                            <button
                              disabled={busy}
                              aria-label={`Delete profile ${profile.label}`}
                              onClick={() => setDeleting(profile)}
                            >
                              Delete
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>No saved profiles for this account at this destination.</p>
            )}
          </section>
          <form className="profile-form" onSubmit={save}>
            <h2>{editing ? "Edit profile" : "Create profile"}</h2>
            <fieldset disabled={busy || !!deleting}>
              <label htmlFor="profile-label">Profile label</label>
              <input
                id="profile-label"
                value={label}
                maxLength={80}
                required
                onChange={(e) => setLabel(e.target.value)}
              />
              <label htmlFor="profile-destination">Approved destination</label>
              <select
                id="profile-destination"
                value={destination}
                required
                onChange={(e) => setDestination(e.target.value)}
              >
                {!data.destinations.some((d) => d.id === destination) && (
                  <option value="">Select a destination</option>
                )}
                {data.destinations.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.label} · {d.service}
                  </option>
                ))}
              </select>
              <div className="action-row">
                <button className="primary-button" type="submit">
                  Save profile
                </button>
                {editing && (
                  <button
                    type="button"
                    onClick={() => {
                      setEditing(null);
                      setLabel("");
                    }}
                  >
                    Cancel editing
                  </button>
                )}
              </div>
            </fieldset>
          </form>
          <form className="profile-form" onSubmit={connect}>
            <h2>Switch connection</h2>
            <p>
              A new Oracle login is required. On success the old connection
              closes, session tokens rotate, and all previous workspace results
              are cleared. Failed authentication keeps the previous connection.
            </p>
            {pending !== false && (
              <p className="warning-message">
                Resolve or check your transaction before switching.{" "}
                <button type="button" onClick={onResolve}>
                  Open transaction controls
                </button>
              </p>
            )}
            <fieldset disabled={busy || pending !== false || !!deleting}>
              <label htmlFor="switch-target">Connection target</label>
              <select
                id="switch-target"
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              >
                <optgroup label="Approved destinations">
                  {data.destinations.map((d) => (
                    <option key={d.id} value={`destination:${d.id}`}>
                      {d.label} · {d.service}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="My saved profiles">
                  {data.profiles.map((p) => (
                    <option
                      key={p.id}
                      value={`profile:${p.id}`}
                      disabled={!p.available}
                    >
                      {p.label}
                    </option>
                  ))}
                </optgroup>
              </select>
              <label htmlFor="switch-username">New connection username</label>
              <input
                id="switch-username"
                name="switchUsername"
                defaultValue={session.user.username}
                required
                maxLength={130}
                autoComplete="username"
              />
              <label htmlFor="switch-password">New connection password</label>
              <input
                id="switch-password"
                name="switchPassword"
                type="password"
                required
                maxLength={1024}
                autoComplete="current-password"
              />
              <label className="check-label">
                <input type="checkbox" required />I confirm replacing the
                current connection and clearing its workspace.
              </label>
              <button className="primary-button" type="submit">
                {busy ? "Connecting…" : "Authenticate and switch"}
              </button>
            </fieldset>
          </form>
        </>
      )}
      {deleting && (
        <ConfirmAction
          title="Delete saved profile?"
          onCancel={() => setDeleting(null)}
          onConfirm={() => {
            const profile = deleting;
            setDeleting(null);
            operation(async () => {
              await api.deleteProfile(profile, token);
              setMessage("Profile deleted. Active connections are unchanged.");
              if (editing?.id === profile.id) {
                setEditing(null);
                setLabel("");
              }
              setTarget(`destination:${session.destination?.id || "default"}`);
              refresh();
            });
          }}
        >
          <p>
            Delete {deleting.label}? This removes only the saved bookmark. It
            does not change Oracle objects or close existing connections.
          </p>
        </ConfirmAction>
      )}
    </section>
  );
}
