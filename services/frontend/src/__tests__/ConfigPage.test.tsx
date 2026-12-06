import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { vi, describe, it, expect, beforeEach } from "vitest";
import { ConfigPage } from "../components/ConfigPage";
import * as api from "../api";
import type { User } from "../types";

vi.mock("../api");

const ADMIN_USER: User = { username: "admin", role: "admin", created_at: "2026-01-01T00:00:00" };

const CATEGORIES = [
  { id: "emerging-malware", name: "Malware", description: "Malware C2 traffic", enabled: true },
  { id: "emerging-p2p", name: "P2P", description: "Peer-to-peer traffic", enabled: false },
  { id: "emerging-scan", name: "Scanning", description: "Port scans", enabled: true },
];

const HA_CONFIGURED: api.HaSettings = { enabled: true, configured: true, health_alerts_enabled: true };
const HA_NOT_CONFIGURED: api.HaSettings = { enabled: false, configured: false, health_alerts_enabled: true };

const GOTIFY_CONFIGURED: api.GotifySettings = {
  enabled: true, configured: true, health_alerts_enabled: true,
  url: "http://192.168.178.97:8070", app_token_set: true, health_app_token_set: false,
};
const GOTIFY_NOT_CONFIGURED: api.GotifySettings = {
  enabled: false, configured: false, health_alerts_enabled: true,
  url: "", app_token_set: false, health_app_token_set: false,
};

const LLM_SETTINGS = { url: "http://lmstudio:1234/v1", model: "gemma-4-27b", timeout: 90, max_tokens: 512, temperature: 0 };

beforeEach(() => {
  vi.mocked(api.fetchRuleCategories).mockResolvedValue(CATEGORIES);
  vi.mocked(api.updateRuleCategories).mockResolvedValue(CATEGORIES);
  vi.mocked(api.reloadSuricata).mockResolvedValue("Rules updated.");
  vi.mocked(api.fetchHaSettings).mockResolvedValue(HA_CONFIGURED);
  vi.mocked(api.updateHaSettings).mockResolvedValue({ enabled: false, configured: true, health_alerts_enabled: true });
  vi.mocked(api.testHaSend).mockResolvedValue(undefined);
  vi.mocked(api.fetchGotifySettings).mockResolvedValue(GOTIFY_NOT_CONFIGURED);
  vi.mocked(api.updateGotifySettings).mockResolvedValue({ ...GOTIFY_CONFIGURED, enabled: false });
  vi.mocked(api.testGotifySend).mockResolvedValue(undefined);
  vi.mocked(api.fetchLlmSettings).mockResolvedValue(LLM_SETTINGS);
  vi.mocked(api.updateLlmSettings).mockResolvedValue(LLM_SETTINGS);
  vi.mocked(api.testLlm).mockResolvedValue({ content: '{"summary":"test","severity_reasoning":"ok","recommended_action":"nothing"}' });
  vi.mocked(api.fetchLlmStatus).mockResolvedValue({ available: true, model: "gemma-4-27b" });
  vi.mocked(api.fetchTuningSuggestions).mockResolvedValue([]);
  vi.mocked(api.fetchPiholeSettings).mockResolvedValue({ url: "http://pihole:80", enabled: true, configured: true });
  vi.mocked(api.updatePiholeSettings).mockResolvedValue({ url: "http://pihole:80", enabled: true, configured: true });
  vi.mocked(api.fetchUsers).mockResolvedValue([ADMIN_USER]);
});

// ── Rule Categories ───────────────────────────────────────────────────────────

