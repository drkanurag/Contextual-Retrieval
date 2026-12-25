import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  const siteUrl = (process.env.NEXT_PUBLIC_SITE_URL || "https://example.com").replace(/\/$/, "");
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/explorer"],
        disallow: [
          "/api/",
          "/health/",
          "/login",
          "/workspace",
          "/chat",
          "/search",
          "/documents",
          "/pipeline",
          "/knowledge-graph",
          "/evaluations",
          "/feedback",
          "/monitoring",
          "/admin",
        ],
      },
    ],
    sitemap: `${siteUrl}/sitemap.xml`,
  };
}
