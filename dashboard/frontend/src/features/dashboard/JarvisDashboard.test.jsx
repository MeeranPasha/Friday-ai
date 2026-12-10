import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";


describe("FRIDAY dashboard implementation", () => {
  it("uses a flat operational topology instead of a 3D core", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(source).toContain("FlatNetworkMap");
    expect(source).not.toContain("<NetworkMap topology=");
  });

  it("displays backend ML and insufficient-data states", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    expect(shell).toContain("MLAnalyticsView");
    expect(shell).toContain("INSUFFICIENT DATA");
    expect(shell).toContain("async function trainCICModel()");
  });
});
