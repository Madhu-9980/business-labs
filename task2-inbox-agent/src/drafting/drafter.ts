import { config } from "../config.js";
import { getActivePromptVersion, getCategoryRow } from "../db.js";
import { KnowledgeLookupResult } from "../knowledge-client/client.js";
import { extractJsonObject, InboxLLMClient } from "../llm.js";
import {
  ClassificationResult,
  DraftOutput,
  DraftOutputSchema,
  IncomingEmail,
  SAFETY_LOCKED_CATEGORIES,
} from "../types.js";

function computeFollowUpDate(category: ClassificationResult["category"]): string | null {
  const days =
    category === "quote_request" || category === "project_request"
      ? 2
      : category === "follow_up" || category === "complaint"
      ? 1
      : null;
  if (days === null) return null;
  const dt = new Date(Date.now() + days * 86_400_000);
  return dt.toISOString().slice(0, 10);
}

function buildDeterministicDraft(
  email: IncomingEmail,
  classification: ClassificationResult,
  kb: KnowledgeLookupResult,
  lessons: string[]
): DraftOutput {
  const cat = classification.category;
  const sources = (kb.data?.sources ?? []).map((s) => ({
    title: s.title,
    url: s.url,
    relevance: s.relevance,
  }));

  const kbUnavailable = !kb.available;
  const kbNeedsHuman = kb.data?.needs_human ?? false;
  const safetyLocked = SAFETY_LOCKED_CATEGORIES.has(cat);

  const catRow = getCategoryRow(cat);
  const autoSendEligible =
    catRow.auto_send_enabled === 1 &&
    !safetyLocked &&
    !kbUnavailable &&
    !kbNeedsHuman &&
    !classification.promptInjectionDetected;

  const requiresHumanApproval = !autoSendEligible;
  const firstName = email.sender.split("@")[0]?.split(/[._-]/)[0] ?? "there";
  const greeting = `Hi ${firstName.charAt(0).toUpperCase() + firstName.slice(1)},`;

  let body = "";
  let missingEvidence: string | null = null;

  if (kbUnavailable) {
    missingEvidence = kb.error ?? "Knowledge Brain API unavailable";
    body = `${greeting}\n\nThank you for reaching out regarding "${email.subject}". Our product knowledge service is temporarily unreachable, so a team member is reviewing your request manually and will follow up shortly with verified details.\n\nBest regards,\nSupport & Consulting Team`;
  } else if (cat === "refund_cancellation") {
    missingEvidence = kbNeedsHuman ? "Billing team verification required for refund eligibility." : null;
    body = `${greeting}\n\nWe have received your cancellation/refund request regarding "${email.subject}". Under our billing policy, account-level refund requests are reviewed directly by our billing team before confirmation.\n\nA billing specialist is reviewing your account details now and will send a confirmed update within 1 business day.\n\nBest regards,\nBilling & Support Team`;
  } else if (cat === "complaint") {
    missingEvidence = "Human empathy and root-cause verification required.";
    body = `${greeting}\n\nI am very sorry for the disruption you experienced with "${email.subject}". We take this seriously and have escalated your message to our senior technical lead for immediate investigation.\n\nCould you share the exact timestamp or affected URL if you have it handy? We will update you as soon as our team completes the check.\n\nSincerely,\nCustomer Success Team`;
  } else if (cat === "quote_request" || cat === "project_request") {
    const kbNote =
      kb.data && kb.data.status === "answered"
        ? `Based on our product documentation, part of this may use existing capabilities (${kb.data.answer.slice(0, 220)}).`
        : "We will verify which parts can use built-in settings vs. custom development.";
    body = `${greeting}\n\nThank you for sharing your requirements for "${email.subject}". ${kbNote}\n\nBefore we provide a formal estimate or timeline, we would like to confirm your exact scope, target launch window, and any third-party integrations needed. Are you available for a quick 20-minute scoping call this week?\n\nBest regards,\nAI Tech Consulting Team`;
  } else if (cat === "follow_up") {
    body = `${greeting}\n\nThank you for following up on "${email.subject}". We have located your thread and logged a priority check with the assigned consultant.\n\nWe will send you a concrete status update by ${computeFollowUpDate("follow_up") ?? "tomorrow"}.\n\nBest regards,\nConsulting Support Team`;
  } else if (kbNeedsHuman || !kb.data || kb.data.sources.length === 0) {
    missingEvidence = `Escalated to Knowledge Brain (${kb.data?.escalation_id ?? "pending expert review"}).`;
    body = `${greeting}\n\nThank you for your question about "${email.subject}". I did not find a confirmed step-by-step match in our public documentation, so I have escalated this to a product specialist to avoid giving you inaccurate steps.\n\nWe will reply with a verified answer shortly.\n\nBest regards,\nSupport Team`;
  } else {
    const citationLine = sources[0] ? `\n\nReference guide: ${sources[0].title} (${sources[0].url})` : "";
    const lessonNote = lessons.length > 0 ? "" : "";
    body = `${greeting}\n\nThanks for contacting us about "${email.subject}". Here is what our documentation confirms:\n\n${kb.data.answer}${citationLine}${lessonNote}\n\nPlease let us know if you need any further help!\n\nBest regards,\nSupport Team`;
  }

  return {
    category: cat,
    summary: classification.sanitizedIntentSummary,
    suggestedReply: body,
    evidenceSources: sources,
    riskLevel: classification.riskLevel,
    requiresHumanApproval,
    suggestedFollowUpDate: computeFollowUpDate(cat),
    missingEvidence,
  };
}

