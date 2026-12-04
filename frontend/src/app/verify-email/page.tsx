import { VerifyEmail } from "@/components/auth/VerifyEmail";
import { AuthShell } from "@/components/auth/ui";

export const metadata = { title: "Confirm your email · ProfitPilot", referrer: "no-referrer" };

export default async function VerifyEmailPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  return (
    <AuthShell title="Confirm your email">
      <VerifyEmail token={token ?? ""} />
    </AuthShell>
  );
}
