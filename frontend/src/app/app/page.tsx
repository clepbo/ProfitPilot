import { SimpleShell } from "@/components/ui/SimpleShell";
import { AppHome } from "@/components/workspace/AppHome";

export const metadata = { title: "Your businesses · ProfitPilot" };

export default function AppPage() {
  return (
    <SimpleShell
      title="Your businesses"
      description="Each business is a separate, private workspace with its own data and team."
    >
      <AppHome />
    </SimpleShell>
  );
}
