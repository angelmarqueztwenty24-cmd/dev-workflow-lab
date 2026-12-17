import { KeyRoundIcon } from "lucide-react";
import { useLocation } from "react-router";
import { Button } from "@/components/ui/button.tsx";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card.tsx";
import { loginUrl } from "@/lib/session.ts";

export function SignInPage() {
  const { pathname, search } = useLocation();
  return (
    <main className="flex min-h-screen items-center justify-center bg-muted/30 p-4">
      <Card className="w-full max-w-sm">
        <CardHeader className="text-center">
          <div className="mx-auto mb-2 flex size-10 items-center justify-center rounded-full bg-primary text-primary-foreground">
            <KeyRoundIcon className="size-5" />
          </div>
          <CardTitle className="text-xl">Lab console</CardTitle>
          <CardDescription>Sign in to see your documents and activity.</CardDescription>
        </CardHeader>
        <CardContent>
          <Button asChild className="w-full">
            <a href={loginUrl(pathname + search)}>Sign in</a>
          </Button>
          <p className="mt-4 text-center text-muted-foreground text-xs">
            You sign in at the identity provider. This page never sees your password.
          </p>
        </CardContent>
      </Card>
    </main>
  );
}
