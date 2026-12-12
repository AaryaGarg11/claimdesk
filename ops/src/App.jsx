import { useEffect, useMemo, useState } from "react";
import { api, money, STATUSES, STATUS_LABEL, DOC_LABEL } from "./api";

const ACTOR = "ops:Ritu";

export default function App() {
  const [claims, setClaims] = useState([]);
  const [filters, setFilters] = useState({ status: "", flag: "", type: "", search: "" });
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");
  const [loadingList, setLoadingList] = useState(true);

  async function loadList() {
    setLoadingList(true);
    try {
      const q = new URLSearchParams();
      Object.entries(filters).forEach(([k, v]) => v && q.set(k, v));
      const rows = await api("/api/claims?" + q.toString());
      setClaims(rows);
      setError("");
    } catch (e) {
      setError(e.message);
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    loadList();
    const t = setInterval(loadList, 8000);
    return () => clearInterval(t);
  }, [filters.status, filters.flag, filters.type, filters.search]);

  async function open(claimId) {
    setSelected(claimId);
    try {
      setDetail(await api("/api/claims/" + claimId));
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }

  async function refresh() {
    await loadList();
    if (selected) {
      try {
        setDetail(await api("/api/claims/" + selected));
      } catch (e) {
        setError(e.message);
      }
    }
  }

  const worklist = useMemo(
    () => claims.filter((c) => c.priority.tier <= 6).slice(0, 8),
    [claims]
  );
  const queue = useMemo(() => claims.filter((c) => c.priority.tier > 2), [claims]);

  return (
    <div className="ops">
      <header className="topbar">
        <div className="brand">
          ClaimDesk <span>Ops</span>
        </div>
        <div className="filters">
          <input
            placeholder="Search claim / policy / reg"
            value={filters.search}
            onChange={(e) => setFilters({ ...filters, search: e.target.value })}
          />
          <select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
            <option value="">All statuses</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>{STATUS_LABEL[s]}</option>
            ))}
          </select>
          <select value={filters.type} onChange={(e) => setFilters({ ...filters, type: e.target.value })}>
            <option value="">All types</option>
            {["accident", "theft", "flood", "glass"].map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
          <input
            placeholder="Flag"
            value={filters.flag}
            onChange={(e) => setFilters({ ...filters, flag: e.target.value.toUpperCase() })}
          />
        </div>
      </header>

      {error && <div className="banner error">{error}</div>}

      <div className="layout">
        <aside className="left">
          <section className="panel">
            <div className="panel-head">
              <h2>Needs you today</h2>
              <span className="count">{worklist.length}</span>
            </div>
            {worklist.length === 0 && <div className="empty">Nothing is waiting on you.</div>}
            {worklist.map((c) => (
              <button
                key={c.claim_id}
                className={"workrow" + (selected === c.claim_id ? " active" : "")}
                onClick={() => open(c.claim_id)}
              >
                <div className="row between">
                  <strong>{c.claim_id}</strong>
                  <span className={"badge tier" + c.priority.tier}>{STATUS_LABEL[c.status]}</span>
                </div>
                <div className="tiny">
                  {c.holder_first_name} · {c.claim_type} · {money(c.gross_estimate_inr)}
                </div>
                <div className={"tiny reason tier" + c.priority.tier}>
                  {c.priority.reason}
                  {c.sla.breached ? " · SLA breach" : ""}
                </div>
              </button>
            ))}
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>Queue</h2>
              <span className="count">{queue.length}</span>
            </div>
            {loadingList && queue.length === 0 && <div className="empty">Loading…</div>}
            {queue.length === 0 && !loadingList && <div className="empty">No claims match.</div>}
            {queue.map((c) => (
              <button
                key={c.claim_id}
                className={"workrow" + (selected === c.claim_id ? " active" : "")}
                onClick={() => open(c.claim_id)}
              >
                <div className="row between">
                  <strong>{c.claim_id}</strong>
                  <span className="badge">{STATUS_LABEL[c.status]}</span>
                </div>
                <div className="tiny">
                  {c.policy_no} · {c.reg_no} · {c.claim_type}
                </div>
                <div className="tiny muted">
                  {c.flags.length ? c.flags.join(", ") : "no flags"} · {c.sla.age_hours}h
                </div>
              </button>
            ))}
          </section>
        </aside>

        <section className="right">
          {!detail && <div className="empty big">Pick a claim to see the full picture.</div>}
          {detail && <Detail detail={detail} onChanged={refresh} />}
        </section>
      </div>
    </div>
  );
}

