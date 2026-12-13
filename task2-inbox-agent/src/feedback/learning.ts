import crypto from "node:crypto";
import { config } from "../config.js";
import { db, logAudit, utcNow } from "../db.js";
import { EmailCategory, ReviewDecision, SAFETY_LOCKED_CATEGORIES } from "../types.js";

/**
 * Normalized text comparison (ignores trivial whitespace/CRLF differences,
 * detects any real wording, factual, or tone changes made by the human).
 */
export function normalizeReplyText(text: string): string {
  return text.replace(/\r\n/g, "\n").replace(/[ \t]+/g, " ").trim();
}

export function computeWordSimilarity(a: string, b: string): number {
  const wa = normalizeReplyText(a).toLowerCase().split(/\s+/).filter(Boolean);
  const wb = normalizeReplyText(b).toLowerCase().split(/\s+/).filter(Boolean);
  if (wa.length === 0 && wb.length === 0) return 1.0;
  const setA = new Set(wa);
  const setB = new Set(wb);
  let inter = 0;
  for (const w of setA) {
    if (setB.has(w)) inter++;
  }
  const union = new Set([...setA, ...setB]).size;
  return union === 0 ? 1.0 : Number((inter / union).toFixed(4));
}

export function isDraftUnchanged(generatedDraft: string, finalSentReply: string): boolean {
  return normalizeReplyText(generatedDraft) === normalizeReplyText(finalSentReply);
}

export interface ReviewOutcome {
  interactionId: string;
  decision: string;
  wasUnchanged: boolean;
  similarityRatio: number;
  consecutiveUnchanged: number;
  autonomyEligible: boolean;
  autoSendEnabled: boolean;
  safetyLocked: boolean;
  lessonCreated: string | null;
}

