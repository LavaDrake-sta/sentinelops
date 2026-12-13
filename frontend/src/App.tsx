import { Route, Routes } from "react-router-dom";

import { RequireRole } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { AccountPage } from "./features/admin/AccountPage";
import { AuditPage } from "./features/admin/AuditPage";
import { UsersPage } from "./features/admin/UsersPage";
import { AgentPage } from "./features/agents/AgentPage";
import { AgentsPage } from "./features/agents/AgentsPage";
import { AlertsPage } from "./features/alerts/AlertsPage";
import { RulesPage } from "./features/alerts/RulesPage";
import { FleetPage } from "./features/fleet/FleetPage";
import { IncidentPage } from "./features/incidents/IncidentPage";
import { IncidentsPage } from "./features/incidents/IncidentsPage";
import { SecurityPage } from "./features/security/SecurityPage";
import { AddServerPage } from "./features/onboarding/AddServerPage";
import { ServerPage } from "./features/server/ServerPage";
import { useLiveUpdates } from "./live/useLiveUpdates";

function NotFound() {
  return <p>There is nothing at this address.</p>;
}

export default function App() {
  const live = useLiveUpdates();
  return (
    <Layout live={live}>
      <Routes>
        <Route path="/" element={<FleetPage />} />
        <Route path="/alerts" element={<AlertsPage />} />
        <Route path="/alerts/rules" element={<RulesPage />} />
        <Route path="/incidents" element={<IncidentsPage />} />
        <Route path="/incidents/:incidentId" element={<IncidentPage />} />
        <Route path="/security" element={<SecurityPage />} />
        <Route path="/agents" element={<AgentsPage />} />
        <Route path="/agents/:serverId" element={<AgentPage />} />
        <Route path="/servers/new" element={<RequireRole role="admin"><AddServerPage /></RequireRole>} />
        <Route path="/users" element={<RequireRole role="admin"><UsersPage /></RequireRole>} />
        <Route path="/audit" element={<RequireRole role="admin"><AuditPage /></RequireRole>} />
        <Route path="/account" element={<AccountPage />} />
        <Route path="/servers/:serverId" element={<ServerPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  );
}