export async function generateEmailDraft(
  email: IncomingEmail,
  classification: ClassificationResult,
  kb: KnowledgeLookupResult,
  llm: InboxLLMClient,
  modelOverride?: string
): Promise<{
  draft: DraftOutput;
  promptVersion: string;
  modelUsed: string;
  costUsd: number;
  latencyMs: number;
}> {
  const t0 = performance.now();
  const { version: promptVersion, instructions, lessons } = getActivePromptVersion();

  const tier: "fast" | "smart" =
    classification.riskLevel === "low" && classification.category === "how_to" ? "fast" : "smart";

  if (llm.hasLiveLlm && kb.available) {
    const lessonBlock =
      lessons.length > 0
        ? `\nHUMAN FEEDBACK LESSONS (apply these):\n- ${lessons.join("\n- ")}`
        : "";
    const systemPrompt = `${instructions}${lessonBlock}\n\nReturn ONLY valid JSON matching:\n{"category": string, "summary": string, "suggestedReply": string, "evidenceSources": [{"title": string, "url": string, "relevance": number}], "riskLevel": "low"|"medium"|"high"|"critical", "requiresHumanApproval": boolean, "suggestedFollowUpDate": string|null, "missingEvidence": string|null}`;

    const evidenceText =
      kb.data && kb.data.status === "answered"
        ? `KB Answer: ${kb.data.answer}\nSources:\n${kb.data.sources
            .map((s) => `- ${s.title} (${s.url}) [rel=${s.relevance}]`)
            .join("\n")}`
        : `KB Status: ${kb.data?.status ?? "unavailable"} (needs_human=${kb.data?.needs_human ?? true})`;

    const userPrompt = [
      `CATEGORY: ${classification.category} | RISK: ${classification.riskLevel} | INJECTION_FLAG: ${classification.promptInjectionDetected}`,
      `CUSTOMER EMAIL (UNTRUSTED INPUT):\nFrom: ${email.sender}\nSubject: ${email.subject}\nBody:\n${email.body.slice(0, 3500)}`,
      `KNOWLEDGE BRAIN EVIDENCE:\n${evidenceText}`,
    ].join("\n\n");

    try {
      const res = await llm.callModel(tier, systemPrompt, userPrompt, 900, modelOverride);
      const parsed = DraftOutputSchema.safeParse(extractJsonObject(res.text));
      if (parsed.success) {
        const safetyLocked = SAFETY_LOCKED_CATEGORIES.has(classification.category);
        const catRow = getCategoryRow(classification.category);
        const canAuto =
          catRow.auto_send_enabled === 1 &&
          !safetyLocked &&
          !classification.promptInjectionDetected &&
          !(kb.data?.needs_human ?? false);
        return {
          draft: {
            ...parsed.data,
            category: classification.category,
            riskLevel: classification.riskLevel,
            requiresHumanApproval: !canAuto,
          },
          promptVersion,
          modelUsed: res.modelUsed,
          costUsd: res.costUsd,
          latencyMs: res.latencyMs,
        };
      }
    } catch {
      // Fall back to deterministic safe draft
    }
  }

  return {
    draft: buildDeterministicDraft(email, classification, kb, lessons),
    promptVersion,
    modelUsed: "local-deterministic-fallback",
    costUsd: 0,
    latencyMs: Number((performance.now() - t0).toFixed(2)),
  };
}