describe("ConfigPage — Rule Categories", () => {
  it("renders category list after loading", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");
    expect(screen.getByText("P2P")).toBeInTheDocument();
    expect(screen.getByText("Scanning")).toBeInTheDocument();
  });

  it("shows enabled toggle for enabled categories and disabled for disabled ones", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");

    const switches = screen.getAllByRole("switch");
    // First 3 are rule category toggles (order matches CATEGORIES array)
    expect(switches[0]).toHaveAttribute("aria-checked", "true");
    expect(switches[1]).toHaveAttribute("aria-checked", "false");
    expect(switches[2]).toHaveAttribute("aria-checked", "true");
  });

  it("calls updateRuleCategories when a toggle is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");

    fireEvent.click(screen.getAllByRole("switch")[0]);

    await waitFor(() => {
      expect(api.updateRuleCategories).toHaveBeenCalled();
    });
  });

  it("calls reloadSuricata when Reload button is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");

    fireEvent.click(screen.getByRole("button", { name: /reload suricata/i }));

    await waitFor(() => {
      expect(api.reloadSuricata).toHaveBeenCalled();
    });
  });

  it("shows success message after successful reload", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");

    fireEvent.click(screen.getByRole("button", { name: /reload suricata/i }));

    await screen.findByText("Rules updated.");
  });

  it("shows error message when reload fails", async () => {
    vi.mocked(api.reloadSuricata).mockRejectedValue(new Error("Container not found"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Malware");

    fireEvent.click(screen.getByRole("button", { name: /reload suricata/i }));

    await screen.findByText("Container not found");
  });
});

// ── AI Enrichment ─────────────────────────────────────────────────────────────

describe("ConfigPage — AI Enrichment", () => {
  it("renders LLM settings fields with loaded values", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    const urlInput = await screen.findByPlaceholderText(/192.168.1.x:1234/);
    expect(urlInput).toHaveValue("http://lmstudio:1234/v1");
    expect(screen.getByPlaceholderText("gemma-4-27b")).toHaveValue("gemma-4-27b");
  });

  it("calls updateLlmSettings when Save is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    // First Save button in DOM belongs to the LLM section (Pi-hole Save comes later)
    fireEvent.click(screen.getAllByRole("button", { name: /^save$/i })[0]);

    await waitFor(() => {
      expect(api.updateLlmSettings).toHaveBeenCalledWith(LLM_SETTINGS);
    });
  });

  it("renders temperature field and includes it on save", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    const tempInput = await screen.findByLabelText("Temperature");
    expect(tempInput).toHaveValue(0);

    fireEvent.change(tempInput, { target: { value: "0.7" } });
    fireEvent.click(screen.getAllByRole("button", { name: /^save$/i })[0]);

    await waitFor(() => {
      expect(api.updateLlmSettings).toHaveBeenCalledWith(
        expect.objectContaining({ temperature: 0.7 })
      );
    });
  });

  it("shows success message after save", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getAllByRole("button", { name: /^save$/i })[0]);

    await screen.findByText(/settings saved/i);
  });

  it("shows error message when save fails", async () => {
    vi.mocked(api.updateLlmSettings).mockRejectedValue(new Error("DB error"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getAllByRole("button", { name: /^save$/i })[0]);

    await screen.findByText("DB error");
  });

  it("calls testLlm when Send test prompt is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /send test prompt/i }));

    await waitFor(() => {
      expect(api.testLlm).toHaveBeenCalled();
    });
  });

  it("renders pretty-printed JSON response after successful test", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /send test prompt/i }));

    await screen.findByText(/LLM response/i);
    expect(screen.getByText(/"summary"/)).toBeInTheDocument();
  });

  it("renders error content when test fails", async () => {
    vi.mocked(api.testLlm).mockRejectedValue(new Error("Connection refused"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /send test prompt/i }));

    await screen.findByText("Connection refused");
  });

  it("disables Send test prompt button when URL/model are empty", async () => {
    vi.mocked(api.fetchLlmSettings).mockResolvedValue({ url: "", model: "", timeout: 90, max_tokens: 512, temperature: 0 });
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    expect(screen.getByRole("button", { name: /send test prompt/i })).toBeDisabled();
  });

  it("Detect button fills model field when server is reachable", async () => {
    vi.mocked(api.fetchLlmStatus).mockResolvedValue({ available: true, model: "gemma-4-27b-auto" });
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /detect/i }));

    await waitFor(() => {
      expect(api.fetchLlmStatus).toHaveBeenCalled();
    });
    await screen.findByText("Connected");
    expect(screen.getByPlaceholderText("gemma-4-27b")).toHaveValue("gemma-4-27b-auto");
  });

  it("Detect button shows Unreachable badge when server is down", async () => {
    vi.mocked(api.fetchLlmStatus).mockResolvedValue({ available: false, model: null });
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /detect/i }));

    await screen.findByText("Unreachable");
  });

  it("Detect button shows warning when server reachable but no model loaded", async () => {
    vi.mocked(api.fetchLlmStatus).mockResolvedValue({ available: true, model: null });
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    fireEvent.click(screen.getByRole("button", { name: /detect/i }));

    await screen.findByText(/no model is loaded/i);
  });

  it("Detect button is disabled when no URL is saved", async () => {
    vi.mocked(api.fetchLlmSettings).mockResolvedValue({ url: "", model: "", timeout: 90, max_tokens: 512, temperature: 0 });
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByPlaceholderText(/192.168.1.x:1234/);

    expect(screen.getByRole("button", { name: /detect/i })).toBeDisabled();
  });
});

