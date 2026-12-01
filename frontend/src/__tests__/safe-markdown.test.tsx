import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SafeMarkdown } from "@/components/SafeMarkdown";
import { ChatBubble, safeHref } from "@/components/ChatBubble";
import type { ChatReply } from "@/types/api";

describe("SafeMarkdown", () => {
  it("renders paragraphs, lists and emphasis", () => {
    render(<SafeMarkdown text={"Intro **bold**\n\n1. one\n2. two\n\n- a\n- b"} />);
    expect(screen.getByText("bold").tagName).toBe("STRONG");
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    expect(document.querySelector("ol")).not.toBeNull();
    expect(document.querySelector("ul")).not.toBeNull();
  });
  it("never emits HTML elements or anchors from model text", () => {
    const { container } = render(<SafeMarkdown text={'<b>x</b> <a href="http://evil">e</a> [t](http://evil) http://evil.example <iframe src=x></iframe>'} />);
    expect(container.querySelector("b, a, iframe")).toBeNull();
    expect(container.textContent).toContain("<b>x</b>");
  });
  it("handles Devanagari text and empty input", () => {
    render(<SafeMarkdown text={"**आधार कार्ड** चाहिए।"} />);
    expect(screen.getByText("आधार कार्ड").tagName).toBe("STRONG");
    const { container } = render(<SafeMarkdown text="" />);
    expect(container.querySelector("p")).toBeNull();
  });
  it("only allows http(s) citation links", () => {
    expect(safeHref("https://example.org/a")).toBe("https://example.org/a");
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "ftp://x", "not a url", "", null, undefined]) expect(safeHref(bad as string)).toBeNull();
  });
});


describe("ChatBubble evidence presentation", () => {
  it("groups excerpts from one source and keeps the source panel collapsed by default", () => {
    const reply: ChatReply = {
      conversation_id: null, message_id: null, history_enabled: false, language: "en", intent: "scheme_info",
      status: "answered_unverified", text: "Here is the answer.",
      citations: [
        { n: 1, scheme_code: "APY", scheme_name: "Atal Pension Yojana", source_url: "https://pfrda.org.in/faq/atal-pension-yojana",
          verification_status: "candidate", field: "document", snippet: "First relevant excerpt.", document_title: "APY FAQ" },
        { n: 2, scheme_code: "APY", scheme_name: "Atal Pension Yojana", source_url: "https://pfrda.org.in/faq/atal-pension-yojana",
          verification_status: "candidate", field: "document", snippet: "Second relevant excerpt.", document_title: "APY FAQ" },
      ],
      caveats: ["Source has not yet been reviewed.", "Retrieved documents do not change eligibility."],
      eligibility: null, questions: [], run: null, suggestions: [], error: null, degraded: null,
      verification: "unverified", disclaimer: null, fallback: null,
      llm: { used: true, model: "qwen3:1.7b", latency_ms: 10, prompt_tokens: null, completion_tokens: null },
    };
    const { container, getByText } = render(<ChatBubble reply={reply} />);
    const details = container.querySelector("details");
    expect(details?.open).toBe(false);
    expect(getByText("1 source(s) · expand to inspect")).toBeTruthy();
    expect(container.querySelectorAll("details")).toHaveLength(1);
    expect(screen.queryByText("First relevant excerpt.")).toBeNull();
    expect(details?.textContent).toContain("APY FAQ");
  });
});