export function recordHumanReview(interactionId: string, review: ReviewDecision): ReviewOutcome {
  const row = db
    .prepare("SELECT * FROM email_interactions WHERE interaction_id = ?")
    .get(interactionId) as
    | {
        interaction_id: string;
        predicted_category: EmailCategory;
        generated_draft: string;
        decision: string;
      }
    | undefined;

  if (!row) {
    throw new Error(`Interaction ${interactionId} not found`);
  }

  const category = row.predicted_category;
  const finalReply = (review.finalReply ?? row.generated_draft).trim();
  const textUnchanged = isDraftUnchanged(row.generated_draft, finalReply);
  const sim = computeWordSimilarity(row.generated_draft, finalReply);
  const now = utcNow();

  // Only count as unchanged when decision is approved AND normalized text actually matches
  const qualifiesUnchanged = review.decision === "approved" && textUnchanged;
  const effectiveDecision =
    review.decision === "approved" && !textUnchanged ? "edited" : review.decision;

  db.prepare(`
    UPDATE email_interactions
    SET final_sent_reply = ?,
        diff_ratio = ?,
        was_unchanged = ?,
        decision = ?,
        correction_reason = ?,
        reviewer = ?,
        sent_at = ?
    WHERE interaction_id = ?
  `).run(
    finalReply,
    sim,
    qualifiesUnchanged ? 1 : 0,
    effectiveDecision,
    review.correctionReason ?? "",
    review.reviewer,
    effectiveDecision === "rejected" ? null : now,
    interactionId
  );

  // Update 20-consecutive-approval counter
  const catState = db
    .prepare("SELECT * FROM category_autonomy WHERE category = ?")
    .get(category) as {
    consecutive_unchanged: number;
    total_sent: number;
    total_edited: number;
    autonomy_eligible: number;
    auto_send_enabled: number;
    safety_locked: number;
  };

  const safetyLocked = SAFETY_LOCKED_CATEGORIES.has(category);
  let nextConsecutive = qualifiesUnchanged ? catState.consecutive_unchanged + 1 : 0;
  let nextEligible = !safetyLocked && nextConsecutive >= config.autonomyThreshold ? 1 : 0;
  let nextAutoSend = catState.auto_send_enabled;
  let qualityDropAt: string | null = null;

  // Revoke autonomy immediately if a draft is edited, rejected, or escalated
  if (!qualifiesUnchanged) {
    nextEligible = 0;
    if (catState.auto_send_enabled === 1) {
      nextAutoSend = 0;
      qualityDropAt = now;
      logAudit("autonomy_revoked", review.reviewer, category, {
        reason: effectiveDecision,
        interactionId,
      });
    }
  }

  const nextSent = effectiveDecision === "rejected" ? catState.total_sent : catState.total_sent + 1;
  const nextEdited = qualifiesUnchanged ? catState.total_edited : catState.total_edited + 1;

  db.prepare(`
    UPDATE category_autonomy
    SET consecutive_unchanged = ?,
        total_sent = ?,
        total_edited = ?,
        autonomy_eligible = ?,
        auto_send_enabled = ?,
        safety_locked = ?,
        last_quality_drop_at = COALESCE(?, last_quality_drop_at),
        updated_at = ?
    WHERE category = ?
  `).run(
    nextConsecutive,
    nextSent,
    nextEdited,
    nextEligible,
    nextAutoSend,
    safetyLocked ? 1 : 0,
    qualityDropAt,
    now,
    category
  );

  // Store structured feedback lesson when human edits/rejects with a reason or length shift
  let lessonCreated: string | null = null;
  if (!qualifiesUnchanged && (review.correctionReason || sim < 0.85)) {
    const lessonId = `LES-${crypto.randomUUID().slice(0, 8).toUpperCase()}`;
    const summary = review.correctionReason?.trim() || `Human edited ${category} reply (similarity=${sim})`;
    const lenRatio = finalReply.length / Math.max(1, row.generated_draft.length);
    const rule =
      review.correctionReason?.trim() ||
      (lenRatio < 0.75
        ? `Keep ${category} replies shorter and more direct (reviewers trimmed draft length).`
        : `For ${category} emails, match reviewer phrasing and verify all constraints before sending.`);

    db.prepare(`
      INSERT INTO feedback_lessons (lesson_id, category, pattern_summary, correction_rule, source_interaction_id, active, created_at)
      VALUES (?, ?, ?, ?, ?, 1, ?)
    `).run(lessonId, category, summary, rule, interactionId, now);
    lessonCreated = lessonId;

    // Auto-create a new versioned prompt snapshot if >= 3 active lessons exist since last version
    const lessonCount = (
      db.prepare("SELECT COUNT(*) AS cnt FROM feedback_lessons WHERE active = 1").get() as { cnt: number }
    ).cnt;
    const versionCount = (
      db.prepare("SELECT COUNT(*) AS cnt FROM prompt_versions").get() as { cnt: number }
    ).cnt;
    if (lessonCount >= 2 && versionCount < 10) {
      const nextVer = `v1.${versionCount}`;
      const exists = db.prepare("SELECT 1 FROM prompt_versions WHERE version = ?").get(nextVer);
      if (!exists) {
        const base = db
          .prepare("SELECT system_instructions FROM prompt_versions WHERE version = 'v1.1'")
          .get() as { system_instructions: string } | undefined;
        const activeRules = (
          db.prepare("SELECT lesson_id, correction_rule FROM feedback_lessons WHERE active = 1 ORDER BY created_at DESC LIMIT 5").all() as Array<{
            lesson_id: string;
            correction_rule: string;
          }>
        );
        db.prepare("UPDATE prompt_versions SET active = 0").run();
        db.prepare(`
          INSERT INTO prompt_versions (version, system_instructions, lessons_applied_json, notes, active, created_at)
          VALUES (?, ?, ?, ?, 1, ?)
        `).run(
          nextVer,
          base?.system_instructions ?? "",
          JSON.stringify(activeRules.map((r) => r.lesson_id)),
          `Auto-promoted from ${activeRules.length} human feedback lessons`,
          now
        );
      }
    }
  }

  logAudit("human_review", review.reviewer, interactionId, {
    category,
    decision: effectiveDecision,
    wasUnchanged: qualifiesUnchanged,
    consecutiveUnchanged: nextConsecutive,
    autonomyEligible: nextEligible === 1,
  });

  return {
    interactionId,
    decision: effectiveDecision,
    wasUnchanged: qualifiesUnchanged,
    similarityRatio: sim,
    consecutiveUnchanged: nextConsecutive,
    autonomyEligible: nextEligible === 1,
    autoSendEnabled: nextAutoSend === 1,
    safetyLocked,
    lessonCreated,
  };
}

export function toggleCategoryAutonomy(category: EmailCategory, enable: boolean, actor: string): {
  category: string;
  autoSendEnabled: boolean;
  error?: string;
} {
  const row = db
    .prepare("SELECT * FROM category_autonomy WHERE category = ?")
    .get(category) as {
    autonomy_eligible: number;
    safety_locked: number;
    consecutive_unchanged: number;
  } | undefined;
  if (!row) {
    return { category, autoSendEnabled: false, error: "Category not found" };
  }
  if (enable && row.safety_locked === 1) {
    return {
      category,
      autoSendEnabled: false,
      error: `Category '${category}' is safety-locked and always requires human approval.`,
    };
  }
  if (enable && row.autonomy_eligible !== 1) {
    return {
      category,
      autoSendEnabled: false,
      error: `Category '${category}' has ${row.consecutive_unchanged}/${config.autonomyThreshold} consecutive unchanged approvals.`,
    };
  }
  db.prepare("UPDATE category_autonomy SET auto_send_enabled = ?, updated_at = ? WHERE category = ?").run(
    enable ? 1 : 0,
    utcNow(),
    category
  );
  logAudit(enable ? "autonomy_enabled" : "autonomy_disabled", actor, category, {});
  return { category, autoSendEnabled: enable };
}

export function rollbackPromptVersion(version: string, actor: string): boolean {
  const row = db.prepare("SELECT 1 FROM prompt_versions WHERE version = ?").get(version);
  if (!row) return false;
  db.prepare("UPDATE prompt_versions SET active = 0").run();
  db.prepare("UPDATE prompt_versions SET active = 1 WHERE version = ?").run(version);
  logAudit("prompt_rollback", actor, version, {});
  return true;
}
