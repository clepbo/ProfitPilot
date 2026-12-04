import { AccountSettings } from "@/components/auth/AccountSettings";
import { SimpleShell } from "@/components/ui/SimpleShell";

export const metadata = { title: "Your account · ProfitPilot" };

export default function AccountPage() {
  return (
    <SimpleShell title="Your account" description="Your sign-in details and security.">
      <AccountSettings />
    </SimpleShell>
  );
}
