"use client";

import { usePathname } from "next/navigation";

// Internal app pages (/me, /admin, …) use the monochrome app theme: white/black backgrounds and
// Inter / Inter Tight / Instrument Serif. The landing story on "/" keeps its own look; the shop
// section under it opts in separately in app/page.tsx. usePathname renders on the server too,
// so there is no flash of the wrong theme.
export default function AppTheme({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  return <div className={path === "/" ? "" : "app-theme min-h-screen"}>{children}</div>;
}
