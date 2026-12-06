import { HealthBadge } from "./features/system/HealthBadge";

export default function App() {
  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
        <div className="flex items-baseline gap-3">
          <span className="text-lg font-semibold tracking-tight">SentinelOps</span>
          <span className="text-sm text-slate-400">Server monitoring &amp; recovery</span>
        </div>
        <HealthBadge />
      </header>
      <main className="mx-auto max-w-5xl px-6 py-10">
        <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-6">
          <h1 className="text-xl font-medium">Platform skeleton is running</h1>
          <p className="mt-2 text-slate-400">
            The badge in the header polls <code className="text-slate-200">/api/ready</code>{" "}
            every 10 seconds. Stop the database container and it turns amber; stop the backend and
            it turns red.
          </p>
        </section>
      </main>
    </div>
  );
}
