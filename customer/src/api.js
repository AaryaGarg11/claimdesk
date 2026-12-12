export const API = import.meta.env.VITE_API_URL || "http://localhost:8000";

export async function api(path, opts = {}) {
  const headers = {};
  if (!(opts.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(API + path, { headers, ...opts });
  const text = await res.text();
  let body = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = { detail: text };
  }
  if (!res.ok) {
    const msg = body && body.detail ? body.detail : "Request failed (" + res.status + ")";
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    throw err;
  }
  return body;
}

export const money = (v) =>
  v === null || v === undefined ? "—" : "₹" + Number(v).toLocaleString("en-IN");

export const STATUS_LABEL = {
  SUBMITTED: "Submitted",
  DOCS_PENDING: "Waiting for documents",
  CUSTOMER_CONFIRMATION_PENDING: "Your decision needed",
  FAST_TRACK_APPROVED: "Approved — fast track",
  APPROVED: "Approved",
  SETTLED: "Settled",
  MANUAL_REVIEW: "Being reviewed",
  SENIOR_REVIEW: "Senior review",
  REJECT_RECOMMENDED: "Under review",
  REJECTED: "Rejected",
  AUTO_CLOSED: "Closed",
  WITHDRAWN: "Withdrawn",
};

export const DOC_LABEL = {
  RC: "Registration certificate (RC)",
  DRIVING_LICENCE: "Driving licence",
  REPAIR_ESTIMATE: "Repair estimate",
  PHOTOS: "Photos of the damage",
  FIR: "Police FIR",
  BOTH_KEYS: "Both car keys",
};

export const ALL_DOCS = ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS", "FIR", "BOTH_KEYS"];
