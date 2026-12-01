"""Deterministic bilingual (English / Hindi) text. Everything a citizen must be able to rely on - disclaimers, status labels,
error explanations and the fallback when the model is unavailable or rejected - is written here, NOT by the model."""
from __future__ import annotations

from typing import Any

T: dict[str, dict[str, str]] = {
    "greeting": {
        "en": "Hello! I can check which schemes you may be eligible for using your saved profile, answer questions about schemes from "
              "the indexed documents, and help you report a change in your circumstances. What would you like to do?",
        "hi": "नमस्ते! मैं आपकी सहेजी हुई प्रोफ़ाइल के आधार पर पात्रता जाँच सकता हूँ, अनुक्रमित दस्तावेज़ों से योजनाओं के बारे में जानकारी दे सकता हूँ, "
              "और आपकी स्थिति में बदलाव दर्ज करने में मदद कर सकता हूँ। आप क्या करना चाहेंगे?"},
    "thanks": {"en": "You're welcome! Ask me anything else about schemes.", "hi": "आपका स्वागत है! योजनाओं के बारे में कुछ और पूछना हो तो बताइए।"},
    "ambiguous": {
        "en": "I'm not sure what you would like to know. I can check which schemes you may be eligible for, answer questions about a named "
              "scheme (benefits, documents, who can apply), or help you report a change such as a new income. Please tell me which one, "
              "or name the scheme.",
        "hi": "मैं समझ नहीं पाया कि आप क्या जानना चाहते हैं। मैं आपके लिए संभावित योजनाओं की पात्रता जाँच सकता हूँ, किसी योजना (लाभ, दस्तावेज़, "
              "पात्रता) के बारे में बता सकता हूँ, या आय जैसे बदलाव को दर्ज करने में मदद कर सकता हूँ। कृपया बताइए आपको क्या चाहिए, या योजना का नाम लिखिए।"},
    "which_scheme": {"en": "Which scheme do you mean? Please name it. Possible matches: {options}",
                     "hi": "आप किस योजना के बारे में पूछ रहे हैं? कृपया उसका नाम लिखिए। संभावित योजनाएँ: {options}"},
    "which_scheme_none": {"en": "Which scheme do you mean? Please type the scheme's name.", "hi": "आप किस योजना के बारे में पूछ रहे हैं? कृपया योजना का नाम लिखिए।"},
    "compare_needs_two": {"en": "Please name the two schemes you want to compare.", "hi": "कृपया वे दो योजनाएँ बताइए जिनकी तुलना करनी है।"},
    "no_documents": {
        "en": "No documents have been indexed for {scope}, so there is nothing to check an answer against. An administrator needs to index "
              "the scheme documents first.",
        "hi": "{scope} के लिए कोई दस्तावेज़ अनुक्रमित (indexed) नहीं है, इसलिए उत्तर की पुष्टि के लिए कोई प्रमाण उपलब्ध नहीं है। पहले प्रशासक को योजना के "
              "दस्तावेज़ अनुक्रमित करने होंगे।"},
    "official_source_candidate": {
            "en": (
                "An official-source link is present, but its source "
                "record has not completed this project's independent "
                "review. Treat it as research evidence, not approved "
                "eligibility authority."
            ),
            "hi": (
                "आधिकारिक स्रोत का लिंक मौजूद है, लेकिन उसके स्रोत "
                "रिकॉर्ड की इस परियोजना में स्वतंत्र समीक्षा पूरी नहीं "
                "हुई है। इसे शोध-साक्ष्य मानें, स्वीकृत पात्रता "
                "प्राधिकरण नहीं।"
            ),
        },
        "no_evidence": {
        "en": "I could not find enough evidence in the indexed scheme documents to answer this, so I will not guess. Please check the scheme's "
              "official website or ask your local government office.",
        "hi": "अनुक्रमित योजना दस्तावेज़ों में इसका उत्तर देने के लिए पर्याप्त प्रमाण नहीं मिला, इसलिए मैं अनुमान नहीं लगाऊँगा। कृपया योजना की आधिकारिक "
              "वेबसाइट देखें या अपने स्थानीय सरकारी कार्यालय से पूछें।"},
    "retrieval_unavailable": {
        "en": "The document search service is not available right now, so I cannot look up evidence. Please try again in a little while.",
        "hi": "दस्तावेज़ खोज सेवा अभी उपलब्ध नहीं है, इसलिए मैं प्रमाण नहीं देख सकता। कृपया कुछ देर बाद फिर प्रयास करें।"},
    "llm_unavailable": {
        "en": "The language model is not responding right now. Nothing was saved or changed. Please try again in a moment.",
        "hi": "भाषा मॉडल अभी उत्तर नहीं दे रहा है। कुछ भी सहेजा या बदला नहीं गया। कृपया थोड़ी देर बाद फिर प्रयास करें।"},
    "llm_disabled": {"en": "The language model is not enabled on this server, so I cannot do that right now.",
                     "hi": "इस सर्वर पर भाषा मॉडल चालू नहीं है, इसलिए मैं अभी यह नहीं कर सकता।"},
    "llm_misconfigured": {"en": "The language model is not configured correctly on this server. Please tell the administrator.",
                          "hi": "इस सर्वर पर भाषा मॉडल सही ढंग से कॉन्फ़िगर नहीं है। कृपया प्रशासक को बताइए।"},
    "invalid_model": {
        "en": "The language model produced an answer that I could not verify against the documents, so I am not showing it. "
              "The relevant passages are listed below instead.",
        "hi": "भाषा मॉडल का उत्तर दस्तावेज़ों से सत्यापित नहीं हो सका, इसलिए मैं उसे नहीं दिखा रहा। इसके बजाय संबंधित अंश नीचे दिए गए हैं।"},
    "evidence_only": {
        "en": "The language model is not available, so here are the most relevant passages from the indexed documents (not summarised):",
        "hi": "भाषा मॉडल उपलब्ध नहीं है, इसलिए अनुक्रमित दस्तावेज़ों के सबसे प्रासंगिक अंश नीचे दिए गए हैं (सारांश के बिना):"},
    "language_mismatch": {"en": "(The model could not answer in the language you asked for; the answer below is in English.)",
                          "hi": "(मॉडल आपकी भाषा में उत्तर नहीं दे सका; नीचे का उत्तर अंग्रेज़ी में है।)"},
    "unverified": {
        "en": "This comes from catalogue text that has not been verified against an official source. Do not rely on it to decide eligibility.",
        "hi": "यह जानकारी ऐसे कैटलॉग पाठ से है जिसे आधिकारिक स्रोत से सत्यापित नहीं किया गया है। इसके आधार पर पात्रता तय न करें।"},
    "standing": {"en": "Retrieved documents do not change any approved rule or eligibility result.",
                 "hi": "प्राप्त दस्तावेज़ किसी भी स्वीकृत नियम या पात्रता परिणाम को नहीं बदलते।"},
    "catalogue_intro": {
        "en": "The catalogue currently contains the following information for {scheme}. These are published catalogue excerpts, not an approved eligibility decision:",
        "hi": "कैटलॉग में {scheme} के बारे में अभी यह जानकारी उपलब्ध है। ये प्रकाशित कैटलॉग अंश हैं, स्वीकृत पात्रता निर्णय नहीं:",
    },
    "catalogue_compare_intro": {
        "en": "Here is the information currently stored in the catalogue for the schemes you named. These excerpts are not approved eligibility decisions:",
        "hi": "आपके द्वारा बताई गई योजनाओं के लिए कैटलॉग में अभी यह जानकारी उपलब्ध है। ये अंश स्वीकृत पात्रता निर्णय नहीं हैं:",
    },
    "catalogue_missing_field": {
        "en": "The catalogue record does not contain these requested details for {scheme}: {fields}.",
        "hi": "कैटलॉग रिकॉर्ड में {scheme} के लिए ये मांगे गए विवरण उपलब्ध नहीं हैं: {fields}।",
    },
    "catalogue_no_requested_fields": {
        "en": "The selected catalogue record does not contain the requested section(s) for {scheme}: {fields}. I cannot provide a source-backed answer for those details from the current record.",
        "hi": "चयनित कैटलॉग रिकॉर्ड में {scheme} के लिए मांगे गए अनुभाग उपलब्ध नहीं हैं: {fields}। मौजूदा रिकॉर्ड के आधार पर इन विवरणों का स्रोत-समर्थित उत्तर देना संभव नहीं है।",
    },
    "catalogue_candidate_caveat": {
        "en": "This catalogue record has not been independently reviewed against the current official scheme source. Treat it as a research lead and verify the details with the issuing authority.",
        "hi": "इस कैटलॉग रिकॉर्ड की वर्तमान आधिकारिक योजना स्रोत से स्वतंत्र समीक्षा नहीं हुई है। इसे केवल प्रारंभिक जानकारी मानें और जारीकर्ता प्राधिकरण से विवरण सत्यापित करें।",
    },
    "disclaimer": {"en": "This is an informational assessment from the rule engine. It is not an official government approval or decision.",
                   "hi": "यह नियम-इंजन द्वारा दिया गया सूचनात्मक आकलन है। यह सरकार की आधिकारिक स्वीकृति या निर्णय नहीं है।"},
    "profile_note": {"en": "I used your saved profile. Things you mention in chat do not change it unless you confirm a change.",
                     "hi": "मैंने आपकी सहेजी हुई प्रोफ़ाइल का उपयोग किया। चैट में बताई गई बातें तब तक प्रोफ़ाइल नहीं बदलतीं जब तक आप किसी बदलाव की पुष्टि न करें।"},
    "status_ELIGIBLE": {"en": "eligible according to the approved rules", "hi": "स्वीकृत नियमों के अनुसार पात्र"},
    "status_NOT_ELIGIBLE": {"en": "not eligible according to the approved rules", "hi": "स्वीकृत नियमों के अनुसार पात्र नहीं"},
    "status_UNKNOWN": {"en": "cannot be determined (information missing or no approved rule)",
                       "hi": "निर्धारित नहीं किया जा सका (जानकारी अनुपलब्ध या स्वीकृत नियम नहीं)"},
    "profile_summary_intro": {
        "en": "Here are the details currently saved in your profile (state version T{version}):",
        "hi": "आपकी प्रोफ़ाइल (स्थिति संस्करण T{version}) में अभी ये विवरण सहेजे गए हैं:",
    },
    "profile_summary_empty": {
        "en": "Your profile (state version T{version}) exists, but no attribute values are currently recorded. Add details through your profile page; I will not infer them.",
        "hi": "आपकी प्रोफ़ाइल (स्थिति संस्करण T{version}) मौजूद है, लेकिन अभी कोई जानकारी दर्ज नहीं है। कृपया प्रोफ़ाइल पृष्ठ से जानकारी जोड़ें; मैं अनुमान नहीं लगाऊँगा।",
    },
    "profile_summary_note": {
        "en": "These are the values currently saved in your profile. Details not listed are not recorded or are unknown. Chat messages do not change your profile; a proposed change is saved only after you review and confirm it.",
        "hi": "ये आपकी प्रोफ़ाइल में अभी सहेजे गए विवरण हैं। जो जानकारी सूची में नहीं है, वह दर्ज नहीं है या अज्ञात है। चैट संदेश आपकी प्रोफ़ाइल नहीं बदलते; प्रस्तावित बदलाव आपकी समीक्षा और पुष्टि के बाद ही सहेजा जाता है।",
    },
    "multi_elig_intro": {
        "en": "I also checked the available reviewed rules against your saved profile. The assessment details are shown below.",
        "hi": "मैंने आपकी सहेजी हुई प्रोफ़ाइल के आधार पर उपलब्ध समीक्षित नियमों की भी जाँच की है। आकलन का विवरण नीचे है।",
    },
    "elig_intro": {"en": "I checked your saved profile (version {v}) against schemes that have structured rules: {e} eligible, {n} not eligible, "
                         "{u} could not be determined.",
                   "hi": "मैंने आपकी सहेजी हुई प्रोफ़ाइल (संस्करण {v}) को संरचित नियमों वाली योजनाओं से मिलाया: {e} में पात्र, {n} में पात्र नहीं, "
                         "{u} का निर्धारण नहीं हो सका।"},
    "elig_missing": {"en": "To decide the rest I need: {labels}.", "hi": "बाकी तय करने के लिए मुझे यह जानकारी चाहिए: {labels}।"},
    "elig_none": {"en": "No schemes with structured rules are available to evaluate yet.", "hi": "अभी मूल्यांकन के लिए संरचित नियमों वाली कोई योजना उपलब्ध नहीं है।"},
    "elig_named_no_rule": {
        "en": "I found information about {scheme}, but there is no independently reviewed, approved eligibility rule for this scheme in the current assessment engine. I can explain its published catalogue information, but I cannot determine your personal eligibility from a candidate record.",
        "hi": "मुझे {scheme} के बारे में जानकारी मिली है, लेकिन वर्तमान आकलन प्रणाली में इस योजना के लिए स्वतंत्र रूप से समीक्षित और स्वीकृत पात्रता नियम उपलब्ध नहीं है। मैं कैटलॉग की प्रकाशित जानकारी समझा सकता हूँ, लेकिन प्रारंभिक रिकॉर्ड के आधार पर आपकी व्यक्तिगत पात्रता तय नहीं कर सकता।",
    },
    "no_profile": {"en": "No citizen profile is linked to this account, so I cannot check personal eligibility.",
                   "hi": "इस खाते से कोई नागरिक प्रोफ़ाइल जुड़ी नहीं है, इसलिए मैं व्यक्तिगत पात्रता नहीं जाँच सकता।"},
    "no_state": {"en": "Your profile has no recorded details yet, so I cannot check eligibility.",
                 "hi": "आपकी प्रोफ़ाइल में अभी कोई जानकारी दर्ज नहीं है, इसलिए मैं पात्रता नहीं जाँच सकता।"},
    "proposal_intro": {"en": "Here is the change I understood{when}. Nothing is saved until you confirm it.",
                       "hi": "मैंने यह बदलाव समझा{when}। आपकी पुष्टि के बिना कुछ भी सहेजा नहीं जाएगा।"},
    "proposal_when": {"en": " (effective {date})", "hi": " (प्रभावी तिथि {date})"},
    "clarify_intro": {"en": "I need a little more information before I can prepare this change:", "hi": "यह बदलाव तैयार करने से पहले मुझे थोड़ी और जानकारी चाहिए:"},
    "invalid_change": {"en": "That change cannot be recorded:", "hi": "यह बदलाव दर्ज नहीं किया जा सकता:"},
    "structured_fallback": {"en": "You can still enter the change using the structured form; no language model is needed for that.",
                            "hi": "आप संरचित फ़ॉर्म से भी बदलाव दर्ज कर सकते हैं; इसके लिए भाषा मॉडल की ज़रूरत नहीं है।"},
    "change_recorded": {"en": "Your change was recorded as a new profile version ({prev} → {cur}) and the affected schemes were re-checked.",
                        "hi": "आपका बदलाव नई प्रोफ़ाइल संस्करण ({prev} → {cur}) के रूप में दर्ज हो गया और प्रभावित योजनाओं की दोबारा जाँच की गई।"},
    "no_affected": {"en": "No scheme was found to depend on the changed detail, so nothing was re-evaluated. This does not prove that no scheme is affected.",
                    "hi": "बदली हुई जानकारी पर निर्भर कोई योजना नहीं मिली, इसलिए किसी का दोबारा मूल्यांकन नहीं हुआ। इसका मतलब यह नहीं कि कोई योजना प्रभावित नहीं है।"},
    "transition_line": {"en": "{scheme}: {frm} → {to}", "hi": "{scheme}: {frm} → {to}"},
    "unchanged_line": {"en": "{scheme}: still {to}", "hi": "{scheme}: अब भी {to}"},
    "change_failed": {"en": "The change could not be completed:", "hi": "बदलाव पूरा नहीं हो सका:"},
    "rejected": {"en": "Okay. I did not change anything in your profile.", "hi": "ठीक है। मैंने आपकी प्रोफ़ाइल में कुछ भी नहीं बदला।"},
    "explain_none": {"en": "There is no earlier answer to rephrase yet. What would you like to know?", "hi": "समझाने के लिए अभी कोई पिछला उत्तर नहीं है। आप क्या जानना चाहेंगे?"},
    "history_none": {"en": "No earlier assessments or changes were found for your profile.", "hi": "आपकी प्रोफ़ाइल के लिए कोई पिछला आकलन या बदलाव नहीं मिला।"},
    "history_intro": {"en": "Here are your most recent eligibility changes:", "hi": "आपके हाल के पात्रता परिवर्तन ये हैं:"},
    "missing_none": {"en": "I do not need any more details from you to evaluate the schemes that currently have rules.",
                     "hi": "जिन योजनाओं के लिए अभी नियम उपलब्ध हैं, उनके मूल्यांकन के लिए मुझे आपसे और जानकारी नहीं चाहिए।"},
    "compare_intro": {"en": "Here is what the indexed documents say about each scheme:", "hi": "अनुक्रमित दस्तावेज़ हर योजना के बारे में यह कहते हैं:"},
    "pending_cancelled": {"en": "I have set the earlier change request aside because you asked something else.",
                          "hi": "आपने कुछ और पूछा, इसलिए मैंने पिछला बदलाव अनुरोध अलग रख दिया है।"},
}

