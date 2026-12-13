import crypto from "node:crypto";
import { config } from "../config.js";
import { KnowledgeQueryResponse, KnowledgeQueryResponseSchema } from "../types.js";

export interface KnowledgeLookupResult {
  available: boolean;
  data: KnowledgeQueryResponse | null;
  error: string | null;
  latencyMs: number;
}

export class KnowledgeBrainClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string = config.knowledgeBrainUrl, timeoutMs: number = 6000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async healthCheck(): Promise<{ ok: boolean; details?: Record<string, unknown>; error?: string }> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3000);
    try {
      const res = await fetch(`${this.baseUrl}/health`, { signal: controller.signal });
      if (!res.ok) {
        return { ok: false, error: `HTTP ${res.status}` };
      }
      const json = (await res.json()) as Record<string, unknown>;
      return { ok: true, details: json };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : "Unreachable" };
    } finally {
      clearTimeout(timer);
    }
  }

  async query(question: string, topK: number = 4): Promise<KnowledgeLookupResult> {
    const t0 = performance.now();
    const requestId = `t2-${crypto.randomUUID().slice(0, 8)}`;
    let lastError = "Unknown error";

    for (let attempt = 1; attempt <= 2; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      try {
        const res = await fetch(`${this.baseUrl}/query`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Request-ID": requestId,
          },
          body: JSON.stringify({
            question,
            top_k: topK,
            include_images: true,
            caller: "task2-inbox-agent",
          }),
          signal: controller.signal,
        });
        clearTimeout(timer);

        if (!res.ok) {
          lastError = `Knowledge Brain returned HTTP ${res.status}`;
          if (res.status >= 500 && attempt < 2) {
            await new Promise((r) => setTimeout(r, 250 * attempt));
            continue;
          }
          return {
            available: false,
            data: null,
            error: lastError,
            latencyMs: Math.round(performance.now() - t0),
          };
        }

        const raw = await res.json();
        const parsed = KnowledgeQueryResponseSchema.safeParse(raw);
        if (!parsed.success) {
          return {
            available: false,
            data: null,
            error: `Invalid Task 1 API response schema: ${parsed.error.message}`,
            latencyMs: Math.round(performance.now() - t0),
          };
        }

        return {
          available: true,
          data: parsed.data,
          error: null,
          latencyMs: Math.round(performance.now() - t0),
        };
      } catch (err) {
        clearTimeout(timer);
        lastError = err instanceof Error ? err.message : "Network timeout";
        if (attempt < 2) {
          await new Promise((r) => setTimeout(r, 250 * attempt));
        }
      }
    }

    return {
      available: false,
      data: null,
      error: `Knowledge Brain unavailable (${lastError})`,
      latencyMs: Math.round(performance.now() - t0),
    };
  }
}
