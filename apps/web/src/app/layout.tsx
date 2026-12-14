import type { Metadata, Viewport } from "next";
import "./globals.css";
import { LiquidBackground } from "@/components/effects/LiquidBackground";
import { LiquidPointer } from "@/components/effects/LiquidPointer";
import { ToastProvider } from "@/components/ui/Toaster";
import { SessionProvider } from "@/lib/session";

export const metadata: Metadata = {
  title: "Cortexa — AI-Native Sales Automation",
  description: "Workspace dashboard for the Cortexa AI-native sales automation platform",
  icons: { icon: "/favicon.svg" },
};

export const viewport: Viewport = {
  themeColor: "#04060d",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <LiquidBackground />
        <LiquidPointer />
        <ToastProvider>
          <SessionProvider>{children}</SessionProvider>
        </ToastProvider>
      </body>
    </html>
  );
}