CLARIFICATIONS_HI: dict[str, str] = {
    "MISSING_EFFECTIVE_DATE": "यह बदलाव किस तारीख से लागू हुआ? कृपया पूरी तारीख बताइए (जैसे 2025-03-12)।",
    "AMBIGUOUS_EFFECTIVE_DATE": "आपके संदेश में कई तारीखें हैं। इस बदलाव की प्रभावी तारीख कौन-सी है?",
    "NO_CHANGES_FOUND": "मुझे कोई स्पष्ट बदलाव नहीं मिला। कृपया बताइए क्या बदला है और नया मान क्या है (जैसे नई वार्षिक पारिवारिक आय)।",
    "UNGROUNDED_OR_INVALID_VALUE": "मैं आपके संदेश से नया मान भरोसेमंद ढंग से नहीं पढ़ सका। कृपया उसे स्पष्ट रूप से लिखें।",
    "CONFLICTING_OLD_VALUE": "आपने जो पिछला मान बताया वह दर्ज मान से अलग है। कौन-सा सही है? (दर्ज इतिहास चुपचाप नहीं बदला जाता।)",
    "UNSUPPORTED_ATTRIBUTE_MENTION": "मैं इस जानकारी में बदलाव दर्ज नहीं कर सकता। कृपया समर्थित जानकारी (जैसे आय, रोज़गार, निवास, वैवाहिक स्थिति, शिक्षा) के साथ दोबारा लिखें।",
    "AMBIGUOUS_MESSAGE": "आपका संदेश अस्पष्ट हो सकता है। कृपया थोड़ा और स्पष्ट बताइए।",
    "INTERPRETATION_FAILED": "मैं इस संदेश को भरोसेमंद ढंग से समझ नहीं सका। कृपया दोबारा लिखें या संरचित फ़ॉर्म का उपयोग करें।",
}

