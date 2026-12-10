import type { Disk, ProcessInfo, ServiceInfo, TopProcess } from "../../api/types";
import { formatBytes, formatPercent } from "../../lib/format";

function Table({ caption, head, children, empty }: {
  caption: string;
  head: string[];
  children: React.ReactNode;
  empty: string | null;
}) {
  return (
    <div className="overflow-x-auto rounded-md border border-rule bg-surface">
      <table className="w-full text-sm">
        <caption className="px-4 pt-3 pb-2 text-left font-bold">{caption}</caption>
        <thead>
          <tr className="border-y border-rule text-left text-muted">
            {head.map((h, i) => (
              <th key={h} scope="col" className={`px-4 py-2 font-normal ${i > 0 ? "text-right" : ""}`}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">{children}</tbody>
      </table>
      {empty && <p className="px-4 py-3 text-sm text-muted">{empty}</p>}
    </div>
  );
}

export function DisksTable({ disks }: { disks: Disk[] }) {
  return (
    <Table caption="Disks" head={["Mount", "Used", "Size", "Usage"]} empty={disks.length ? null : "No disks reported."}>
      {disks.map((d) => {
        const tone = d.percent >= 90 ? "bg-critical" : d.percent >= 75 ? "bg-warning" : "bg-ink/70";
        return (
          <tr key={d.mountpoint}>
            <th scope="row" className="px-4 py-2 text-left font-normal">
              <span className="font-bold">{d.mountpoint}</span>
              <span className="ml-2 text-xs text-muted">{d.fstype}</span>
            </th>
            <td className="px-4 py-2 text-right">{formatBytes(d.used_bytes)}</td>
            <td className="px-4 py-2 text-right">{formatBytes(d.total_bytes)}</td>
            <td className="px-4 py-2">
              <span className="ml-auto flex max-w-48 items-center justify-end gap-2">
                <span className="h-1.5 w-24 overflow-hidden rounded-full bg-rule">
                  <span className={`block h-full ${tone}`} style={{ width: `${d.percent}%` }} />
                </span>
                <span className="w-10 text-right">{formatPercent(d.percent)}</span>
              </span>
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

export function ServicesTable({ services }: { services: ServiceInfo[] }) {
  return (
    <Table
      caption="Services"
      head={["Unit", "State"]}
      empty={services.length ? null : "No services watched. Add them with --services when installing the agent."}
    >
      {services.map((s) => {
        const ok = s.active_state === "active";
        return (
          <tr key={s.name}>
            <th scope="row" className="px-4 py-2 text-left font-normal">{s.name}</th>
            <td className={`px-4 py-2 text-right ${ok ? "" : "font-bold text-critical"}`}>
              {s.active_state} ({s.sub_state})
            </td>
          </tr>
        );
      })}
    </Table>
  );
}

export function ProcessesTable({ processes }: { processes: ProcessInfo[] }) {
  return (
    <Table
      caption="Processes"
      head={["Name", "Instances", "CPU", "Memory"]}
      empty={processes.length ? null : "No processes watched. Add them with --processes when installing the agent."}
    >
      {processes.map((p) => (
        <tr key={p.name}>
          <th scope="row" className="px-4 py-2 text-left font-normal">
            {p.name}
            {!p.running && <span className="ml-2 font-bold text-critical">not running</span>}
          </th>
          <td className="px-4 py-2 text-right">{p.instance_count}</td>
          <td className="px-4 py-2 text-right">{formatPercent(p.cpu_percent)}</td>
          <td className="px-4 py-2 text-right">{formatBytes(p.memory_rss_bytes)}</td>
        </tr>
      ))}
    </Table>
  );
}

export function TopProcessesTable({ processes, caption = "Heaviest processes right now" }: { processes: TopProcess[]; caption?: string }) {
  return (
    <Table
      caption={caption}
      head={["Process", "User", "CPU", "Memory", "Threads"]}
      empty={processes.length ? null : "The agent did not report processes (agent 0.3 or newer is needed)."}
    >
      {processes.map((p) => (
        <tr key={p.pid}>
          <th scope="row" className="px-4 py-2 text-left font-normal">
            <span className="font-bold">{p.name}</span>
            <span className="ml-2 text-xs text-muted">pid {p.pid}</span>
          </th>
          <td className="px-4 py-2 text-right text-muted">{p.username ?? "–"}</td>
          <td className="px-4 py-2 text-right">{formatPercent(p.cpu_percent)}</td>
          <td className="px-4 py-2 text-right">{formatBytes(p.memory_rss_bytes)}</td>
          <td className="px-4 py-2 text-right">{p.threads ?? "–"}</td>
        </tr>
      ))}
    </Table>
  );
}
