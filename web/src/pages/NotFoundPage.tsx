import { Link } from "react-router-dom";
import { Compass } from "lucide-react";
import { Button, Card } from "@/components/ui/primitives";

export function NotFoundPage() {
  return (
    <Card className="mx-auto mt-12 max-w-md p-10 text-center">
      <Compass className="mx-auto mb-3 h-10 w-10 text-muted" />
      <h2 className="text-xl font-semibold">404 — Page not found</h2>
      <p className="mt-2 text-sm text-muted">
        The route you opened does not exist in LedgerFlow.
      </p>
      <Link to="/" className="mt-5 inline-block">
        <Button>Back to Dashboard</Button>
      </Link>
    </Card>
  );
}
