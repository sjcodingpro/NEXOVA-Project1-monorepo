import type { Metadata } from "next";
import Link from "next/link";
import NavAuthLinks from "@/components/NavAuthLinks";
import RfpNotifications from "@/components/RfpNotifications";
import TelemetryProvider from "@/components/TelemetryProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Nexova Backoffice",
  description: "Internal operations dashboard for Nexova.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="bg-slate-950 text-slate-100 antialiased">
        <TelemetryProvider />
        <div className="min-h-screen flex flex-col">
          <header className="border-b border-slate-800 px-6 py-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="font-semibold tracking-tight text-lg">
                  Nexova
                </span>
                <span className="text-xs uppercase tracking-widest text-slate-500">
                  Backoffice
                </span>
              </div>
              <nav className="flex items-center gap-4 text-sm">
                <Link href="/" className="text-slate-300 hover:text-white">
                  Home
                </Link>
                <Link href="/incidents" className="text-slate-300 hover:text-white">
                  Incident Analysis
                </Link>
                <Link href="/suppliers" className="text-slate-300 hover:text-white">
                  Suppliers
                </Link>
                <Link href="/inventory/products" className="text-slate-300 hover:text-white">
                  Inventory
                </Link>
                <Link href="/reporting" className="text-slate-300 hover:text-white">
                  Reporting
                </Link>
                <Link href="/knowledge" className="text-slate-300 hover:text-white">
                  Sales Assistant
                </Link>
                <Link href="/support-chat" className="text-slate-300 hover:text-white">
                  Support Chat
                </Link>
                <Link href="/rfp" className="text-slate-300 hover:text-white">
                  RFP Intake
                </Link>
                <NavAuthLinks />
              </nav>
            </div>
          </header>
          <main className="flex-1">
            <RfpNotifications>{children}</RfpNotifications>
          </main>
        </div>
      </body>
    </html>
  );
}
