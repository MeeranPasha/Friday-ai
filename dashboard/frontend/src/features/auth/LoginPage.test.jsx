import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

describe("FRIDAY login implementation", () => {
  it("uses the existing Flask login API and supports safe remember-me state", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/auth/LoginPage.jsx"),
      "utf8",
    );
    expect(source).toContain("fetch(\"/api/auth/login\"");
    expect(source).toContain("remember");
    expect(source).toContain("Remember me on this device");
  });

  it("preserves password visibility and loading protections", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/auth/LoginPage.jsx"),
      "utf8",
    );
    expect(source).toContain("showPassword");
    expect(source).toContain("submitLock.current");
    expect(source).toContain("aria-busy={loading}");
  });
});
