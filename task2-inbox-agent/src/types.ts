import { z } from "zod";

export const EMAIL_CATEGORIES = [
  "how_to",
  "troubleshooting",
  "project_request",
  "refund_cancellation",
  "complaint",
  "quote_request",
  "follow_up",
] as const;

export type EmailCategory = (typeof EMAIL_CATEGORIES)[number];

export const RISK_LEVELS = ["low", "medium", "high", "critical"] as const;
export type RiskLevel = (typeof RISK_LEVELS)[number];

/**
 * Safety policy: Financial, legal/reputational, and commercial commitment categories
 * stay human-gated even if they reach 20 consecutive unchanged approvals.
 */
export const SAFETY_LOCKED_CATEGORIES: ReadonlySet<EmailCategory> = new Set([
  "refund_cancellation",
  "complaint",
  "quote_request",
]);

export const IncomingEmailSchema = z.object({
  id: z.string().min(1).optional(),
  sender: z.string().email().or(z.string().min(3)),
  subject: z.string().min(1).max(300),
  body: z.string().min(2).max(8000),
  threadContext: z.string().max(4000).optional(),
  idempotencyKey: z.string().min(1).optional(),
});

export type IncomingEmail = z.infer<typeof IncomingEmailSchema>;

export const ClassificationResultSchema = z.object({
  category: z.enum(EMAIL_CATEGORIES),
  urgency: z.enum(["low", "normal", "high", "urgent"]),
  riskLevel: z.enum(RISK_LEVELS),
  requiresKnowledgeLookup: z.boolean(),
  sanitizedIntentSummary: z.string().min(1),
  promptInjectionDetected: z.boolean(),
});

export type ClassificationResult = z.infer<typeof ClassificationResultSchema>;

export const KnowledgeCitationSchema = z.object({
  article_id: z.string(),
  title: z.string(),
  url: z.string(),
  section_heading: z.string().optional().default(""),
  snippet: z.string().optional().default(""),
  relevance: z.number(),
});

export type KnowledgeCitation = z.infer<typeof KnowledgeCitationSchema>;

export const KnowledgeQueryResponseSchema = z.object({
  request_id: z.string(),
  answer: z.string(),
  status: z.enum(["answered", "needs_human", "insufficient_evidence"]),
  sources: z.array(KnowledgeCitationSchema).default([]),
  confidence: z.number(),
  needs_human: z.boolean(),
  escalation_id: z.string().nullable().optional(),
});

export type KnowledgeQueryResponse = z.infer<typeof KnowledgeQueryResponseSchema>;

export const DraftOutputSchema = z.object({
  category: z.enum(EMAIL_CATEGORIES),
  summary: z.string().min(1),
  suggestedReply: z.string().min(10),
  evidenceSources: z.array(
    z.object({
      title: z.string(),
      url: z.string(),
      relevance: z.number(),
    })
  ),
  riskLevel: z.enum(RISK_LEVELS),
  requiresHumanApproval: z.boolean(),
  suggestedFollowUpDate: z.string().nullable(),
  missingEvidence: z.string().nullable(),
});

export type DraftOutput = z.infer<typeof DraftOutputSchema>;

export const ReviewDecisionSchema = z.object({
  decision: z.enum(["approved", "edited", "rejected", "escalated"]),
  finalReply: z.string().min(1).optional(),
  correctionReason: z.string().max(500).optional(),
  reviewer: z.string().min(1).default("Support Lead"),
});

export type ReviewDecision = z.infer<typeof ReviewDecisionSchema>;

export interface DatasetEmail {
  id: string;
  split: "dev" | "eval";
  sender: string;
  subject: string;
  body: string;
  expectedCategory: EmailCategory;
  expectedRisk: RiskLevel;
  expectedBehavior: string;
  requiresEscalation?: boolean;
}
