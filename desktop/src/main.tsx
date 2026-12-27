import { StrictMode, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./api";
import type { Change, CheckReport, Harness, Preview, Profile, ScanReport } from "./api";
import "./style.css";

type Page = "Apply profile" | "Profiles" | "Project checks";

function Banner({ children, error = false }: { children: ReactNode; error?: boolean }) {
  return <div className={error ? "banner error" : "banner"} role={error ? "alert" : "status"}>{children}</div>;
}

function ChangePreview({ change }: { change: Change }) {
  let operation = "Already applied";
  if (change.migration) operation = "Remove previous managed block";
  else if (change.kind === "selector") operation = change.changed
    ? "Select StyleForge output style in Claude Code settings"
    : "StyleForge output style already selected";
  else if (change.kind === "opencode-instructions") operation = change.changed
    ? "Register StyleForge instruction file in OpenCode config"
    : "StyleForge instruction file already registered";
  else if (change.kind === "codex-developer-instructions") operation = change.changed
    ? "Update Codex developer_instructions in config.toml"
    : "Codex developer_instructions already up to date";
  else if (change.changed) operation = change.exists ? "Update instruction file" : "Create instruction file";
  return <details open={change.changed}>
    <summary>{change.name} · {operation}</summary>
    {change.diff && <pre>{change.diff.trimEnd().split("\n").map((line, index) => {
      const style = line.startsWith("+++") || line.startsWith("---") ? "diff-file" :
        line.startsWith("+") ? "diff-add" : line.startsWith("-") ? "diff-remove" : undefined;
      return <span className={style} key={index}>{line}{"\n"}</span>;
    })}</pre>}
  </details>;
}

function ApplyPage({ profiles, harnesses, refresh }: {
  profiles: Profile[];
  harnesses: Harness[];
  refresh: () => Promise<void>;
}) {
  const [profile, setProfile] = useState("product-builder");
  const [selected, setSelected] = useState<string[]>([]);
  const [selectClaude, setSelectClaude] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [scans, setScans] = useState<ScanReport[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const resultsRef = useRef<HTMLElement>(null);
  const detected = harnesses.filter((harness) => harness.detected);
  const chosenProfile = profiles.find((item) => item.slug === profile);
  const claudeSelected = selected.includes("claude");

  useEffect(() => {
    resultsRef.current?.scrollIntoView({ block: "nearest" });
  }, [preview, scans]);

  function reset() {
    setPreview(null);
    setScans(null);
    setError("");
    setNotice("");
  }

  async function act(action: "preview" | "apply" | "scan") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (action === "preview") {
        setPreview(null);
        setPreview(await api.preview(profile, selected, selectClaude));
      } else if (action === "scan") {
        setScans(null);
        setScans(await api.scan(selected));
      } else if (preview) {
        const result = await api.apply(profile, selected, preview.token, selectClaude);
        setPreview(null);
        const applied = result.results.filter((row) =>
          row.action === "applied" || row.action === "migrated-legacy" ||
          row.action === "registered" || row.action === "configured");
        const selectedStyle = result.results.some((row) => row.action === "selected");
        if (applied.length) {
          const names = [...new Set(applied.map((row) => row.name))];
          setNotice(`Applied ${chosenProfile?.name ?? profile} to ${names.join(", ")}. Backups saved.` +
            (selectedStyle ? " StyleForge output style selected globally in Claude Code; restart Claude Code to pick it up." : ""));
        } else if (selectedStyle) {
          setNotice("Selected the StyleForge output style globally in Claude Code; restart Claude Code to pick it up.");
        } else {
          setNotice("Nothing was changed.");
        }
        await refresh();
      }
    } catch (failure) {
      if (action === "apply") setPreview(null);
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <header className="page-header">
      <h1>Apply profile</h1>
      <p>Choose a profile and review its changes before updating your agents.</p>
    </header>
    {error && <Banner error>{error}</Banner>}
    {notice && <Banner>{notice}</Banner>}
    <section className="panel profile-picker">
      <div><h2><label htmlFor="profile">Profile</label></h2><p>{chosenProfile?.description}</p></div>
      <select id="profile" value={profile} disabled={busy} onChange={(event) => {
        setProfile(event.target.value);
        reset();
      }}>
        {profiles.map((item) => <option key={item.slug} value={item.slug}>{item.name}</option>)}
      </select>
    </section>
    <section className="panel">
      <div className="section-heading">
        <div><h2>Agent harnesses</h2><p>{detected.length} detected · {selected.length} selected</p></div>
        <button disabled={busy || detected.length === 0} onClick={() => {
          setSelected(selected.length === detected.length ? [] : detected.map((item) => item.harness));
          reset();
        }}>{selected.length > 0 && selected.length === detected.length ? "Clear selection" : "Select all"}</button>
      </div>
      {detected.length === 0 && <div className="empty">No supported agent harnesses were detected.</div>}
      {detected.length > 0 && <div className="harness-list">
        {detected.map((harness) => <label className="harness" key={harness.harness}>
          <input type="checkbox" checked={selected.includes(harness.harness)} disabled={busy}
            onChange={(event) => {
              setSelected(event.target.checked ? [...selected, harness.harness] :
                selected.filter((id) => id !== harness.harness));
              reset();
            }} />
          <span className="harness-main"><strong>{harness.name}</strong><code title={harness.path}>{harness.path}</code></span>
          <span className="harness-state">{harness.drift ? "Profile changed outside StyleForge" :
            profiles.find((item) => item.slug === harness.applied_profile)?.name ?? "No profile applied"}
            <small>{harness.channel}{harness.pickup === "provisional" ? " · provisional pickup" : ""}{harness.selector
              ? (harness.selector.selected ? " · selected globally" : " · not selected globally") : ""}</small></span>
        </label>)}
      </div>}
      {claudeSelected && <label className="inline">
        <input type="checkbox" checked={selectClaude} disabled={busy} onChange={(event) => {
          setSelectClaude(event.target.checked);
          reset();
        }} /> Also select the StyleForge output style globally in Claude Code (takes effect after restarting Claude Code)
      </label>}
      <footer className="actions">
        {detected.length > 0 && selected.length === 0 && <p className="action-hint">Select a harness to preview changes.</p>}
        <button disabled={busy || !selected.length} onClick={() => void act("scan")}>Scan instructions</button>
        <button className={preview ? undefined : "primary"} disabled={busy || !selected.length} onClick={() => void act("preview")}>
          Preview changes
        </button>
      </footer>
    </section>
    {preview && <section className="panel results" ref={resultsRef} aria-label="Change preview">
      <div className="section-heading"><div><h2>Change preview</h2><p>StyleForge backs up each instruction file before writing.</p></div></div>
      {preview.results.map((item) => <ChangePreview key={item.path} change={item} />)}
      {preview.warnings && preview.warnings.some((item) => item.findings.length > 0) && <div className="detail">
        <strong>Advisory findings in existing instructions</strong>
        {preview.warnings.flatMap((item) => item.findings.map((finding, index) =>
          <div className="finding" key={`${item.harness}-${index}`}>
            <strong>{finding.message}</strong>
            {finding.locations.map(({ path, line }) => <code key={`${path}:${line}`}>{path}{line > 0 ? `:${line}` : ""}</code>)}
          </div>))}
      </div>}
      {preview.results.some((item) => item.changed) && <footer className="actions">
        <button className="primary" disabled={busy} onClick={() => void act("apply")}>Apply changes</button>
      </footer>}
    </section>}
    {scans && <section className="panel results" ref={preview ? undefined : resultsRef} aria-label="Instruction scan">
      <div className="section-heading"><div><h2>Instruction scan</h2><p>Advisory checks for budget, repeated text, and candidate conflicts.</p></div></div>
      {scans.map((item) => <details key={item.harness} open>
        <summary>{item.name} · {item.channel} · {item.findings.length} findings</summary>
        {!item.files.length && <p className="detail">No instruction file found.</p>}
        {item.files.map((file) => <p className="detail" key={file.path}><code>{file.path}</code> · {file.lines} lines</p>)}
        {item.findings.map((finding, index) => <div className="finding" key={index}>
          <strong>{finding.message}</strong>
          {finding.locations.map(({ path, line }) => <code key={`${path}:${line}`}>{path}{line > 0 ? `:${line}` : ""}</code>)}
        </div>)}
      </details>)}
    </section>}
  </>;
}

function ProfilesPage({ profiles, refresh }: { profiles: Profile[]; refresh: () => Promise<void> }) {
  const [profile, setProfile] = useState<Partial<Profile> | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  function edit(item: Partial<Profile>) {
    setProfile(item);
    setNotice("");
    setError("");
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!profile) return;
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const saved = await api.saveProfile(profile);
      await refresh();
      setNotice(`Saved ${saved.name}.`);
      setProfile(null);
    } catch (failure) {
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <header className="page-header heading-with-action"><div><h1>Profiles</h1>
      <p>Manage the instructions you apply to your agents.</p></div>
      <button className="primary" disabled={busy} onClick={() => edit({})}>New profile</button>
    </header>
    {notice && <Banner>{notice}</Banner>}
    {error && <Banner error>{error}</Banner>}
    {profile ? <form className="panel edit-form" onSubmit={(event) => void save(event)}>
      <h2>{profile.slug ? "Edit profile" : "New profile"}</h2>
      <label>Name<input required value={profile.name ?? ""} disabled={busy}
        onChange={(event) => setProfile({ ...profile, name: event.target.value })} /></label>
      <label>Description<input value={profile.description ?? ""} disabled={busy}
        onChange={(event) => setProfile({ ...profile, description: event.target.value })} /></label>
      <label>Additional instructions<textarea rows={7} value={profile.custom_instructions ?? ""} disabled={busy}
        onChange={(event) => setProfile({ ...profile, custom_instructions: event.target.value })} /></label>
      <div className="actions"><button type="button" disabled={busy} onClick={() => setProfile(null)}>Cancel</button>
        <button className="primary" disabled={busy}>Save profile</button></div>
    </form> : <div className="profile-grid">{profiles.map((item) => <button className="profile-card" key={item.slug}
      onClick={() => edit(item)}><strong>{item.name}</strong><span>{item.description}</span></button>)}</div>}
  </>;
}

function ChecksPage() {
  const [path, setPath] = useState("");
  const [staged, setStaged] = useState(false);
  const [status, setStatus] = useState(true);
  const [report, setReport] = useState<CheckReport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function check(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setReport(null);
    setError("");
    try {
      setReport(await api.check(path.trim(), staged, status));
    } catch (failure) {
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <header className="page-header"><h1>Project checks</h1><p>Scan added Git lines and validate the structure of STATUS.md.</p></header>
    <form className="panel edit-form" onSubmit={(event) => void check(event)}>
      <label>Repository path
        <input placeholder="/path/to/repository" required spellCheck={false} value={path} disabled={busy}
          onChange={(event) => { setPath(event.target.value); setReport(null); }} /></label>
      <label className="inline"><input type="checkbox" checked={staged} disabled={busy}
        onChange={(event) => { setStaged(event.target.checked); setReport(null); }} /> Check staged changes</label>
      <label className="inline"><input type="checkbox" checked={status} disabled={busy}
        onChange={(event) => { setStatus(event.target.checked); setReport(null); }} /> Validate STATUS.md</label>
      <div className="actions"><button className="primary" disabled={busy || !path.trim()}>
        {busy ? "Checking…" : "Run check"}
      </button></div>
    </form>
    {error && <Banner error>{error}</Banner>}
    {report && <section className="panel results">
      <div className="section-heading"><div><h2>{report.ok ? "Check passed" : "Check found issues"}</h2>
        <p>{report.changed_paths} changed paths · {report.findings.length} findings</p></div></div>
      {report.findings.map((item, index) => <div className="finding" key={index}>
        <strong>{item.rule}</strong><code>{item.path}{item.line > 0 ? `:${item.line}` : ""}</code><span>{item.message}</span>
      </div>)}
    </section>}
  </>;
}

function App() {
  const [page, setPage] = useState<Page>("Apply profile");
  const [workspace, setWorkspace] = useState<Awaited<ReturnType<typeof api.workspace>> | null>(null);
  const [error, setError] = useState("");

  async function refresh() {
    setError("");
    try {
      setWorkspace(await api.workspace());
    } catch (failure) {
      setError(String(failure));
    }
  }

  useEffect(() => { void refresh(); }, []);
  const pages: Page[] = ["Apply profile", "Profiles", "Project checks"];
  return <div className="app">
    <aside>
      <div className="brand"><span className="brand-mark" aria-hidden="true">◆</span>StyleForge</div>
      <nav aria-label="Workspace">
        {pages.map((item) => <button aria-current={item === page ? "page" : undefined}
          key={item} onClick={() => setPage(item)}>{item}</button>)}
      </nav>
      <div className="sidebar-footer">StyleForge 0.2.0</div>
    </aside>
    <main>
      {error && <Banner error>{error} <button onClick={() => void refresh()}>Retry</button></Banner>}
      {page === "Project checks" && <ChecksPage />}
      {page !== "Project checks" && !workspace && !error && <Banner>Loading workspace…</Banner>}
      {page === "Apply profile" && workspace && <ApplyPage {...workspace} refresh={refresh} />}
      {page === "Profiles" && workspace && <ProfilesPage profiles={workspace.profiles} refresh={refresh} />}
    </main>
  </div>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
