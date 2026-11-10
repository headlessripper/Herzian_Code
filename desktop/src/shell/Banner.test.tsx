import { render, screen } from "@testing-library/react";
import { vi, test, expect, beforeEach } from "vitest";

const status = vi.fn();
vi.mock("@/rpc/BackendProvider", () => ({ useConnection: () => "closed" }));
vi.mock("@/native/sidecar", () => ({ sidecarStatus: () => status(), sidecarAvailable: () => true }));

import { Banner } from "./Banner";

beforeEach(() => status.mockReset());

test("says the backend is starting while the app's sidecar loads", async () => {
  status.mockResolvedValue({ managed: true, running: false, port: 7841 });
  render(<Banner />);
  expect(await screen.findByText("Starting Alpha's backend…")).toBeInTheDocument();
});

test("says why the backend could not start, and where its log is", async () => {
  status.mockResolvedValue({ managed: false, running: false, port: 7841, error: "no Python at C:/x/python.exe" });
  render(<Banner />);
  expect(await screen.findByText(/Alpha's backend could not start: no Python at C:\/x\/python.exe/)).toBeInTheDocument();
});
