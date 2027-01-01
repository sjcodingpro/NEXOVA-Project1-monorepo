// Mirrors services/api/app/rfp/schemas.py.

export type RfpStatus =
  | "analyzing"
  | "discarded"
  | "intake_complete"
  | "drafting"
  | "under_evaluation"
  | "needs_human_review";
export type RfpQueue = "proposal_generation_queue" | "approval_queue";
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
  approval_status: "pending" | null;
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
}
