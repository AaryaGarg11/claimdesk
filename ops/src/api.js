export const API = import.meta.env.VITE_API_URL || "http://localhost:8000";

export const STATUSES = [
  "SUBMITTED",
  "DOCS_PENDING",
  "CUSTOMER_CONFIRMATION_PENDING",
  "FAST_TRACK_APPROVED",
  "APPROVED",
  "SETTLED",
  "MANUAL_REVIEW",
  "SENIOR_REVIEW",
  "REJECT_RECOMMENDED",
  "REJECTED",
  "AUTO_CLOSED",
  "WITHDRAWN",
];

export const STATUS_LABEL = {
  SUBMITTED: "Submitted",
  DOCS_PENDING: "Docs pending",
  CUSTOMER_CONFIRMATION_PENDING: "Customer decision",
  FAST_TRACK_APPROVED: "Fast-track approved",
  APPROVED: "Approved",
  SETTLED: "Settled",
  MANUAL_REVIEW: "Manual review",
  SENIOR_REVIEW: "Senior review",
  REJECT_RECOMMENDED: "Rejection recommended",
  REJECTED: "Rejected",
  AUTO_CLOSED: "Auto closed",
  WITHDRAWN: "Withdrawn",
};

export const DOC_LABEL = {
  RC: "RC",
  DRIVING_LICENCE: "Driving licence",
  REPAIR_ESTIMATE: "Repair estimate",
  PHOTOS: "Photos",
  FIR: "FIR",
  BOTH_KEYS: "Both keys",
};

export async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const text = await res.text();
  let body = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = { detail: text };
  }
  if (!res.ok) {
    const msg = body && body.detail ? body.detail : "Request failed (" + res.status + ")";
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return body;
}

export const money = (v) =>
  v === null || v === undefined ? "—" : "₹" + Number(v).toLocaleString("en-IN");
