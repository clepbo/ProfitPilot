import { VerifyEmail } from "@/components/auth/VerifyEmail";
import { AuthShell } from "@/components/auth/ui";

export const metadata = { title: "Confirm your email · ProfitPilot", referrer: "no-referrer" };

export default function VerifyEmailPage() {
  return (
    <AuthShell title="Confirm your email">
      <VerifyEmail />
    </AuthShell>
  );
}
