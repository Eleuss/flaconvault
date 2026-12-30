import type { Metadata, Viewport } from "next";
import { Geist } from "next/font/google";
import "./globals.css";
import { SiteHeader } from "@/components/site-header";
import { SiteFooter } from "@/components/site-footer";

const geist = Geist({ subsets: ["latin", "latin-ext"], variable: "--font-geist", display: "swap" });

export const metadata: Metadata = {
  title: { default: "FlaconVault seal check", template: "%s – FlaconVault" },
  description: "Hold your phone to a FlaconVault seal to see whether the seal is ours, and read who sealed the bottle and when its seal was checked.",
  manifest: "/manifest.webmanifest",
  applicationName: "FlaconVault",
  appleWebApp: { capable: true, title: "FlaconVault", statusBarStyle: "default" },
  icons: { icon: "/icon.svg", apple: "/apple-icon.png" },
};
export const viewport: Viewport = {
  // The browser's own bar wears the page's ground (--bg in globals.css) in both modes.
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f5f2ec" },
    { media: "(prefers-color-scheme: dark)", color: "#121110" },
  ],
  colorScheme: "light dark",
  width: "device-width", initialScale: 1, viewportFit: "cover",
};

/** No wallet code here: only the expert pages load it (app/(expert)/layout.tsx). */
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={geist.variable}>
      <body className="flex min-h-dvh flex-col font-sans text-[15px] leading-relaxed">
        <SiteHeader />
        <main className="flex-1">{children}</main>
        <SiteFooter />
      </body>
    </html>
  );
}
