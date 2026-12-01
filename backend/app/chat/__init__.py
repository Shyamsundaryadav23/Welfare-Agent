"""Citizen chat: an LLM-assisted conversational layer over the existing deterministic services.

The LLM interprets language and phrases explanations. Facts (scheme rules, eligibility, temporal state) always come from
retrieval, the rule engine and the temporal workflow; every model output passes through `guards` before a citizen sees it.
"""
