import { useEffect, useState } from "react";
import { DEMO, loadSession, saveSession } from "./api";
import { ConversationPage } from "./pages/ConversationPage";
import { ConversationsPage } from "./pages/ConversationsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { UploadPage } from "./pages/UploadPage";
import type { Session } from "./types";

function useRoute(): string[] {
  const read = () => location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const change = () => { setRoute(read()); window.scrollTo(0, 0); };
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return route;
}

export function App() {
  const [session, setSession] = useState<Session | null>(loadSession);
  const [section = "overview", id] = useRoute();
  const change = (s: Session | null) => { saveSession(s); setSession(s); };
  if (!session) return <LoginPage onLogin={change} />;
  const tab = (key: string, label: string) => <a href={`#/${key}`} aria-current={section === key ? "page" : undefined}>{label}</a>;
  return (
    <>
      {DEMO && <p className="demo-bar">Demo with made-up conversations. The analysis was produced by Earshot's own pipeline using its offline rules.</p>}
      <header className="top"><a className="brand" href="#/overview">Earshot</a>
        <nav aria-label="Main">{tab("overview", "Overview")}{tab("conversations", "Conversations")}{session.role !== "agent" && tab("upload", "Add")}</nav>
        <div className="who-am-i"><span>{session.tenant}</span>{!DEMO && <button type="button" className="link" onClick={() => change(null)}>Sign out</button>}</div></header>
      <main>{section === "conversations" ? (id ? <ConversationPage id={id} /> : <ConversationsPage />)
        : section === "upload" ? <UploadPage /> : <DashboardPage />}</main>
    </>
  );
}
