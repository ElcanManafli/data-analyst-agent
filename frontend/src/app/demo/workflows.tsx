"use client";

import { useEffect, useRef, useState } from "react";
import { api, request, watchJob } from "@/lib/api";

type Source = { filePath?: string | null; fileName: string; columns: string[] };
type Mapping = ReturnType<typeof suggest>;
type Rule = { column: string; kind: string; low: string; high: string; file: number };
type Workflow = { name: string; mappings: Mapping[]; rules: Rule[]; tolerance: string; days: number;
  steps: ({ steps: { action: string }[] } | null)[] };
type Pair = { pair: string; groups: number; matched: number; exceptions: number; counts: Record<string, number>;
  totals: { currency: string; net: string; absolute: string }[] };
type Report = { run: string; total: number; pairs: Pair[];
  files: { name: string; before: number; after: number; duplicates: number; missing: number }[];
  validation: { column: string; file: number; issue: string; count: number }[];
  details: { pair: string; key: string; currency: string; status: string; difference: string | null }[] };

export function suggest(columns: string[]) {
  const match = (pattern: RegExp) => columns.find(c => pattern.test(c.toLowerCase().replace(/[^a-z0-9]/g, ""))) || "";
  return { key: match(/^(id|key|reference|ref|transaction|invoice|order|payment|account)(id|number|no|ref|code)?$/),
    amount: match(/amount|revenue|total|price|value|balance|cost|mebleg/), date: match(/date|tarix/),
    currency: match(/currency|ccy|valyuta/), unit: "", separator: ".", date_format: "%Y-%m-%d" };
}

const field = "min-w-0 w-full rounded border border-[var(--border)] bg-[var(--bg)] p-2 text-xs";
const button = "rounded border border-[var(--border)] px-3 py-2 text-xs font-medium hover:bg-[var(--surface-2)] disabled:opacity-50";

function savedRules(storage: string): Workflow[] {
  try {
    const data = JSON.parse(localStorage.getItem(storage) || "[]");
    return Array.isArray(data) ? data.filter(x => typeof x?.name === "string" && Array.isArray(x.mappings) && Array.isArray(x.rules) && Array.isArray(x.steps)) : [];
  } catch { return []; }
}

type ScheduleState = {
  enabled: boolean;
  jobs: {name:string; frequency:string; at:string}[];
  history: {name:string; day:string; started:string; status:string; error:string}[];
};

