import { render, screen } from "@testing-library/react";
import { vi, test, expect, beforeEach } from "vitest";

const status = vi.fn();
let conn = "closed";
const appStatus = vi.fn();
vi.mock("@/rpc/BackendProvider", () => ({ useConnection: () => conn, useBackend: () => ({ call: () => appStatus() }) }));
vi.mock("@/native/sidecar", () => ({ sidecarStatus: () => status(), sidecarAvailable: () => true }));

import { Banner } from "./Banner";

beforeEach(() => { status.mockReset(); appStatus.mockReset(); conn = "closed"; });

test("says the backend is starting while the app's sidecar loads", async () => {
  status.mockResolvedValue({ managed: true, running: false, port: 7841 });
  render(<Banner />);
  expect(await screen.findByText("Starting AlphaVectis…")).toBeInTheDocument();
});

test("says why the backend could not start, and where its log is", async () => {
  status.mockResolvedValue({ managed: false, running: false, port: 7841, error: "no Python at C:/x/python.exe" });
  render(<Banner />);
  expect(await screen.findByText(/AlphaVectis \(Alpha's mind\) could not start: no Python at C:\/x\/python.exe/)).toBeInTheDocument();
});

test("shows the booting screen with what is loading while Alpha's mind boots", async () => {
  conn = "open";
  appStatus.mockResolvedValue({ ready: false, stage: "loading Alpha's memory" });
  render(<Banner />);
  expect(await screen.findByText("Loading Alpha's memory…")).toBeInTheDocument();
  expect(screen.getByRole("status", { name: "Booting Alpha" })).toBeInTheDocument();
});

test("goes away once Alpha is ready", async () => {
  conn = "open";
  appStatus.mockResolvedValue({ ready: true, stage: "ready" });
  const { container } = render(<Banner />);
  await new Promise(r => setTimeout(r, 0));
  expect(container).toBeEmptyDOMElement();
});
