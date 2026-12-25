import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  const configuredUrl = process.env.NEXT_PUBLIC_SITE_URL?.trim().replace(/\/$/, "");
  if (!configuredUrl || configuredUrl.includes("example.com")) {
    // Do not publish placeholder sitemap URLs or invite indexing on unconfigured deployments.
    return {
      rules: [{ userAgent: "*", disallow: ["/"] }],
    };
  }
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
    sitemap: `${configuredUrl}/sitemap.xml`,
  };
}
