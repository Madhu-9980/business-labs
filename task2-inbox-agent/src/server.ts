import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config } from "./config.js";
import { db, initDb, logAudit, utcNow } from "./db.js";
import { generateEmailDraft } from "./drafting/drafter.js";
import { classifyEmail } from "./email/classifier.js";
import {
  recordHumanReview,
  rollbackPromptVersion,
  toggleCategoryAutonomy,
} from "./feedback/learning.js";
import { KnowledgeBrainClient } from "./knowledge-client/client.js";
import { InboxLLMClient } from "./llm.js";
import {
  DatasetEmail,
  EMAIL_CATEGORIES,
  EmailCategory,
  IncomingEmail,
  IncomingEmailSchema,
  ReviewDecisionSchema,
} from "./types.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PUBLIC_HTML = path.join(__dirname, "public", "index.html");

initDb();
const kbClient = new KnowledgeBrainClient();
const llmClient = new InboxLLMClient();

export async function processIncomingEmail(
  rawInput: unknown,
  modelOverride?: string
): Promise<{ statusCode: number; body: Record<string, unknown> }> {
  const parsed = IncomingEmailSchema.safeParse(rawInput);
  if (!parsed.success) {
    return { statusCode: 400, body: { error: "Invalid email payload", details: parsed.error.flatten() } };
  }
  const email: IncomingEmail = parsed.data;
  const idempKey = email.idempotencyKey ?? null;

  // Idempotency check prevents duplicate drafts/sends on retries
  if (idempKey) {
    const existing = db
      .prepare("SELECT * FROM email_interactions WHERE idempotency_key = ?")
      .get(idempKey) as Record<string, unknown> | undefined;
    if (existing) {
      return {
        statusCode: 200,
        body: {
          deduplicated: true,
          interactionId: existing.interaction_id,
          category: existing.predicted_category,
          draft: JSON.parse(String(existing.draft_json)),
          autoSent: existing.auto_send_enabled === 1 || existing.auto_sent === 1,
        },
      };
    }
  }

  const clsOut = await classifyEmail(email, llmClient, modelOverride);
  const cls = clsOut.result;

  const kbResult = cls.requiresKnowledgeLookup
    ? await kbClient.query(`${email.subject}\n${email.body.slice(0, 600)}`, 4)
    : { available: true, data: null, error: null, latencyMs: 0 };

  const draftOut = await generateEmailDraft(email, cls, kbResult, llmClient, modelOverride);
  const interactionId = `INB-${crypto.randomUUID().slice(0, 8).toUpperCase()}`;
  const now = utcNow();
  const totalLatency = Number((clsOut.latencyMs + kbResult.latencyMs + draftOut.latencyMs).toFixed(2));
  const totalCost = Number((clsOut.costUsd + draftOut.costUsd).toFixed(6));

  const autoSent = draftOut.draft.requiresHumanApproval ? 0 : 1;
  const initialDecision = autoSent ? "approved" : "pending";
  const knowledgeStatus = !kbResult.available
    ? "unavailable"
    : kbResult.data?.needs_human
    ? "needs_human"
    : kbResult.data
    ? "answered"
    : "skipped";

  db.prepare(`
    INSERT INTO email_interactions (
      interaction_id, idempotency_key, sender, subject, body, predicted_category, risk_level, urgency,
      knowledge_status, citations_json, draft_json, generated_draft, final_sent_reply,
      was_unchanged, decision, prompt_version, model_used, latency_ms, cost_usd, auto_sent, created_at, sent_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `).run(
    interactionId,
    idempKey,
    email.sender,
    email.subject,
    email.body,
    cls.category,
    cls.riskLevel,
    cls.urgency,
    knowledgeStatus,
    JSON.stringify(draftOut.draft.evidenceSources),
    JSON.stringify(draftOut.draft),
    draftOut.draft.suggestedReply,
    autoSent ? draftOut.draft.suggestedReply : null,
    autoSent ? 1 : 0,
    initialDecision,
    draftOut.promptVersion,
    draftOut.modelUsed,
    totalLatency,
    totalCost,
    autoSent,
    now,
    autoSent ? now : null
  );

  logAudit("draft_generated", "inbox-agent", interactionId, {
    category: cls.category,
    riskLevel: cls.riskLevel,
    knowledgeStatus,
    autoSent: autoSent === 1,
    promptInjectionDetected: cls.promptInjectionDetected,
  });

  return {
    statusCode: 200,
    body: {
      interactionId,
      classification: cls,
      knowledgeStatus,
      knowledgeError: kbResult.error,
      draft: draftOut.draft,
      autoSent: autoSent === 1,
      promptVersion: draftOut.promptVersion,
      modelUsed: draftOut.modelUsed,
      latencyMs: totalLatency,
      costUsd: totalCost,
    },
  };
}

