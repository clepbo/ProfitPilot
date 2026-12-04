import { AuthShell } from "@/components/auth/ui";
import { AcceptInvite } from "@/components/workspace/AcceptInvite";

export const metadata = { title: "Join a business · ProfitPilot", referrer: "no-referrer" };

export default function InvitePage() {
  return (
    <AuthShell title="Join a business">
      <AcceptInvite />
    </AuthShell>
  );
}
