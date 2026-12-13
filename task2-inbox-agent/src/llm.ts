import Anthropic from "@anthropic-ai/sdk";
import { config, MODEL_PRICING } from "./config.js";

export interface LLMCallResult {
  text: string;
  modelUsed: string;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  latencyMs: number;
}

export function calculateCost(model: string, inputTokens: number, outputTokens: number): number {
  const pricing = MODEL_PRICING[model];
  if (!pricing) return 0;
  return Number(
    (
      (inputTokens / 1_000_000) * pricing.inputPerMillion +
      (outputTokens / 1_000_000) * pricing.outputPerMillion
    ).toFixed(6)
  );
}

export function extractJsonObject(raw: string): unknown | null {
  const fenced = /```(?:json)?\s*([\s\S]*?)\s*```/.exec(raw);
  const candidate = fenced?.[1] ?? /(\{[\s\S]*\})/.exec(raw)?.[1] ?? raw.trim();
  try {
    return JSON.parse(candidate);
  } catch {
    return null;
  }
}

export class InboxLLMClient {
  private readonly client: Anthropic | null;
  private readonly geminiKey: string;

  constructor() {
    this.client = config.anthropicApiKey
      ? new Anthropic({ apiKey: config.anthropicApiKey, timeout: 25_000 })
      : null;
    this.geminiKey = config.geminiApiKey;
  }

  get hasLiveClaude(): boolean {
    return this.client !== null;
  }

  get hasLiveGemini(): boolean {
    return Boolean(this.geminiKey);
  }

  get hasLiveLlm(): boolean {
    return this.hasLiveClaude || this.hasLiveGemini;
  }

  get activeProvider(): string {
    if (this.hasLiveClaude) return "claude";
    if (this.hasLiveGemini) return "gemini";
    return "local";
  }

  async callModel(
    tier: "fast" | "smart",
    systemPrompt: string,
    userPrompt: string,
    maxTokens: number = 900,
    modelOverride?: string
  ): Promise<LLMCallResult> {
    if (this.client && !(modelOverride ?? "").startsWith("gemini")) {
      const model = modelOverride ?? (tier === "fast" ? config.claudeFastModel : config.claudeSmartModel);
      return this.callClaude(model, systemPrompt, userPrompt, maxTokens);
    }
    if (this.geminiKey) {
      const model =
        modelOverride && modelOverride.startsWith("gemini")
          ? modelOverride
          : tier === "fast"
          ? config.geminiFastModel
          : config.geminiSmartModel;
      return this.callGemini(model, systemPrompt, userPrompt, maxTokens);
    }
    throw new Error("No live LLM API key configured");
  }

  async callGemini(
    model: string,
    systemPrompt: string,
    userPrompt: string,
    maxTokens: number = 900
  ): Promise<LLMCallResult> {
    if (!this.geminiKey) {
      throw new Error("GEMINI_API_KEY not configured");
    }
    let lastErr: unknown;
    for (let attempt = 1; attempt <= 3; attempt++) {
      const t0 = performance.now();
      try {
        const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${this.geminiKey}`;
        const resp = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            systemInstruction: { parts: [{ text: systemPrompt }] },
            contents: [{ role: "user", parts: [{ text: userPrompt }] }],
            generationConfig: { temperature: 0.1, maxOutputTokens: maxTokens },
          }),
        });
        if (!resp.ok) {
          throw new Error(`Gemini HTTP ${resp.status}`);
        }
        const data = (await resp.json()) as {
          candidates?: Array<{ content?: { parts?: Array<{ text?: string }> } }>;
          usageMetadata?: { promptTokenCount?: number; candidatesTokenCount?: number };
        };
        const latencyMs = Number((performance.now() - t0).toFixed(2));
        const text = (data.candidates?.[0]?.content?.parts ?? [])
          .map((p) => p.text ?? "")
          .join("\n")
          .trim();
        const inTok = data.usageMetadata?.promptTokenCount ?? 0;
        const outTok = data.usageMetadata?.candidatesTokenCount ?? 0;
        return {
          text,
          modelUsed: model,
          inputTokens: inTok,
          outputTokens: outTok,
          costUsd: calculateCost(model, inTok, outTok),
          latencyMs,
        };
      } catch (err) {
        lastErr = err;
        if (attempt < 3) {
          await new Promise((r) => setTimeout(r, 400 * attempt));
        }
      }
    }
    throw lastErr instanceof Error ? lastErr : new Error("Gemini call failed");
  }

  async callClaude(
    model: string,
    systemPrompt: string,
    userPrompt: string,
    maxTokens: number = 900
  ): Promise<LLMCallResult> {
    if (!this.client) {
      throw new Error("ANTHROPIC_API_KEY not configured");
    }

    let lastErr: unknown;
    for (let attempt = 1; attempt <= 3; attempt++) {
      const t0 = performance.now();
      try {
        const resp = await this.client.messages.create({
          model,
          max_tokens: maxTokens,
          temperature: 0.1,
          system: systemPrompt,
          messages: [{ role: "user", content: userPrompt }],
        });
        const latencyMs = Number((performance.now() - t0).toFixed(2));
        const text = resp.content
          .filter((b): b is Anthropic.TextBlock => b.type === "text")
          .map((b) => b.text)
          .join("\n")
          .trim();
        const inTok = resp.usage?.input_tokens ?? 0;
        const outTok = resp.usage?.output_tokens ?? 0;
        return {
          text,
          modelUsed: model,
          inputTokens: inTok,
          outputTokens: outTok,
          costUsd: calculateCost(model, inTok, outTok),
          latencyMs,
        };
      } catch (err) {
        lastErr = err;
        if (attempt < 3) {
          await new Promise((r) => setTimeout(r, 400 * attempt));
        }
      }
    }
    throw lastErr instanceof Error ? lastErr : new Error("Claude call failed");
  }
}
