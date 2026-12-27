import React from "react";
import { AlertTriangle } from "lucide-react";
import { Button, Card } from "@/components/ui/primitives";

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || "Unexpected rendering error" };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-bg p-6">
          <Card className="max-w-md p-8 text-center">
            <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-danger" />
            <h1 className="text-lg font-semibold">Something went wrong</h1>
            <p className="mt-2 text-sm text-muted">{this.state.message}</p>
            <Button className="mt-5" onClick={() => window.location.reload()}>
              Reload Dashboard
            </Button>
          </Card>
        </div>
      );
    }
    return this.props.children;
  }
}
