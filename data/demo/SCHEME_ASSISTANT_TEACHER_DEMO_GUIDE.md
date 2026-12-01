# Scheme Assistant — multi-scheme teacher demonstration

This guide demonstrates the query-understanding layer and the 50-scheme catalogue cohort. It is a prompt guide, **not** an answer key. The assistant must answer only from retrieved evidence or clearly labelled catalogue excerpts. Candidate records are research leads, not approved eligibility rules.

## Recommended 8–10 minute walkthrough

### 1. Citizen profile awareness

```text
What information do you currently have saved in my profile? Please show the profile version and identify details that are not recorded.
```

Expected route: authenticated `get_citizen_profile` tool. The response should display only saved attributes and the state version; it should not invent missing values or update the profile.

### 2. Broad scheme discovery

```text
Can you help me find government schemes that might be relevant to my circumstances? Please distinguish reviewed eligibility rules from candidate catalogue records.
```

Expected route: deterministic eligibility assessment against the saved profile. It must distinguish ELIGIBLE, NOT_ELIGIBLE and UNKNOWN. It must not infer personal eligibility from an unreviewed catalogue entry.

### 3. Multi-facet scheme information — PM Kisan

```text
For PM Kisan, explain the available eligibility information, benefits, required documents and how to apply. Tell me which details are missing or unreviewed.
```

Expected route: scheme-scoped RAG retrieval where indexed evidence covers the requested fields; otherwise clearly labelled catalogue excerpts. This prompt tests all four topics in one message.

### 4. Housing — PMAY Urban

```text
For PMAY Urban, explain the available eligibility information, benefits, documents and application steps. Which details are missing from the record?
```

### 5. Maternal support — PMMVY

```text
What does the current catalogue say about PMMVY: who it is intended for, what support is described, and how to apply? Show the source and review status.
```

### 6. Clean cooking — Ujjwala 2.0

```text
What information is available for Pradhan Mantri Ujjwala Yojana 2.0 about benefits, documents and application?
```

### 7. Internship — PM Internship Scheme

```text
I am looking for an internship. What eligibility, benefits and application information is available for the Prime Minister's Internship Scheme?
```

### 8. Skills — PM Vishwakarma

```text
What is recorded for PM Vishwakarma about artisan support, training and application?
```

### 9. Scholarship — PM-USP

```text
What does the PM-USP Central Sector Scholarship record say about student eligibility, scholarship support and documents?
```

### 10. Pensions and social protection — NSAP / Madhu Babu Pension

```text
What does the available NSAP Indira Gandhi National Old Age Pension catalogue entry say about its purpose, eligibility information, benefits and application? Please identify missing fields and source review status.
```

```text
Summarise the available Madhu Babu Pension Yojana catalogue details, including any listed eligibility, benefits and application information.
```

### 11. Women's support — Lakshmir Bhandar / New Swarnima

```text
What does the Lakshmir Bhandar catalogue entry say about eligibility, support, documents and application?
```

```text
What information is listed for the New Swarnima Scheme for Women, including eligibility and financial support? Show missing fields and review status.
```

### 12. State schemes — Maharashtra / West Bengal

```text
Can you explain the available information for Majhi Ladki Bahin Yojana, including who it is intended for, benefits, documents and how to apply?
```

```text
What does the Lakshmir Bhandar catalogue entry say about eligibility, support, documents and application?
```

## Natural-language and follow-up stress tests

```text
im 20 and studying right now. are there any govt schemes that could help students like me?
```

```text
is aadhar mandetory for joining atal penson yojna or can i submit it leter?
```

```text
Can I submit those documents later?
```

```text
Compare PMAY Urban and PM Ujjwala 2.0. Show what information is available for each and where the records are incomplete.
```

The typo normalizer is deliberately finite. Unrecognized or ambiguous wording may be sent to the enumerated LLM intent classifier; the model cannot select arbitrary tools or override rules.

## What to show on each answer

1. The response and its route (scheme information, profile, eligibility, comparison, etc.).
2. Supporting source title, excerpt and external link when available.
3. Source review status. Candidate/unreviewed source warnings must remain visible.
4. Missing fields or incomplete evidence.
5. For eligibility, the deterministic result and any UNKNOWN conditions.

## Current coverage boundary

- The selected cohort contains 50 named catalogue records and 50 matching aliases.
- The local processed catalogue has details, eligibility text, benefits and application text for all 50 selected records; documents text is populated for 48/50.
- A 200-question query bank provides four prompt forms for each selected scheme.
- Catalogue fallback is read-only and marks candidate records as unreviewed. It is not a substitute for official-source verification.
- Executable, independently approved eligibility rules do **not** exist for all 50. Personal eligibility must be limited to rules the deterministic engine actually has available.
- PMJJBY/PMSBY/APY have known focused evidence tests. PMSBY's complete disability benefit table remains a known live retrieval limitation until both disability rows are retrieved.

Do not describe the assistant as supporting every Indian welfare scheme or as providing official government decisions.