function Detail({ detail, onChanged }) {
  const [tab, setTab] = useState("overview");
  const [note, setNote] = useState("");
  const [noteInternal, setNoteInternal] = useState(true);
  const [status, setStatus] = useState(detail.status);
  const [approvedAmount, setApprovedAmount] = useState(
    detail.approved_amount_inr === null || detail.approved_amount_inr === undefined
      ? ""
      : String(detail.approved_amount_inr)
  );
  const [reason, setReason] = useState("");
  const [lines, setLines] = useState(
    detail.estimate_lines.map((l) => ({ item: l.item, part_type: l.part_type, amount_inr: l.amount_inr }))
  );
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    setStatus(detail.status);
    setApprovedAmount(
      detail.approved_amount_inr === null || detail.approved_amount_inr === undefined
        ? ""
        : String(detail.approved_amount_inr)
    );
    setLines(
      detail.estimate_lines.map((l) => ({ item: l.item, part_type: l.part_type, amount_inr: l.amount_inr }))
    );
    setNote("");
    setReason("");
    setErr("");
  }, [detail.claim_id]);

  async function act(name, fn) {
    setBusy(name);
    setErr("");
    try {
      await fn();
      await onChanged();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy("");
    }
  }

  const isApproval = ["APPROVED", "FAST_TRACK_APPROVED", "SETTLED"].includes(status);
  const needsAmount = isApproval && (approvedAmount === "" || Number(approvedAmount) < 0);

  const changeStatus = () =>
    act("status", () =>
      api("/api/claims/" + detail.claim_id + "/status", {
        method: "PATCH",
        body: JSON.stringify({
          status,
          reason: reason || "status changed by ops",
          actor: ACTOR,
          approved_amount_inr: approvedAmount === "" ? null : Number(approvedAmount),
        }),
      })
    );

  const addNote = () =>
    act("note", async () => {
      if (!note.trim()) throw new Error("Write a note first.");
      await api("/api/claims/" + detail.claim_id + "/notes", {
        method: "POST",
        body: JSON.stringify({ body: note.trim(), actor: ACTOR, is_internal: noteInternal }),
      });
      setNote("");
    });

  const saveEstimate = () =>
    act("estimate", async () => {
      await api("/api/claims/" + detail.claim_id + "/estimate", {
        method: "PUT",
        body: JSON.stringify({ lines, actor: ACTOR }),
      });
    });

  const recalc = () =>
    act("recalc", () =>
      api("/api/claims/" + detail.claim_id + "/recalculate", {
        method: "POST",
        body: JSON.stringify({ actor: ACTOR }),
      })
    );

  const confirmRejection = () =>
    act("reject", async () => {
      if (!confirm("Send the rejection to the customer? This is final.")) return;
      await api("/api/claims/" + detail.claim_id + "/confirm-rejection", {
        method: "POST",
        body: JSON.stringify({ actor: ACTOR, reason: reason || "confirmed after review" }),
      });
    });

  const markDoc = (doc) =>
    act("doc-" + doc, () =>
      api("/api/claims/" + detail.claim_id + "/documents", {
        method: "POST",
        body: JSON.stringify({ doc_code: doc, actor: ACTOR }),
      })
    );

  const gross = lines.reduce((s, l) => s + Number(l.amount_inr || 0), 0);

  return (
    <div className="detail">
      <div className="detail-head">
        <div>
          <div className="row gap">
            <h1>{detail.claim_id}</h1>
            <span className={"pill st-" + detail.status}>{STATUS_LABEL[detail.status]}</span>
            {detail.flags.map((f) => (
              <span key={f} className="pill flag">{f}</span>
            ))}
          </div>
          <div className="muted small">
            {detail.holder_first_name} · {detail.make_model} · {detail.reg_no} · {detail.claim_type} ·{" "}
            {detail.incident_date}
          </div>
        </div>
        <div className="moneybox">
          <div className="tiny muted">Estimated payout</div>
          <div className="amount">{money(detail.estimated_payable_inr)}</div>
          <div className="tiny muted">gross {money(detail.gross_estimate_inr)}</div>
          <div className="tiny muted">
            {detail.priority.label} · {detail.sla.age_hours}h in status
            {detail.sla.breached ? " · breach" : ""}
          </div>
        </div>
      </div>

      {err && <div className="banner error">{err}</div>}

      <nav className="tabs">
        {["overview", "decision", "documents", "estimate", "history", "audit", "outbox", "ask ai"].map((t) => (
          <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>

      {tab === "overview" && (
        <div className="grid2">
          <div className="card">
            <h3>Policy & vehicle</h3>
            <dl>
              <dt>Policy</dt><dd>{detail.policy_no}</dd>
              <dt>Vehicle</dt><dd>{detail.make_model}</dd>
              <dt>Registration</dt><dd>{detail.reg_no}</dd>
              <dt>IDV</dt><dd>{money(detail.idv_inr)}</dd>
              <dt>NCB</dt><dd>{detail.ncb_percent}%</dd>
              <dt>Zero-dep</dt><dd>{detail.zero_dep_addon ? "Yes" : "No"}</dd>
              <dt>Garage</dt>
              <dd>
                {detail.garage
                  ? `${detail.garage.name} (${detail.garage.network ? "cashless" : "reimbursement"})`
                  : detail.garage_name
                  ? `${detail.garage_name} (not in network list)`
                  : "—"}
              </dd>
            </dl>
          </div>
          <div className="card">
            <h3>Customer's words</h3>
            <p className="small">{detail.description || "No description."}</p>
            <dl>
              {detail.declarations.car_was_parked ? (
                <><dt>Driver</dt><dd>Car was parked — no driver involved</dd></>
              ) : (
                <><dt>Licence</dt><dd>{detail.declarations.driver_had_valid_licence ? "Valid" : "Not valid"}</dd></>
              )}
              <dt>Alcohol</dt><dd>{detail.declarations.alcohol_involved ? "Involved" : "No"}</dd>
              <dt>Commercial</dt><dd>{detail.declarations.commercial_use ? "Yes" : "No"}</dd>
              <dt>Cause</dt><dd>{detail.declarations.cause}</dd>
              <dt>Reported</dt><dd>{detail.reported_at}</dd>
            </dl>
          </div>
          <div className="card">
            <h3>SLA</h3>
            <dl>
              <dt>Reminders sent</dt><dd>{detail.sla.reminders_sent}</dd>
              <dt>Last reminder</dt><dd>{detail.sla.last_reminder_at || "—"}</dd>
              <dt>Next due</dt><dd>{detail.sla.next_due || "—"}</dd>
              <dt>Auto-close</dt><dd>{detail.sla.auto_close_at || "—"}</dd>
              <dt>Breached</dt><dd>{detail.sla.breached ? "Yes" : "No"}</dd>
            </dl>
          </div>
          <div className="card">
            <h3>Documents</h3>
            <div className="chips">
              {detail.documents_required.map((d) => (
                <span
                  key={d}
                  className={"chip " + (detail.documents_submitted.includes(d) ? "ok" : "missing")}
                >
                  {DOC_LABEL[d] || d} {detail.documents_submitted.includes(d) ? "✓" : "missing"}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "decision" && (
        <div className="card">
          <h3>Engine decision</h3>
          {!detail.decision && <p className="muted">No decision object recorded yet.</p>}
          {detail.decision && (
            <>
              <div className="kvline">
                <span>Winning rule</span>
                <strong>{detail.decision.rule || "none (Level 1 stub)"}</strong>
              </div>
              <h4>Conditions evaluated</h4>
              <table className="tbl">
                <thead><tr><th>Rule</th><th>Condition</th><th>Value</th></tr></thead>
                <tbody>
                  {(detail.decision.conditions || []).map((c, i) => (
                    <tr key={i}><td>{c.rule}</td><td>{c.condition}</td><td>{String(c.value)}</td></tr>
                  ))}
                </tbody>
              </table>
              <h4>Facts used</h4>
              <table className="tbl">
                <tbody>
                  {Object.entries(detail.decision.facts || {}).map(([k, v]) => (
                    <tr key={k}><td>{k}</td><td>{String(v)}</td></tr>
                  ))}
                </tbody>
              </table>
              <p className="tiny muted">
                Engine decisions are recorded and never overwritten by an ops change. Recalculate records a new
                decision alongside the old.
              </p>
            </>
          )}
        </div>
      )}

      {tab === "documents" && (
        <div className="card">
          <h3>Documents</h3>
          <div className="chips">
            {detail.documents_required.map((d) => (
              <span key={d} className={"chip " + (detail.documents_submitted.includes(d) ? "ok" : "missing")}>
                {DOC_LABEL[d] || d} {detail.documents_submitted.includes(d) ? "received" : "MISSING"}
              </span>
            ))}
          </div>
          {detail.documents_required.filter((d) => !detail.documents_submitted.includes(d)).length > 0 && (
            <>
              <h4>Mark received</h4>
              <div className="row gap">
                {detail.documents_required
                  .filter((d) => !detail.documents_submitted.includes(d))
                  .map((d) => (
                    <button
                      key={d}
                      className="btn ghost small"
                      disabled={busy === "doc-" + d}
                      onClick={() => markDoc(d)}
                    >
                      {busy === "doc-" + d ? "Saving…" : DOC_LABEL[d] || d}
                    </button>
                  ))}
              </div>
              <p className="tiny muted">Uploading a document re-runs triage on the same report date.</p>
            </>
          )}
          <h4>All submitted</h4>
          {detail.document_details && detail.document_details.length > 0 ? (
            <div className="doclist">
              {detail.document_details.map((d, i) => {
                const hasFile = !!d.file_name;
                const fileUrl =
                  API + "/api/claims/" + detail.claim_id + "/documents/" + d.doc_code + "/file";
                const isImage = hasFile && /\.(png|jpe?g|gif|webp|bmp)$/i.test(d.file_name);
                return (
                  <div key={i} className="doc-file">
                    {isImage && (
                      <a href={fileUrl} target="_blank" rel="noreferrer">
                        <img className="doc-thumb" src={fileUrl} alt={d.doc_code} />
                      </a>
                    )}
                    <div className="doc-meta">
                      <strong>{DOC_LABEL[d.doc_code] || d.doc_code}</strong>
                      <div className="tiny muted">
                        {hasFile ? d.file_name : "declared, no file attached"}
                      </div>
                      <div className="tiny muted">{d.added_by} · {d.submitted_at}</div>
                    </div>
                    {hasFile && (
                      <a className="btn ghost small" href={fileUrl} target="_blank" rel="noreferrer">
                        View
                      </a>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="small">None.</p>
          )}
        </div>
      )}

      {tab === "estimate" && (
        <div className="card">
          <h3>Estimate lines</h3>
          {detail.claim_type === "theft" ? (
            <p className="muted">Theft claims have no parts estimate. Payout is IDV minus deductible.</p>
          ) : (
            <>
              <table className="tbl edit">
                <thead>
                  <tr><th>Item</th><th>Part type</th><th className="num">Amount</th><th /></tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={i}>
                      <td>
                        <input
                          value={l.item}
                          onChange={(e) => {
                            const n = [...lines];
                            n[i] = { ...n[i], item: e.target.value };
                            setLines(n);
                          }}
                        />
                      </td>
                      <td>
                        <select
                          value={l.part_type}
                          onChange={(e) => {
                            const n = [...lines];
                            n[i] = { ...n[i], part_type: e.target.value };
                            setLines(n);
                          }}
                        >
                          {["metal", "plastic", "glass", "paint", "labour", "total"].map((p) => (
                            <option key={p} value={p}>{p}</option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <input
                          type="number"
                          value={l.amount_inr}
                          onChange={(e) => {
                            const n = [...lines];
                            n[i] = { ...n[i], amount_inr: e.target.value };
                            setLines(n);
                          }}
                        />
                      </td>
                      <td>
                        <button className="icon" onClick={() => setLines(lines.filter((_, j) => j !== i))}>×</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="row between">
                <button
                  className="btn ghost small"
                  onClick={() => setLines([...lines, { item: "", part_type: "metal", amount_inr: 0 }])}
                >
                  + Add line
                </button>
                <strong>Gross {money(gross)}</strong>
              </div>
              <div className="row gap">
                <button className="btn primary small" disabled={busy === "estimate"} onClick={saveEstimate}>
                  Save lines
                </button>
                <button className="btn ghost small" disabled={busy === "recalc"} onClick={recalc}>
                  Recalculate
                </button>
              </div>
              <p className="tiny muted">
                Saving lines does not change the decision. Recalculate records a fresh engine decision and keeps
                the previous one in the audit trail.
              </p>
            </>
          )}
        </div>
      )}

      {tab === "history" && (
        <div className="card">
          <h3>Status history</h3>
          <table className="tbl">
            <thead><tr><th>When</th><th>From</th><th>To</th><th>Actor</th><th>Why</th></tr></thead>
            <tbody>
              {detail.status_history.map((h, i) => (
                <tr key={i}>
                  <td>{h.changed_at}</td>
                  <td>{h.from_status || "—"}</td>
                  <td>{h.to_status}</td>
                  <td>{h.actor}</td>
                  <td>{h.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h4>Notes</h4>
          {detail.notes.length === 0 && <p className="muted">No notes.</p>}
          {detail.notes.map((n, i) => (
            <div key={i} className="notebox">
              <div className="tiny muted">{n.created_at} · {n.author} {n.is_internal ? "· internal" : ""}</div>
              <div className="small">{n.body}</div>
            </div>
          ))}
          <div className="noteform">
            <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note…" />
            <div className="row between">
              <label className="check">
                <input type="checkbox" checked={noteInternal} onChange={(e) => setNoteInternal(e.target.checked)} />
                Internal only
              </label>
              <button className="btn ghost small" disabled={busy === "note"} onClick={addNote}>Add note</button>
            </div>
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div className="card">
          <h3>Audit trail</h3>
          <table className="tbl">
            <thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Detail</th></tr></thead>
            <tbody>
              {detail.audit.map((a, i) => (
                <tr key={i}>
                  <td>{a.created_at}</td>
                  <td>{a.actor}</td>
                  <td>{a.action}</td>
                  <td className="tiny">{JSON.stringify(a.detail)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "outbox" && (
        <div className="card">
          <h3>Outbox</h3>
          {detail.outbox.length === 0 && <p className="muted">Nothing sent.</p>}
          <table className="tbl">
            <thead><tr><th>When</th><th>Template</th><th>Body</th></tr></thead>
            <tbody>
              {detail.outbox.map((o) => (
                <tr key={o.id}>
                  <td>{o.created_at}</td>
                  <td>{o.template}</td>
                  <td className="tiny">{o.payload && o.payload.body ? o.payload.body : JSON.stringify(o.payload)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "ask ai" && <AskAi key={detail.claim_id} claimId={detail.claim_id} />}

      <div className="actions card">
        <h3>Actions</h3>
        <div className="row gap">
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUSES.map((s) => (
              <option key={s} value={s}>{STATUS_LABEL[s]}</option>
            ))}
          </select>
          {isApproval && (
            <input
              type="number"
              className="reason"
              style={{ maxWidth: 160 }}
              min="0"
              placeholder="Approved amount ₹"
              value={approvedAmount}
              onChange={(e) => setApprovedAmount(e.target.value)}
            />
          )}
          <input
            className="reason"
            placeholder="Reason (goes in the audit trail)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <button
            className="btn primary small"
            disabled={busy === "status" || needsAmount}
            title={needsAmount ? "Type the approved amount — the customer is told this number" : ""}
            onClick={changeStatus}
          >
            Change status
          </button>
          {needsAmount && (
            <span className="tiny muted">An approval needs the approved amount.</span>
          )}
          {detail.status === "REJECT_RECOMMENDED" && (
            <button className="btn danger small" disabled={busy === "reject"} onClick={confirmRejection}>
              Confirm rejection & notify
            </button>
          )}
        </div>
        <p className="tiny muted">
          Rejections are never sent automatically. Confirming here writes the audit entry and only then sends the
          message.
        </p>
      </div>
    </div>
  );
}

function AskAi({ claimId }) {
  const [turns, setTurns] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const ask = async () => {
    const q = input.trim();
    if (!q || busy) return;
    setInput("");
    setTurns((t) => [...t, { role: "officer", text: q }]);
    setBusy(true);
    setError("");
    try {
      const r = await api("/api/claims/" + claimId + "/copilot", {
        method: "POST",
        body: JSON.stringify({ message: q, actor: ACTOR }),
      });
      setTurns((t) => [...t, { role: "ai", text: r.reply, tools: r.tool_calls || [] }]);
    } catch (e) {
      setError(e.message);
      setTurns((t) => [...t, { role: "ai", failed: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card">
      <h3>Ask AI</h3>
      <p className="tiny muted">
        The copilot can read this claim and draft messages through the same service layer you use.
        It has no tool that changes anything — approvals and rejections stay with you. Every call
        it makes is shown here and written to the audit trail as actor <code>ai:copilot</code>.
      </p>
      {turns.length === 0 && (
        <p className="muted">
          Try: <em>“Why is this claim pending, and what should I tell the customer?”</em>
        </p>
      )}
      {turns.map((t, i) =>
        t.role === "officer" ? (
          <div key={i} style={{ margin: "10px 0 4px" }}>
            <strong>You:</strong> {t.text}
          </div>
        ) : (
          <div key={i} style={{ margin: "4px 0 10px" }}>
            <div className="chips" style={{ marginBottom: 4 }}>
              {(t.tools || []).map((tc, j) => (
                <span key={j} className="chip ok">
                  🔧 {tc.tool}
                </span>
              ))}
            </div>
            {t.failed ? (
              <span className="tiny" style={{ color: "crimson" }}>The copilot could not answer — see the error above.</span>
            ) : (
              <div style={{ whiteSpace: "pre-wrap" }}>{t.text}</div>
            )}
          </div>
        )
      )}
      {busy && <p className="tiny muted">Copilot is thinking… (it may read a few tools first)</p>}
      {error && <div className="banner error">{error}</div>}
      <div className="row gap" style={{ marginTop: 10 }}>
        <input
          style={{ flex: 1 }}
          placeholder="Ask about this claim…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && ask()}
          disabled={busy}
        />
        <button className="btn primary small" disabled={busy || !input.trim()} onClick={ask}>
          Ask
        </button>
      </div>
    </div>
  );
}