// ── Home Assistant ────────────────────────────────────────────────────────────

describe("ConfigPage — Home Assistant", () => {
  it("renders HA section with toggle and Send test button when configured", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    expect(screen.getByRole("button", { name: /^send test$/i })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: /home assistant notifications/i })).toBeInTheDocument();
  });

  it("shows HA toggle as enabled when configured and enabled", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    const haSwitch = screen.getByRole("switch", { name: /home assistant notifications/i });
    expect(haSwitch).toHaveAttribute("aria-checked", "true");
  });

  it("calls updateHaSettings when HA toggle is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");

    fireEvent.click(screen.getByRole("switch", { name: /home assistant notifications/i }));

    await waitFor(() => {
      expect(api.updateHaSettings).toHaveBeenCalledWith({ enabled: false });
    });
  });

  it("renders the health alerts sub-toggle when HA is configured", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    expect(screen.getByRole("switch", { name: /health alert notifications/i })).toBeInTheDocument();
  });

  it("health alerts toggle is checked when health_alerts_enabled is true", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    expect(screen.getByRole("switch", { name: /health alert notifications/i })).toHaveAttribute("aria-checked", "true");
  });

  it("calls updateHaSettings with health_alerts_enabled when health alerts toggle is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");

    fireEvent.click(screen.getByRole("switch", { name: /health alert notifications/i }));

    await waitFor(() => {
      expect(api.updateHaSettings).toHaveBeenCalledWith({ health_alerts_enabled: false });
    });
  });

  it("hides health alerts sub-toggle when HA is not configured", async () => {
    vi.mocked(api.fetchHaSettings).mockResolvedValue(HA_NOT_CONFIGURED);
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    expect(screen.queryByRole("switch", { name: /health alert notifications/i })).not.toBeInTheDocument();
  });

  it("hides Send test button when HA is not configured", async () => {
    vi.mocked(api.fetchHaSettings).mockResolvedValue(HA_NOT_CONFIGURED);
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");
    expect(screen.queryByRole("button", { name: /^send test$/i })).not.toBeInTheDocument();
  });

  it("calls testHaSend when Send test is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await waitFor(() => {
      expect(api.testHaSend).toHaveBeenCalled();
    });
  });

  it("shows success message after successful test send", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await screen.findByText("Test notification sent.");
  });

  it("shows error message when test send fails", async () => {
    vi.mocked(api.testHaSend).mockRejectedValue(new Error("Connection refused"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Home Assistant");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await screen.findByText("Connection refused");
  });
});

// ── Gotify ──────────────────────────────────────────────────────────────────

