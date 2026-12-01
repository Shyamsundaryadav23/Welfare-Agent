/** Presentation-only labels for citizen-facing pages. These never affect rule keys or API payloads. */
const ATTRIBUTE_LABELS: Record<string, string> = {
  age: "Age",
  gender: "Gender",
  is_student: "Student status",
  residence_type: "Area type",
  education_level: "Education level",
  employment_status: "Employment status",
  receiving_schemes: "Other benefits received",
  state_of_residence: "State of residence",
  owns_agricultural_land: "Owns agricultural land",
  annual_household_income: "Annual household income",
  family_income: "Family income",
  parental_income: "Parental income",
  personal_income: "Personal income",
  family_size: "Family size",
  marital_status: "Marital status",
  disability_pct: "Disability percentage",
  residency_years: "Years lived in the state",
  occupation_group: "Occupation",
  occupation_trade: "Trade or occupation",
  land_holding: "Landholding",
  land_holding_acres: "Landholding (acres)",
  owns_pucca_house: "Owns a permanent house",
  bank_account: "Has a bank account",
  other_pension: "Receives another pension",
  other_scholarship: "Receives another scholarship",
  pregnancy_status: "Currently pregnant",
  course_type: "Course type",
  previous_marks: "Previous marks",
  previous_marks_pct: "Previous marks (%)",
  class12_percentile: "Class 12 percentile",
  disability_type: "Disability type",
  bpl_status: "Below-poverty-line status",
  category: "Social category",
  minority_community: "Minority-community status",
};

export function citizenLabel(attribute: string): string {
  return ATTRIBUTE_LABELS[attribute] ?? attribute.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function citizenValue(attribute: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not provided";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length ? value.map(String).join(", ") : "None recorded";
  if (typeof value === "number" && /income|amount|turnover/i.test(attribute)) {
    return `${new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(value)} per year`;
  }
  if (typeof value === "string") return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function outcomeLabel(value: string | null | undefined): string {
  if (!value) return "No earlier assessment";
  if (value === "ELIGIBLE") return "Meets recorded conditions";
  if (value === "NOT_ELIGIBLE") return "One or more conditions not met";
  if (value === "UNKNOWN") return "More information needed";
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function transitionLabel(value: string): string {
  const labels: Record<string, string> = {
    NEWLY_ELIGIBLE: "Newly meets the conditions",
    NO_LONGER_ELIGIBLE: "No longer meets the conditions",
    REMAINED_ELIGIBLE: "Continues to meet the conditions",
    REMAINED_NOT_ELIGIBLE: "Conditions remain unmet",
    UNCHANGED: "No change in the assessment",
    RESOLVED_TO_ELIGIBLE: "Now meets the conditions",
    RESOLVED_TO_NOT_ELIGIBLE: "Conditions confirmed as unmet",
    BECAME_UNKNOWN: "Needs more information",
    REMAINED_UNKNOWN: "Still needs more information",
    OTHER_STATUS_CHANGE: "Assessment result changed",
  };
  return labels[value] ?? value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function eventLabel(value: string): string {
  const labels: Record<string, string> = {
    INCOME_CHANGE: "Income changed",
    EMPLOYMENT_CHANGE: "Employment changed",
    MARITAL_CHANGE: "Marital status changed",
    FAMILY_CHANGE: "Family circumstances changed",
    LOCATION_CHANGE: "Residence changed",
    EDUCATION_CHANGE: "Education changed",
    DISABILITY_CHANGE: "Disability information changed",
    ASSET_CHANGE: "Assets changed",
    BENEFIT_CHANGE: "Other benefits changed",
    CLOCK_TICK: "Time-based review",
  INITIAL_STATE: "Starting profile saved",
  };
  return labels[value.toUpperCase()] ?? value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

/** Explain how a raw condition participates in the containing AND/OR/NOT rule tree. */
export function conditionLogicContext(groupContext: string[] | undefined, outcome: string): string | null {
  const context = groupContext ?? [];
  if (context.some((entry) => entry.startsWith("NOT"))) {
    if (outcome === "FAILED") return "This condition is intentionally negated: not meeting it satisfies this part of the rule.";
    if (outcome === "PASSED") return "This condition is negated: meeting it does not satisfy this part of the rule.";
    return "The rule requires the opposite of this condition, but the recorded details are incomplete.";
  }
  if (context.some((entry) => entry.startsWith("OR")) && outcome === "FAILED") {
    return "This is one alternative. Another alternative may still satisfy this part of the rule.";
  }
  return null;
}
