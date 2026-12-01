import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/services/api";

export const loginSchema = z.object({
  email: z.string().min(1, "Email is required").pipe(z.email("Enter a valid email address")),
  password: z.string().min(1, "Password is required"),
});
type LoginValues = z.infer<typeof loginSchema>;

export function LoginForm({ onSubmit }: { onSubmit: (email: string, password: string) => Promise<void> }) {
  const [serverError, setServerError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
  });

  const submit = handleSubmit(async ({ email, password }) => {
    setServerError(null);
    try {
      await onSubmit(email, password);
    } catch (e) {
      setServerError(e instanceof ApiError ? e.message : "Unexpected error. Please try again.");
    }
  });

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4" aria-label="Sign in">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="email">Email</Label>
        <Input id="email" type="email" autoComplete="username" aria-invalid={!!errors.email}
               aria-describedby={errors.email ? "email-err" : undefined} {...register("email")} />
        {errors.email && <p id="email-err" className="text-xs text-destructive">{errors.email.message}</p>}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="password">Password</Label>
        <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password}
               aria-describedby={errors.password ? "pw-err" : undefined} {...register("password")} />
        {errors.password && <p id="pw-err" className="text-xs text-destructive">{errors.password.message}</p>}
      </div>
      {serverError && <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-destructive">{serverError}</p>}
      <Button type="submit" disabled={isSubmitting}>
        {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />} Sign in
      </Button>
    </form>
  );
}
