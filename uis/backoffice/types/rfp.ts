// Mirrors services/api/app/rfp/schemas.py.

export type RfpStatus =
  | "analyzing"
  | "discarded"
  | "intake_complete"
  | "drafting"
  | "under_evaluation"
  | "needs_human_review"
  | "waiting_for_approval"
  | "done";
export type RfpQueue =
  | "proposal_generation_queue"
  | "approval_queue"
  | "approval_processing"
  | "department_owners";
export type RfpAction = "approve" | "request_changes" | "reject";
export type DepartmentId = "seleccion" | "capacitacion" | "soporte";

export interface RfpTicketCreated {
  ticket_id: string;
  status: RfpStatus;
}

export interface RfpTicketSummary {
  ticket_id: string;
  status: RfpStatus;
  original_filename: string;
  client_name: string | null;
  error: string | null;
  routing_next: RfpQueue | null;
  created_at: string;
  updated_at: string;
}

/** Data of the `rfp_ticket_created` event. */
export interface RfpTicketCreatedEvent {
  ticket_id: string;
  rfp_id: string;
  client_name: string | null;
  client_hq: "Spain" | "Miami" | null;
  services_requested: string[] | null;
  status: RfpStatus;
  created_at: string;
}

export interface RfpReadability {
  word_count: number;
  estimated_tokens: number;
  flesch_kincaid_grade: number | null;
  gunning_fog: number | null;
  flesch_reading_ease: number | null;
  note: string | null;
  complexity: "low" | "medium" | "high";
}

export interface RfpMetadata {
  rfp_id: string;
  client_name: string | null;
  client_hq: "Spain" | "Miami" | null;
  client_location: string | null;
  client_contact: string | null;
  client_reference: string | null;
  services_requested: string[] | null;
  scope: string | null;
  deadline: string | null;
  deadline_date: string | null;
  deadline_type: "proposal_due" | "service_start" | null;
  budget_range: string | null;
  departments_needed: DepartmentId[] | null;
  currency: "EUR" | "USD" | null;
  readability: RfpReadability | null;
}

export interface RfpEvaluation {
  readability: { pass: boolean; score: number | null };
  relevance: { pass: boolean; missing_aspects: string[] };
  compliance: { pass: boolean; rule_ids: string[]; violations: string[] };
  overall_pass: boolean;
  iterations: number;
}

export interface RfpSection {
  department_id: DepartmentId;
  contact: string;
  key_aspects: string[];
  figures: Record<string, string | null>;
  open_questions: string[];
  generation_status: "drafting" | "under_evaluation" | "passed" | "needs_human_review" | null;
  draft_content: string | null;
  evaluation_results: RfpEvaluation | null;
  approval_status: "pending" | "approved" | "rejected" | "changes_requested" | null;
  approver: string | null;
  approved_at: string | null;
  revisions: number | null;
  commitments: RfpCommitments | null;
  last_decision: {
    decision: RfpAction;
    actor: string;
    comment: string | null;
    requested_changes: string | null;
    conflict_id: string | null;
  } | null;
  owner: string;
  busy: boolean;
  actions: RfpAction[];
  can_decide: boolean;
}

/** What a draft commits Nexova to. Each department has its own keys. */
export interface RfpCommitments {
  currencies: string[];
  last_close_days?: number | null;
  starts_after_selection?: boolean;
  training_start_days?: number | null;
  response_sla_hours?: number | null;
  support_agents?: number | null;
}

export interface RfpArbitration {
  conflict_id: string;
  arbiter: string;
  resolution: string;
  departments: DepartmentId[];
  at: string;
}

export interface RfpDocument {
  content: string;
  generated_at: string;
  sections: { department: DepartmentId; approver: string; approved_at: string }[];
}

export interface RfpTraceEvent {
  ts: string;
  duration_ms: number;
  agent: string;
  department: DepartmentId | null;
  outcome: "ok" | "paused" | "failed";
}

export interface RfpSynthesis {
  summary: string;
  by_department: {
    department: DepartmentId;
    needs: string[];
    open_questions: string[];
    contact: string;
  }[];
  client_questions: string[];
  contradictions: string[];
  unmapped_requests: string[];
}

export interface RfpTicketDetail extends RfpTicketSummary {
  status_history: { status: RfpStatus; at: string }[];
  classifier_result: { is_rfp: boolean; confidence: number; reason: string } | null;
  metadata: RfpMetadata | null;
  sections: RfpSection[];
  synthesis: RfpSynthesis | null;
  arbitrations: RfpArbitration[];
}
