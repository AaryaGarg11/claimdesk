import { useEffect, useMemo, useState } from "react";
import { api, money, STATUS_LABEL, DOC_LABEL, ALL_DOCS } from "./api";

const STEPS = ["Policy", "Type", "Incident", "Garage", "Documents", "Estimate", "Review"];

// Mirrors engine.REQUIRED_DOCS (the engine remains the source of truth;
// this only decides what the filing form shows).
const REQUIRED_DOCS = {
  accident: ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
  theft: ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
  flood: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
  glass: ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
};

const DOC_HINT = {
  DRIVING_LICENCE: "The driver's licence. If the car was parked, we don't ask for this.",
  REPAIR_ESTIMATE: "Ask any garage — network or not — for a written estimate. Send it when you have it.",
  FIR: "For theft: file at the police station and send us the copy they give you.",
  BOTH_KEYS: "Both keys prove the car was locked when it was taken.",
  PHOTOS: "Clear photos of the damage — this is what the claims team looks at first.",
  RC: "The car's registration certificate.",
};
const TYPES = [
  { id: "accident", label: "Accident", hint: "Collision, scrape, hit in a car park" },
  { id: "theft", label: "Theft", hint: "Car or parts stolen" },
  { id: "flood", label: "Flood", hint: "Water damage" },
  { id: "glass", label: "Glass", hint: "Windscreen or window only" },
];
const PART_TYPES = ["metal", "plastic", "glass", "paint", "labour", "total"];
const IST = () => {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(
    d.getMinutes()
  )}:${p(d.getSeconds())}`;
};

export default function App() {
  const [claimId, setClaimId] = useState(() => localStorage.getItem("claimdesk.claim"));
  const [view, setView] = useState(() => (localStorage.getItem("claimdesk.claim") ? "tracker" : "home"));

  if (view === "tracker" && claimId) {
    return (
      <Shell>
        <Tracker
          claimId={claimId}
          onHome={() => setView("home")}
          onNew={() => {
            localStorage.removeItem("claimdesk.claim");
            setClaimId(null);
            setView("file");
          }}
        />
      </Shell>
    );
  }
  if (view === "file") {
    return (
      <Shell>
        <Filing
          onFiled={(id) => {
            localStorage.setItem("claimdesk.claim", id);
            setClaimId(id);
            setView("tracker");
          }}
          onOpenTracked={() => setView("home")}
        />
      </Shell>
    );
  }
  return (
    <Shell>
      <Home
        onOpen={(id) => {
          localStorage.setItem("claimdesk.claim", id);
          setClaimId(id);
          setView("tracker");
        }}
        onFile={() => setView("file")}
      />
    </Shell>
  );
}

/* ------------------------------------------------------------------ home */

function Home({ onOpen, onFile }) {
  const [policyNo, setPolicyNo] = useState(() => localStorage.getItem("claimdesk.policy") || "");
  const [claims, setClaims] = useState(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  async function load(no) {
    if (!no.trim()) return;
    setLoading(true);
    setErr("");
    try {
      const rows = await api("/api/my/claims?policy_no=" + encodeURIComponent(no.trim()));
      setClaims(rows);
      localStorage.setItem("claimdesk.policy", no.trim().toUpperCase());
    } catch (e) {
      setClaims([]);
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    const saved = localStorage.getItem("claimdesk.policy");
    if (saved) load(saved);
  }, []);

  return (
    <main className="app-body">
      <h1>My claims</h1>
      <p className="lede">Every claim on your policy, in one place.</p>
      <label className="field">
        <span>Policy number</span>
        <input
          value={policyNo}
          placeholder="MP-1006"
          onChange={(e) => setPolicyNo(e.target.value.toUpperCase())}
        />
      </label>
      <button className="btn primary" onClick={() => load(policyNo)} disabled={!policyNo.trim()}>
        {loading ? "Looking…" : "Show my claims"}
      </button>
      {err && <div className="alert error">{err}</div>}
      {claims && claims.length === 0 && !err && (
        <div className="card">
          <strong>No claims yet</strong>
          <p className="tiny muted">When you file one, it appears here with its live status.</p>
        </div>
      )}
      {claims && claims.length > 0 && (
        <div className="list">
          {claims.map((c) => (
            <button key={c.claim_id} className="option" onClick={() => onOpen(c.claim_id)}>
              <div className="row between">
                <strong>{c.claim_id}</strong>
                <span className={"pill status " + (c.status || "").toLowerCase()}>
                  {STATUS_LABEL[c.status] || c.status}
                </span>
              </div>
              <div className="tiny muted">
                {c.claim_type} · {c.incident_date}
                {c.approved_amount_inr != null ? " · approved " + money(c.approved_amount_inr) : ""}
              </div>
            </button>
          ))}
        </div>
      )}
      <button className="btn ghost" onClick={onFile}>File a new claim</button>
    </main>
  );
}

function Shell({ children }) {
  return (
    <div className="phone">
      <header className="brandbar">
        <div className="logo">ClaimDesk</div>
        <div className="tag">Motor claims, without the guesswork</div>
      </header>
      {children}
    </div>
  );
}

/* ------------------------------------------------------------------ filing */

function Filing({ onFiled, onOpenTracked }) {
  const [step, setStep] = useState(0);
  const [policy, setPolicy] = useState(null);
  const [policyNo, setPolicyNo] = useState("");
  const [regNo, setRegNo] = useState("");
  const [lookupErr, setLookupErr] = useState("");
  const [claimType, setClaimType] = useState("");
  const [incidentDate, setIncidentDate] = useState("");
  const [description, setDescription] = useState("");
  const [garages, setGarages] = useState([]);
  const [garageId, setGarageId] = useState("");
  const [city, setCity] = useState("");
  const [garageName, setGarageName] = useState("");
  const [carParked, setCarParked] = useState(false);
  const [docs, setDocs] = useState({
    RC: true,
    DRIVING_LICENCE: true,
    PHOTOS: true,
    REPAIR_ESTIMATE: false,
    FIR: false,
    BOTH_KEYS: false,
  });
  const [files, setFiles] = useState({});
  const [skipEstimate, setSkipEstimate] = useState(false);
  const [lines, setLines] = useState([]);
  const [preview, setPreview] = useState(null);
  const [previewErr, setPreviewErr] = useState("");
  const [previewing, setPreviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitErr, setSubmitErr] = useState("");

  useEffect(() => {
    api("/api/garages").then(setGarages).catch(() => {});
  }, []);

  // Documents this claim actually asks for: the type's list, minus the
  // licence when the car was parked (no driver, nothing to check).
  const shownDocs = useMemo(() => {
    const base = REQUIRED_DOCS[claimType] || ["RC"];
    return claimType !== "theft" && carParked
      ? base.filter((d) => d !== "DRIVING_LICENCE")
      : base;
  }, [claimType, carParked]);

  const submittedDocs = useMemo(() => shownDocs.filter((d) => docs[d]), [docs, shownDocs]);

  const estimateLines = useMemo(
    () =>
      lines
        .filter((l) => l.item.trim() && Number(l.amount_inr) > 0)
        .map((l) => ({ item: l.item, part_type: l.part_type, amount_inr: Number(l.amount_inr) })),
    [lines]
  );

  const cities = useMemo(
    () => [...new Set(garages.map((g) => g.city))],
    [garages]
  );
  const cityGarages = useMemo(
    () => garages.filter((g) => g.city === city),
    [garages, city]
  );

  const payload = useMemo(
    () => ({
      policy_no: policy ? policy.policy_no : policyNo,
      claim_type: claimType,
      incident_date: incidentDate,
      reported_at: IST(),
      garage_id: garageId || null,
      garage_name: garageName.trim() || null,
      description,
      declarations: {
        driver_had_valid_licence: true,
        alcohol_involved: false,
        commercial_use: false,
        cause: claimType === "theft" ? "theft" : claimType === "flood" ? "flood" : "collision",
        car_was_parked: claimType === "theft" ? null : carParked,
      },
      documents_submitted: submittedDocs,
      estimate: claimType === "theft" || skipEstimate ? [] : estimateLines,
    }),
    [policy, policyNo, claimType, incidentDate, garageId, garageName, description, carParked, submittedDocs, skipEstimate, estimateLines]
  );

  useEffect(() => {
    if (step !== 6) return;
    let alive = true;
    setPreviewing(true);
    setPreviewErr("");
    api("/api/claims/preview", { method: "POST", body: JSON.stringify(payload) })
      .then((p) => alive && setPreview(p))
      .catch((e) => alive && setPreviewErr(e.message))
      .finally(() => alive && setPreviewing(false));
    return () => {
      alive = false;
    };
  }, [step]);

  async function lookup() {
    setLookupErr("");
    try {
      const q = new URLSearchParams();
      if (policyNo.trim()) q.set("policy_no", policyNo.trim());
      if (regNo.trim()) q.set("reg_no", regNo.trim());
      const p = await api("/api/policies/lookup?" + q.toString());
      setPolicy(p);
      if (!regNo) setRegNo(p.reg_no);
    } catch (e) {
      setPolicy(null);
      setLookupErr(e.message);
    }
  }

  const isTheft = claimType === "theft";

  // Theft has no garage step: a stolen car isn't going to a workshop.
  function nextStep() {
    if (step === 2 && isTheft) return 4;
    return step + 1;
  }
  function prevStep() {
    if (step === 4 && isTheft) return 2;
    return step - 1;
  }

  function canNext() {
    if (step === 0) return !!policy;
    if (step === 1) return !!claimType;
    if (step === 2) return /^\d{4}-\d{2}-\d{2}$/.test(incidentDate) && description.trim().length >= 5;
    if (step === 3) return isTheft || (!!city && (city === "__other" || !!garageId));
    // A damage photo is required only when photos belong to this claim type.
    if (step === 4) return !shownDocs.includes("PHOTOS") || !docs.PHOTOS || !!files.PHOTOS;
    if (step === 5) return true;
    return true;
  }

  function pickType(t) {
    setClaimType(t.id);
    // Different claim types ask for different documents — start clean.
    setDocs({ RC: true, DRIVING_LICENCE: true, PHOTOS: true, REPAIR_ESTIMATE: false, FIR: false, BOTH_KEYS: false });
    setFiles({});
    setCity("");
    setGarageId("");
    setGarageName("");
  }

  async function submit() {
    setSubmitting(true);
    setSubmitErr("");
    try {
      const res = await api("/api/claims", { method: "POST", body: JSON.stringify(payload) });
      for (const [code, f] of Object.entries(files)) {
        if (!docs[code]) continue;
        const fd = new FormData();
        fd.append("doc_code", code);
        fd.append("actor", "customer");
        fd.append("file", f);
        await api("/api/claims/" + res.claim_id + "/upload-document", { method: "POST", body: fd });
      }
      onFiled(res.claim_id);
    } catch (e) {
      setSubmitErr(e.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="app-body">
      {step === 0 && (
        <section>
          <h1>Let's find your policy</h1>
          <p className="lede">
            Your policy number is on the renewal email. The registration is on your number plate.
          </p>
          <label className="field">
            <span>Policy number</span>
            <input
              value={policyNo}
              placeholder="MP-1001"
              onChange={(e) => setPolicyNo(e.target.value.toUpperCase())}
            />
          </label>
          <label className="field">
            <span>Registration</span>
            <input
              value={regNo}
              placeholder="KA05MH1234"
              onChange={(e) => setRegNo(e.target.value.toUpperCase())}
            />
          </label>
          <button className="btn ghost" onClick={lookup} disabled={!policyNo && !regNo}>
            Find my policy
          </button>
          {lookupErr && <div className="alert error">{lookupErr}</div>}
          {policy && (
            <div className="card verified">
              <div className="row between">
                <strong>{policy.policy_no}</strong>
                <span className="pill ok">Found</span>
              </div>
              <div>{policy.make_model} · {policy.reg_no}</div>
              <div className="muted">
                {policy.holder_first_name} · {policy.city} · IDV {money(policy.idv_inr)}
              </div>
            </div>
          )}
          <p className="tiny muted">
            No claim yet?{" "}
            <a href="#" onClick={(e) => { e.preventDefault(); onOpenTracked(); }}>
              Open my tracked claim
            </a>
          </p>
        </section>
      )}

      {step === 1 && (
        <section>
          <h1>What happened?</h1>
          <div className="type-grid">
            {TYPES.map((t) => (
              <button
                key={t.id}
                className={"type-card" + (claimType === t.id ? " selected" : "")}
                onClick={() => pickType(t)}
              >
                <strong>{t.label}</strong>
                <span>{t.hint}</span>
              </button>
            ))}
          </div>
          {claimType === "theft" && (
            <div className="alert info">Theft claims are settled on the insured value, not per part.</div>
          )}
        </section>
      )}

      {step === 2 && (
        <section>
          <h1>When did it happen?</h1>
          <label className="field">
            <span>Incident date</span>
            <input
              type="date"
              max={IST().slice(0, 10)}
              value={incidentDate}
              onChange={(e) => setIncidentDate(e.target.value)}
            />
          </label>
          <label className="field">
            <span>What happened, in your words?</span>
            <textarea
              rows={4}
              value={description}
              placeholder="Someone hit the rear bumper while the car was parked."
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <p className="tiny muted">A few words is enough. We can ask for detail later.</p>
          {!isTheft && (
            <div className="field">
              <span>Was the car being driven when it happened?</span>
              <div className="row gap">
                <button
                  className={"toggle" + (!carParked ? " on" : "")}
                  onClick={() => setCarParked(false)}
                >
                  Yes, someone was driving
                </button>
                <button
                  className={"toggle" + (carParked ? " on" : "")}
                  onClick={() => setCarParked(true)}
                >
                  No, it was parked
                </button>
              </div>
              {carParked && (
                <p className="tiny muted">
                  Understood — we won't ask for a driving licence, since nobody was driving.
                </p>
              )}
            </div>
          )}
        </section>
      )}

      {step === 3 && !isTheft && (
        <section>
          <h1>Where will the car be repaired?</h1>
          <p className="lede">Network garages are cashless. Others are reimbursement.</p>
          <div className="field">
            <span>Where did it happen?</span>
            <div className="row gap wrap">
              {cities.map((ct) => (
                <button
                  key={ct}
                  className={"toggle" + (city === ct ? " on" : "")}
                  onClick={() => { setCity(ct); setGarageId(""); setGarageName(""); }}
                >
                  {ct}
                </button>
              ))}
              <button
                className={"toggle" + (city === "__other" ? " on" : "")}
                onClick={() => { setCity("__other"); setGarageId(""); }}
              >
                Somewhere else
              </button>
            </div>
          </div>
          {city === "__other" ? (
            <>
              <p className="tiny muted">
                No problem — you can still file. Add the garage's name if you have it; the claim
                goes to our team to handle repairs manually.
              </p>
              <label className="field">
                <span>Garage name (optional)</span>
                <input
                  value={garageName}
                  placeholder="e.g. Sharma Motors, Indore"
                  onChange={(e) => setGarageName(e.target.value)}
                />
              </label>
            </>
          ) : (
            <div className="list">
              {cityGarages.map((g) => (
                <button
                  key={g.garage_id}
                  className={"option" + (garageId === g.garage_id ? " selected" : "")}
                  onClick={() => setGarageId(g.garage_id)}
                >
                  <div className="row between">
                    <strong>{g.name}</strong>
                    <span className={"pill " + (g.network ? "ok" : "warn")}>
                      {g.network ? "Cashless" : "Reimbursement"}
                    </span>
                  </div>
                  <span className="muted">{g.city}</span>
                </button>
              ))}
              {city && cityGarages.length === 0 && (
                <div className="muted">No partner garages here yet — try "Somewhere else".</div>
              )}
              {!city && <div className="muted">Pick a city to see garages.</div>}
            </div>
          )}
        </section>
      )}

      {step === 4 && (
        <section>
          <h1>Which documents do you have?</h1>
          <p className="lede">
            Only what this claim needs. Anything you don't have now can be sent later from the
            tracker.
          </p>
          <div className="list">
            {shownDocs.map((d) => (
              <div className="doc-row" key={d}>
                <div className="doc-info">
                  <strong>{DOC_LABEL[d]}</strong>
                  <div className="tiny muted">{DOC_HINT[d]}</div>
                  <div className="tiny muted">
                    {!docs[d]
                      ? "Send later"
                      : files[d]
                      ? files[d].name
                      : d === "PHOTOS"
                      ? "Choose a photo to continue, or send later"
                      : "Attached as a file"}
                  </div>
                </div>
                <div className="row gap">
                  {docs[d] && (
                    <label className="btn ghost small upload-btn">
                      {files[d] ? "Change" : "Choose file"}
                      <input
                        type="file"
                        accept="image/*,.pdf"
                        hidden
                        onChange={(e) => {
                          const f = e.target.files && e.target.files[0];
                          if (f) setFiles({ ...files, [d]: f });
                          e.target.value = "";
                        }}
                      />
                    </label>
                  )}
                  <button
                    className={"toggle" + (docs[d] ? " on" : "")}
                    onClick={() => {
                      const next = { ...docs, [d]: !docs[d] };
                      setDocs(next);
                      if (!next[d] && files[d]) {
                        const rest = { ...files };
                        delete rest[d];
                        setFiles(rest);
                      }
                    }}
                  >
                    {docs[d] ? "I have it" : "Send later"}
                  </button>
                </div>
              </div>
            ))}
          </div>
          {shownDocs.includes("PHOTOS") && docs.PHOTOS && !files.PHOTOS && (
            <div className="alert info">
              Add at least one photo of the damage, or switch photos to "send later".
            </div>
          )}
        </section>
      )}

      {step === 5 && (
        <section>
          <h1>What did the garage quote?</h1>
          {claimType === "theft" ? (
            <div className="alert info">
              Theft has no parts estimate. Nothing to enter here.
            </div>
          ) : (
            <>
              <p className="lede">
                Any garage — network or not — can write this estimate for you. No estimate yet?
                That's fine — file anyway, and add it when you have it.
              </p>
              {!skipEstimate &&
                lines.map((l, i) => (
                  <div className="line-edit" key={i}>
                    <input
                      placeholder="Item (rear bumper)"
                      value={l.item}
                      onChange={(e) => {
                        const next = [...lines];
                        next[i] = { ...next[i], item: e.target.value };
                        setLines(next);
                      }}
                    />
                    <select
                      value={l.part_type}
                      onChange={(e) => {
                        const next = [...lines];
                        next[i] = { ...next[i], part_type: e.target.value };
                        setLines(next);
                      }}
                    >
                      {PART_TYPES.map((p) => (
                        <option key={p} value={p}>{p}</option>
                      ))}
                    </select>
                    <input
                      type="number"
                      placeholder="Amount ₹"
                      value={l.amount_inr}
                      onChange={(e) => {
                        const next = [...lines];
                        next[i] = { ...next[i], amount_inr: e.target.value };
                        setLines(next);
                      }}
                    />
                    <button
                      className="icon"
                      onClick={() => setLines(lines.filter((_, j) => j !== i))}
                      aria-label="Remove line"
                    >
                      ×
                    </button>
                  </div>
                ))}
              <div className="row gap">
                {!skipEstimate && (
                  <button
                    className="btn ghost small"
                    onClick={() =>
                      setLines([...lines, { item: "", part_type: "metal", amount_inr: "" }])
                    }
                  >
                    + Add a line
                  </button>
                )}
                <label className="check inline">
                  <input
                    type="checkbox"
                    checked={skipEstimate}
                    onChange={(e) => {
                      setSkipEstimate(e.target.checked);
                      if (e.target.checked) setLines([]);
                    }}
                  />
                  I don't have an estimate yet
                </label>
              </div>
            </>
          )}
        </section>
      )}

      {step === 6 && (
        <section>
          <h1>Here's the picture</h1>
          <p className="lede">
            This is what we can tell you before you commit. Nothing is final yet.
          </p>
          {previewing && <div className="card muted">Working out your estimate…</div>}
          {previewErr && <div className="alert error">{previewErr}</div>}
          {preview && (
            <>
              <div className="card payout">
                <div className="tiny muted">Estimated payout</div>
                <div className="big">{money(preview.estimated_payable_inr)}</div>
                <div className="tiny muted">
                  {preview.estimated_payable_inr === null
                    ? "The estimate is calculated once your claim is checked. Never a promise."
                    : "Estimated, not final. Your insurer confirms the amount."}
                </div>
                {preview.customer_pays_inr !== null && (
                  <div className="tiny muted">You would pay {money(preview.customer_pays_inr)}</div>
                )}
              </div>

              {claimType !== "theft" && estimateLines.length > 0 && (
                <div className="card">
                  <div className="row between">
                    <strong>Your estimate</strong>
                    <span className="muted">{money(preview.gross_estimate_inr)}</span>
                  </div>
                  <table className="lines">
                    <tbody>
                      {estimateLines.map((l, i) => (
                        <tr key={i}>
                          <td>{l.item}</td>
                          <td className="muted">{l.part_type}</td>
                          <td className="num">{money(l.amount_inr)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="tiny muted">
                    Depreciation is applied per part once the claim is checked.
                  </div>
                </div>
              )}

              {claimType === "theft" && (
                <div className="card">
                  <strong>Settled on insured value</strong>
                  <p className="tiny muted">
                    IDV{" "}
                    {money(
                      preview.decision && preview.decision.facts
                        ? preview.decision.facts.idv_inr
                        : policy && policy.idv_inr
                    )}{" "}
                    minus the ₹1,000 deductible. No parts breakdown.
                  </p>
                </div>
              )}

              <div className="card">
                <strong>Still to send</strong>
                {preview.missing_documents && preview.missing_documents.length > 0 ? (
                  <ul className="plain">
                    {preview.missing_documents.map((d) => (
                      <li key={d}>{DOC_LABEL[d] || d}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="tiny muted">Everything we need is attached.</p>
                )}
                <div className="tiny muted">You can send these later from the tracker.</div>
              </div>

              <div className="card">
                <strong>What it costs you either way</strong>
                <ul className="plain">
                  <li>₹1,000 deductible is deducted from any approved amount.</li>
                  <li>
                    {policy && policy.ncb_percent > 0
                      ? `Your ${policy.ncb_percent}% no-claim bonus is at risk if you claim.`
                      : "No no-claim bonus at risk on this policy."}
                  </li>
                </ul>
              </div>

              {(preview.garage || payload.garage_name) && (
                <div className="card">
                  {preview.garage ? (
                    <>
                      <span className={"pill " + (preview.garage.network ? "ok" : "warn")}>
                        {preview.garage.network ? "Cashless garage" : "Reimbursement garage"}
                      </span>
                      <div className="tiny muted">
                        {preview.garage.network
                          ? "We settle with the garage directly."
                          : "You pay the garage and we reimburse you."}
                      </div>
                    </>
                  ) : (
                    <>
                      <span className="pill warn">Garage not in our network list</span>
                      <div className="tiny muted">
                        {payload.garage_name} — our team will coordinate the repairs with you.
                      </div>
                    </>
                  )}
                </div>
              )}

              {submitErr && <div className="alert error">{submitErr}</div>}
              <button className="btn primary" onClick={submit} disabled={submitting || previewing}>
                {submitting ? "Submitting…" : "Submit claim"}
              </button>
              <p className="tiny muted center">
                Estimated payout, not a settlement. You can withdraw before approval.
              </p>
            </>
          )}
        </section>
      )}

      <nav className="wizard-nav">
        <button className="btn ghost" onClick={() => setStep(Math.max(0, prevStep()))} disabled={step === 0}>
          Back
        </button>
        {step < 6 ? (
          <button className="btn primary" onClick={() => setStep(nextStep())} disabled={!canNext()}>
            Continue
          </button>
        ) : (
          <button className="btn ghost" onClick={() => onOpenTracked()}>
            My claims
          </button>
        )}
      </nav>

      <div className="progress">
        {STEPS.map((s, i) => (
          <div key={s} className={"dot" + (i <= step ? " on" : "")} title={s} />
        ))}
      </div>
      <div className="tiny muted center">
        Step {step + 1} of {STEPS.length} · {STEPS[step]}
      </div>
    </main>
  );
}

/* ----------------------------------------------------------------- tracker */

const NEXT_TEXT = {
  SUBMITTED: "We're checking the details. You'll hear from us shortly.",
  DOCS_PENDING: "Send the missing documents and we'll pick it straight back up.",
  CUSTOMER_CONFIRMATION_PENDING: "You have a decision to make — open the messages below.",
  MANUAL_REVIEW: "Someone is reviewing this by hand. No action needed from you right now.",
  SENIOR_REVIEW: "A senior reviewer is looking at this. No action needed.",
  FAST_TRACK_APPROVED: "Approved. We'll settle with the garage.",
  APPROVED: "Approved. Settlement starts now.",
  SETTLED: "Settled. Nothing further is needed.",
  REJECT_RECOMMENDED: "We're checking something. Nothing is decided yet.",
  REJECTED: "This claim could not be approved. The message explains why.",
  AUTO_CLOSED: "This claim was closed because we didn't hear back.",
  WITHDRAWN: "You withdrew this claim. Your no-claim bonus is preserved.",
};

function Tracker({ claimId, onHome, onNew }) {
  const [claim, setClaim] = useState(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState("");
  const [note, setNote] = useState("");

  async function load(silent) {
    if (!silent) setLoading(true);
    try {
      const c = await api("/api/claims/" + claimId);
      setClaim(c);
      setErr("");
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(false);
    const t = setInterval(() => load(true), 6000);
    return () => clearInterval(t);
  }, [claimId]);

  async function sendDoc(doc, file) {
    setSending(doc);
    try {
      const fd = new FormData();
      fd.append("doc_code", doc);
      fd.append("actor", "customer");
      fd.append("file", file);
      await api("/api/claims/" + claimId + "/upload-document", { method: "POST", body: fd });
      await load(true);
    } catch (e) {
      setErr(e.message);
    } finally {
      setSending("");
    }
  }

  async function withdraw() {
    if (!confirm("Withdraw this claim? Your no-claim bonus is preserved. This cannot be undone.")) return;
    try {
      await api("/api/claims/" + claimId + "/withdraw", {
        method: "POST",
        body: JSON.stringify({ actor: "customer", reason: "customer declined after advisory" }),
      });
      await load(true);
    } catch (e) {
      setErr(e.message);
    }
  }

  async function addNote() {
    if (!note.trim()) return;
    try {
      await api("/api/claims/" + claimId + "/notes", {
        method: "POST",
        body: JSON.stringify({ body: note.trim(), actor: "customer" }),
      });
      setNote("");
      await load(true);
    } catch (e) {
      setErr(e.message);
    }
  }

  if (loading && !claim) return <main className="app-body"><div className="card muted">Loading your claim…</div></main>;
  if (err && !claim)
    return (
      <main className="app-body">
        <div className="alert error">{err}</div>
        <button className="btn ghost" onClick={() => load(false)}>Try again</button>
        <button className="btn primary" onClick={onNew}>Start a new claim</button>
      </main>
    );
  if (!claim) return null;

  const approved = claim.status === "APPROVED" || claim.status === "FAST_TRACK_APPROVED";
  const closed = ["SETTLED", "REJECTED", "AUTO_CLOSED", "WITHDRAWN"].includes(claim.status);

  return (
    <main className="app-body">
      <p className="tiny">
        <a href="#" onClick={(e) => { e.preventDefault(); onHome(); }}>← My claims</a>
      </p>
      <div className="row between">
        <div>
          <div className="tiny muted">Claim</div>
          <h1>{claim.claim_id}</h1>
        </div>
        <span className={"pill status " + claim.status.toLowerCase()}>{STATUS_LABEL[claim.status] || claim.status}</span>
      </div>
      <div className="tiny muted">
        {claim.make_model} · {claim.reg_no} · {claim.claim_type}
      </div>

      <div className="card payout">
        <div className="tiny muted">{approved ? "Approved amount" : "Estimated payout"}</div>
        <div className="big">
          {money(approved ? claim.approved_amount_inr ?? claim.estimated_payable_inr : claim.estimated_payable_inr)}
        </div>
        <div className="tiny muted">
          {approved
            ? "This is approved. Settlement is next."
            : claim.estimated_payable_inr === null
            ? "An estimate appears here once your claim has been checked."
            : "Estimated, not final."}
        </div>
        {claim.customer_pays_inr !== null && claim.customer_pays_inr !== undefined && (
          <div className="tiny muted">Your share: {money(claim.customer_pays_inr)}</div>
        )}
      </div>

      {claim.status === "SETTLED" && claim.approved_amount_inr != null && (
        <div className="card settled">
          <div className="tiny muted">Claim settled</div>
          <div className="big">{money(claim.approved_amount_inr)}</div>
          <div className="tiny muted">
            Paid on {claim.status_updated_at}. Nothing more to do — this claim is closed.
          </div>
        </div>
      )}

      <div className="card">
        <strong>What's happening</strong>
        <p className="tiny">{NEXT_TEXT[claim.status] || "We're working on it."}</p>
        {claim.status === "REJECT_RECOMMENDED" && (
          <p className="tiny muted">
            We haven't rejected anything. If we do, you'll get a message explaining why and how to respond.
          </p>
        )}
      </div>

      {claim.documents_missing && claim.documents_missing.length > 0 && !closed && (
        <div className="card">
          <strong>What we need from you</strong>
          <p className="tiny muted">Take a photo or attach the file. It goes straight onto the claim.</p>
          <div className="list">
            {claim.documents_missing.map((d) => (
              <div className="doc-row" key={d}>
                <div>
                  <strong>{DOC_LABEL[d] || d}</strong>
                  <div className="tiny muted">Not received yet</div>
                </div>
                <label className="btn ghost small upload-btn">
                  {sending === d ? "Uploading…" : "Upload"}
                  <input
                    type="file"
                    accept="image/*,.pdf"
                    hidden
                    disabled={sending === d}
                    onChange={(e) => {
                      const f = e.target.files && e.target.files[0];
                      if (f) sendDoc(d, f);
                      e.target.value = "";
                    }}
                  />
                </label>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card">
        <strong>What happens next</strong>
        <p className="tiny">
          {closed
            ? "This claim is closed. You can file a new claim at any time."
            : "We'll message you at each step. You don't need to call."}
        </p>
      </div>

      <div className="card">
        <strong>Timeline</strong>
        <ul className="timeline">
          {[...claim.status_history].reverse().map((h, i) => (
            <li key={i}>
              <div className="dotline" />
              <div>
                <strong>{STATUS_LABEL[h.to_status] || h.to_status}</strong>
                <div className="tiny muted">
                  {h.changed_at} · {h.actor}
                  {h.reason ? " · " + h.reason : ""}
                </div>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="card">
        <strong>Messages we sent</strong>
        {claim.outbox.length === 0 && <p className="tiny muted">No messages yet.</p>}
        <ul className="plain">
          {claim.outbox.map((o) => (
            <li key={o.id}>
              <strong>{o.template}</strong>
              <div className="tiny muted">{o.created_at}</div>
              {o.payload && o.payload.body && <div className="tiny">{o.payload.body}</div>}
            </li>
          ))}
        </ul>
      </div>

      {claim.status === "CUSTOMER_CONFIRMATION_PENDING" && (
        <NcbDecision claim={claim} onChanged={() => load(true)} />
      )}

      {!closed && claim.status !== "CUSTOMER_CONFIRMATION_PENDING" && (
        <p className="tiny muted center">
          <a href="#" onClick={(e) => { e.preventDefault(); if (confirm("Withdraw this claim? Your no-claim bonus is preserved.")) withdraw(); }}>
            Withdraw this claim
          </a>
        </p>
      )}

      <div className="card">
        <strong>Add something to your claim</strong>
        <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="A detail we should know…" />
        <button className="btn ghost small" onClick={addNote}>Send to the team</button>
      </div>

      <button className="btn primary" onClick={onNew}>File another claim</button>
    </main>
  );
}

function NcbDecision({ claim, onChanged }) {
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const payout = claim.estimated_payable_inr;
  const ncbValue = Math.round(
    ((claim.ncb_percent || 0) / 100) * (claim.base_od_premium_inr || 0)
  );
  const claimNowBetter = payout !== null && ncbValue > 0 && payout >= ncbValue;
  const diff = payout !== null && ncbValue > 0 ? Math.abs(payout - ncbValue) : null;

  async function act(kind) {
    setBusy(kind);
    setErr("");
    try {
      if (kind === "withdraw") {
        if (!confirm("Withdraw this claim? Your no-claim bonus is preserved. This cannot be undone.")) {
          setBusy("");
          return;
        }
        await api("/api/claims/" + claim.claim_id + "/withdraw", {
          method: "POST",
          body: JSON.stringify({
            actor: "customer",
            reason: "declined after NCB advisory: keeping the bonus",
          }),
        });
      } else {
        await api("/api/claims/" + claim.claim_id + "/notes", {
          method: "POST",
          body: JSON.stringify({
            body:
              "Customer reviewed the NCB advisory and chose to continue with the claim (payout ~" +
              money(payout) +
              " vs bonus " +
              money(ncbValue) +
              ").",
            actor: "customer",
          }),
        });
      }
      await onChanged();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="card warnbox">
      <strong>Claim now, or keep your no-claim bonus?</strong>
      <p className="tiny">
        Your {claim.ncb_percent}% bonus is worth {money(ncbValue)} off next year's premium. Claiming this
        sets it to zero.
      </p>
      <div className="ncb-options">
        <div className="ncb-option">
          <div className="tiny muted">Claim now</div>
          <div className="ncb-amount">{money(payout)}</div>
          <div className="tiny muted">lose the {claim.ncb_percent}% bonus</div>
        </div>
        <div className="ncb-option">
          <div className="tiny muted">Keep the bonus</div>
          <div className="ncb-amount">{money(0)}</div>
          <div className="tiny muted">bonus {money(ncbValue)} next year</div>
        </div>
      </div>
      {diff !== null && (
        <p className="tiny">
          <strong>
            {claimNowBetter ? "Claiming is better" : "Keeping the bonus is better"} by {money(diff)}.
          </strong>{" "}
          The choice is yours either way.
        </p>
      )}
      {err && <div className="alert error">{err}</div>}
      <div className="row gap">
        <button className="btn primary small" disabled={busy !== ""} onClick={() => act("continue")}>
          {busy === "continue" ? "Recording…" : "Continue with claim"}
        </button>
        <button className="btn ghost small" disabled={busy !== ""} onClick={() => act("withdraw")}>
          {busy === "withdraw" ? "Withdrawing…" : "Withdraw and keep my bonus"}
        </button>
      </div>
    </div>
  );
}
