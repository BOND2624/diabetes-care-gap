import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { ApiProvider } from "./api/ApiContext";
import { createHttpApi } from "./api/httpApi";
import { createMockApi } from "./api/mock/mockApi";
import { AppRoutes } from "./AppRoutes";
import { AuthProvider } from "./features/auth/AuthContext";
import "./index.css";

// The mock API runs the screens with no backend. Turn it off in .env.local for Azure.
const api = import.meta.env.VITE_USE_MOCK_API === "true" ? createMockApi({ latencyMs: 200 }) : createHttpApi();

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("Missing #root element in index.html.");

createRoot(rootElement).render(
  <StrictMode>
    <ApiProvider api={api}>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </ApiProvider>
  </StrictMode>,
);
