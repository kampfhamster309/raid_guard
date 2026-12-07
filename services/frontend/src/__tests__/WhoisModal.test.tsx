import { render, screen, fireEvent } from "@testing-library/react";
import { WhoisModal } from "../components/WhoisModal";
import * as api from "../api";

vi.mock("../api", () => ({ runWhois: vi.fn() }));

describe("WhoisModal", () => {
  beforeEach(() => vi.mocked(api.runWhois).mockReset());

  it("shows the summary and the raw reply", async () => {
    vi.mocked(api.runWhois).mockResolvedValue({
      target: "8.8.8.8", network: "8.8.8.0 - 8.8.8.255", name: "GOGL", org: "Google LLC",
      country: "US", abuse: "network-abuse@google.com", raw: "NetName: GOGL",
    });
    render(<WhoisModal target="8.8.8.8" onClose={() => {}} />);
    expect(api.runWhois).toHaveBeenCalledWith("8.8.8.8");
    expect(await screen.findByText("Google LLC")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "network-abuse@google.com" })).toHaveAttribute("href", "mailto:network-abuse@google.com");
    expect(screen.getByText("NetName: GOGL")).toBeInTheDocument();
  });

  it("shows the error and closes on Escape", async () => {
    vi.mocked(api.runWhois).mockRejectedValueOnce(new Error("POST /api/pro/whois failed: 502 — timed out"));
    const onClose = vi.fn();
    render(<WhoisModal target="8.8.8.8" onClose={onClose} />);
    expect(await screen.findByText(/502 — timed out/)).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });
});
