import { useMutation, useQuery } from "@tanstack/react-query";
import { BookOpen, ClipboardList, FileText, Loader2, Search, Sparkles, UserRound } from "lucide-react";
import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ChatBubble } from "@/components/ChatBubble";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RunPanel } from "@/components/RunPanel";
import { ApiError, api } from "@/services/api";
import type { AgentRun, AttributeInfo, ChatLanguage, ChatReply, EligibilityQuestion } from "@/types/api";
import { dateInputToEffectiveAt } from "@/utils/effective-date";

const MAX_CHARS = 1000;   // mirrors the backend default CHAT_MAX_MESSAGE_CHARS; the server is authoritative
type AnswerValue = string | number | boolean | string[];
type LangChoice = "auto" | ChatLanguage;
interface Turn { id: number; role: "citizen" | "assistant"; text: string; reply?: ChatReply; failed?: boolean }

const UI: Record<ChatLanguage, Record<string, string>> = {
  en: {
    title: "Scheme assistant", subtitle: "Explore government schemes, understand published requirements, and ask questions using your saved details.",
    greeting: "Hello! I can help you explore government schemes, understand the information available about them, or review how a reported change may affect your profile. What would you like to do?",
    message: "Message", send: "Send", working: "Working…", placeholder: "Ask about a scheme, its benefits, documents, or your recorded details…",
    thinking: "Preparing a response…", retry: "Retry", newChat: "New conversation", language: "Reply language",
    auto: "Auto-detect", suggested: "Suggested questions", sessionExpired: "Your session has expired. Please sign in again.",
    network: "We could not reach the service just now. Please try again.", generic: "Something went wrong. Please try again.",
    footer: "Use this as general information. Scheme details may change and should be checked against the sources shown. Your profile is never changed unless you review and confirm a reported change.",
    noProfile: "No citizen profile is linked to this account, or it could not be loaded. Eligibility and change requests need your own linked profile.",
    followTitle: "Answer missing profile details", followNote: "Answers are temporary for this eligibility check and will not be saved to your profile.",
    followSubmit: "Use answers for this check only", refine: "Refine my eligibility check using these temporary answers.", tempAnswers: "Temporary answers for eligibility check",
    suggestions: "Which schemes might I be eligible for?|What documents are required for a scheme?|I want to report a change in my profile",
    chars: "characters",
    tryPromptTitle: "Start with a question",
    tryPromptNote: "Ask in your own words. You can use short, informal or multi-part questions.",
    starterProfile: "My saved profile",
    starterProfileNote: "See which details are currently recorded.",
    starterDiscovery: "Find relevant schemes",
    starterDiscoveryNote: "Explore schemes using your saved circumstances.",
    starterScheme: "Explore a scheme",
    starterSchemeNote: "Ask about benefits, eligibility and documents.",
    starterCompare: "Compare schemes",
    starterCompareNote: "Understand the differences between two schemes.",
    starterMulti: "Ask a detailed question",
    starterMultiNote: "Combine eligibility, benefits, documents and application steps.",
    capabilityProfile: "Saved profile",
    capabilityRules: "Reviewed rules",
    capabilitySources: "Scheme sources",
    capabilityHistory: "Change history",
  },
  hi: {
    title: "योजना सहायक", subtitle: "सरकारी योजनाएँ देखें, प्रकाशित पात्रता जानकारी समझें और अपनी सहेजी हुई जानकारी से जुड़े प्रश्न पूछें।",
    greeting: "नमस्ते! मैं सरकारी योजनाएँ समझने, उनके बारे में उपलब्ध जानकारी देखने या आपकी प्रोफ़ाइल में बताए गए बदलाव का असर समझने में मदद कर सकता हूँ। आप क्या जानना चाहेंगे?",
    message: "संदेश", send: "भेजें", working: "प्रक्रिया जारी…", placeholder: "योजना, लाभ, दस्तावेज़ या अपनी सहेजी हुई जानकारी के बारे में पूछें…",
    thinking: "उत्तर तैयार किया जा रहा है…", retry: "फिर प्रयास करें", newChat: "नई बातचीत", language: "उत्तर की भाषा",
    auto: "अपने आप पहचानें", suggested: "सुझाए गए प्रश्न", sessionExpired: "आपका सत्र समाप्त हो गया है। कृपया दोबारा साइन इन करें।",
    network: "अभी सेवा से संपर्क नहीं हो सका। कृपया फिर प्रयास करें।", generic: "कुछ गलत हो गया। कृपया फिर प्रयास करें।",
    footer: "इसे सामान्य जानकारी के रूप में उपयोग करें। योजनाओं की जानकारी बदल सकती है; दिखाए गए स्रोतों से जाँच करें। आपकी समीक्षा और पुष्टि के बिना आपकी प्रोफ़ाइल में कोई बदलाव नहीं होगा।",
    noProfile: "इस खाते से कोई नागरिक प्रोफ़ाइल जुड़ी नहीं है, या लोड नहीं हो सकी। पात्रता और बदलाव के अनुरोध के लिए आपकी अपनी प्रोफ़ाइल चाहिए।",
    followTitle: "प्रोफ़ाइल की छूटी जानकारी दें", followNote: "ये उत्तर केवल इस पात्रता जाँच के लिए अस्थायी हैं और आपकी प्रोफ़ाइल में सहेजे नहीं जाएँगे।",
    followSubmit: "केवल इस जाँच के लिए उत्तर उपयोग करें", refine: "मेरी पात्रता की जाँच इन अस्थायी उत्तरों के साथ दोबारा करें।", tempAnswers: "पात्रता जाँच के अस्थायी उत्तर",
    suggestions: "मैं किन योजनाओं के लिए पात्र हो सकता हूँ?|किसी योजना के लिए कौन-से दस्तावेज़ चाहिए?|मैं अपनी प्रोफ़ाइल में बदलाव बताना चाहता हूँ",
    chars: "अक्षर",
    tryPromptTitle: "किसी प्रश्न से शुरुआत करें",
    tryPromptNote: "अपने शब्दों में पूछें। छोटे, सामान्य या एक से अधिक भागों वाले प्रश्न भी पूछ सकते हैं।",
    starterProfile: "मेरी सहेजी हुई प्रोफ़ाइल",
    starterProfileNote: "देखें कि अभी कौन-सी जानकारी दर्ज है।",
    starterDiscovery: "उपयुक्त योजनाएँ खोजें",
    starterDiscoveryNote: "अपनी सहेजी हुई जानकारी के आधार पर योजनाएँ देखें।",
    starterScheme: "किसी योजना को समझें",
    starterSchemeNote: "लाभ, पात्रता और दस्तावेज़ पूछें।",
    starterCompare: "योजनाओं की तुलना करें",
    starterCompareNote: "दो योजनाओं के बीच अंतर समझें।",
    starterMulti: "विस्तृत प्रश्न पूछें",
    starterMultiNote: "पात्रता, लाभ, दस्तावेज़ और आवेदन प्रक्रिया एक साथ पूछें।",
    capabilityProfile: "सहेजी हुई प्रोफ़ाइल",
    capabilityRules: "समीक्षित नियम",
    capabilitySources: "योजना स्रोत",
    capabilityHistory: "बदलाव का इतिहास",
  },
};

