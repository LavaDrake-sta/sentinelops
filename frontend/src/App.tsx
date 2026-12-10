import { Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { AlertsPage } from "./features/alerts/AlertsPage";
import { RulesPage } from "./features/alerts/RulesPage";
import { FleetPage } from "./features/fleet/FleetPage";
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
        <Route path="/servers/new" element={<AddServerPage />} />
        <Route path="/servers/:serverId" element={<ServerPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Layout>
  );
}
