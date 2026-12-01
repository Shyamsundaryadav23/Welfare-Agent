import { Navigate, useLocation } from "react-router-dom";
import { useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "@/app/auth";
import { LoginForm } from "@/features/LoginForm";
import { DemoBanner } from "@/layouts/AppShell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useHealth } from "@/hooks/useHealth";
import { LoadingState } from "@/components/StateViews";
import { ArrowLeft, ArrowRight, BookOpen, ClipboardList, ShieldCheck, History } from "lucide-react";

type ProfileForm = {
  dateOfBirth: string; age: string; state: string; residenceSince: string; residenceType: string; income: string; incomeUnknown: boolean; householdSize: string;
  indianCitizen: string; gender: string; maritalStatus: string; student: string; educationLevel: string; employmentStatus: string;
  socialCategory: string; disabilityPercentage: string; bpl: string; agriculturalLand: string; pregnancy: string;
};

const EMPTY_PROFILE: ProfileForm = {
  dateOfBirth: "", age: "", state: "", residenceSince: "", residenceType: "", income: "", incomeUnknown: false, householdSize: "",
  indianCitizen: "", gender: "", maritalStatus: "", student: "", educationLevel: "", employmentStatus: "",
  socialCategory: "", disabilityPercentage: "", bpl: "", agriculturalLand: "", pregnancy: "",
};

function optionalNumber(value: string): number | undefined {
  if (!value.trim()) return undefined;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : undefined;
}

function optionalBoolean(value: string): boolean | undefined {
  if (value === "true") return true;
  if (value === "false") return false;
  return undefined;
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="flex flex-col gap-1.5 text-sm font-medium">{label}{children}{hint && <span className="text-xs font-normal text-muted-foreground">{hint}</span>}</label>;
}

export function LoginPage() {
  const { state, login, register: registerAccount } = useAuth();
  const loc = useLocation();
  const health = useHealth();
  const [registerMode, setRegisterMode] = useState(false);
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState<ProfileForm>(EMPTY_PROFILE);
  const [acknowledged, setAcknowledged] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const update = (key: keyof ProfileForm, value: string) => setProfile((current) => ({ ...current, [key]: value }));

  function beginRegistration() {
    setRegisterMode(true); setStep(1); setError("");
  }

  function validateAccount(): boolean {
    if (name.trim().length < 2) { setError("Enter your name (at least 2 characters)."); return false; }
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) { setError("Enter a valid email address."); return false; }
    if (password.length < 12) { setError("Choose a password with at least 12 characters."); return false; }
    setError(""); return true;
  }

  function validateBasicCircumstances(): boolean {
    const hasDob = Boolean(profile.dateOfBirth);
    const hasAge = Boolean(profile.age.trim());
    if (!hasDob && !hasAge) { setError("Enter your date of birth or current age to create a useful starting profile."); return false; }
    if (hasDob) {
      const today = new Date();
      const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
      if (profile.dateOfBirth > todayIso) { setError("Date of birth cannot be in the future."); return false; }
    }
    if (hasAge) {
      const age = Number(profile.age);
      if (!Number.isInteger(age) || age < 0 || age > 130) { setError("Enter a whole-number age between 0 and 130."); return false; }
    }
    if (profile.state.trim().length < 2) { setError("Choose or enter your State or Union Territory of residence."); return false; }
    if (!profile.incomeUnknown && !profile.income.trim()) { setError("Enter an approximate annual household income, or select ‘I don't know / prefer not to say’."); return false; }
    if (profile.income.trim() && (!Number.isFinite(Number(profile.income)) || Number(profile.income) < 0)) { setError("Enter a valid non-negative household income."); return false; }
    setError(""); return true;
  }

  function nextStep() {
    if (step === 1 && !validateAccount()) return;
    if (step === 2 && !validateBasicCircumstances()) return;
    setError("");
    setStep((current) => Math.min(3, current + 1) as 1 | 2 | 3);
  }

  function buildAttributes(): Record<string, unknown> {
    const attributes: Record<string, unknown> = {};
    // Prefer DOB because the backend derives age at each state date; otherwise keep the supplied current age.
    if (profile.dateOfBirth) attributes.date_of_birth = profile.dateOfBirth;
    else if (profile.age.trim()) attributes.age = optionalNumber(profile.age);
    if (profile.state.trim()) attributes.state_of_residence = profile.state.trim();
    if (profile.residenceSince) attributes.residency_since = profile.residenceSince;
    if (profile.residenceType) attributes.residence_type = profile.residenceType;
    if (profile.indianCitizen) attributes.is_indian_citizen = optionalBoolean(profile.indianCitizen);
    if (profile.income.trim() && !profile.incomeUnknown) attributes.annual_household_income = optionalNumber(profile.income);
    if (profile.householdSize.trim()) attributes.household_size = optionalNumber(profile.householdSize);
    if (profile.gender) attributes.gender = profile.gender;
    if (profile.maritalStatus) attributes.marital_status = profile.maritalStatus;
    if (profile.student) attributes.is_student = optionalBoolean(profile.student);
    if (profile.educationLevel) attributes.education_level = profile.educationLevel;
    if (profile.employmentStatus) attributes.employment_status = profile.employmentStatus;
    if (profile.socialCategory) attributes.social_category = profile.socialCategory;
    if (profile.disabilityPercentage.trim()) attributes.disability_percentage = optionalNumber(profile.disabilityPercentage);
    if (profile.bpl) attributes.has_bpl_card = optionalBoolean(profile.bpl);
    if (profile.agriculturalLand) attributes.owns_agricultural_land = optionalBoolean(profile.agriculturalLand);
    if (profile.pregnancy) attributes.is_pregnant_or_lactating = optionalBoolean(profile.pregnancy);
    return attributes;
  }

  async function register(e: FormEvent) {
    e.preventDefault(); setError("");
    if (!validateAccount()) { setStep(1); return; }
    if (!acknowledged) { setError("Please acknowledge how your information is used before creating your profile."); return; }
    setSubmitting(true);
    try {
      await registerAccount({ email: email.trim(), password, display_name: name.trim(), attributes: buildAttributes() });
    } catch (err) { setError(err instanceof Error ? err.message : "Registration failed. Please try again."); }
    finally { setSubmitting(false); }
  }

  if (state.status === "loading") return <LoadingState label="Restoring session…" />;
  if (state.status === "authenticated") return <Navigate to={(loc.state as { from?: string } | null)?.from ?? "/"} replace />;

  return (
    <div className="min-h-screen bg-background">
      <DemoBanner />
      <main className="mx-auto grid min-h-[calc(100vh-36px)] max-w-6xl items-center gap-10 px-4 py-10 lg:grid-cols-[1.1fr_0.9fr] lg:px-8">
        <section className="flex flex-col gap-6">
          <div>
            <Badge tone="blue">Welfare information and decision support</Badge>
            <h1 className="mt-4 max-w-2xl text-3xl font-semibold tracking-tight sm:text-4xl">Start with your circumstances. Understand the support you can explore.</h1>
            <p className="mt-4 max-w-xl text-base leading-relaxed text-muted-foreground">Create a starting profile from the details you choose to share. We compare those details with reviewed scheme conditions, explain what is known, and show when more information is needed.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border bg-card p-4"><ClipboardList className="h-5 w-5 text-primary"/><h2 className="mt-3 text-sm font-semibold">1. Create a profile</h2><p className="mt-1 text-xs leading-relaxed text-muted-foreground">Share relevant details. Optional answers can be left blank.</p></div>
            <div className="rounded-xl border bg-card p-4"><BookOpen className="h-5 w-5 text-primary"/><h2 className="mt-3 text-sm font-semibold">2. Explore schemes</h2><p className="mt-1 text-xs leading-relaxed text-muted-foreground">Review available scheme information and the conditions that can be checked.</p></div>
            <div className="rounded-xl border bg-card p-4"><History className="h-5 w-5 text-primary"/><h2 className="mt-3 text-sm font-semibold">3. Keep it current</h2><p className="mt-1 text-xs leading-relaxed text-muted-foreground">Later changes are recorded separately so earlier profile versions remain available.</p></div>
          </div>
          <div className="flex items-start gap-3 rounded-xl border border-border bg-muted/50 p-4 text-sm">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-primary"/>
            <p className="text-muted-foreground">Your profile is self-reported. This prototype does not verify identity, access private government databases, or make official eligibility decisions. Never enter Aadhaar numbers, bank credentials or other service passwords.</p>
          </div>
        </section>

        <Card className="mx-auto w-full max-w-xl shadow-sm">
          <CardHeader>
            <CardTitle className="text-xl">{registerMode ? "Create your citizen profile" : "Welcome back"}</CardTitle>
            <p className="text-sm text-muted-foreground">{registerMode ? "Your account and first profile snapshot are created together. This becomes your starting point (T1)." : "Sign in to review your profile, explore scheme information and keep your details up to date."}</p>
          </CardHeader>
          <CardContent className="flex flex-col gap-4 pt-2">
            {health.isError && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-destructive">The service is temporarily unavailable. Please try again when the server is running.</p>}
            {!registerMode ? (
              <>
                <LoginForm onSubmit={login}/>
                <div className="relative py-1 text-center text-xs text-muted-foreground"><span className="bg-card px-2">New to Welfare Access?</span><div className="absolute inset-x-0 top-1/2 -z-10 border-t"/></div>
                <button type="button" onClick={beginRegistration} className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-3 text-sm font-semibold text-primary-foreground hover:opacity-90">Create your starting profile <ArrowRight className="h-4 w-4"/></button>
              </>
            ) : (
              <>
                <div className="flex items-center gap-2" aria-label={`Registration step ${step} of 3`}>
                  {[1,2,3].map((n) => <div key={n} className={`h-1.5 flex-1 rounded-full ${step >= n ? "bg-primary" : "bg-muted"}`}/>) }
                  <span className="ml-1 text-xs text-muted-foreground">{step}/3</span>
                </div>
                {step === 1 && <div className="flex flex-col gap-3">
                  <h2 className="font-semibold">Your account</h2>
                  <Field label="Full name"><input required autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2" placeholder="How should we address you?"/></Field>
                  <Field label="Email address"><input required type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2" placeholder="you@example.com"/></Field>
                  <Field label="Password" hint="Use at least 12 characters."><input required type="password" autoComplete="new-password" minLength={12} value={password} onChange={(e) => setPassword(e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"/></Field>
                  <Button type="button" onClick={nextStep}>Continue to your profile <ArrowRight className="ml-2 h-4 w-4"/></Button>
                </div>}
                {step === 2 && <div className="flex flex-col gap-3">
                  <div><h2 className="font-semibold">Your basic circumstances</h2><p className="mt-1 text-xs text-muted-foreground">Age or date of birth, State/UT and an income response help create a useful starting profile. You may explicitly choose not to share income; other details can be skipped.</p></div>
                  <Field label="Date of birth (or enter current age below)" hint="Provide date of birth or current age. Date of birth lets us calculate age as time passes."><input type="date" value={profile.dateOfBirth} onChange={(e) => { update("dateOfBirth", e.target.value); if (e.target.value) update("age", ""); }} className="w-full rounded-md border border-input bg-background px-3 py-2"/></Field>
                  <Field label="Current age (if date of birth is not provided)" hint="Provide this if you leave date of birth blank."><input type="number" min="0" max="130" value={profile.age} disabled={!!profile.dateOfBirth} onChange={(e) => update("age", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2 disabled:opacity-50" placeholder="e.g. 28"/></Field>
                  <Field label="State or Union Territory of residence *"><input value={profile.state} onChange={(e) => update("state", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2" placeholder="e.g. Maharashtra"/></Field>
                  <Field label="When did you begin living in this state?" hint="Optional. Helps assess schemes with minimum residence-duration conditions over time."><input type="date" value={profile.residenceSince} onChange={(e) => update("residenceSince", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"/></Field>
                  <Field label="Area of residence"><select value={profile.residenceType} onChange={(e) => update("residenceType", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Prefer not to say / not sure</option><option value="rural">Rural</option><option value="urban">Urban</option></select></Field>
                  <Field label="Are you an Indian citizen?" hint="Optional; some schemes include citizenship conditions."><select value={profile.indianCitizen} onChange={(e) => update("indianCitizen", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="true">Yes</option><option value="false">No</option></select></Field>
                  <Field label="Annual household income (₹) *" hint="Enter an approximate annual amount, or explicitly choose not to share it."><input type="number" min="0" value={profile.income} disabled={profile.incomeUnknown} onChange={(e) => update("income", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2 disabled:opacity-50" placeholder="e.g. 240000"/><span className="mt-1 flex items-start gap-2 text-xs font-normal"><input id="income-unknown" type="checkbox" checked={profile.incomeUnknown} onChange={(e) => setProfile((current) => ({ ...current, incomeUnknown: e.target.checked, income: e.target.checked ? "" : current.income }))}/><label htmlFor="income-unknown">I don't know / prefer not to say</label></span></Field>
                  <Field label="Number of people in your household"><input type="number" min="1" max="100" value={profile.householdSize} onChange={(e) => update("householdSize", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2" placeholder="e.g. 4"/></Field>
                  <div className="flex gap-2"><Button type="button" variant="outline" className="flex-1" onClick={() => setStep(1)}><ArrowLeft className="mr-2 h-4 w-4"/>Back</Button><Button type="button" className="flex-1" onClick={nextStep}>Continue <ArrowRight className="ml-2 h-4 w-4"/></Button></div>
                </div>}
                {step === 3 && <form onSubmit={register} className="flex flex-col gap-3">
                  <div><h2 className="font-semibold">Additional details</h2><p className="mt-1 text-xs text-muted-foreground">Some schemes consider education, work, family or other circumstances. Share only what you are comfortable sharing; blank answers remain unknown.</p></div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Gender"><select value={profile.gender} onChange={(e) => update("gender", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Prefer not to say</option><option value="female">Female</option><option value="male">Male</option><option value="transgender">Transgender</option><option value="other">Other</option></select></Field>
                    <Field label="Marital status"><select value={profile.maritalStatus} onChange={(e) => update("maritalStatus", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Prefer not to say</option><option value="single">Single</option><option value="married">Married</option><option value="widowed">Widowed</option><option value="divorced">Divorced</option><option value="separated">Separated</option></select></Field>
                    <Field label="Currently studying"><select value={profile.student} onChange={(e) => update("student", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="true">Yes</option><option value="false">No</option></select></Field>
                    <Field label="Highest education completed"><select value={profile.educationLevel} onChange={(e) => update("educationLevel", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="none">No formal education</option><option value="primary">Primary</option><option value="secondary">Secondary</option><option value="higher_secondary">Higher secondary</option><option value="graduate">Graduate</option><option value="postgraduate">Postgraduate</option></select></Field>
                    <Field label="Employment status"><select value={profile.employmentStatus} onChange={(e) => update("employmentStatus", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="employed">Employed</option><option value="unemployed">Unemployed</option><option value="self_employed">Self-employed</option><option value="unorganised_worker">Unorganised worker</option><option value="retired">Retired</option></select></Field>
                    <Field label="Social category (optional)"><select value={profile.socialCategory} onChange={(e) => update("socialCategory", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Prefer not to say</option><option value="general">General</option><option value="obc">OBC</option><option value="sc">SC</option><option value="st">ST</option></select></Field>
                    <Field label="Disability percentage (optional)" hint="Enter 0 if none, or leave blank."><input type="number" min="0" max="100" value={profile.disabilityPercentage} onChange={(e) => update("disabilityPercentage", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"/></Field>
                    <Field label="Do you hold a BPL card?"><select value={profile.bpl} onChange={(e) => update("bpl", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="true">Yes</option><option value="false">No</option></select></Field>
                    <Field label="Do you own agricultural land?"><select value={profile.agriculturalLand} onChange={(e) => update("agriculturalLand", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Not provided</option><option value="true">Yes</option><option value="false">No</option></select></Field>
                    <Field label="Pregnant or lactating (optional)"><select value={profile.pregnancy} onChange={(e) => update("pregnancy", e.target.value)} className="w-full rounded-md border border-input bg-background px-3 py-2"><option value="">Prefer not to say</option><option value="true">Yes</option><option value="false">No</option></select></Field>
                  </div>
                  <div className="rounded-lg border bg-muted/40 p-3 text-xs text-muted-foreground">You can create a profile with only a few details and add more later. Missing information is shown as “more information needed”; it is never assumed to be false. Do not upload documents or enter government ID or bank-account numbers.</div>
                  <label className="flex items-start gap-2 text-xs text-muted-foreground"><input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} className="mt-0.5"/><span>I understand that these details are self-reported and used to compare my profile with available scheme information. This is an informational research prototype, not an official government eligibility decision.</span></label>
                  {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
                  <div className="flex gap-2"><Button type="button" variant="outline" className="flex-1" disabled={submitting} onClick={() => setStep(2)}><ArrowLeft className="mr-2 h-4 w-4"/>Back</Button><Button type="submit" className="flex-1" disabled={submitting || !acknowledged}>{submitting ? "Creating your profile…" : "Create account and starting profile"}</Button></div>
                </form>}
                {step !== 3 && error && <p role="alert" className="text-sm text-destructive">{error}</p>}
                <button type="button" onClick={() => { setRegisterMode(false); setStep(1); setError(""); }} className="text-center text-xs text-muted-foreground underline">Already have an account? Sign in</button>
              </>
            )}
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
