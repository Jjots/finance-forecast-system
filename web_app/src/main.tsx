import "@fontsource/inter/400.css"; import "@fontsource/inter/600.css"; import "./styles.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 15 * 60_000, retry: false } } });
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={qc}><BrowserRouter><App /></BrowserRouter></QueryClientProvider>);
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
