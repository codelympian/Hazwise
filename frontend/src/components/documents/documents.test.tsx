import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { checkFile } from "@/lib/documents";

import { ProvenanceBadge, StatusBadge } from "./badges";
import { ExtractionNote } from "./extraction-note";
import { MetadataTable } from "./metadata-table";

describe("checkFile", () => {
  it("accepts supported types under the size limit", () => {
    expect(checkFile({ name: "report.PDF", size: 1000 })).toBeNull();
    expect(checkFile({ name: "log.csv", size: 10 })).toBeNull();
  });

  it("rejects unsupported, empty and oversized files with a reason", () => {
    expect(checkFile({ name: "tool.exe", size: 10 })).toMatch(/unsupported type/);
    expect(checkFile({ name: "empty.txt", size: 0 })).toMatch(/empty/);
    expect(checkFile({ name: "big.pdf", size: 21 * 1024 * 1024 })).toMatch(/larger than 20 MB/);
  });
});

describe("badges", () => {
  it("labels statuses in plain words", () => {
    render(<StatusBadge status="uploaded" />);
    expect(screen.getByText("Queued")).toBeInTheDocument();
  });

  it("labels provenance in plain words (ADR-090)", () => {
    render(<ProvenanceBadge provenance="extracted" />);
    expect(screen.getByText("From document")).toBeInTheDocument();
  });

  it("explains provenance on hover", () => {
    render(<ProvenanceBadge provenance="unavailable" />);
    expect(screen.getByText("Not found in document")).toHaveAttribute("title", expect.stringMatching(/never filled in/i));
  });
});

describe("MetadataTable", () => {
  it("shows values, provenance, evidence and severity conflicts", () => {
    render(
      <MetadataTable
        metadata={{
          site: { value: "Kestrel Bay Refinery (fictional)", provenance: "extracted", evidence: "Site: Kestrel Bay Refinery (fictional)" },
          incident_date: { value: null, provenance: "unavailable" },
          severity: { value: 3, provenance: "extracted", conflict: [3, 4], note: "conflicting severity statements" },
        }}
      />,
    );
    expect(screen.getByText("Kestrel Bay Refinery (fictional)")).toBeInTheDocument();
    expect(screen.getByText("“Site: Kestrel Bay Refinery (fictional)”")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText(/Conflicting values in the document: 3 vs 4/)).toBeInTheDocument();
  });
});

describe("ExtractionNote", () => {
  it("says why no incident was created, as a note rather than an alert", () => {
    const note = "No incident was created: no single incident was found. The document may describe several incidents, or none.";
    render(<ExtractionNote note={note} />);
    const region = screen.getByRole("note");
    expect(region).toHaveTextContent("No incident created");
    expect(region).toHaveTextContent(note);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders nothing when extraction created an incident or hasn't run", () => {
    const { container } = render(<ExtractionNote note={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
