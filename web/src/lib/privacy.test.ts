import { describe, expect, it } from "vitest";
import { redactTicket } from "./privacy";

describe("ticket redaction", () => {
  it("removes PNR, phone and email but keeps train, stations, date and times", () => {
    const out = redactTicket("PNR:4521873390 Trn:12230 Dt:18-12-2026 Frm LKO to NDLS Dep 22:00 Ph +91 98765 43210 a.b@mail.com");
    expect(out).not.toMatch(/4521873390|98765|43210|a\.b@mail\.com/);
    expect(out).toContain("12230");
    expect(out).toContain("18-12-2026");
    expect(out).toContain("LKO to NDLS");
    expect(out).toContain("22:00");
  });

  it("removes an airline booking reference after its label, not the flight number", () => {
    const out = redactTicket("Booking ref: QX7P2L. Flight 6E 2135 DEL-BLR 10:20");
    expect(out).not.toContain("QX7P2L");
    expect(out).toContain("6E 2135");
  });
});
