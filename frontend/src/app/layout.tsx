import type { Metadata } from "next";
import { CopilotKit } from "@copilotkit/react-core";
import "@copilotkit/react-ui/styles.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "AnoDe · AI anomaly hunt",
  description: "Watch an analyst agent and a reviewer agent hunt anomalies in made-up data.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        <CopilotKit runtimeUrl="/api/copilotkit" agent="anomaly_agent">
          {children}
        </CopilotKit>
      </body>
    </html>
  );
}