describe("ConfigPage — Gotify", () => {
  beforeEach(() => {
    // Keep HA unconfigured in this block so its "Send test" button / switch
    // don't collide with Gotify's identically-labeled controls.
    vi.mocked(api.fetchHaSettings).mockResolvedValue(HA_NOT_CONFIGURED);
    vi.mocked(api.fetchGotifySettings).mockResolvedValue(GOTIFY_CONFIGURED);
  });

  it("renders Gotify section with toggle and Send test button when configured", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");
    expect(screen.getByRole("button", { name: /^send test$/i })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: /gotify notifications/i })).toBeInTheDocument();
  });

  it("shows Gotify toggle as enabled when configured and enabled", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");
    const gotifySwitch = screen.getByRole("switch", { name: /gotify notifications/i });
    expect(gotifySwitch).toHaveAttribute("aria-checked", "true");
  });

  it("calls updateGotifySettings when Gotify toggle is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");

    fireEvent.click(screen.getByRole("switch", { name: /gotify notifications/i }));

    await waitFor(() => {
      expect(api.updateGotifySettings).toHaveBeenCalledWith({ enabled: false });
    });
  });

  it("renders the health alerts sub-toggle when Gotify is configured", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");
    expect(screen.getByRole("switch", { name: /gotify health alert notifications/i })).toBeInTheDocument();
  });

  it("calls updateGotifySettings with health_alerts_enabled when health alerts toggle is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");

    fireEvent.click(screen.getByRole("switch", { name: /gotify health alert notifications/i }));

    await waitFor(() => {
      expect(api.updateGotifySettings).toHaveBeenCalledWith({ health_alerts_enabled: false });
    });
  });

  it("hides health alerts sub-toggle and Send test when Gotify is not configured", async () => {
    vi.mocked(api.fetchGotifySettings).mockResolvedValue(GOTIFY_NOT_CONFIGURED);
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");
    expect(screen.queryByRole("switch", { name: /gotify health alert notifications/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^send test$/i })).not.toBeInTheDocument();
  });

  it("calls testGotifySend when Send test is clicked", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await waitFor(() => {
      expect(api.testGotifySend).toHaveBeenCalled();
    });
  });

  it("shows success message after successful test send", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await screen.findByText("Test notification sent.");
  });

  it("shows error message when test send fails", async () => {
    vi.mocked(api.testGotifySend).mockRejectedValue(new Error("Connection refused"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText("Gotify");

    fireEvent.click(screen.getByRole("button", { name: /^send test$/i }));

    await screen.findByText("Connection refused");
  });

  function gotifyForm() {
    return within(screen.getByLabelText(/server url/i).closest(".space-y-3") as HTMLElement);
  }

  it("shows the stored server URL and never pre-fills tokens", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    const url = await screen.findByLabelText(/server url/i);
    expect(url).toHaveValue("http://192.168.178.97:8070");
    const token = screen.getByLabelText(/app token \(alerts\)/i);
    expect(token).toHaveValue("");
    expect(token).toHaveAttribute("type", "password");
    expect(token).toHaveAttribute("placeholder", "leave blank to keep existing");
  });

  it("saves URL and new app token, then clears the token field", async () => {
    render(<ConfigPage currentUser={ADMIN_USER} />);
    const url = await screen.findByLabelText(/server url/i);
    fireEvent.change(url, { target: { value: "http://gotify.new:8070" } });
    fireEvent.change(screen.getByLabelText(/app token \(alerts\)/i), { target: { value: "AnewTok" } });
    fireEvent.click(gotifyForm().getByRole("button", { name: /^save$/i }));

    await waitFor(() => {
      expect(api.updateGotifySettings).toHaveBeenCalledWith({
        url: "http://gotify.new:8070",
        app_token: "AnewTok",
        health_app_token: "",
      });
    });
    await screen.findByText("Gotify settings saved.");
    expect(screen.getByLabelText(/app token \(alerts\)/i)).toHaveValue("");
  });

  it("lets you configure Gotify from scratch when nothing is set", async () => {
    vi.mocked(api.fetchGotifySettings).mockResolvedValue(GOTIFY_NOT_CONFIGURED);
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByText(/enter your gotify server url and an app token/i);
    expect(screen.getByLabelText(/app token \(alerts\)/i)).toHaveAttribute("placeholder", "enter app token");
  });

  it("shows the error when saving fails", async () => {
    vi.mocked(api.updateGotifySettings).mockRejectedValueOnce(new Error("Gotify URL must start with http:// or https://"));
    render(<ConfigPage currentUser={ADMIN_USER} />);
    await screen.findByLabelText(/server url/i);
    fireEvent.click(gotifyForm().getByRole("button", { name: /^save$/i }));
    await screen.findByText(/must start with http/i);
  });
});