function parseAnswer(question: EligibilityQuestion, value: string): AnswerValue {
  if (question.type === "number") return Number(value);
  if (question.type === "boolean") return value === "true";
  if (question.type === "array") return value.split(",").map((item) => item.trim()).filter(Boolean);
  return value;
}

function parseChangeValue(attribute: AttributeInfo, value: string): AnswerValue {
  if (attribute.type === "number") return Number(value);
  if (attribute.type === "boolean") return value === "true";
  if (attribute.type === "array") return value.split(",").map((item) => item.trim()).filter(Boolean);
  return value;
}

function FollowUpField({ question, value, onChange }: {
  question: EligibilityQuestion; value: string | undefined; onChange: (value: string) => void;
}) {
  const id = `follow-up-${question.attribute}`;
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{question.question}{question.unit ? ` (${question.unit})` : ""}</Label>
      {question.enum ? (
        <Select id={id} value={value ?? ""} onChange={(event) => onChange(event.target.value)}>
          <option value="">Select…</option>{question.enum.map((item) => <option key={item} value={item}>{item}</option>)}
        </Select>
      ) : question.type === "boolean" ? (
        <Select id={id} value={value ?? ""} onChange={(event) => onChange(event.target.value)}>
          <option value="">Select…</option><option value="true">Yes</option><option value="false">No</option>
        </Select>
      ) : (
        <Input id={id} type={question.type === "number" ? "number" : "text"} value={value ?? ""}
          onChange={(event) => onChange(event.target.value)}
          placeholder={question.type === "array" ? "Comma-separated values" : ""} />
      )}
    </div>
  );
}

