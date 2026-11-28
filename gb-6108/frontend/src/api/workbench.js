import { request } from "./http.js";

export const api = {
  config: () => request("/workbench"),
  login: data => request("/auth/login", {method: "POST", data}),
  cases: () => request("/cases"),
  createCase: data => request("/cases", {method: "POST", data}),
  deleteCase: id => request(`/cases/${id}`, {method: "DELETE"}),
  runs: () => request("/runs"),
  run: (id, signal) => request(`/runs/${id}`, {signal}),
  enqueue: (id, data) => request(`/cases/${id}/runs`, {method: "POST", data}),
  review: id => request(`/runs/${id}/review`),
  submitReview: (id, data) => request(`/runs/${id}/review`, {method: "POST", data}),
  export: id => request(`/runs/${id}/export`, {raw: true}),
  audit: () => request("/audit", {signal: AbortSignal.timeout(5000)}),
  segments: () => request("/backups/segments"),
  sealSegment: () => request("/backups/segments", {method: "POST"}),
  recoveries: () => request("/recovery/jobs"),
  recovery: (id, signal) => request(`/recovery/jobs/${id}`, {signal}),
  startRecovery: data => request("/recovery/jobs", {method: "POST", data}),
  drillRecovery: () => request("/drill/recovery"),
  drillEvidence: () => request("/drill/evidence"),
  drillExport: id => request(`/drill/evidence/runs/${id}/export`, {raw: true}),
};
