import { describe, expect, it } from "vitest";

import { attentionCounts, inProgress, type Overview, quickActions } from "./overview";

function overview(overrides: Partial<Overview> = {}): Overview {
  return {
    documents: { uploaded: 0, processing: 0, ready: 10, failed: 0, total: 10 },
    incidents_total: 5,
    recent_incidents: [],
    attention: [],
    attention_total: 0,
    can_review: false,
    awaiting_review: 0,
    ...overrides,
  };
}

const hrefs = (actions: { href: string }[]) => actions.map((a) => a.href);

describe("quick actions by role", () => {
  it("offers an engineer only what every role can do", () => {
    expect(hrefs(quickActions("engineer", overview()))).toEqual(["/documents", "/jobs/new", "/assistant"]);
  });

  it("adds the review queue, with its count, for a reviewer", () => {
    const actions = quickActions("reviewer", overview({ can_review: true, awaiting_review: 2 }));
    expect(hrefs(actions)).toEqual(["/jobs?status=in_review", "/documents", "/jobs/new", "/assistant"]);
    expect(actions[0].label).toBe("Review assessments");
    expect(actions[0].detail).toBe("2 awaiting your review");
  });

  it("says when nothing is waiting, rather than hiding the queue", () => {
    expect(quickActions("reviewer", overview({ can_review: true }))[0].detail).toBe("Nothing awaiting your review");
  });

  it("adds risk rules for an admin", () => {
    expect(hrefs(quickActions("admin", overview({ can_review: true })))).toContain("/risk-rules");
    expect(hrefs(quickActions("reviewer", overview({ can_review: true })))).not.toContain("/risk-rules");
  });
});

describe("wording", () => {
  it("counts critical and high findings, biggest first, skipping zeros", () => {
    expect(attentionCounts({ critical: 2, high: 1 })).toBe("2 Critical, 1 High");
    expect(attentionCounts({ critical: 0, high: 3 })).toBe("3 High");
  });

  it("knows when documents are still being processed", () => {
    expect(inProgress(overview())).toBe(0);
    expect(inProgress(overview({ documents: { uploaded: 1, processing: 2, ready: 0, failed: 0, total: 3 } }))).toBe(3);
  });
});
