import { AuthShell } from "@/components/auth/ui";
import { AppHome } from "@/components/workspace/AppHome";

export const metadata = { title: "Your businesses · ProfitPilot" };

export default function AppPage() {
  return (
    <AuthShell title="Your businesses">
      <AppHome />
    </AuthShell>
  );
}