function ChangeField({ attribute, value, onChange }: {
  attribute: AttributeInfo; value: string; onChange: (value: string) => void;
}) {
  const id = `change-${attribute.name}`;
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{attribute.label}{attribute.unit ? ` (${attribute.unit})` : ""}</Label>
      {attribute.enum ? (
        <Select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">Select…</option>{attribute.enum.map((item) => <option key={item} value={item}>{item}</option>)}
        </Select>
      ) : attribute.type === "boolean" ? (
        <Select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">Select…</option><option value="true">Yes</option><option value="false">No</option>
        </Select>
      ) : (
        <Input id={id} type={attribute.type === "number" ? "number" : "text"} value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={attribute.type === "array" ? "Comma-separated values" : ""} />
      )}
    </div>
  );
}

function isRetryable(cause: unknown): boolean {
  return cause instanceof ApiError && (cause.kind === "network" || cause.status === 429 || cause.status >= 500);
}

export function FindSchemesPage() {
  const agentStatus = useQuery({ queryKey: ["agent-status"], queryFn: api.agentStatus, retry: false });
  const citizen = useQuery({ queryKey: ["my-citizen"], queryFn: api.myCitizen, retry: false });
  const [query, setQuery] = useState("");
  const [langChoice, setLangChoice] = useState<LangChoice>("auto");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [lastReplyLang, setLastReplyLang] = useState<ChatLanguage>("en");
  const [answerValues, setAnswerValues] = useState<Record<string, string>>({});
  const [activeQuestions, setActiveQuestions] = useState<EligibilityQuestion[]>([]);
  const [changeAttribute, setChangeAttribute] = useState("");
  const [changeValue, setChangeValue] = useState("");
  const [changeDate, setChangeDate] = useState("");
  const [showStructuredChange, setShowStructuredChange] = useState(false);
  const [activeRun, setActiveRun] = useState<AgentRun | null>(null);
  const [error, setError] = useState<{ message: string; retryable: boolean } | null>(null);
  const nextId = useRef(1);
  const lastRequest = useRef<{ text: string; answers?: Record<string, unknown> } | null>(null);

  const uiLang: ChatLanguage = langChoice === "auto" ? lastReplyLang : langChoice;
  const t = UI[uiLang];
  const apiLang = langChoice === "auto" ? undefined : langChoice;

  const sendMutation = useMutation({ mutationFn: api.chatSend });
  const confirmMutation = useMutation({ mutationFn: ({ id }: { id: string }) => api.chatConfirm(id, { conversation_id: conversationId, language: uiLang }) });
  const rejectMutation = useMutation({ mutationFn: ({ id }: { id: string }) => api.chatReject(id, { conversation_id: conversationId, language: uiLang }) });
  const submitChange = useMutation({ mutationFn: api.agentSubmitMe, onSuccess: setActiveRun });
  const clarify = useMutation({ mutationFn: ({ id, body }: { id: string; body: { text?: string; effective_at?: string; ignore_unsupported?: boolean } }) => api.agentClarify(id, body), onSuccess: setActiveRun });
  const busy = sendMutation.isPending || confirmMutation.isPending || rejectMutation.isPending || submitChange.isPending || clarify.isPending;
  const status = agentStatus.data;

  const addTurn = (turn: Omit<Turn, "id">) => setTurns((cur) => [...cur, { ...turn, id: nextId.current++ }]);

  const describe = (cause: unknown): { message: string; retryable: boolean } => {
    if (cause instanceof ApiError) {
      if (cause.status === 401) return { message: t.sessionExpired, retryable: false };
      if (cause.kind === "network") return { message: t.network, retryable: true };
      if (cause.status >= 500) return { message: t.generic, retryable: isRetryable(cause) };
      return { message: cause.message, retryable: isRetryable(cause) };
    }
    return { message: t.generic, retryable: false };
  };

  const applyReply = (reply: ChatReply) => {
    setLastReplyLang(reply.language);
    if (reply.conversation_id) setConversationId(reply.conversation_id);
    addTurn({ role: "assistant", text: reply.text, reply, failed: reply.error !== null });
    setActiveQuestions(reply.questions);
    setAnswerValues({});
    setActiveRun(reply.run && !reply.error && reply.status !== "rejected_change" ? reply.run : null);
    setShowStructuredChange(reply.fallback === "structured_form");
    if (reply.fallback === "structured_form") { setChangeAttribute(""); setChangeValue(""); setChangeDate(""); }
  };

  const submit = async (text: string, opts: { answers?: Record<string, unknown>; display?: string; retry?: boolean } = {}) => {
    const normalized = text.trim();
    if (!normalized || busy || normalized.length > MAX_CHARS) return;
    lastRequest.current = { text: normalized, answers: opts.answers };
    if (opts.retry) setTurns((cur) => cur.filter((turn) => !turn.failed));
    else addTurn({ role: "citizen", text: opts.display ?? normalized });
    setQuery("");
    setError(null);
    setActiveRun(null);
    setActiveQuestions([]);
    setShowStructuredChange(false);
    try {
      applyReply(await sendMutation.mutateAsync({ message: normalized, conversation_id: conversationId, answers: opts.answers, language: apiLang }));
    } catch (cause) {
      setError(describe(cause));          // never fabricate an assistant answer when the backend failed
    }
  };

  const retry = () => { const last = lastRequest.current; if (last) void submit(last.text, { answers: last.answers, retry: true }); };
  const lastReply = [...turns].reverse().find((turn) => turn.reply)?.reply;
  const retryable = Boolean(lastReply?.error?.retryable && turns[turns.length - 1]?.failed) || (error?.retryable ?? false);

  const onSubmit = (event: FormEvent) => { event.preventDefault(); void submit(query); };
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void submit(query); }
  };

  const runAction = async (kind: "confirm" | "reject", id: string) => {
    setError(null);
    try {
      const reply = await (kind === "confirm" ? confirmMutation : rejectMutation).mutateAsync({ id });
      applyReply(reply);
    } catch (cause) {
      setError(describe(cause));
    }
  };

  const submitFollowUp = (event: FormEvent) => {
    event.preventDefault();
    if (!activeQuestions.length || !activeQuestions.every((item) => answerValues[item.attribute]?.trim())) return;
    const answers = Object.fromEntries(activeQuestions.map((item) => [item.attribute, parseAnswer(item, answerValues[item.attribute])]));
    const summary = activeQuestions.map((item) => `${item.label}: ${answerValues[item.attribute]}`).join("; ");
    void submit(t.refine, { answers, display: `${t.tempAnswers}: ${summary}` });
  };

  const submitStructuredChange = (event: FormEvent) => {
    event.preventDefault();
    if (!status || !changeAttribute || !changeValue.trim()) return;
    const attribute = status.attributes.find((item) => item.name === changeAttribute);
    if (!attribute) return;
    const value = parseChangeValue(attribute, changeValue);
    if (typeof value === "number" && !Number.isFinite(value)) { setError({ message: `Enter a valid number for ${attribute.label}.`, retryable: false }); return; }
    addTurn({ role: "citizen", text: `Report change: ${attribute.label} → ${changeValue} (effective ${changeDate})` });
    setError(null);
    setShowStructuredChange(false);
    submitChange.mutate({ structured: { changes: { [attribute.name]: { new: value } } }, ...(changeDate ? { effective_at: dateInputToEffectiveAt(changeDate) } : {}) });
  };

  const newConversation = () => {
    setTurns([]); setConversationId(null); setActiveRun(null); setActiveQuestions([]); setAnswerValues({}); setError(null);
    setShowStructuredChange(false); setQuery(""); lastRequest.current = null; setLastReplyLang(langChoice === "auto" ? "en" : langChoice);
  };

  const allAnswersProvided = activeQuestions.length > 0 && activeQuestions.every((item) => answerValues[item.attribute]?.trim());
  const activeAttribute = status?.attributes.find((item) => item.name === changeAttribute);
  const suggestions = (lastReply?.suggestions?.length ? lastReply.suggestions : t.suggestions.split("|"));

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <div className="rounded-2xl border border-teal-100 bg-gradient-to-br from-teal-50 via-white to-sky-50 p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-teal-100 bg-white text-teal-700 shadow-sm">
              <BookOpen className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-teal-700">Citizen guidance</p>
              <h1 className="mt-0.5 text-xl font-semibold tracking-tight">{t.title}</h1>
              <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">{t.subtitle}</p>
            </div>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={newConversation} disabled={busy} className="bg-white/90">{t.newChat}</Button>
        </div>
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor="chat-language">{t.language}</Label>
            <Select id="chat-language" value={langChoice} onChange={(e) => setLangChoice(e.target.value as LangChoice)} className="min-w-36 bg-white">
              <option value="auto">{t.auto}</option><option value="en">English</option><option value="hi">हिन्दी</option>
            </Select>
          </div>
          <p className="pb-2 text-xs text-muted-foreground">{t.tryPromptNote}</p>
        </div>
        <div className="flex flex-wrap gap-2 border-t border-teal-100/80 pt-3">
          {[{ icon: UserRound, label: t.capabilityProfile }, { icon: ClipboardList, label: t.capabilityRules },
            { icon: BookOpen, label: t.capabilitySources }, { icon: FileText, label: t.capabilityHistory }].map((item) => {
              const Icon = item.icon;
              return <span key={item.label} className="inline-flex items-center gap-1.5 rounded-full border border-teal-100 bg-white/80 px-2.5 py-1 text-[11px] font-medium text-slate-600"><Icon className="h-3 w-3 text-teal-700" aria-hidden="true" />{item.label}</span>;
            })}
        </div>
      </div>
      {!citizen.isPending && citizen.isError && (
        <p role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">{t.noProfile}</p>
      )}
      {turns.length === 0 && !busy && (
        <section aria-label={t.tryPromptTitle} className="rounded-2xl border border-border bg-card p-4 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-50 text-teal-700"><Search className="h-4 w-4" aria-hidden="true" /></div>
            <div>
              <h2 className="text-sm font-semibold">{t.tryPromptTitle}</h2>
              <p className="text-xs text-muted-foreground">{t.tryPromptNote}</p>
            </div>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {[
              { icon: UserRound, title: t.starterProfile, note: t.starterProfileNote, query: "What information do you currently have saved in my profile?" },
              { icon: ClipboardList, title: t.starterDiscovery, note: t.starterDiscoveryNote, query: "Which government schemes might be relevant to my saved circumstances?" },
              { icon: BookOpen, title: t.starterScheme, note: t.starterSchemeNote, query: "What are the benefits, age requirements and documents for PM Kisan?" },
              { icon: Search, title: t.starterCompare, note: t.starterCompareNote, query: "Compare PMAY Urban and PM Ujjwala 2.0." },
              { icon: Sparkles, title: t.starterMulti, note: t.starterMultiNote, query: "For PM Kisan, explain the available eligibility information, benefits, required documents and how to apply. Tell me which details are missing or unreviewed." },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <button key={item.title} type="button" disabled={busy} onClick={() => void submit(item.query)}
                  className="group flex min-h-[76px] items-start gap-3 rounded-xl border border-border bg-background p-3 text-left transition-all hover:-translate-y-0.5 hover:border-teal-300 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-teal-50 text-teal-700"><Icon className="h-4 w-4" aria-hidden="true" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium">{item.title}</span>
                    <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{item.note}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}
      {turns.length === 0 && !busy && (
        <section aria-label="More scheme examples" className="overflow-hidden rounded-2xl border border-teal-100 bg-gradient-to-br from-white via-teal-50/50 to-sky-50/70 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-teal-100/80 px-4 py-3.5">
            <div className="flex items-start gap-2.5">
              <span className="mt-0.5 flex h-8 w-8 items-center justify-center rounded-lg bg-teal-100 text-teal-800"><BookOpen className="h-4 w-4" aria-hidden="true" /></span>
              <div>
                <h2 className="text-sm font-semibold">Explore more scheme examples</h2>
                <p className="mt-0.5 text-xs text-muted-foreground">Try catalogue questions from different welfare areas in the selected cohort.</p>
                <p className="mt-1 text-[11px] leading-relaxed text-amber-800">Catalogue records are research material; details may not be independently reviewed or backed by an approved eligibility rule.</p>
              </div>
            </div>
            <span className="rounded-full border border-teal-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-teal-800">50 selected records</span>
          </div>
          <div className="flex flex-wrap gap-2 px-4 py-3">
            {[
              ["PM Kisan · Farmers", "For PM Kisan, explain the available eligibility information, benefits, required documents and how to apply. Tell me which details are missing or unreviewed."],
              ["PMAY Urban · Housing", "For PMAY Urban, explain the available eligibility information, benefits, documents and application steps. Which details are missing from the record?"],
              ["PM Matru Vandana · Mothers", "What does the current catalogue say about PMMVY: who it is intended for, what support is described, and how to apply? Show the source and review status."],
              ["Ujjwala 2.0 · LPG", "What information is available for Pradhan Mantri Ujjwala Yojana 2.0 about benefits, documents and application?"],
              ["PM Internship · Youth", "I am looking for an internship. What eligibility, benefits and application information is available for the Prime Minister's Internship Scheme?"],
              ["PM Vishwakarma · Artisans", "What is recorded for PM Vishwakarma about artisan support, training and application?"],
              ["Ladki Bahin · Women", "Summarise the available catalogue information for Majhi Ladki Bahin Yojana and show its review status."],
              ["PM-USP · Students", "What does the PM-USP Central Sector Scholarship record say about student eligibility, support and documents?"],
              ["NSAP · Older adults", "What does the available NSAP Indira Gandhi National Old Age Pension catalogue entry say about its purpose, eligibility information, benefits and application?"],
              ["Lakshmir Bhandar · Women", "What does the Lakshmir Bhandar catalogue entry say about eligibility, support, documents and application?"],
              ["New Swarnima · Finance", "What information is listed for the New Swarnima Scheme for Women, including eligibility and financial support? Show missing fields and review status."],
              ["Madhu Babu Pension · Odisha", "Summarise the available Madhu Babu Pension Yojana catalogue details, including any listed eligibility, benefits and application information."]
            ].map(([label, question]) => (
              <button key={label} type="button" disabled={busy} onClick={() => void submit(question)}
                className="rounded-full border border-teal-200/90 bg-white/90 px-3 py-1.5 text-xs font-medium text-slate-700 shadow-[0_1px_0_rgba(15,118,110,0.04)] transition-all hover:-translate-y-0.5 hover:border-teal-400 hover:bg-teal-50 hover:text-teal-900 hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50">
                {label}
              </button>
            ))}
          </div>
        </section>
      )}
      <div role="log" aria-label="Conversation" aria-live="polite" className="flex max-h-[58vh] min-h-80 flex-col gap-3 overflow-y-auto rounded-2xl border border-border bg-gradient-to-b from-muted/40 to-background p-4 shadow-inner">
        <div className="max-w-[95%] self-start rounded-lg border border-border bg-card p-3"><p lang={uiLang} className="text-sm">{t.greeting}</p></div>
        {turns.map((turn) => (
          <div key={turn.id} className={`max-w-[95%] rounded-2xl p-3.5 shadow-sm ${turn.role === "citizen" ? "self-end rounded-br-md whitespace-pre-line bg-primary text-sm text-primary-foreground" : "self-start rounded-bl-md border border-border bg-card"}`}>
            {turn.reply ? <ChatBubble reply={turn.reply} /> : <p className="whitespace-pre-line text-sm">{turn.text}</p>}
            {turn.reply?.error && (
              <p role="note" className="mt-2 rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-950">
                {turn.reply.error.message}
              </p>
            )}
          </div>
        ))}
        {busy && (
          <div role="status" aria-live="polite" className="flex items-center gap-2 self-start rounded-lg border border-border bg-card p-3 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /><span>{t.thinking}</span>
          </div>
        )}
      </div>

      {activeQuestions.length > 0 && (
        <form onSubmit={submitFollowUp} className="flex flex-col gap-3 rounded-md border border-border p-4">
          <h2 className="font-medium">{t.followTitle}</h2>
          <p className="text-xs text-muted-foreground">{t.followNote}</p>
          {activeQuestions.map((item) => <FollowUpField key={item.attribute} question={item} value={answerValues[item.attribute]}
            onChange={(value) => setAnswerValues((cur) => ({ ...cur, [item.attribute]: value }))} />)}
          <Button type="submit" disabled={!allAnswersProvided || busy}>{t.followSubmit}</Button>
        </form>
      )}

      {status && showStructuredChange && (
        <form onSubmit={submitStructuredChange} className="flex flex-col gap-3 rounded-md border border-border p-4">
          <h2 className="font-medium">Report a change using the structured form</h2>
          <p className="text-xs text-muted-foreground">The change will be validated and shown for your confirmation before it is saved.</p>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="change-attribute">What changed?</Label>
            <Select id="change-attribute" value={changeAttribute} onChange={(event) => { setChangeAttribute(event.target.value); setChangeValue(""); }}>
              <option value="">Select…</option>{status.attributes.map((item) => <option key={item.name} value={item.name}>{item.label[0]?.toLocaleUpperCase()}{item.label.slice(1)}</option>)}
            </Select>
          </div>
          {activeAttribute && <ChangeField attribute={{ ...activeAttribute, label: `${activeAttribute.label[0]?.toLocaleUpperCase() ?? ""}${activeAttribute.label.slice(1)}` }} value={changeValue} onChange={setChangeValue} />}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="change-effective-date">When did this change take effect? (optional)</Label>
            <Input id="change-effective-date" type="date" value={changeDate} onChange={(event) => setChangeDate(event.target.value)} />
            <p className="text-xs text-muted-foreground">Leave blank to use the time you report this change. If you choose today, it is recorded from the current time.</p>
          </div>
          <Button type="submit" disabled={busy || !changeAttribute || !changeValue.trim()}>Review my change</Button>
        </form>
      )}

      {activeRun && <RunPanel run={activeRun} busy={busy} error={null}
        onConfirm={() => void runAction("confirm", activeRun.run_id)}
        onReject={() => void runAction("reject", activeRun.run_id)}
        onClarify={(body) => clarify.mutate({ id: activeRun.run_id, body })} />}

      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-950">
          <span>{error.message}</span>
        </div>
      )}
      {retryable && !busy && <div><Button type="button" variant="outline" size="sm" onClick={retry}>{t.retry}</Button></div>}
      {agentStatus.isError && <p role="note" className="text-xs text-amber-900">Some assistant features are temporarily unavailable. You can still explore the scheme catalogue.</p>}
      {turns.length > 0 && <div className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3" aria-label={t.suggested}>
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{t.suggested}</p>
        <div className="flex flex-wrap gap-2">
          {suggestions.slice(0, 3).map((suggestion) => (
            <Button key={suggestion} type="button" variant="outline" size="sm" disabled={busy} className="whitespace-normal text-left" onClick={() => void submit(suggestion)}>{suggestion}</Button>
          ))}
        </div>
      </div>}
      <form onSubmit={onSubmit} className="flex items-end gap-2 rounded-2xl border border-border bg-card p-3 shadow-sm">
        <div className="flex flex-1 flex-col gap-1.5">
          <Label htmlFor="citizen-chat-input">{t.message}</Label>
          <textarea id="citizen-chat-input" lang={uiLang} className="min-h-20 rounded-xl border border-border bg-muted/30 p-3 text-sm outline-none transition focus:border-teal-300 focus:ring-2 focus:ring-teal-100" maxLength={MAX_CHARS}
            value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={onKeyDown} placeholder={t.placeholder} />
          <span className="self-end text-xs text-muted-foreground" aria-hidden="true">{query.length}/{MAX_CHARS} {t.chars}</span>
        </div>
        <Button type="submit" disabled={busy || !query.trim()}>{busy ? t.working : t.send}</Button>
      </form>
      <p className="text-xs text-muted-foreground">{t.footer}</p>
    </div>
  );
}
