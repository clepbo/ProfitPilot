import Link from "next/link";
import { SignupForm } from "@/components/auth/SignupForm";
import { AuthShell } from "@/components/auth/ui";

export const metadata = { title: "Create account · ProfitPilot" };

export default function SignupPage() {
  return (
    <AuthShell
      title="Create your account"
      subtitle="Turn your business data into clear profit insight."
      footer={
        <>
          Already have an account?{" "}
          <Link href="/login" className="underline">
            Sign in
          </Link>
        </>
      }
    >
      <SignupForm />
    </AuthShell>
  );
}