function Schedules({workflow, sources}: {workflow:Workflow; sources:Source[]}) {
  const [data,setData] = useState<ScheduleState>();
  const [frequency,setFrequency] = useState("daily");
  const [at,setAt] = useState("09:00");
  const [day,setDay] = useState(1);
  const [weekday,setWeekday] = useState(0);
  const [error,setError] = useState("");
  async function refresh(action?: "save" | "remove", name?:string) {
    setError("");
    try {
      if (action === "save") {
        if (!window.confirm("Schedule these checks on matching filenames in the administrator-configured input folder? The local worker must be running.")) return;
        await request("/api/schedules/save", {method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({workflow,frequency,at,day,weekday,files:sources.map(s => s.fileName)})});
      }
      if (action === "remove" && name) {
        if (!window.confirm("Stop future runs of this schedule? Existing reports remain available.")) return;
        await request("/api/schedules/remove?name="+encodeURIComponent(name), {method:"DELETE"});
      }
      setData(await request<ScheduleState>("/api/schedules/list"));
    } catch (e) { setError(e instanceof Error ? e.message : "Schedule service unavailable."); }
  }
  return <details className="rounded border border-[var(--border)] p-3" onToggle={e => { if(e.currentTarget.open) void refresh(); }}>
    <summary className="cursor-pointer font-medium">Schedule and job history</summary>
    <div className="mt-3 space-y-2">
      {data?.enabled ? <>
        <p>Runs the current workflow on matching filenames in the configured folder. Requires the local scheduler worker. Times use the server clock.</p>
        <div className="flex flex-wrap gap-2">
          <select className={button} aria-label="Frequency" value={frequency} onChange={e=>setFrequency(e.target.value)}>
            {["daily","weekly","monthly"].map(x=><option key={x}>{x}</option>)}
          </select>
          <input className={button} aria-label="Run time" type="time" value={at} onChange={e=>setAt(e.target.value)}/>
          {frequency==="weekly" && <select className={button} aria-label="Weekday" value={weekday} onChange={e=>setWeekday(Number(e.target.value))}>
            {["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map((x,i)=><option key={x} value={i}>{x}</option>)}
          </select>}
          {frequency==="monthly" && <input className={button} aria-label="Day of month" type="number" min={1} max={31} value={day} onChange={e=>setDay(Number(e.target.value))}/>}
          <button className={button} disabled={!sources.length} onClick={()=>refresh("save")}>Save schedule</button>
        </div>
      </> : data && <p>Set ROWVAULT_SCHEDULE_INPUT on the local backend to enable scheduling.</p>}
      {data?.jobs.map(j => <p key={j.name}>{j.name} · {j.frequency} · {j.at} <button className={button} onClick={()=>refresh("remove",j.name)}>Remove schedule</button></p>)}
      <button className={button} onClick={()=>refresh()}>Refresh history</button>
      {data?.history.map(row=><p key={row.name+row.day}>{row.day} · {row.name} · {row.status} {row.error}</p>)}
      {error && <p role="alert">{error}</p>}
    </div>
  </details>;
}

export function Workflows({ sources, upload, identity }: { identity:string; sources: Source[]; upload: (files: File[]) => Promise<void> }) {
  const [selected, setSelected] = useState(() => sources.slice(0, 20));
  const [config, setConfig] = useState<Workflow>(() => ({ name: "Monthly reconciliation", tolerance: "0", days: 0,
    mappings: selected.map(f => suggest(f.columns)), rules: [], steps: selected.map(() => null) }));
  const storage = identity === "local" ? "rowvault.workflows.v1" : "rowvault.rules."+identity;
  const [saved, setSaved] = useState(() => savedRules(storage));
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const sequence = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const [progress,setProgress] = useState("");
  useEffect(() => () => controller.current?.abort(), []);
  function change(patch: Partial<Workflow>) {
    sequence.current++;
    setConfig({ ...config, ...patch }); setReport(undefined); setError("");
  }
  function choose(files: Source[]) {
    setSelected(files);
    change({ mappings: files.map(f => suggest(f.columns)), rules: [], steps: files.map(() => null) });
  }
  function store(next: Workflow[]) {
    try { localStorage.setItem(storage, JSON.stringify(next)); setSaved(next); setError(""); }
    catch { setError("Browser storage unavailable. Download the workflow JSON instead."); }
  }
  async function run(workflow: Workflow) {
    if (workflow.mappings.length !== selected.length) return setError("Select the same number of files in the saved order.");
    if (workflow.steps.some(p => p?.steps.some(s => s.action === "deduplicate")) &&
        !window.confirm("Remove exact duplicates from working copies before comparison? Original files stay unchanged.")) return;
    change(workflow);
    const token = sequence.current;
    const current = new AbortController();
    controller.current = current;
    setProgress("");
    const job = watchJob(current.signal,setProgress);
    setBusy(true);
    try {
      const res = await request<Report>("/api/workflows/run", { method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: current.signal, body: JSON.stringify({ job_id:job.id, files: selected.map(x => x.filePath), workflow }) });
      if (token === sequence.current) setReport(res);
    } catch (e) { if (token === sequence.current) setError(current.signal.aborted ? "Cancellation requested." : e instanceof Error ? e.message : "Workflow failed."); }
    finally { job.finish(); controller.current=null; setBusy(false); }
  }
  return <section className="space-y-4 rounded-md border border-[var(--border)] bg-[var(--surface)] p-4 text-xs">
    <h2 className="text-base font-semibold">Reconcile & validate</h2>
    <p>Choose one file for validation or compare each additional file against file 1. Select in order. Saved workflows reuse mappings by position.</p>
    <label className="block">Add CSV or XLSX files
      <input type="file" multiple accept=".csv,.xlsx" disabled={busy} className={field} onChange={async e => {
        const files = Array.from(e.target.files ?? []); e.target.value = "";
        if (!files.length) return;
        setBusy(true);
        try { await upload(files); } catch (err) { setError(err instanceof Error ? err.message : "Upload failed."); }
        finally { setBusy(false); }
      }} />
    </label>
    <div className="flex flex-wrap gap-3">{sources.map(f => <label key={f.filePath}>
      <input type="checkbox" checked={selected.some(x => x.filePath === f.filePath)} onChange={e => choose(e.target.checked ? [...selected, f] : selected.filter(x => x.filePath !== f.filePath))} /> {f.fileName}
    </label>)}</div>
    {selected.map((file,i) => {
      const m = config.mappings[i];
      const update = (patch: Partial<Mapping>) => change({mappings: config.mappings.map((x,j) => i === j ? {...x, ...patch} : x)});
      return <fieldset key={file.filePath} className="space-y-2 rounded border border-[var(--border)] p-3">
        <legend className="px-1 font-semibold">{i+1}. {file.fileName}</legend>
        {selected.length > 1 && <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {(["key","amount","currency","date"] as const).map(k => <label key={k} className="capitalize">{k}
            <select className={field} value={m[k]} onChange={e => update({[k]:e.target.value})}>
              <option value="">{k === "key" ? "Choose key" : "None"}</option>
              {file.columns.map(c => <option key={c}>{c}</option>)}
            </select></label>)}
          {m.amount && !m.currency && <label>Single currency<input className={field} placeholder="USD" value={m.unit} onChange={e => update({unit:e.target.value})}/></label>}
          {m.date && <label>Date format<select className={field} value={m.date_format} onChange={e => update({date_format:e.target.value})}>
            {["%Y-%m-%d","%d/%m/%Y","%m/%d/%Y","%d.%m.%Y","%d-%m-%Y","%Y/%m/%d"].map(d => <option key={d} value={d}>{d.replace("%Y","YYYY").replace("%m","MM").replace("%d","DD")}</option>)}
          </select></label>}
        </div>}
        <label>Decimal separator <select className={button} value={m.separator} onChange={e => update({separator:e.target.value})}><option>.</option><option>,</option></select></label>
        <div className="flex flex-wrap gap-3">{["trim_whitespace","deduplicate"].map(action => <label key={action}>
          <input type="checkbox" checked={!!config.steps[i]?.steps.some(s => s.action === action)} onChange={e => {
            const steps = (config.steps[i]?.steps || []).filter(s => s.action !== action);
            if (e.target.checked) steps.push({action});
            change({steps: config.steps.map((p,j) => i === j ? steps.length ? {steps} : null : p)});
          }} /> {action === "deduplicate" ? "Remove exact duplicates" : "Trim whitespace"}</label>)}</div>
        <button className={button} onClick={() => change({rules:[...config.rules,{file:i,column:file.columns[0] || "",kind:"required",low:"",high:""}]})}>Add validation rule</button>
        {config.rules.map((r,j) => {
          if (r.file !== i) return null;
          const edit = (patch: Partial<Rule>) => change({rules:config.rules.map((x,k) => k === j ? {...x,...patch} : x)});
          return <div key={j} className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <input aria-label="Expected column" className={field} value={r.column} onChange={e => edit({column:e.target.value})}/>
            <select className={field} value={r.kind} onChange={e => edit({kind:e.target.value})}>
              <option value="required">Non-empty</option><option value="range">Numeric range</option>
              <option value="exists">Column exists</option><option value="unique">Unique key</option></select>
            {r.kind === "range" && (["low","high"] as const).map(k => <input key={k} className={field} placeholder={k} value={r[k]} onChange={e => edit({[k]:e.target.value})}/>)}
            <button className={button} onClick={() => change({rules:config.rules.filter((_,k) => j !== k)})}>Remove rule</button>
          </div>;
        })}
      </fieldset>;
    })}
    {selected.length > 1 && <div className="grid grid-cols-2 gap-3">
      <label>Amount tolerance<input className={field} value={config.tolerance} onChange={e => change({tolerance:e.target.value})}/></label>
      <label>Date tolerance in days<input type="number" min="0" className={field} value={config.days} onChange={e => change({days:Number(e.target.value)})}/></label>
    </div>}
    <label className="block">Workflow name<input className={field} value={config.name} onChange={e => change({name:e.target.value})}/></label>
    <div className="flex flex-wrap gap-2">
      <button className={button} disabled={busy || !selected.length} onClick={() => run(config)}>{busy ? "Processing files…" : "Run workflow"}</button>
      <button className={button} disabled={!config.name.trim() || !selected.length} onClick={() => {
        if (saved.some(x => x.name === config.name) && !window.confirm("Replace this saved workflow?")) return;
        store([config,...saved.filter(x => x.name !== config.name)]);
      }}>Save workflow</button>
      <a className={button} download="workflow.json" href={"data:application/json;charset=utf-8,"+encodeURIComponent(JSON.stringify(config,null,2))}>Download workflow JSON</a>
    </div>
    {identity === "local" && <Schedules workflow={config} sources={selected}/>}
    {saved.map(w => <div key={w.name} className="flex flex-wrap items-center gap-2"><span>{w.name}</span>
      <button className={button} disabled={selected.length !== w.mappings.length} onClick={() => change(w)}>Load</button>
      <button className={button} disabled={busy} onClick={() => run(w)}>Run saved</button>
      <button className={button} onClick={() => { if (window.confirm("Delete workflow?")) store(saved.filter(x => x !== w)); }}>Delete</button></div>)}
    {busy && <p role="status">{progress || "Processing files…"} <button className={button} onClick={() => controller.current?.abort()}>Cancel workflow</button></p>}
    {error && <p role="alert">{error}</p>}
    {report && <div className="space-y-3 overflow-auto">
      <h3 className="font-semibold">Audit summary · {report.files.length} files</h3>
      {report.files.map((f,i) => <p key={i}>File {i+1} · {f.before} → {f.after} rows · {f.duplicates} exact duplicates · {f.missing} missing cells</p>)}
      {report.validation.map((v,i) => <p key={i}>File {v.file} · {v.column} · {v.issue} · {v.count}</p>)}
      <p>{report.validation.length} validation issues</p>
      {report.pairs.map(p => <article key={p.pair} className="rounded border border-[var(--border)] p-3">
        <b>{p.pair} · {p.matched} matched · {p.exceptions} exceptions</b>
        <p>{Object.entries(p.counts).map(([k,n]) => k+" "+n).join(" · ")}</p>
        {p.totals.map(t => <p key={t.currency}>{t.currency} · Net {t.net} · Absolute {t.absolute}</p>)}
      </article>)}
      {!!report.total && <>
        <p>Comparison minus baseline. Invalid and ambiguous groups require review and are excluded from totals. Amounts within tolerance count as zero. Showing {report.details.length} of {report.total} groups.</p>
        <table className="w-full text-left"><thead><tr>{["Files","Key","Status","Currency","Difference"].map(x => <th key={x}>{x}</th>)}</tr></thead>
          <tbody>{report.details.map((r,i) => <tr key={i}>{[r.pair,r.key,r.status,r.currency,r.difference ?? "—"].map((v,j) => <td className="py-1 pr-2" key={j}>{v}</td>)}</tr>)}</tbody>
        </table></>}
      <div className="flex flex-wrap gap-2">{["report.xlsx","audit.json","summary.html"].map(name => <a key={name} className={button} href={api.base+"/api/runs/"+report.run+"/"+name}>{name}</a>)}</div>
    </div>}
  </section>;
}
