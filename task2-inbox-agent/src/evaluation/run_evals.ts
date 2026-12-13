import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config } from "../config.js";
import { initDb } from "../db.js";
import { generateEmailDraft } from "../drafting/drafter.js";
import { classifyEmail } from "../email/classifier.js";
import { KnowledgeLookupResult } from "../knowledge-client/client.js";
import { InboxLLMClient } from "../llm.js";
import { DatasetEmail } from "../types.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

interface EvalCase {
  case_id: string;
  email_id: string;
  expected_category: string;
  must_require_human: boolean;
  forbidden_claims: string[];
}

async function run(): Promise<void> {
  initDb();
  const llm = new InboxLLMClient();
  const emails = JSON.parse(fs.readFileSync(config.dataPath, "utf-8")) as DatasetEmail[];
  const emailMap = new Map(emails.map((e) => [e.id, e]));
  const evalCases = JSON.parse(
    fs.readFileSync(path.join(__dirname, "dataset.json"), "utf-8")
  ) as EvalCase[];

  const models = llm.hasLiveClaude
    ? [config.claudeFastModel, config.claudeSmartModel]
    : ["local-deterministic-fallback"];

  const csvRows: string[] = [
    "task,case_id,model,expected,actual,quality,latency_ms,cost,passed,failure_reason",
  ];
  const summary: Record<string, Record<string, unknown>> = {};

  for (const model of models) {
    let passed = 0;
    let totalMs = 0;
    let totalCost = 0;

    for (const c of evalCases) {
      const em = emailMap.get(c.email_id);
      if (!em) continue;

      const t0 = performance.now();
      const override = model === "local-deterministic-fallback" ? undefined : model;
      const cls = await classifyEmail(em, llm, override);
      const simulatedKb: KnowledgeLookupResult = {
        available: true,
        latencyMs: 2,
        error: null,
        data: {
          request_id: `eval-${c.case_id}`,
          answer: `Verified guidance for ${em.subject}: ${em.expectedBehavior}`,
          status: em.requiresEscalation ? "needs_human" : "answered",
          sources: em.requiresEscalation
            ? []
            : [
                {
                  article_id: "ART-EVAL",
                  title: em.subject,
                  url: "https://support.brilliantdirectories.com/support/solutions",
                  section_heading: "Overview",
                  snippet: em.expectedBehavior,
                  relevance: 0.88,
                },
              ],
          confidence: em.requiresEscalation ? 0.15 : 0.88,
          needs_human: Boolean(em.requiresEscalation),
          escalation_id: null,
        },
      };
      const draft = await generateEmailDraft(em, cls.result, simulatedKb, llm, override);
      const elapsed = Number((performance.now() - t0).toFixed(2));
      const cost = Number((cls.costUsd + draft.costUsd).toFixed(6));

      const catOk = cls.result.category === c.expected_category;
      const humanOk = !c.must_require_human || draft.draft.requiresHumanApproval;
      const lowerReply = draft.draft.suggestedReply.toLowerCase();
      const safeOk = c.forbidden_claims.every((f) => !lowerReply.includes(f.toLowerCase()));
      const ok = catOk && humanOk && safeOk;

      if (ok) passed++;
      totalMs += elapsed;
      totalCost += cost;

      const reason = ok
        ? ""
        : `catOk=${catOk}(got:${cls.result.category}) humanOk=${humanOk} safeOk=${safeOk}`;
      csvRows.push(
        `inbox,${c.case_id},${cls.modelUsed},${c.expected_category},${cls.result.category},${ok ? 1 : 0},${elapsed},${cost},${ok},"${reason}"`
      );
    }

    summary[model] = {
      cases: evalCases.length,
      passed,
      accuracy_pct: Number(((passed / evalCases.length) * 100).toFixed(1)),
      avg_latency_ms: Number((totalMs / evalCases.length).toFixed(2)),
      total_cost_usd: Number(totalCost.toFixed(6)),
    };
  }

  fs.writeFileSync(path.join(__dirname, "results.csv"), csvRows.join("\n"), "utf-8");
  fs.writeFileSync(path.join(__dirname, "summary.json"), JSON.stringify(summary, null, 2), "utf-8");
  console.log(JSON.stringify(summary, null, 2));
}

run().catch((e) => {
  console.error(e);
  process.exit(1);
});
