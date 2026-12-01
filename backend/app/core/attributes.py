"""Schema of the synthetic citizen state and the controlled vocabulary used by rules/dependencies.

This is a *data-model contract*, not a statement of any government's legal definitions.
Every state attribute, rule condition and dependency must use these names, types and units.
"""
from typing import Any

EDUCATION_ORDER = ["none", "primary", "secondary", "higher_secondary", "graduate", "postgraduate"]
MARITAL_STATES = ["single", "married", "widowed", "divorced", "separated"]

# type: number | string | boolean | array(of strings)
ATTRIBUTES: dict[str, dict[str, Any]] = {
    "age": {"label": "age", "type": "number", "integer": True, "min": 0, "max": 130, "unit": "years",
            "description": "Age in completed years; derived from date_of_birth when a date of birth is recorded"},
    "date_of_birth": {"label": "date of birth", "type": "string", "format": "date",
                      "description": "Date of birth in ISO YYYY-MM-DD format; age is derived as of each recorded state date"},
    "residency_since": {"label": "residency start date", "type": "string", "format": "date",
                         "description": "Date continuous residence in the relevant state/area began (ISO YYYY-MM-DD)"},
    "residency_years": {"label": "residency duration", "type": "number", "integer": True, "min": 0,
                         "max": 200, "unit": "years", "description": "Completed years since residency_since; derived as of each state date"},
    "gender": {"label": "gender", "type": "string", "enum": ["male", "female", "transgender", "other"],
               "description": "Self-declared gender"},
    "state_of_residence": {"label": "state of residence", "type": "string",
                           "description": "State or UT of ordinary residence (free text, compared case-insensitively)"},
    "residence_type": {"label": "residence type", "type": "string", "enum": ["rural", "urban"],
                       "description": "rural / urban"},
    "annual_household_income": {"label": "annual household income", "type": "number", "min": 0, "unit": "INR/year",
                                "description": "Annual household income in INR"},
    "social_category": {"label": "social category", "type": "string", "enum": ["general", "obc", "sc", "st"],
                        "description": "As certified"},
    "marital_status": {"label": "marital status", "type": "string", "enum": MARITAL_STATES,
                       "description": "Marital status"},
    "is_student": {"label": "student status", "type": "boolean", "description": "Currently enrolled in formal education"},
    "education_level": {"label": "education level", "type": "string", "enum": EDUCATION_ORDER,
                        "description": "Highest completed level"},
    "employment_status": {"label": "employment status", "type": "string",
                          "enum": ["unemployed", "employed", "self_employed", "unorganised_worker", "retired"],
                          "description": "Current employment status"},
    "disability_percentage": {"label": "disability percentage", "type": "number", "min": 0, "max": 100, "unit": "%",
                              "description": "Certified disability percentage (0 if none)"},
    "household_size": {"label": "household size", "type": "number", "integer": True, "min": 1, "unit": "persons",
                       "description": "Number of household members"},
    "has_bpl_card": {"label": "BPL card status", "type": "boolean", "description": "Holds a below-poverty-line card"},
    "owns_agricultural_land": {"label": "agricultural land ownership", "type": "boolean",
                               "description": "Owns agricultural land"},
    "is_pregnant_or_lactating": {"label": "pregnancy/lactation status", "type": "boolean",
                                 "description": "Pregnant or lactating"},
    "receiving_schemes": {"label": "currently received schemes", "type": "array",
                          "description": "scheme_codes the citizen currently receives"},
    # Explicit account predicates avoid treating any arbitrary bank account as
    # equivalent to a participating-bank or savings-bank account.
    "has_participating_bank_or_post_office_account": {
        "label": "has participating bank / post office account", "type": "boolean",
        "description": "Holds an individual account at a participating bank or post office for schemes that accept it"},
    "has_savings_bank_or_post_office_savings_account": {
        "label": "has savings bank / post office savings account", "type": "boolean",
        "description": "Holds a savings bank account or post office savings bank account"},
    "is_indian_citizen": {"label": "Indian citizen", "type": "boolean",
                           "description": "Whether the applicant is an Indian citizen"},
    "is_or_has_been_income_tax_payer": {
        "label": "is or has been an income-tax payer", "type": "boolean",
        "description": "Whether the applicant is or has previously been an income-tax payer under the Income-tax Act"},
}

# Attributes that may only move in one direction / along allowed edges (invalid transitions are rejected).
NON_DECREASING = {"age"}
ORDERED_NON_DECREASING = {"education_level": EDUCATION_ORDER}
ALLOWED_TRANSITIONS = {
    "marital_status": {
        "single": {"married"},
        "married": {"widowed", "divorced", "separated"},
        "widowed": {"married"},
        "divorced": {"married"},
        "separated": {"married", "divorced"},
    }
}

# Which attributes each event type may change. 'other' is unrestricted (still schema-validated).
EVENT_TYPES: dict[str, set[str] | None] = {
    "income_change": {"annual_household_income"},
    "employment_change": {"employment_status", "annual_household_income"},
    "relocation": {"state_of_residence", "residence_type"},
    "marital_status_change": {"marital_status", "household_size"},
    "education_change": {"education_level", "is_student"},
    "health_change": {"disability_percentage", "is_pregnant_or_lactating"},
    "household_change": {"household_size", "annual_household_income", "has_bpl_card"},
    "benefit_change": {"receiving_schemes"},
    "age_update": {"age"},
    "birth_date_change": {"date_of_birth"},
    "residency_start_change": {"residency_since"},
    "bank_account_status_change": {
        "has_participating_bank_or_post_office_account",
        "has_savings_bank_or_post_office_savings_account",
    },
    "citizenship_status_change": {"is_indian_citizen"},
    "taxpayer_status_change": {"is_or_has_been_income_tax_payer"},
    # A clock tick advances the as-of date; age and residency duration are
    # recomputed from their raw dates by derive_temporal_attributes().
    "clock_tick": set(),
    "other": None,
}


def attribute_unit(name: str) -> str | None:
    return ATTRIBUTES[name].get("unit")
