import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
export const BASE_DIR = path.resolve(__dirname, "..");
export const ROOT_DIR = path.resolve(BASE_DIR, "..");

dotenv.config({ path: path.join(ROOT_DIR, ".env") });
dotenv.config({ path: path.join(BASE_DIR, ".env") });

export interface ModelPricing {
  inputPerMillion: number;
  outputPerMillion: number;
}

export const MODEL_PRICING: Record<string, ModelPricing> = {
  "claude-haiku-4-5-20251001": { inputPerMillion: 0.8, outputPerMillion: 4.0 },
  "claude-sonnet-4-5-20250929": { inputPerMillion: 3.0, outputPerMillion: 15.0 },
  "gemini-2.5-flash-lite": { inputPerMillion: 0.0, outputPerMillion: 0.0 },
  "gemini-2.5-flash": { inputPerMillion: 0.0, outputPerMillion: 0.0 },
  "local-deterministic-fallback": { inputPerMillion: 0.0, outputPerMillion: 0.0 },
};

export const config = {
  port: Number(process.env.TASK2_PORT ?? "8002"),
  knowledgeBrainUrl: process.env.KNOWLEDGE_BRAIN_URL ?? "http://127.0.0.1:8001",
  anthropicApiKey: (process.env.ANTHROPIC_API_KEY ?? "").trim(),
  geminiApiKey: (process.env.GEMINI_API_KEY ?? "").trim(),
  claudeFastModel: process.env.CLAUDE_FAST_MODEL ?? "claude-haiku-4-5-20251001",
  claudeSmartModel: process.env.CLAUDE_SMART_MODEL ?? "claude-sonnet-4-5-20250929",
  geminiFastModel: process.env.GEMINI_FAST_MODEL ?? "gemini-2.5-flash-lite",
  geminiSmartModel: process.env.GEMINI_SMART_MODEL ?? "gemini-2.5-flash",
  autonomyThreshold: Number(process.env.AUTONOMY_THRESHOLD ?? "20"),
  dbPath: path.join(BASE_DIR, "data", "inbox_agent.db"),
  dataPath: path.join(BASE_DIR, "data", "emails.json"),
};
