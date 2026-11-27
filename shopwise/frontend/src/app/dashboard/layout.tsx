import { DashboardNav } from "@/components/screen/ScreenDashboard";

// Screen-activity dashboard: everything the screen assistant recorded, from the desktop app or the browser.
export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="mx-auto max-w-7xl px-4 pb-24 pt-12 sm:px-6">
      <p className="text-xs font-semibold uppercase tracking-[0.22em] text-muted">Screen activity</p>
      <h1 className="display mt-2 text-5xl leading-[0.98] sm:text-6xl">What you shopped, <em>and what it cost.</em></h1>
      <p className="mt-4 max-w-2xl text-sm text-ink-2">
        Recorded from your screen with your permission. Only confirmed payments count as spending; anything uncertain waits for you.
      </p>
      <div className="mt-8"><DashboardNav /></div>
      {children}
    </main>
  );
}
