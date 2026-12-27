import { BrowserRouter, Routes, Route } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "sonner";
import { ErrorBoundary } from "@/app/ErrorBoundary";
import { Layout } from "@/app/Layout";
import { DashboardPage } from "@/pages/DashboardPage";
import { EventsPage } from "@/pages/EventsPage";
import { DlqPage } from "@/pages/DlqPage";
import { ReconciliationPage } from "@/pages/ReconciliationPage";
import { AnomaliesPage } from "@/pages/AnomaliesPage";
import { DriftPage } from "@/pages/DriftPage";
import { SimulatorPage } from "@/pages/SimulatorPage";
import { SystemPage } from "@/pages/SystemPage";
import { NotFoundPage } from "@/pages/NotFoundPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 3000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/events" element={<EventsPage />} />
              <Route path="/dlq" element={<DlqPage />} />
              <Route path="/reconciliation" element={<ReconciliationPage />} />
              <Route path="/anomalies" element={<AnomaliesPage />} />
              <Route path="/drift" element={<DriftPage />} />
              <Route path="/simulator" element={<SimulatorPage />} />
              <Route path="/system" element={<SystemPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
        <Toaster richColors position="bottom-right" />
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
