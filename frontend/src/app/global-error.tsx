"use client";

import React from "react";

export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: "system-ui, sans-serif", padding: "3rem", textAlign: "center" }}>
        <h1 style={{ fontSize: "1.25rem", fontWeight: 600 }}>Application Error</h1>
        <p style={{ color: "#64748b", margin: "0.75rem 0 1.25rem" }}>
          A critical error occurred while rendering this page.
        </p>
        <button
          onClick={reset}
          style={{
            background: "#3730a3",
            color: "#fff",
            border: "none",
            borderRadius: "8px",
            padding: "0.55rem 1.1rem",
            cursor: "pointer",
          }}
        >
          Reload application
        </button>
      </body>
    </html>
  );
}
