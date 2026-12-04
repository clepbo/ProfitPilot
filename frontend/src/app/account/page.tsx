import { AccountSettings } from "@/components/auth/AccountSettings";
import { AuthShell } from "@/components/auth/ui";

export const metadata = { title: "Your account · ProfitPilot" };

export default function AccountPage() {
  return (
    <AuthShell title="Your account">
      <AccountSettings />
    </AuthShell>
  );
}
