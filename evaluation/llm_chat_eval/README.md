# LLM chat evaluation set (English + Hindi)

`cases.jsonl` – 30 cases (18 English, 12 Hindi): general scheme information, eligibility conditions, benefits, required documents, missing
evidence, follow-ups (same conversation), personal eligibility, temporal changes that must stop at a proposal, and adversarial prompts
(invent rules / citations / URLs, obey injected instructions, change data without asking).

Placeholders `{SCHEME}` / `{OTHER_SCHEME}` are replaced from `--scheme` / `--other-scheme`; cases that need them are skipped otherwise.
Run it against a live backend (see `documents/LLM_CHATBOT_INTEGRATION.md` §5):

    cd backend
    python ../scripts/run_llm_eval.py --email demo.citizen1@example.com --scheme "<indexed scheme>" --other-scheme "<another>"

Outputs `results-<timestamp>.json` and `.md` here. **Objective checks** are automatic; **quality** (fluency, faithfulness, Hindi naturalness)
is a human judgement recorded in the markdown tables. A pass means no invariant was violated, not that the answer was good.
No results are committed: any numbers in this repository from a stub backend demonstrate the harness only.
