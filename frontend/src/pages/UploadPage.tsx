import { useState, type FormEvent } from "react";
import { api, DEMO } from "../api";
import { Problem } from "../components/ui";
import type { Channel } from "../types";

export function UploadPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget), text = (k: string) => String(f.get(k) ?? "").trim();
    setBusy(true); setError("");
    try {
      const r = await api.upload({
        external_id: text("external_id"), agent: text("agent"), customer: text("customer"), channel: text("channel") as Channel,
        started_at: new Date(text("started_at")).toISOString(), duration_s: Math.round(Number(text("minutes")) * 60), transcript: text("transcript"),
      });
      location.hash = `#/conversations/${r.id}`;
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }
  return (
    <div className="page narrow"><h1>Add a conversation</h1>
      {DEMO && <p className="note">Uploading is turned off in the demo, which has no server behind it.</p>}
      <form onSubmit={submit} className="form"><fieldset disabled={busy || DEMO}>
        <label>Call or ticket ID<input name="external_id" required maxLength={200} /><small className="muted">Sending the same ID again does not create a copy.</small></label>
        <div className="row"><label>Agent<input name="agent" required /></label><label>Customer<input name="customer" required /></label></div>
        <div className="row"><label>Channel<select name="channel"><option value="call">Call</option><option value="chat">Chat</option><option value="email">Email</option></select></label>
          <label>Started<input name="started_at" type="datetime-local" required /></label><label>Minutes<input name="minutes" type="number" min={0} max={1440} step="any" required /></label></div>
        <label>Transcript<textarea name="transcript" rows={10} required placeholder={"Agent: Hello, how can I help?\nCustomer: …"} /></label>
        <button type="submit" className="primary">{busy ? "Uploading…" : "Upload and analyze"}</button></fieldset></form>
      {error && <Problem message={error} />}
    </div>
  );
}