SUGGESTIONS = {
    "en": ["Which schemes might I be eligible for?", "What documents are required for a scheme?", "I want to report a change in my profile"],
    "hi": ["मैं किन योजनाओं के लिए पात्र हो सकता हूँ?", "किसी योजना के लिए कौन-से दस्तावेज़ चाहिए?", "मैं अपनी प्रोफ़ाइल में बदलाव बताना चाहता हूँ"],
}


def t(key: str, lang: str, **kw: Any) -> str:
    entry = T[key]
    return entry.get(lang, entry["en"]).format(**kw) if kw else entry.get(lang, entry["en"])


def status_label(status: str, lang: str) -> str:
    return t(f"status_{status}", lang)


def localise_clarification(code: str, english: str, lang: str) -> str:
    """Hindi wording for known clarification codes; otherwise the engine's own (English) text, never invented text."""
    return CLARIFICATIONS_HI.get(code, english) if lang == "hi" else english


ATTR_LABEL_HI = {
    "age": "आयु", "gender": "लिंग", "state_of_residence": "निवास का राज्य", "residence_type": "निवास का प्रकार (ग्रामीण/शहरी)",
    "annual_household_income": "वार्षिक पारिवारिक आय", "social_category": "सामाजिक श्रेणी", "marital_status": "वैवाहिक स्थिति",
    "is_student": "विद्यार्थी स्थिति", "education_level": "शिक्षा स्तर", "employment_status": "रोज़गार की स्थिति",
    "disability_percentage": "दिव्यांगता प्रतिशत", "household_size": "परिवार के सदस्यों की संख्या", "has_bpl_card": "बीपीएल कार्ड की स्थिति",
    "owns_agricultural_land": "कृषि भूमि का स्वामित्व", "is_pregnant_or_lactating": "गर्भावस्था/स्तनपान की स्थिति",
    "receiving_schemes": "वर्तमान में मिल रही योजनाएँ",
    "date_of_birth": "जन्म तिथि", "residency_since": "राज्य/क्षेत्र में निवास शुरू होने की तिथि",
    "residency_years": "निवास की अवधि (वर्ष)",
    "has_participating_bank_or_post_office_account": "भागीदार बैंक/डाकघर में खाता",
    "has_savings_bank_or_post_office_savings_account": "बचत बैंक/डाकघर बचत खाता",
    "is_indian_citizen": "भारतीय नागरिकता", "is_or_has_been_income_tax_payer": "आयकरदाता हैं या रहे हैं"}
VALUE_HI = {"yes": "हाँ", "no": "नहीं", "not recorded": "दर्ज नहीं"}


def attr_label(attribute: str, english: str, lang: str) -> str:
    return ATTR_LABEL_HI.get(attribute, english) if lang == "hi" else english


def value_text(display: str, lang: str) -> str:
    return VALUE_HI.get(display, display) if lang == "hi" else display
