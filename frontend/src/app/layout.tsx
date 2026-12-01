import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "VoiceSales OS — Enterprise AI Voice Sales Platform",
  description: "Multi-tenant AI voice sales agent management, testing, and telephony control plane",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
