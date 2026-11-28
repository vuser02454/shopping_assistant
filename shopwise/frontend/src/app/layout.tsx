import type { Metadata } from "next";
import { Geist, Geist_Mono, Instrument_Serif, Inter, Inter_Tight } from "next/font/google";
import AppTheme from "@/components/AppTheme";
import ChatPanel from "@/components/ChatPanel";
import Header from "@/components/Header";
import Motion from "@/components/Motion";
import ScreenAssistant from "@/components/ScreenAssistant";
import ShopProvider from "@/components/ShopProvider";
import { THEME_SCRIPT } from "@/components/ThemeSwitcher";
import "./globals.css";

const sans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const mono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });
const serif = Instrument_Serif({ variable: "--font-display-serif", subsets: ["latin"], weight: "400", style: ["normal", "italic"] });
// App pages: Inter for the interface, Inter Tight for heavy headings and figures.
const inter = Inter({ variable: "--font-inter", subsets: ["latin"] });
const interTight = Inter_Tight({ variable: "--font-inter-tight", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "ShopWise AI",
  description: "Understand your interests. Predict your needs. Plan your budget.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // data-mode / data-theme-pref are set by THEME_SCRIPT before first paint (the server can't know them).
    <html lang="en" suppressHydrationWarning className={`${sans.variable} ${mono.variable} ${serif.variable} ${inter.variable} ${interTight.variable} antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-screen">
        <Motion>
          <ShopProvider>
            <AppTheme>
              <Header />
              {children}
              <ScreenAssistant />
              <ChatPanel />
            </AppTheme>
          </ShopProvider>
        </Motion>
      </body>
    </html>
  );
}
