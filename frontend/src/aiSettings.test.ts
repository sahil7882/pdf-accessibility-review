import { describe, expect, it } from "vitest";
import { privacyLine } from "./aiSettings";
import type { AiProvider, AiSettings } from "./types";

const provider = (over: Partial<AiProvider>): AiProvider => ({
  id: "anthropic",
  name: "Claude (Anthropic)",
  model: "claude-opus-5-5",
  default_model: "claude-opus-5-5",
  base_url: "",
  parallel: 4,
  needs_base_url: false,
  key_optional: false,
  has_key: true,
  destination: "Anthropic",
  leaves_machine: true,
  unencrypted: false,
  ...over,
});

const settings = (over: Partial<AiSettings>, providers: AiProvider[]): AiSettings => ({
  enabled: false,
  enabled_at: null,
  provider: null,
  leaves_machine: false,
  keychain: { available: true, name: "Windows Credential Manager" },
  providers,
  ...over,
});

describe("privacyLine", () => {
  it("says local only while AI is off or unknown", () => {
    expect(privacyLine(null)).toEqual({ cloud: false, text: "Local only · documents stay on this computer" });
    expect(privacyLine(settings({ provider: "anthropic" }, [provider({})])).cloud).toBe(false);
  });

  it("names the provider when crops can leave the computer", () => {
    const s = settings({ enabled: true, provider: "anthropic", leaves_machine: true }, [provider({})]);
    expect(privacyLine(s)).toEqual({ cloud: true, text: "AI on · page crops can go to Anthropic" });
  });

  it("names the host of an endpoint elsewhere, and stays local for one on this computer", () => {
    const remote = provider({ id: "openai_compatible", base_url: "http://10.0.0.5:8000/v1", destination: "the endpoint you enter" });
    expect(privacyLine(settings({ enabled: true, provider: "openai_compatible" }, [remote])).text).toBe(
      "AI on · page crops can go to 10.0.0.5:8000",
    );
    const local = provider({ id: "openai_compatible", base_url: "http://localhost:11434/v1", leaves_machine: false });
    expect(privacyLine(settings({ enabled: true, provider: "openai_compatible" }, [local]))).toEqual({
      cloud: false,
      text: "Local only · AI runs on this computer",
    });
  });
});