function readJsonBody(req: http.IncomingMessage): Promise<unknown> {
  return new Promise((resolve, reject) => {
    let raw = "";
    req.on("data", (chunk) => {
      raw += chunk;
      if (raw.length > 1_000_000) reject(new Error("Payload too large"));
    });
    req.on("end", () => {
      if (!raw.trim()) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch {
        reject(new Error("Invalid JSON"));
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res: http.ServerResponse, status: number, payload: unknown): void {
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
  });
  res.end(JSON.stringify(payload));
}

export function createServer(): http.Server {
  return http.createServer(async (req, res) => {
    if (req.method === "OPTIONS") {
      res.writeHead(204, {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
      });
      res.end();
      return;
    }

    const url = new URL(req.url ?? "/", `http://127.0.0.1:${config.port}`);
    const pathname = url.pathname;

    try {
      if (req.method === "GET" && pathname === "/") {
        const html = fs.readFileSync(PUBLIC_HTML, "utf-8");
        res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
        res.end(html);
        return;
      }

      if (req.method === "GET" && pathname === "/health") {
        const kbHealth = await kbClient.healthCheck();
        const total = (db.prepare("SELECT COUNT(*) AS cnt FROM email_interactions").get() as { cnt: number }).cnt;
        sendJson(res, 200, {
          status: "ok",
          service: "task2-inbox-agent",
          live_claude_enabled: llmClient.hasLiveClaude,
          live_gemini_enabled: llmClient.hasLiveGemini,
          active_provider: llmClient.activeProvider,
          knowledge_brain: kbHealth,
          total_interactions: total,
        });
        return;
      }

      if (req.method === "GET" && pathname === "/api/dataset") {
        const raw = fs.readFileSync(config.dataPath, "utf-8");
        const emails = JSON.parse(raw) as DatasetEmail[];
        sendJson(res, 200, { count: emails.length, emails });
        return;
      }

      if (req.method === "POST" && pathname === "/api/emails/process") {
        const body = await readJsonBody(req);
        const result = await processIncomingEmail(body);
        sendJson(res, result.statusCode, result.body);
        return;
      }

      if (req.method === "GET" && pathname === "/api/interactions") {
        const rows = db
          .prepare("SELECT * FROM email_interactions ORDER BY created_at DESC LIMIT 60")
          .all();
        sendJson(res, 200, { interactions: rows });
        return;
      }

      const reviewMatch = /^\/api\/interactions\/([^/]+)\/review$/.exec(pathname);
      if (req.method === "POST" && reviewMatch?.[1]) {
        const body = await readJsonBody(req);
        const parsed = ReviewDecisionSchema.safeParse(body);
        if (!parsed.success) {
          sendJson(res, 400, { error: "Invalid review payload", details: parsed.error.flatten() });
          return;
        }
        const outcome = recordHumanReview(reviewMatch[1], parsed.data);
        sendJson(res, 200, outcome);
        return;
      }

      if (req.method === "GET" && pathname === "/api/autonomy") {
        const categories = db.prepare("SELECT * FROM category_autonomy ORDER BY category").all();
        const lessons = db.prepare("SELECT * FROM feedback_lessons ORDER BY created_at DESC LIMIT 20").all();
        const prompts = db.prepare("SELECT * FROM prompt_versions ORDER BY created_at DESC").all();
        sendJson(res, 200, {
          threshold: config.autonomyThreshold,
          categories,
          lessons,
          prompts,
        });
        return;
      }

      if (req.method === "POST" && pathname === "/api/autonomy/toggle") {
        const body = (await readJsonBody(req)) as { category?: string; enable?: boolean; actor?: string };
        const cat = body.category as EmailCategory;
        if (!EMAIL_CATEGORIES.includes(cat)) {
          sendJson(res, 400, { error: "Invalid category" });
          return;
        }
        const resToggle = toggleCategoryAutonomy(cat, Boolean(body.enable), body.actor ?? "Admin");
        sendJson(res, resToggle.error ? 400 : 200, resToggle);
        return;
      }

      if (req.method === "POST" && pathname === "/api/prompts/rollback") {
        const body = (await readJsonBody(req)) as { version?: string; actor?: string };
        if (!body.version || !rollbackPromptVersion(body.version, body.actor ?? "Admin")) {
          sendJson(res, 404, { error: "Prompt version not found" });
          return;
        }
        sendJson(res, 200, { status: "rolled_back", activeVersion: body.version });
        return;
      }

      sendJson(res, 404, { error: "Not found" });
    } catch (err) {
      sendJson(res, 500, { error: err instanceof Error ? err.message : "Internal error" });
    }
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(__filename)) {
  const server = createServer();
  server.listen(config.port, "127.0.0.1", () => {
    console.log(`Task 2 Inbox Agent running at http://127.0.0.1:${config.port}`);
  });
}
