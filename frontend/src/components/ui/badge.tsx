import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/utils/cn";

const badgeVariants = cva("inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium", {
  variants: {
    tone: {
      neutral: "border-border bg-muted text-foreground",
      amber: "border-amber-300 bg-amber-50 text-amber-900",
      green: "border-emerald-300 bg-emerald-50 text-emerald-900",
      red: "border-red-300 bg-red-50 text-red-900",
      blue: "border-blue-300 bg-blue-50 text-blue-900",
      purple: "border-purple-300 bg-purple-50 text-purple-900",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({ className, tone, ...p }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...p} />;
}
